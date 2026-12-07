"""Check that credentials and user input stay out of the projection tools' reports and errors.

These repository tests use deliberately credential-shaped values to exercise redaction.
"""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

from rdflib import Graph

SKILL_SCRIPTS = Path(__file__).resolve().parents[1] / "skills" / "data" / "ontology-to-lpg" / "scripts"
sys.path.insert(0, str(SKILL_SCRIPTS))
import build
import copy_graph as cg
import load_verify as lv
import model_review as mr
from shell import redact
from test_engine_gate import passing_report
from test_modeling import TEMPLATES, run_main
import triplestore as ts


CANARY, CANARY2 = "canaryPW1", "canaryPW2"


def leaky_neo4j():
    """A neo4j module whose driver fails with the URI and the credentials in its message, as a real
    driver's configuration error can."""
    fake = mock.MagicMock()

    def driver(uri, auth=None, **_):
        raise Exception(f"cannot reach {uri} as {auth}")
    fake.GraphDatabase.driver.side_effect = driver
    return fake


class Secrets(unittest.TestCase):
    """Finding #1 of the 2026-10-25 review: no password or token reaches the output or a report."""

    def test_redact_hides_userinfo_tokens_and_fragments(self):
        self.assertEqual(redact(f"neo4j+s://neo4j:{CANARY}@x.io:7687"), "neo4j+s://***@x.io:7687")
        self.assertEqual(redact(f"https://{CANARY}@host/x"), "https://***@host/x")   # userinfo without a colon
        self.assertEqual(redact(f"https://h/ds?graph=g&token={CANARY}#{CANARY2}"), "https://h/ds?graph=g&token=***")
        self.assertEqual(redact(f"https://h/q?X-Amz-Signature={CANARY}"), "https://h/q?X-Amz-Signature=***")
        self.assertEqual(redact("bolt://127.0.0.1:7687"), "bolt://127.0.0.1:7687")
        self.assertEqual(redact("not a url"), "not a url")

    def test_model_review_prints_no_credential(self):
        with mock.patch.dict(os.environ, {"NEO4J_PASSWORD": CANARY2}), mock.patch.dict(sys.modules, {"neo4j": leaky_neo4j()}):
            code, out = run_main(mr.main, ["--uri", f"bolt://neo4j:{CANARY}@h:7687"])
        self.assertEqual(code, 2)
        self.assertNotIn(CANARY, out)
        self.assertNotIn(CANARY2, out)
        self.assertIn("the review query failed (Exception)", out)

    def test_copy_graph_prints_no_credential(self):
        env = tempfile.NamedTemporaryFile("w", suffix=".env", delete=False)
        env.write(f"NEO4J_URI=neo4j+s://neo4j:{CANARY}@x.io\nNEO4J_USERNAME=neo4j\nNEO4J_PASSWORD={CANARY}\n")
        env.close()
        self.addCleanup(os.remove, env.name)
        with mock.patch.dict(os.environ, {"NEO4J_PASSWORD": CANARY2}), mock.patch.dict(sys.modules, {"neo4j": leaky_neo4j()}):
            code, out = run_main(cg.main, ["--source", f"bolt://neo4j:{CANARY2}@h", "--target-env", env.name,
                                           "--report", passing_report(self)])
        self.assertEqual(code, 1, out)
        self.assertNotIn(CANARY, out)
        self.assertNotIn(CANARY2, out)
        self.assertNotIn(CANARY, cg.describe_target({"NEO4J_URI": f"bolt://u:{CANARY}@h", "NEO4J_USERNAME": "u"}))

    def test_load_verify_prints_no_credential(self):
        tmp = tempfile.mkdtemp()
        with mock.patch.dict(os.environ, {"NEO4J_PASSWORD": CANARY2}), mock.patch.dict(sys.modules, {"neo4j": leaky_neo4j()}):
            code, out = run_main(lv.main, ["--config", os.path.join(TEMPLATES, "projection-config.json"),
                                           "--bolt", f"bolt://neo4j:{CANARY}@h", "--import-dir", tmp,
                                           "--merged", "m.ttl", "--loadable", "l.nt", "--inferred", "i.nt",
                                           "--report", os.path.join(tmp, "r.json"),
                                           "--shapes", os.path.join(TEMPLATES, "library-shapes.ttl"),
                                           os.path.join(TEMPLATES, "library-module.ttl")])
        self.assertEqual(code, 1, out)
        self.assertNotIn(CANARY, out)
        self.assertNotIn(CANARY2, out)

    def test_load_verify_scrubs_its_own_messages(self):
        tmp = tempfile.mkdtemp()
        with mock.patch.dict(os.environ, {"NEO4J_PASSWORD": CANARY2}), mock.patch.dict(sys.modules, {"neo4j": mock.MagicMock()}), \
                mock.patch.object(lv, "run", side_effect=lv.Failed(f"check failed near {CANARY2}")):
            code, out = run_main(lv.main, ["--config", os.path.join(TEMPLATES, "projection-config.json"),
                                           "--bolt", "bolt://h", "--import-dir", tmp, "--merged", "m.ttl",
                                           "--loadable", "l.nt", "--inferred", "i.nt", "--report", os.path.join(tmp, "r.json"),
                                           "--shapes", os.path.join(TEMPLATES, "library-shapes.ttl"),
                                           os.path.join(TEMPLATES, "library-module.ttl")])
        self.assertEqual(code, 1, out)
        self.assertIn("check failed near ***", out)
        self.assertNotIn(CANARY2, out)

    def store_run(self, put=None, counts=None):
        import urllib.error  # noqa: F401
        tmp = tempfile.mkdtemp()
        nt = os.path.join(tmp, "inferred.nt")
        open(nt, "w").close()
        report = os.path.join(tmp, "ts.json")
        module = os.path.join(TEMPLATES, "library-module.ttl")
        graph = ts.graph_iri(Graph().parse(module), module, ts.DEFAULT_BASE)
        n = len(Graph().parse(module))

        def select(store, sparql, default_graphs=()):
            if "GROUP BY ?p" in sparql:
                return [{"p": {"value": p}, "n": {"value": str(c)}}
                        for p, c in (counts or ts.predicate_counts([Graph().parse(module)])).items()]
            return [{"n": {"value": str(n if graph in sparql else 0)}}]
        with mock.patch.object(ts.Store, "put_graph", side_effect=put or (lambda *a: 201)), \
                mock.patch.object(ts.Store, "select", select):
            code, out = run_main(ts.main, ["--gsp", f"http://u:{CANARY}@h/ds?token={CANARY2}",
                                           "--query", f"http://u:{CANARY}@h/q", "--inferred", nt, "--report", report, module])
        return code, out, report

    def test_triplestore_failure_prints_no_credential(self):
        import urllib.error
        code, out, _ = self.store_run(put=urllib.error.URLError(f"refused http://u:{CANARY}@h token={CANARY2}"))
        self.assertEqual(code, 1, out)
        self.assertNotIn(CANARY, out)
        self.assertNotIn(CANARY2, out)

    def test_triplestore_setup_errors_print_no_credential(self):
        tmp = tempfile.mkdtemp()
        env = os.path.join(tmp, "store.env")
        with open(env, "w") as f:
            f.write(f"SPARQL_USER=storeuser\nSPARQL_PASSWORD={CANARY2}\n")
        nt = os.path.join(tmp, "inferred.nt")
        open(nt, "w").close()
        gsp = f"http://storeuser:{CANARY}@h/ds?token={CANARY2}"
        # An input path that holds the URL and the password, so the open error carries them.
        missing = f"/nonexistent/{gsp}/{CANARY2}.ttl"
        code, out = run_main(ts.main, ["--env", env, "--gsp", gsp, "--query", f"http://storeuser:{CANARY}@h/q",
                                       "--inferred", nt, "--report", os.path.join(tmp, "r.json"), missing])
        self.assertEqual(code, 2, out)
        self.assertNotIn(CANARY, out)
        self.assertNotIn(CANARY2, out)
        self.assertNotIn("storeuser", out)
        self.assertIn("ERROR", out)

    def test_an_env_configured_url_in_an_error_prints_no_secret(self):
        tmp = tempfile.mkdtemp()
        url = f"https://{CANARY}@h/ds?token={CANARY2}"
        nt = os.path.join(tmp, "inferred.nt")
        open(nt, "w").close()
        # 1. The env file fails to parse on a line that holds the URL.
        bad = os.path.join(tmp, "bad.env")
        with open(bad, "w") as f:
            f.write(f"{url}\n")
        # 2. The env file parses, and an input path that holds its URL fails to open.
        good = os.path.join(tmp, "good.env")
        with open(good, "w") as f:
            f.write(f"SPARQL_GSP={url}\nSPARQL_QUERY={url}\n")
        for env, data in ((bad, nt), (good, f"/nonexistent/{url}.ttl")):
            with self.subTest(env=os.path.basename(env)):
                code, out = run_main(ts.main, ["--env", env, "--inferred", nt, "--report", os.path.join(tmp, "r.json"), data])
                self.assertEqual(code, 2, out)
                self.assertNotIn(CANARY, out)
                self.assertNotIn(CANARY2, out)
        env = os.path.join(tmp, "neo.env")
        with open(env, "w") as f:
            f.write(f"NEO4J_URI={url}\nNEO4J_USERNAME=neo4j\nNEO4J_PASSWORD={CANARY2}\n")
        with mock.patch.dict(sys.modules, {"neo4j": leaky_neo4j()}):
            code, out = run_main(mr.main, ["--env", env])
        self.assertEqual(code, 2, out)
        self.assertNotIn(CANARY, out)
        self.assertNotIn(CANARY2, out)

    def test_an_error_prints_its_type_only(self):
        from shell import Refusal, error_line
        self.assertEqual(error_line("x failed", ValueError(f"bad {CANARY}")), "x failed (ValueError)")
        self.assertEqual(error_line("x failed", FileNotFoundError(2, "No such file", f"/a/{TOKEN}.ttl")),
                         "x failed (FileNotFoundError)")
        self.assertEqual(error_line("x failed", Refusal("missing --report")), "missing --report")


    def test_triplestore_reports_store_no_credential(self):
        for counts, name in ((None, ""), ({"urn:x": 1}, ".failed")):
            with self.subTest(report=name or "passed"):
                code, out, report = self.store_run(counts=counts)
                with open(report + name, encoding="utf-8") as f:
                    text = f.read()
                self.assertNotIn(CANARY, text + out)
                self.assertNotIn(CANARY2, text + out)



TOKEN = "ghp_Z9tokenLike0123456789"   # a token-shaped string with no URL or @ in it


class NoUserText(unittest.TestCase):
    """A refusal or error line never holds text the user supplied: no path, no value, no unknown option
    (quick check of 8bf10b2). Each path is tried with a token-shaped path and a --secret TOKEN argument."""

    def tokenpath(self, content=None, suffix=".env"):
        folder = os.path.join(tempfile.mkdtemp(), TOKEN)
        os.mkdir(folder)
        path = os.path.join(folder, TOKEN + suffix)
        if content is not None:
            with open(path, "w") as f:
                f.write(content)
        return path

    def clean(self, out):
        self.assertNotIn(TOKEN, out)

    def test_copy_graph(self):
        bad_env = self.tokenpath(f"{TOKEN}\n")
        for argv in (["--source", "bolt://h", "--target-env", bad_env, "--report", passing_report(self)],
                     ["--source", "bolt://h", "--target-env", self.tokenpath(), "--report", passing_report(self)],
                     ["--source", "bolt://h", "--target-env", bad_env, "--report", passing_report(self), "--secret", TOKEN],
                     ["--source", "bolt://h", "--target-env", bad_env, "--report", self.tokenpath(suffix=".json")]):
            with self.subTest(argv=argv[-2:]), mock.patch.dict(os.environ, {"NEO4J_PASSWORD": "pw"}):
                code, out = run_main(cg.main, argv)
                self.assertEqual(code, 2, out)
                self.clean(out)
        code, out = run_main(cg.main, ["--source", "bolt://h", "--target-env", bad_env, "--report", "r", "--secret", TOKEN])
        self.assertIn("unknown option(s) or argument(s): 1", out)

    def test_triplestore(self):
        tmp = tempfile.mkdtemp()
        nt = os.path.join(tmp, "inferred.nt")
        open(nt, "w").close()
        module = os.path.join(TEMPLATES, "library-module.ttl")
        unearned = self.tokenpath(json.dumps({"passed": False}), ".json")
        base = ["--gsp", "http://h/ds", "--query", "http://h/q", "--inferred", nt, "--report", os.path.join(tmp, "r.json")]
        for argv in (["--env", self.tokenpath(f"{TOKEN}\n"), "--inferred", nt, "--report", os.path.join(tmp, "r.json"), module],
                     base + [self.tokenpath(suffix=".ttl")],
                     base + ["--projection-report", unearned, module],
                     base + ["--projection-report", self.tokenpath(suffix=".json"), module],
                     base + ["--cq", self.tokenpath(suffix=".rq"), module],
                     base + ["--secret", TOKEN, self.tokenpath(suffix=".ttl")]):
            with self.subTest(argv=argv[-3:]):
                code, out = run_main(ts.main, argv)
                self.assertEqual(code, 2, out)
                self.clean(out)

    def test_model_review(self):
        for argv in (["--env", self.tokenpath()], ["--env", self.tokenpath(f"{TOKEN}\n")],
                     ["--uri", "bolt://h", "--secret", TOKEN], ["--uri", "bolt://h", "--limit", TOKEN],
                     ["--uri", "bolt://h", "--query-timeout", TOKEN]):
            with self.subTest(argv=argv), mock.patch.dict(os.environ, {"NEO4J_PASSWORD": "pw"}):
                code, out = run_main(mr.main, argv)
                self.assertEqual(code, 2, out)
                self.clean(out)

    def test_load_verify(self):
        tmp = tempfile.mkdtemp()
        common = ["--bolt", "bolt://h", "--import-dir", tmp, "--merged", "m", "--loadable", "l", "--inferred", "i",
                  "--report", os.path.join(tmp, "r.json"), "--shapes", os.path.join(TEMPLATES, "library-shapes.ttl")]
        config = os.path.join(TEMPLATES, "projection-config.json")
        module = os.path.join(TEMPLATES, "library-module.ttl")
        for argv in (["--config", self.tokenpath(suffix=".json")] + common + [module],
                     ["--config", config, "--manual-cases", self.tokenpath("{}", ".json")] + common + [module],
                     ["--config", config, "--manual-cases", self.tokenpath(suffix=".json")] + common + [module],
                     ["--config", config, "--query-timeout", TOKEN] + common + [module],
                     ["--config", config] + common + [module, "--" + TOKEN]):
            with self.subTest(argv=argv[:3]), mock.patch.dict(os.environ, {"NEO4J_PASSWORD": "pw"}):
                code, out = run_main(lv.main, argv)
                self.assertEqual(code, 2, out)
                self.clean(out)

    def test_an_option_without_a_value_is_not_echoed(self):
        with self.assertRaises(ValueError) as caught:
            build.options(["--" + TOKEN])
        self.assertNotIn(TOKEN, str(caught.exception))


if __name__ == "__main__":
    unittest.main()
