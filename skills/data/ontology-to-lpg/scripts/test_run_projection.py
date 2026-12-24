"""Tests of run_projection.py with stand-ins for every command and endpoint.

Run: uv run --no-project --with rdflib python -m unittest test_run_projection
"""
import contextlib
import hashlib
from http.client import IncompleteRead
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import run_projection as rp  # noqa: E402

HEAD = ("<https://x.org/{m}> a <http://www.w3.org/2002/07/owl#Ontology> ; "
        "<http://www.w3.org/2002/07/owl#versionIRI> <https://x.org/{m}/1.0.0> .\n")
TRIPLE = '<https://x.org/s> <https://x.org/p> "v" .\n'
REPORT = {"passed": True, "determinism_hash_sorted": "h", "determinism_hash_shuffled": "h"}


class FakeRun:
    """Record each command and write a fixture where it expects an output."""

    GRAPHS = [("a", ""), ("a", "/shapes"), ("b", ""), ("b", "/shapes")]

    def __init__(self, fail=None, report=None, graphs=None):
        self.calls, self.fail, self.report = [], fail or {}, report or REPORT
        # the graphs an export holds: (graph IRI, Turtle text)
        self.graphs = graphs or [(f"https://x.org/{m}/1.0.0{suffix}", HEAD.format(m=m) if not suffix else "")
                                 for m, suffix in self.GRAPHS]

    def __call__(self, cmd, cwd=None, env=None, capture=False):
        self.calls.append((list(cmd), cwd, dict(env) if env else None))
        text = " ".join(cmd)
        for name, code in self.fail.items():
            if name in text:
                return code, ""
        for flag in ("--output", "--report", "--out"):
            if flag in cmd:
                path = cmd[cmd.index(flag) + 1]
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "w", encoding="utf-8", newline="\n") as f:
                    if path.endswith("projection-report.json"):
                        json.dump(self.report, f)
                    elif path.endswith("loadable.nt"):
                        f.write(TRIPLE)
                    else:
                        f.write("")
        if "--ttl-dir" in cmd:   # rdfstore.py export: one Turtle file per graph, listed in graphs.tsv
            ttl = cmd[cmd.index("--ttl-dir") + 1]
            os.makedirs(ttl)
            rows = []
            for n, (graph, text) in enumerate(self.graphs, 1):
                with open(os.path.join(ttl, f"graph-{n}.ttl"), "w", encoding="utf-8", newline="\n") as f:
                    f.write(text)
                rows.append(f"graph-{n}.ttl\t{graph}\n")
            with open(os.path.join(ttl, "graphs.tsv"), "w", encoding="utf-8", newline="\n") as f:
                f.writelines(rows)
        return 0, ""

    def scripts(self):
        """The skill or rdf-store script each command ran, in order, with its subcommand if any."""
        names = []
        for cmd, _, _ in self.calls:
            for i, part in enumerate(cmd):
                if part.endswith(".py"):
                    sub = cmd[i + 1] if i + 1 < len(cmd) and not cmd[i + 1].startswith("-") and \
                        not cmd[i + 1].startswith("/") else ""
                    names.append((os.path.basename(part) + " " + sub).strip())
                    break
            else:
                name = self.command_name(cmd)
                if name:
                    names.append(name)
        return names

    def command_name(self, cmd):
        return "robot" if cmd[0] == "java" else None


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = self.enterContext(tempfile.TemporaryDirectory())   # it removes git's read-only files on Windows too
        self.jar = self.write("robot.jar", "jar")
        patch = mock.patch.object(rp, "ROBOT_SHA256", hashlib.sha256(b"jar").hexdigest())
        patch.start()
        self.addCleanup(patch.stop)
        for m in ("a", "b"):
            self.write(f"releases/{m}/1.0.0/{m}.ttl", HEAD.format(m=m))
            self.write(f"releases/{m}/1.0.0/shapes.ttl", "")
        self.write("whole/shapes.ttl", "")
        self.write("config.json", "{}")
        self.write("queries.json", "[]")
        self.write("target.env", "")
        self.write("dbx.env", "")

    def write(self, name, text):
        path = os.path.join(self.tmp, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        return path

    def run_config(self, **extra):
        cfg = {"mode": "releases", "store_mode": "external", "projection_config": "config.json", "out": "out", "releases": "releases", "robot_jar": "robot.jar",
               "data": ["releases/a/1.0.0/a.ttl", "releases/b/1.0.0/b.ttl"],
               "shapes": ["releases/a/1.0.0/shapes.ttl", "releases/b/1.0.0/shapes.ttl", "whole/shapes.ttl"],
               "release_graphs": ["shapes"], "queries": "queries.json", "target_env": "target.env", **extra}
        path = self.write("run.json", json.dumps(cfg))
        with mock.patch.object(rp, "inside_repository", return_value=False):
            return self.read_config(path, cfg)

    def read_config(self, path, cfg):
        return rp.read_config(path)

    def driver(self, cfg, fake, **kwargs):
        return rp.Driver(cfg, run=fake, ready=lambda url: True, sleep=lambda s: None,
                         **({"log": lambda line: None} | kwargs))


class ExternalStores(Base):
    ENDPOINTS = {
        "jena": "http://127.0.0.1:3030/release",
        "triplestore_fuseki": "http://127.0.0.1:3030/counts",
        "explore_fuseki": "http://127.0.0.1:3030/walks",
    }

    def test_supplied_endpoints_run_without_provisioning_or_cleanup(self):
        fake = FakeRun()
        baseline = self.write("verify.env", "")
        rebuild = self.write("rebuild.env", "")
        rebuild_walks = "http://127.0.0.1:3030/rebuild-walks"
        cfg = self.run_config(store_mode="external", neo4j_env=baseline, replace_target=True, separator="_", **self.ENDPOINTS,
                              rebuild={"source": "repo", "out": "re", "neo4j_env": rebuild,
                                       "explore_fuseki": rebuild_walks})
        empty = mock.Mock(return_value=True)
        driver = rp.Driver(cfg, run=fake, ready=mock.Mock(side_effect=AssertionError), empty=empty, log=mock.Mock())
        driver.run_steps(["project", "load", "review", "tags", "release-record", "triplestore", "copy",
                          "jena", "explore", "rebuild"])
        self.assertTrue(all(cmd[0] in ("uv", "java") for cmd, _, _ in fake.calls))
        for cmd, _, _ in fake.calls:
            if cmd[0] == "uv":
                self.assertIn("python", cmd)
                self.assertNotIn("python3", cmd)
        self.assertEqual(empty.call_args_list, [mock.call(self.ENDPOINTS[key])
                          for key in ("triplestore_fuseki", "jena", "explore_fuseki")] + [mock.call(rebuild_walks)])

        def commands(name):
            return [cmd for cmd, _, _ in fake.calls if any(os.path.basename(c) == name + ".py" for c in cmd)]

        self.assertEqual([cmd[cmd.index("--env") + 1] for cmd in commands("load_verify")], [baseline, rebuild])
        self.assertEqual([cmd[cmd.index("--source-env") + 1] for cmd in commands("copy_graph")], [baseline, rebuild])
        for name in ("load_verify", "model_review", "module_tags", "explore"):
            for cmd in commands(name):
                self.assertEqual(cmd[cmd.index("--separator") + 1], "_")
        self.assertIn(self.ENDPOINTS["jena"] + "/data", commands("rdfstore")[0])
        self.assertIn(self.ENDPOINTS["triplestore_fuseki"], commands("triplestore")[0])
        self.assertIn(self.ENDPOINTS["explore_fuseki"] + "/query", commands("explore")[0])
        self.assertIn(rebuild_walks + "/query", commands("explore")[-1])

    def test_an_occupied_or_unverifiable_dataset_gets_no_store_command(self):
        for key, step in (("jena", "jena"), ("triplestore_fuseki", "triplestore"), ("explore_fuseki", "explore")):
            with self.subTest(key=key):
                fake = FakeRun()
                cfg = self.run_config(store_mode="external", neo4j_env="verify.env", **self.ENDPOINTS)
                driver = rp.Driver(cfg, run=fake, empty=mock.Mock(return_value=False), log=mock.Mock())
                driver.run_steps(["project", "load"])
                fake.calls.clear()
                with self.assertRaisesRegex(rp.Failed, "could not verify an empty Fuseki dataset"):
                    getattr(driver, "step_" + step)()
                self.assertEqual(fake.calls, [])

    def test_probe_requires_a_literal_false_result(self):
        for body in ('{"boolean": false}', '{"boolean": true}', '{"boolean": 0}', '{"boolean": "false"}', '{}', 'bad'):
            with self.subTest(body=body), mock.patch.object(rp.urllib.request, "urlopen") as request:
                request.return_value.__enter__.return_value = io.StringIO(body)
                self.assertEqual(rp.fuseki_is_empty(self.ENDPOINTS["jena"]), body == '{"boolean": false}')
                query = rp.urllib.parse.unquote_plus(request.call_args.args[0].full_url)
                self.assertIn("GRAPH ?g", query)
                self.assertIn("GRAPH <urn:x-arq:DefaultGraph>", query)

    def test_an_incomplete_http_response_refuses_the_fuseki_probe(self):
        with mock.patch.object(rp.urllib.request, "urlopen", side_effect=IncompleteRead(b"")):
            self.assertFalse(rp.fuseki_is_empty(self.ENDPOINTS["jena"]))
            self.assertFalse(rp.http_ready(self.ENDPOINTS["jena"]))

    def test_dataset_urls_refuse_markers_and_normalize_host_and_default_port(self):
        for value in ("http://local/ds?", "http://local/ds#", "http://@local/ds", "http://:80/ds"):
            with self.subTest(value=value), self.assertRaises(rp.Refusal):
                rp.dataset_url(value)
        self.assertEqual(rp.dataset_url("HTTP://LOCAL:80/ds/"), "http://local/ds")
        self.assertEqual(rp.dataset_url("https://[::1]:443/ds/"), "https://[::1]/ds")
        with self.assertRaisesRegex(rp.Refusal, "own empty dataset"):
            self.run_config(store_mode="external", jena="HTTP://LOCAL:80/ds/", triplestore_fuseki="http://local/ds")

    def test_an_explicit_rebuild_uses_its_own_env_without_a_baseline_endpoint(self):
        self.run_config(store_mode="external", rebuild={"source": "repo", "out": "rebuilt",
                        "neo4j_env": "rebuilt.env", "explore_fuseki": self.ENDPOINTS["explore_fuseki"]})
        path = os.path.join(self.tmp, "run.json")
        with mock.patch.object(rp, "Driver") as driver, contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(rp.main(["--config", path, "--only", "rebuild"]), 0)
            driver.return_value.run_steps.assert_called_once_with(["rebuild"])
            self.assertNotIn("neo4j_env", driver.call_args.args[0])

    def test_external_plan_names_missing_endpoints_and_rejects_duplicate_roles(self):
        cfg = self.run_config(store_mode="external")
        rows = dict(rp.plan(cfg))
        self.assertIn("neo4j_env", rows["load"])
        self.assertIn("triplestore_fuseki", rows["triplestore"])
        with self.assertRaisesRegex(rp.Refusal, "own empty dataset"):
            self.run_config(store_mode="external", jena=self.ENDPOINTS["jena"],
                            triplestore_fuseki=self.ENDPOINTS["jena"] + "/")
        with self.assertRaisesRegex(rp.Refusal, "separate dedicated Neo4j"):
            self.run_config(store_mode="external", rebuild={"source": "repo", "out": "r",
                            "neo4j_env": "target.env", "explore_fuseki": self.ENDPOINTS["explore_fuseki"]})


class Cli(Base):
    def test_default_runner_refuses_managed_mode_before_any_command(self):
        path = self.write("run.json", json.dumps({"mode": "files", "store_mode": "managed",
                          "projection_config": "config.json", "out": "out", "files": ["releases"]}))
        with mock.patch.object(rp, "Driver") as driver, contextlib.redirect_stderr(io.StringIO()) as errors:
            self.assertEqual(rp.main(["--config", path]), 2)
            self.assertIn("optional runner", errors.getvalue())
            driver.assert_not_called()

    def test_old_config_does_not_report_a_store_pass_without_endpoints(self):
        path = self.write("run.json", json.dumps({"mode": "files", "projection_config": "config.json",
                         "out": "out", "files": ["releases"], "robot_jar": "robot.jar"}))
        with mock.patch.object(rp, "Driver") as driver, contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(io.StringIO()) as errors:
            self.assertEqual(rp.main(["--config", path]), 2)
            self.assertIn("no store endpoints", errors.getvalue())
            self.assertEqual(rp.main(["--config", path, "--only", "load"]), 2)
            self.assertIn("requested steps are unavailable", errors.getvalue())
            driver.assert_not_called()
            self.assertEqual(rp.main(["--config", path, "--only", "project,graph-type"]), 0)
            driver.return_value.run_steps.assert_called_once_with(["project", "graph-type"])

    def test_plan_runs_nothing_and_bad_arguments_exit_2(self):
        path = self.write("run.json", json.dumps({"mode": "files", "projection_config": "config.json", "out": "out",
                                                   "files": ["releases"]}))
        import contextlib
        import io
        with mock.patch.object(rp, "inside_repository", return_value=False), \
                mock.patch.object(rp, "run_command") as run, contextlib.redirect_stdout(io.StringIO()), \
                contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(rp.main(["--config", path, "--plan"]), 0)
            run.assert_not_called()
            bad = self.write("bad.json", json.dumps({"mode": "files", "projection_config": "config.json", "out": "out",
                                                     "files": ["releases"], "separator": "x"}))
            self.assertEqual(rp.main(["--config", bad, "--plan"]), 2)
            run.assert_not_called()
            self.assertEqual(rp.main(["--config", path, "--only", "nope"]), 2)
            self.assertEqual(rp.main(["--plan"]), 2)
            self.assertEqual(rp.main(["--config", path, "--extra"]), 2)



if __name__ == "__main__":
    unittest.main()
