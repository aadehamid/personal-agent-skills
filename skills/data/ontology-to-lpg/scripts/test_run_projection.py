"""Tests of run_projection.py with a stand-in for every command: no Docker, database or store.

Run: uv run --no-project --with rdflib python3 -m unittest test_run_projection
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
    """Records each command and plays its part: writes the files the real command would, answers
    docker logs with Neo4j's start line, and exits with the code set for a command name."""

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
        if cmd[:2] == ["docker", "compose"] and "logs" in cmd:
            return 0, "Started.\n"
        for flag in ("--output", "--report", "--out"):
            if flag in cmd:
                path = cmd[cmd.index(flag) + 1]
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "w", encoding="utf-8") as f:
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
                with open(os.path.join(ttl, f"graph-{n}.ttl"), "w", encoding="utf-8") as f:
                    f.write(text)
                rows.append(f"graph-{n}.ttl\t{graph}\n")
            with open(os.path.join(ttl, "graphs.tsv"), "w", encoding="utf-8") as f:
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
                if cmd[:2] == ["docker", "compose"]:
                    names.append("docker " + " ".join(c for c in cmd if c in ("up", "down", "logs")))
                elif cmd[0] == "java":
                    names.append("robot")
        return names


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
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
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        return path

    def run_config(self, **extra):
        cfg = {"mode": "releases", "store_mode": "managed", "projection_config": "config.json", "out": "out", "releases": "releases", "robot_jar": "robot.jar",
               "data": ["releases/a/1.0.0/a.ttl", "releases/b/1.0.0/b.ttl"],
               "shapes": ["releases/a/1.0.0/shapes.ttl", "releases/b/1.0.0/shapes.ttl", "whole/shapes.ttl"],
               "release_graphs": ["shapes"], "queries": "queries.json", "target_env": "target.env", **extra}
        path = self.write("run.json", json.dumps(cfg))
        with mock.patch.object(rp, "inside_repository", return_value=False):
            return rp.read_config(path)

    def driver(self, cfg, fake):
        return rp.Driver(cfg, run=fake, ready=lambda url: True, sleep=lambda s: None, log=lambda line: None)


class Config(Base):
    def test_paths_are_made_absolute_against_the_configurations_folder(self):
        cfg = self.run_config()
        self.assertEqual(cfg["out"], os.path.join(self.tmp, "out"))
        self.assertEqual(cfg["data"][0], os.path.join(self.tmp, "releases/a/1.0.0/a.ttl"))
        self.assertEqual(cfg["target_env"], os.path.join(self.tmp, "target.env"))
        self.assertEqual(cfg["neo4j"], {"compose_project": "lpg-local", "bolt_port": 17711})

    def test_bad_configurations_are_refused(self):
        for extra in ({"other": 1}, {"inputs_script": "x.py"}, {"mode": "both"}, {"databricks": {"env": "dbx.env"}},
                      {"rebuild": {"source": "s3", "out": "re"}}, {"rebuild": {"source": "jena", "out": "out"}},
                      {"release_graphs": ["a/b"]}, {"rebuild": {"source": "databricks", "out": "re"}},
                      {"separator": None}, {"separator": 1}, {"separator": ["_"]}, {"separator": ""},
                      {"separator": "-"}, {"separator": "x"}, {"separator": "_x"}):
            with self.subTest(extra), self.assertRaises(rp.Refusal):
                self.run_config(**extra)
        for sep in ("_", "__", "___"):
            self.assertEqual(self.run_config(separator=sep)["separator"], sep)

    def test_an_output_folder_inside_the_repository_is_refused(self):
        # Without the hook's variables: inherited from a pre-push hook run in a linked worktree, `git init`
        # re-initialised the shared repository as bare (core.bare=true; retro of 2026-10-26).
        subprocess.run(["git", "init", "-q", self.tmp], env=rp.git_env(), check=True, capture_output=True)
        path = self.write("run.json", json.dumps({"mode": "files", "projection_config": "config.json", "out": "out",
                                                   "files": ["releases"]}))
        with self.assertRaises(rp.Refusal):
            rp.read_config(path)

    def test_hook_variables_reach_neither_the_repository_check_nor_this_test(self):
        """Under a pre-push hook in a linked worktree, Git sets GIT_DIR to the worktree's git folder. With it
        inherited, `git init` in a test folder made the shared repository bare, and the repository check
        answered for the hook's repository. Both now run without the hook's variables."""
        outer = os.path.join(self.tmp, "outer")
        run = lambda *a, cwd=None: subprocess.run(["git", *a], cwd=cwd, env=rp.git_env(), check=True,
                                                  capture_output=True, text=True)
        run("init", "-q", "-b", "main", outer)
        run("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "x", cwd=outer)
        tree = os.path.join(self.tmp, "tree")
        run("worktree", "add", "-q", tree, "-b", "side", cwd=outer)
        hook = {"GIT_DIR": os.path.join(outer, ".git", "worktrees", "tree")}
        folder = os.path.join(self.tmp, "folder")
        os.makedirs(folder)
        bare = lambda: run("config", "core.bare", cwd=outer).stdout.strip()
        with mock.patch.dict(os.environ, hook):
            # The hazard itself, on throwaway repositories: inherited, GIT_DIR turns the outer one bare.
            subprocess.run(["git", "init", "-q", folder], check=True, capture_output=True)
            self.assertEqual(bare(), "true")
            run("config", "core.bare", "false", cwd=outer)
            # Without the hook's variables, as this test file and run_projection.py now run git, it does not.
            subprocess.run(["git", "init", "-q", folder], env=rp.git_env(), check=True, capture_output=True)
            self.assertEqual(bare(), "false")
            self.assertTrue(rp.inside_repository(os.path.join(folder, "out"), folder))

    def test_the_plan_skips_a_step_whose_configuration_is_absent(self):
        cfg = self.run_config()
        rows = dict(rp.plan(cfg, None, {"triplestore"}))
        self.assertIsNone(rows["project"])
        self.assertIsNone(rows["copy"])
        self.assertEqual(rows["triplestore"], "--skip")
        self.assertEqual(rows["databricks"], "no databricks in the run configuration")
        self.assertEqual(rows["rebuild"], "no rebuild in the run configuration")
        self.assertEqual(dict(rp.plan(cfg, {"load"}))["project"], "not in --only")
        with self.assertRaises(rp.Refusal):
            rp.step_names("load,nope")


    def test_the_template_reads(self):
        cfg = rp.read_config(os.path.join(os.path.dirname(HERE), "templates", "run-config.json"))
        self.assertEqual(cfg["out"], os.path.expanduser("~/lpg-out/library"))
        self.assertEqual((cfg["mode"], cfg["rebuild"]["source"]), ("files", "jena"))

    def test_without_a_mode_the_user_is_asked_to_choose(self):
        import contextlib
        import io
        path = self.write("run.json", json.dumps({"projection_config": "config.json", "out": "out"}))
        shown = io.StringIO()
        with contextlib.redirect_stdout(shown):
            self.assertEqual(rp.main(["--config", path, "--plan"]), 2)
        self.assertIn("releases (recommended)", shown.getvalue())
        self.assertIn(rp.PACKAGING, shown.getvalue())

    def test_releases_mode_without_releases_points_to_the_packaging_walk_through(self):
        with self.assertRaises(rp.Refusal) as caught:
            self.run_config(releases="nowhere")
        self.assertIn(rp.PACKAGING, str(caught.exception))
        with self.assertRaises(rp.Refusal):
            self.run_config(files=["releases"])   # files belongs to files mode

    def test_prerelease_tree_needs_explicit_candidate_mode(self):
        self.write("candidate/a/1.0.0-rc.1/a.ttl", HEAD.format(m="a"))
        with self.assertRaises(rp.Refusal):
            self.run_config(releases="candidate")
        self.assertTrue(self.run_config(releases="candidate", candidate=True)["candidate"])
        with self.assertRaises(rp.Refusal):
            self.run_config(releases="candidate", candidate="true")
        with self.assertRaisesRegex(rp.Refusal, "candidate must be a boolean in releases mode"):
            self.run_config(mode="files", candidate=True)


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
        cfg = self.run_config(store_mode="external", neo4j_env=baseline, replace_target=True, **self.ENDPOINTS,
                              rebuild={"source": "repo", "out": "re", "neo4j_env": rebuild,
                                       "explore_fuseki": rebuild_walks})
        empty = mock.Mock(return_value=True)
        driver = rp.Driver(cfg, run=fake, ready=mock.Mock(side_effect=AssertionError), empty=empty, log=mock.Mock())
        driver.run_steps(["project", "load", "review", "tags", "release-record", "triplestore", "copy",
                          "jena", "explore", "rebuild"])
        self.assertTrue(all(cmd[0] != "docker" for cmd, _, _ in fake.calls))
        self.assertEqual(empty.call_args_list, [mock.call(self.ENDPOINTS[key])
                          for key in ("triplestore_fuseki", "jena", "explore_fuseki")] + [mock.call(rebuild_walks)])

        def commands(name):
            return [cmd for cmd, _, _ in fake.calls if any(os.path.basename(c) == name + ".py" for c in cmd)]

        self.assertEqual([cmd[cmd.index("--env") + 1] for cmd in commands("load_verify")], [baseline, rebuild])
        self.assertEqual([cmd[cmd.index("--source-env") + 1] for cmd in commands("copy_graph")], [baseline, rebuild])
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


class Steps(Base):
    def test_candidate_mode_reaches_the_rule_check_and_run_record(self):
        self.write("candidate/a/1.0.0-rc.1/a.ttl", HEAD.format(m="a"))
        self.write("candidate/a/1.0.0-rc.1/shapes.ttl", "")
        self.write("config.json", json.dumps({"packages": {"a": "1.0.0-rc.1"}}))
        cfg = self.run_config(candidate=True, releases="candidate", data=["candidate/a/1.0.0-rc.1/a.ttl"],
                              shapes=["candidate/a/1.0.0-rc.1/shapes.ttl"])
        with self.assertRaisesRegex(rp.Failed, "candidate data must be exactly"):
            self.driver({**cfg, "data": self.run_config()["data"]}, FakeRun())
        fake = FakeRun()
        d = self.driver(cfg, fake)
        d.run_steps(["project"])
        command = next(cmd for cmd, _, _ in fake.calls if any(part.endswith("check_projection_rules.py") for part in cmd))
        self.assertIn("--candidate", command)
        with open(os.path.join(d.out, "run-manifest.json"), encoding="utf-8") as stream:
            self.assertIs(json.load(stream)["candidate"], True)
        d.same_source()
        self.write("out/loadable.nt", "changed since projection")
        fake.calls.clear()
        with self.assertRaisesRegex(rp.Failed, "candidate projection files differ"):
            d.step_load()
        self.assertEqual(fake.calls, [])
        failed_run = self.driver(cfg, FakeRun(fail={"validate_data.py": 1}))
        with self.assertRaises(rp.Failed):
            failed_run.step_project()
        self.assertFalse(os.path.exists(os.path.join(d.out, "run-manifest.json")))

    def test_a_full_run_calls_every_script_in_order_and_removes_the_containers(self):
        fake = FakeRun()
        d = self.driver(self.run_config(), fake)
        d.run_steps(["project", "load", "review", "tags", "release-record", "copy", "jena", "explore"])
        self.assertEqual(fake.scripts(), [
            "check_projection_rules.py", "validate_data.py", "build.py merge", "robot", "build.py inferred",
            "build.py loadable", "build.py check-serialised", "validate_data.py", "build.py manifest",
            "in_graph_shapes.py",
            "docker down", "docker up", "docker logs", "load_verify.py", "build.py check-report",
            "model_review.py",
            "module_tags.py tag", "module_tags.py check", "module_tags.py modules",
            "release_record.py records", "release_record.py write", "release_record.py check",
            "copy_graph.py", "module_tags.py check", "module_tags.py modules",
            "release_record.py write", "release_record.py check", "model_review.py",
            "docker down", "docker up", "rdfstore.py roundtrip",
            "docker down", "docker up", "rdfstore.py roundtrip", "explore.py compare", "explore.py compare",
            "docker down",                            # explore's Fuseki
            "docker down", "docker down"])            # then Jena's Fuseki and the local Neo4j
        self.assertEqual(d.passed, ["project", "load", "review", "tags", "release-record", "copy", "jena", "explore"])

    def test_keep_jena_leaves_the_jena_fuseki_up_and_removes_the_others(self):
        fake = FakeRun()
        d = self.driver(self.run_config(keep_jena=True), fake)
        d.run_steps(["project", "load", "jena", "explore"])
        downs = [cmd for cmd, _, _ in fake.calls if "down" in cmd]
        jena = [cmd for cmd in downs if "lpg-jena" in cmd]
        self.assertEqual(len(jena), 1)   # only the clean start before its own load, never after the round trip
        self.assertLess(fake.calls.index(next(c for c in fake.calls if c[0] == jena[0])),
                        fake.calls.index(next(c for c in fake.calls if "up" in c[0] and "lpg-jena" in c[0])))
        self.assertEqual(d.fusekis, [])
        self.assertEqual(sum("lpg-explore" in cmd for cmd in downs), 2)   # the transient Fuseki still goes

    def test_only_jena_makes_its_output_folder_first_and_keeps_jena_up(self):
        class Strict(FakeRun):   # as rdfstore.py: the report's folder must exist before any store is touched
            def __call__(self, cmd, cwd=None, env=None, capture=False):
                if "--report" in cmd and "roundtrip" in cmd and not os.path.isdir(os.path.dirname(cmd[cmd.index("--report") + 1])):
                    return 2, ""
                return super().__call__(cmd, cwd=cwd, env=env, capture=capture)
        fake = Strict()
        cfg = self.run_config(keep_jena=True)
        d = self.driver(cfg, fake)
        self.assertFalse(os.path.isdir(d.out))
        d.run_steps(["jena"])
        self.assertEqual(d.passed, ["jena"])
        self.assertEqual(d.fusekis, [])

    def test_only_databricks_makes_its_output_folder_first(self):
        fake = FakeRun()
        d = self.driver(self.run_config(databricks={"env": "dbx.env", "table": "c.s.t"}), fake)
        self.assertFalse(os.path.isdir(d.out))
        d.run_steps(["databricks"])
        self.assertTrue(os.path.isdir(d.out))

    def test_a_catalog_changed_since_the_run_stops_a_rebuild(self):
        fake = FakeRun()
        d = self.driver(self.run_config(), fake)
        path = os.path.join(os.path.dirname(d.data[0]), "catalog.ttl")
        with open(path, "w", encoding="utf-8") as f:
            f.write("# one\n")
        d.run_steps(["project"])
        manifest = os.path.join(d.out, "run-manifest.json")
        with open(manifest, encoding="utf-8") as f:
            ran = json.load(f)
        self.assertEqual(ran["catalogs"], [{"path": path, "sha256": rp.sha256_file(path)}])
        d.same_source()
        with open(path, "w", encoding="utf-8") as f:
            f.write("# edited\n")
        with self.assertRaisesRegex(rp.Failed, "catalogs differ"):
            d.same_source()
        os.remove(path)   # removed since the run
        with self.assertRaisesRegex(rp.Failed, "catalogs differ"):
            d.same_source()
        with open(manifest, "w", encoding="utf-8") as f:
            json.dump({**ran, "catalogs": []}, f)
        d.same_source()
        added = os.path.join(os.path.dirname(d.data[1]), "catalog.ttl")   # added since the run
        with open(added, "w", encoding="utf-8") as f:
            f.write("# new\n")
        with self.assertRaisesRegex(rp.Failed, "catalogs differ"):
            d.same_source()

    def test_keep_jena_removes_a_fuseki_whose_round_trip_failed(self):
        fake = FakeRun(fail={"rdfstore.py roundtrip": 1})
        d = self.driver(self.run_config(keep_jena=True), fake)
        with self.assertRaises(rp.Failed):
            d.run_steps(["project", "load", "jena"])
        self.assertEqual(sum("lpg-jena" in cmd and "down" in cmd for cmd, _, _ in fake.calls), 2)

    def test_without_keep_jena_the_jena_fuseki_is_removed(self):
        fake = FakeRun()
        d = self.driver(self.run_config(), fake)
        d.run_steps(["project", "load", "jena"])
        self.assertEqual(sum("lpg-jena" in cmd and "down" in cmd for cmd, _, _ in fake.calls), 2)

    def test_a_new_load_drops_the_last_runs_release_records(self):
        fake = FakeRun()
        d = self.driver(self.run_config(), fake)
        d.run_steps(["project", "load", "tags", "release-record"])
        self.assertTrue(os.path.isfile(os.path.join(d.out, rp.RECORDS)))
        d.run_steps(["load", "tags", "copy"])
        self.assertFalse(os.path.isfile(os.path.join(d.out, rp.RECORDS)))
        self.assertNotIn("release_record.py write", fake.scripts()[-6:])   # no records: the copy writes none

    def test_files_mode_plans_no_release_record(self):
        cfg = {**self.run_config(), "mode": "files"}
        self.assertEqual(dict(rp.plan(cfg))["release-record"], "files mode has no catalog.ttl to read")

    def test_the_triplestore_fuseki_comes_from_the_skills_compose_profile(self):
        fake = FakeRun()
        d = self.driver(self.run_config(), fake)
        d.run_steps(["project", "load", "triplestore"])
        up = next(cmd for cmd, _, _ in fake.calls if "up" in cmd and "lpg-triplestore" in cmd)
        self.assertEqual(up[up.index("--profile") + 1], "fuseki")

    def test_no_command_carries_the_password_and_every_path_is_absolute(self):
        fake = FakeRun()
        d = self.driver(self.run_config(), fake)
        d.run_steps(["project", "load", "tags", "copy"])
        password = d.password()
        with open(os.path.join(d.out, "neo4j-run", "run.env")) as f:
            self.assertIn(password, f.read())
        self.assertEqual(oct(os.stat(os.path.join(d.out, "neo4j-run", "run.env")).st_mode & 0o777), "0o600")
        for cmd, _, env in fake.calls:
            self.assertNotIn(password, " ".join(cmd))
            for i, part in enumerate(cmd[:-1]):
                if part in ("--config", "--report", "--output", "--target-env", "--env", "--inferred", "--releases"):
                    self.assertTrue(os.path.isabs(cmd[i + 1]), cmd)
        load = next(env for cmd, _, env in fake.calls if any(c.endswith("load_verify.py") for c in cmd))
        self.assertEqual(load["NEO4J_PASSWORD"], password)
        copy = next(cmd for cmd, _, _ in fake.calls if any(c.endswith("copy_graph.py") for c in cmd))
        self.assertEqual(copy[copy.index("--target-env") + 1], os.path.join(self.tmp, "target.env"))
        self.assertNotIn("--replace", copy)

    def test_a_robot_jar_with_another_checksum_stops_before_any_command(self):
        self.write("robot.jar", "other")
        fake = FakeRun()
        with self.assertRaises(rp.Failed):
            self.driver(self.run_config(), fake).run_steps(["project"])
        self.assertEqual(fake.calls, [])

    def test_a_failed_load_removes_the_local_neo4j(self):
        fake = FakeRun(fail={"load_verify.py": 1})
        d = self.driver(self.run_config(), fake)
        d.run_steps(["project"])
        with self.assertRaises(rp.Failed):
            d.run_steps(["load"])
        self.assertEqual(fake.scripts()[-2:], ["load_verify.py", "docker down"])
        self.assertFalse(d.local_up)

    def test_one_failed_removal_does_not_stop_the_others(self):
        class Breaking(FakeRun):
            def __call__(self, cmd, cwd=None, env=None, capture=False):
                if "down" in cmd and "lpg-jena" in cmd and any("roundtrip" in c for c, _, _ in self.calls):
                    self.calls.append((list(cmd), cwd, None))
                    raise OSError("docker went away")
                return super().__call__(cmd, cwd, env, capture)
        fake = Breaking()
        d = self.driver(self.run_config(), fake)
        with self.assertRaises(rp.Failed):   # every step passed, but a container was left up
            d.run_steps(["project", "load", "jena"])
        last = [cmd for cmd, _, _ in fake.calls[-2:]]
        self.assertIn("lpg-jena", last[0])
        self.assertIn("lpg-local", last[1])   # the local Neo4j still removed
        self.assertFalse(d.local_up)

    def test_a_failed_step_whose_clean_up_fails_keeps_its_own_failure_and_retries(self):
        class Breaking(FakeRun):
            downs = 0

            def __call__(self, cmd, cwd=None, env=None, capture=False):
                if "explore.py" in " ".join(cmd):
                    return 1, ""
                if "down" in cmd and "lpg-explore" in cmd and any("roundtrip" in c for c, _, _ in self.calls):
                    self.downs += 1
                    self.calls.append((list(cmd), cwd, None))
                    raise OSError("docker went away")
                return super().__call__(cmd, cwd, env, capture)
        fake, logged = Breaking(), []
        d = rp.Driver(self.run_config(), run=fake, ready=lambda url: True, sleep=lambda s: None, log=logged.append)
        with self.assertRaises(rp.Failed) as caught:
            d.run_steps(["project", "load", "explore"])
        self.assertIn("explore.py compare", str(caught.exception))
        self.assertEqual(fake.downs, 2)   # the step's own removal, then finish()'s retry
        self.assertEqual(sum("could not be removed" in line for line in logged), 2)
        self.assertIn("lpg-local", fake.calls[-1][0])   # the local Neo4j still removed
        self.assertEqual(len(d.fusekis), 1)               # still tracked: it was never removed

    def test_a_removal_that_exits_non_zero_fails_the_run_and_stays_tracked(self):
        fake = FakeRun()
        d = self.driver(self.run_config(), fake)
        d.run_steps(["project", "load"])
        fake.fail = {"down": 7}
        d.local_up = True
        d.rdf_store_fuseki = lambda key: None
        d.fusekis.append((["docker", "compose", "-p", "lpg-jena"], {}))
        with self.assertRaises(rp.Failed) as caught:
            d.run_steps([])
        self.assertIn("2 container removal(s) failed", str(caught.exception))
        self.assertTrue(d.local_up)
        self.assertEqual(len(d.fusekis), 1)

    def test_a_second_call_retries_what_the_first_left_and_counts_afresh(self):
        fake = FakeRun()
        d = self.driver(self.run_config(), fake)
        d.run_steps(["project", "load"])
        fake.fail = {"down": 7}
        d.local_up = True
        with self.assertRaises(rp.Failed):
            d.run_steps([])
        fake.fail = {}
        d.run_steps([])   # the retry succeeds; the earlier count does not linger
        self.assertFalse(d.local_up)

    def test_the_rebuild_hands_back_what_its_child_could_not_remove(self):
        class Sticky(FakeRun):
            # the child's last removal of its Neo4j (run folder under re/, after its walks) fails
            def __call__(self, cmd, cwd=None, env=None, capture=False):
                child_run = env and os.sep + "re" + os.sep in env.get("LPG_RUN", "")
                walked = any("explore.py" in " ".join(c) for c, _, _ in self.calls)
                if "down" in cmd and child_run and walked:
                    self.calls.append((list(cmd), cwd, dict(env)))
                    return 7, ""
                return super().__call__(cmd, cwd, env, capture)
        fake = Sticky()
        d = self.driver(self.run_config(rebuild={"source": "repo", "out": "re"}), fake)
        d.run_steps(["project", "load", "rebuild"])   # the parent's own removal succeeds on retry
        self.assertFalse(d.local_up)
        self.assertNotIn(os.sep + "re" + os.sep, fake.calls[-1][2]["LPG_RUN"])

    def test_a_step_that_needs_the_local_neo4j_says_so(self):
        d = self.driver(self.run_config(), FakeRun())
        with self.assertRaises(rp.Failed):
            d.run_steps(["tags"])

    def test_the_inputs_script_supplies_the_lists(self):
        script = self.write("inputs.py", "")
        a, b = os.path.join(self.tmp, "a.ttl"), os.path.join(self.tmp, "s.ttl")

        def run(cmd, cwd=None, env=None, capture=False):
            return 0, (a if cmd[-1] == "data" else b) + "\n"
        cfg = self.run_config()
        del cfg["data"], cfg["shapes"]
        cfg["inputs_script"] = script
        d = rp.Driver(cfg, run=run, ready=lambda u: True, sleep=lambda s: None, log=lambda line: None)
        self.assertEqual((d.data, d.shapes), ([a], [b]))

        def relative(cmd, cwd=None, env=None, capture=False):
            return 0, "a.ttl\n"
        with self.assertRaises(rp.Failed):
            rp.Driver(cfg, run=relative)


class Rebuild(Base):
    def test_release_graphs_sit_beside_each_data_file(self):
        cfg = self.run_config()
        args = rp.release_graph_args(cfg["data"][:1], ["shapes"])
        shapes = os.path.join(self.tmp, "releases/a/1.0.0/shapes.ttl")
        self.assertEqual(args, [cfg["data"][0], "--graph", f"{shapes}=https://x.org/a/1.0.0/shapes", shapes])
        with self.assertRaises(rp.Failed):
            rp.release_graph_args(cfg["data"][:1], ["catalog"])

    def test_the_export_maps_to_the_inputs_and_other_shapes_come_from_the_repository(self):
        cfg = self.run_config()
        self.write("export/graphs.tsv", "graph-1.ttl\thttps://x.org/a/1.0.0\ngraph-2.ttl\thttps://x.org/a/1.0.0/shapes\n")
        export = os.path.join(self.tmp, "export")
        rows = rp.input_list(export, cfg["data"][:1], [cfg["shapes"][0], cfg["shapes"][2]], ["shapes"])
        self.assertEqual(rows, [("data", os.path.join(export, "graph-1.ttl"), False),
                                ("shapes", os.path.join(export, "graph-2.ttl"), False),
                                ("shapes", cfg["shapes"][2], True)])
        with self.assertRaises(rp.Failed):
            rp.input_list(export, cfg["data"], cfg["shapes"], ["shapes"])   # no graph for b

    def test_triples_compare_as_rdf_terms_and_a_changed_value_differs(self):
        xs = "<http://www.w3.org/2001/XMLSchema#string>"
        for side, text in (("a", f'<https://x.org/s> <https://x.org/p> "v"^^{xs} .\n'), ("b", TRIPLE),
                           ("c", '<https://x.org/s> <https://x.org/p> "w" .\n')):
            self.write(f"{side}/loadable.nt", text)
            self.write(f"{side}/inferred.nt", "")
        problems, lines = rp.compare_triples(os.path.join(self.tmp, "b"), os.path.join(self.tmp, "a"))
        self.assertEqual((problems, len(lines)), ([], 2))
        self.assertEqual(len(rp.compare_triples(os.path.join(self.tmp, "c"), os.path.join(self.tmp, "a"))[0]), 1)

    def test_reports_must_carry_exactly_the_two_equal_hashes(self):
        both = {"determinism_hash_sorted": "h", "determinism_hash_shuffled": "h"}
        a = self.write("a.json", json.dumps({**both, "nodes": 1}))
        b = self.write("b.json", json.dumps({**both, "nodes": 2}))
        changed = self.write("c.json", json.dumps({**both, "determinism_hash_shuffled": "g"}))
        one = self.write("d.json", json.dumps({"determinism_hash_sorted": "h"}))
        extra = self.write("e.json", json.dumps({**both, "other_hash": "x"}))
        empty = self.write("f.json", json.dumps({"determinism_hash_sorted": "", "determinism_hash_shuffled": ""}))
        self.assertEqual(rp.compare_reports(b, a)[0], [])
        for bad in (changed, one, extra):
            self.assertEqual(len(rp.compare_reports(bad, a)[0]), 1, bad)
            self.assertEqual(len(rp.compare_reports(a, bad)[0]), 1, bad)
        self.assertEqual(len(rp.compare_reports(empty, empty)[0]), 1)

    def rebuild(self, source, fake, **extra):
        cfg = self.run_config(rebuild={"source": source, "out": "re"}, replace_target=True, **extra)
        d = self.driver(cfg, fake)
        d.run_steps(["project", "load", "rebuild"])
        return d

    def test_a_rebuild_from_databricks_exports_compares_and_projects_the_export(self):
        fake = FakeRun()
        self.rebuild("databricks", fake, databricks={"env": "dbx.env", "table": "c.s.t"})
        names = fake.scripts()
        start = names.index("rdfstore.py export")
        self.assertEqual(names[start:start + 3], ["rdfstore.py export", "rdfstore.py pack", "rdfstore.py compare"])
        export = next(cmd for cmd, _, _ in fake.calls if "export" in cmd)
        self.assertEqual(export[export.index("--env") + 1], os.path.join(self.tmp, "dbx.env"))
        merge = [cmd for cmd, _, _ in fake.calls if "merge" in cmd][-1]
        ttl = os.path.join(self.tmp, "re", "databricks-export", "ttl")
        self.assertEqual(merge[-2:], [os.path.join(ttl, "graph-1.ttl"), os.path.join(ttl, "graph-3.ttl")])
        rules = [cmd for cmd, _, _ in fake.calls if any(c.endswith("check_projection_rules.py") for c in cmd)][-1]
        shapes = [rules[i + 1] for i, c in enumerate(rules) if c == "--shapes"]
        self.assertEqual(shapes, [os.path.join(ttl, "graph-2.ttl"), os.path.join(ttl, "graph-4.ttl"),
                                  os.path.join(self.tmp, "whole/shapes.ttl")])
        # The release records read the release's own files: an export has no catalog.ttl beside each graph.
        records = [cmd for cmd, _, _ in fake.calls if "records" in cmd][-1]
        first = next(cmd for cmd, _, _ in fake.calls if any(c.endswith("build.py") for c in cmd) and "merge" in cmd)
        self.assertEqual(records[records.index("--output") + 2:], first[first.index("--output") + 2:])
        self.assertEqual(records[records.index("--manifest") + 1], os.path.join(self.tmp, "out", "run-manifest.json"))
        self.assertEqual(records[records.index("--output") + 1], os.path.join(self.tmp, "re", rp.RECORDS))
        # the rebuilt local graph and its copy target each get those records, written and read back
        self.assertEqual([n for n in names if n.startswith("release_record.py")][-5:],
                         ["release_record.py records", "release_record.py write", "release_record.py check",
                          "release_record.py write", "release_record.py check"])
        copy = [cmd for cmd, _, _ in fake.calls if any(c.endswith("copy_graph.py") for c in cmd)][-1]
        self.assertIn("--replace", copy)
        self.assertEqual(names[-4:], ["explore.py compare", "explore.py compare", "docker down", "docker down"])

    def test_a_rebuild_from_jena_loads_jena_first(self):
        fake = FakeRun()
        self.rebuild("jena", fake)
        names = fake.scripts()
        self.assertLess(names.index("rdfstore.py roundtrip"), names.index("rdfstore.py export"))

    def test_a_rebuild_whose_graph_hash_differs_fails(self):
        class Drifting(FakeRun):
            def __call__(self, cmd, cwd=None, env=None, capture=False):
                self.report = {**REPORT, "determinism_hash_sorted": "g", "determinism_hash_shuffled": "g"} \
                    if any(os.sep + "re" + os.sep in c for c in cmd) else REPORT
                return super().__call__(cmd, cwd, env, capture)
        fake = Drifting()
        with self.assertRaises(rp.Failed) as caught:
            self.rebuild("repo", fake)
        self.assertIn("determinism_hash_sorted", str(caught.exception))
        self.assertNotIn("module_tags.py tag", fake.scripts()[fake.scripts().index("build.py check-report") + 1:])


class Cli(Base):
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


PLAIN = ('<https://x.org/b1> a <https://x.org/Book> ; <https://x.org/title> "One" ; <https://x.org/by> <https://x.org/p1> .\n'
         '<https://x.org/b2> a <https://x.org/Book> ; <https://x.org/title> "Two", "Deux" .\n'
         '<https://x.org/Book> a <http://www.w3.org/2002/07/owl#Class> .\n')


class FilesMode(Base):
    def setUp(self):
        super().setUp()
        self.write("plain/books.ttl", PLAIN)
        self.write("plain/more/people.nt", '<https://x.org/p1> <https://x.org/name> "Ann" .\n')
        self.write("plain/notes.txt", "not RDF")
        self.write("named.ttl", '<https://x.org/s> <https://x.org/p> <https://x.org/o> .\n')

    def files_config(self, **extra):
        cfg = {"mode": "files", "store_mode": "managed", "projection_config": "config.json", "out": "out", "robot_jar": "robot.jar",
               "files": ["plain", "named.ttl", "releases/a/1.0.0/a.ttl"], "graphs": {"named.ttl": "https://x.org/named"},
               "queries": "queries.json", **extra}
        path = self.write("run.json", json.dumps(cfg))
        with mock.patch.object(rp, "inside_repository", return_value=False):
            return rp.read_config(path)

    def test_folders_expand_and_each_file_gets_a_graph_name(self):
        d = self.driver(self.files_config(), FakeRun())
        t = lambda p: os.path.join(self.tmp, p)   # noqa: E731
        self.assertEqual(d.data, [t("plain/books.ttl"), t("plain/more/people.nt"), t("named.ttl"), t("releases/a/1.0.0/a.ttl")])
        self.assertEqual(d.graphs, {
            t("plain/books.ttl"): (rp.FILE_GRAPH + "plain/books.ttl", "file name"),
            t("plain/more/people.nt"): (rp.FILE_GRAPH + "plain/more/people.nt", "file name"),
            t("named.ttl"): ("https://x.org/named", "graphs"),
            t("releases/a/1.0.0/a.ttl"): ("https://x.org/a/1.0.0", "owl:versionIRI")})

    def test_a_graphs_entry_cannot_rename_a_versioned_file_or_name_an_unlisted_one(self):
        for graphs in ({"releases/a/1.0.0/a.ttl": "https://x.org/other"}, {"elsewhere.ttl": "https://x.org/e"}):
            with self.subTest(graphs), self.assertRaises(rp.Failed):
                self.driver(self.files_config(graphs=graphs), FakeRun())
        with self.assertRaises(rp.Failed):
            self.driver(self.files_config(files=["plain/notes.txt"], graphs={}), FakeRun())
        with self.assertRaises(rp.Refusal):
            self.files_config(data=["named.ttl"])

    def test_without_shapes_default_shapes_come_from_the_data(self):
        from rdflib import Graph, Literal, Namespace, URIRef
        SH = Namespace("http://www.w3.org/ns/shacl#")
        shapes, count = rp.default_shapes([os.path.join(self.tmp, "plain/books.ttl")])
        self.assertEqual(count, 1)   # Book; owl:Class is vocabulary
        node = next(shapes.subjects(SH.targetClass, URIRef("https://x.org/Book")))
        props = {str(shapes.value(p, SH.path)): (shapes.value(p, SH.minCount), shapes.value(p, SH.maxCount))
                 for p in shapes.objects(node, SH.property)}
        self.assertEqual(props, {"https://x.org/title": (Literal(1), Literal(2)),
                                 "https://x.org/by": (None, Literal(1))})
        self.assertIsInstance(shapes, Graph)

    def test_default_shapes_count_subclass_instances_and_registered_inverse_ends(self):
        from rdflib import Literal, Namespace, URIRef
        SH = Namespace("http://www.w3.org/ns/shacl#")
        path = self.write("sub.ttl", PLAIN + '<https://x.org/Novel> <http://www.w3.org/2000/01/rdf-schema#subClassOf> <https://x.org/Book> .\n'
                                             '<https://x.org/b3> a <https://x.org/Novel> .\n'
                                             '<https://x.org/r1> <https://x.org/has> <https://x.org/b1> .\n')
        shapes, _ = rp.default_shapes([path], {"https://x.org/Book": ["https://x.org/has"]})
        node = next(shapes.subjects(SH.targetClass, URIRef("https://x.org/Book")))
        props = {}
        for prop in shapes.objects(node, SH.property):
            path_node = shapes.value(prop, SH.path)
            key = str(shapes.value(path_node, SH.inversePath) or path_node)
            props[key] = (shapes.value(prop, SH.minCount), shapes.value(prop, SH.maxCount))
        self.assertEqual(props["https://x.org/title"], (None, Literal(2)))   # b3, a Novel, has no title
        self.assertEqual(props["https://x.org/has"], (None, Literal(1)))     # only b1 is pointed at
        self.write("cfg.json", json.dumps({"prefixes": {"x": "https://x.org/"},
                                           "qualified_relations": [{"class": "x:Book", "ends": [], "inverse_ends": ["x:has"]}]}))
        self.assertEqual(rp.inverse_ends(os.path.join(self.tmp, "cfg.json")), {"https://x.org/Book": ["https://x.org/has"]})

    def test_a_files_run_names_graphs_everywhere_and_records_the_manifest(self):
        fake = FakeRun()
        d = self.driver(self.files_config(target_env="target.env"), fake)
        self.assertTrue(d.default_shapes)
        d.run_steps(["project", "load", "tags", "copy", "jena", "explore"])
        rules = next(cmd for cmd, _, _ in fake.calls if any(c.endswith("check_projection_rules.py") for c in cmd))
        self.assertNotIn("--releases", rules)
        self.assertEqual(rules[rules.index("--shapes") + 1], os.path.join(d.out, "default-shapes.ttl"))
        books = os.path.join(self.tmp, "plain/books.ttl")
        for cmd, _, _ in fake.calls:
            if any(c.endswith("module_tags.py") for c in cmd):
                self.assertIn(f"{books}={rp.FILE_GRAPH}plain/books.ttl", cmd)
                self.assertNotIn(f"{os.path.join(self.tmp, 'releases/a/1.0.0/a.ttl')}=https://x.org/a/1.0.0", cmd)
            if "roundtrip" in cmd:
                self.assertIn(f"{books}={rp.FILE_GRAPH}plain/books.ttl", cmd)
            if any(c.endswith("explore.py") for c in cmd):
                self.assertIn("--files", cmd)
        with open(os.path.join(d.out, "run-manifest.json")) as f:
            manifest = json.load(f)
        self.assertEqual(manifest["mode"], "files")
        self.assertEqual(manifest["data"][0]["sha256"], rp.sha256_file(books))
        self.assertEqual(manifest["data"][0]["graph_from"], "file name")
        self.assertTrue(manifest["default_shapes"])
        self.assertEqual(len(manifest["notes"]), 2)

    def test_a_files_rebuild_from_jena_keeps_each_files_graph_name(self):
        d0 = self.driver(self.files_config(), FakeRun())
        exported = []
        for p in d0.data:
            with open(p, encoding="utf-8") as f:
                exported.append((d0.graphs[p][0], f.read()))
        fake = FakeRun(graphs=list(reversed(exported)))   # the export lists graphs in its own order
        d = self.driver(self.files_config(rebuild={"source": "jena", "out": "re"}), fake)
        d.run_steps(["project", "load", "rebuild"])
        ttl = os.path.join(self.tmp, "re", "jena-export", "ttl")
        tags = [cmd for cmd, _, _ in fake.calls if any(c.endswith("module_tags.py") for c in cmd)]
        self.assertTrue(tags)
        last = tags[-1]
        books = os.path.join(ttl, "graph-4.ttl")
        self.assertIn(f"{books}={rp.FILE_GRAPH}plain/books.ttl", last)
        self.assertEqual(last[-4:], [books, os.path.join(ttl, "graph-3.ttl"), os.path.join(ttl, "graph-2.ttl"),
                                     os.path.join(ttl, "graph-1.ttl")])

    def test_a_rebuild_refuses_inputs_changed_since_the_run_it_compares_with(self):
        d = self.driver(self.files_config(rebuild={"source": "repo", "out": "re"}), FakeRun())
        d.run_steps(["project", "load"])
        self.write("plain/books.ttl", PLAIN + '<https://x.org/b3> a <https://x.org/Book> .\n')
        with self.assertRaises(rp.Failed) as caught:
            d.run_steps(["rebuild"])
        self.assertIn("run-manifest.json", str(caught.exception))


if __name__ == "__main__":
    unittest.main()


# The scripts that read or describe the kept graph's names, by the name FakeRun.scripts gives them.
READS_THE_GRAPH = {"load_verify.py", "model_review.py", "module_tags.py tag", "module_tags.py check",
                   "module_tags.py modules", "build.py graph-type", "explore.py"}


def separator_of(cmd):
    return cmd[cmd.index("--separator") + 1] if "--separator" in cmd else None


class SeparatorKey(Base):
    """`separator` in the run configuration reaches every script that reads or describes the kept graph's
    names, on the local graph, the copy and the rebuild, and no other script."""

    def test_the_key_is_known_and_passed_on(self):
        d = rp.Driver.__new__(rp.Driver)
        d.cfg = {"separator": "_"}
        self.assertEqual(d.sep_args(), ["--separator", "_"])
        d.cfg = {}
        self.assertEqual(d.sep_args(), [])

    def test_every_consumer_of_the_kept_graph_gets_the_separator_and_no_other_script_does(self):
        fake = FakeRun()
        d = self.driver(self.run_config(separator="_"), fake)
        d.run_steps(["project", "load", "review", "tags", "graph-type", "copy", "jena", "explore"])
        seen = {}
        for cmd, _, _ in fake.calls:
            script = next((os.path.basename(c) for c in cmd if c.endswith(".py")), None)
            if script is None:
                continue
            name = script + (" " + cmd[[os.path.basename(c) for c in cmd].index(script) + 1]
                             if script in ("module_tags.py", "build.py") else "")
            seen.setdefault(name, []).append(separator_of(cmd))
        for name in READS_THE_GRAPH:
            with self.subTest(name):
                self.assertTrue(seen[name] and all(s == "_" for s in seen[name]), (name, seen[name]))
        self.assertEqual(len(seen["model_review.py"]), 2)            # the local graph and the copy
        self.assertEqual(len(seen["explore.py"]), 2)
        self.assertEqual(len(seen["module_tags.py check"]), 2)
        for name, values in seen.items():
            if name not in READS_THE_GRAPH:
                with self.subTest(name):
                    self.assertEqual(values, [None] * len(values), name)
        self.assertIn("copy_graph.py", seen)
        self.assertIn("build.py manifest", seen)
        # without the key, no script gets the flag
        fake = FakeRun()
        self.driver(self.run_config(), fake).run_steps(["project", "load", "review", "tags", "graph-type", "copy"])
        self.assertFalse(any("--separator" in cmd for cmd, _, _ in fake.calls))

    def test_the_rebuild_passes_the_separator_to_its_own_load_review_tags_copy_and_walk(self):
        fake = FakeRun()
        d = self.driver(self.run_config(separator="_", rebuild={"source": "repo", "out": "re"}), fake)
        d.run_steps(["project", "load", "rebuild"])
        rebuilt = [cmd for cmd, _, _ in fake.calls if any(c.endswith(".py") for c in cmd)
                   and any(os.path.join(self.tmp, "re") in c for c in cmd)]
        names = {next(os.path.basename(c) for c in cmd if c.endswith(".py")) for cmd in rebuilt}
        self.assertTrue({"load_verify.py", "module_tags.py", "model_review.py", "explore.py"} <= names, names)
        for cmd in rebuilt:
            script = next(os.path.basename(c) for c in cmd if c.endswith(".py"))
            with self.subTest(script=script):
                if script in ("load_verify.py", "module_tags.py", "model_review.py", "explore.py"):
                    self.assertEqual(separator_of(cmd), "_", cmd)
                else:
                    self.assertIsNone(separator_of(cmd), cmd)
