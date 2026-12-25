"""Tests for compare_routes.py: choose the route a task may use, from controlled metering on held-out tasks.

Run: uv run --no-project --python=">=3.11" python -m unittest test_compare_routes
"""
import contextlib
import io
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import compare_routes  # noqa: E402
from test_route import to_toml  # noqa: E402

SCRIPT = HERE / "compare_routes.py"
TEMPLATES = HERE.parent / "templates"


def route(rid, deterministic=True, locality="local", needs=("read", "test"), capabilities=("exact-answer",),
          validated=True):
    return {"id": rid, "version": "v1", "deterministic": deterministic, "locality": locality,
            "needs": list(needs), "capabilities": list(capabilities), "validated": validated}


def attempt(rid, task, domain, outcome="accepted", cost=0, elapsed=10, reviewer=1, exact=True, unsupported=0,
            missed=0):
    return {"route": rid, "task": task, "domain": domain, "outcome": outcome, "cost": cost,
            "elapsed_seconds": elapsed, "reviewer_minutes": reviewer, "exact": exact,
            "unsupported_claims": unsupported, "missed_exceptions": missed}


def passing(rid, cost=0, reviewer=1):
    """Four held-out tasks in two unrelated domains, all accepted at the first attempt."""
    return [attempt(rid, f"{d}-{i}", d, cost=cost, reviewer=reviewer) for d in ("loans", "weather") for i in (1, 2)]


def task(**over):
    base = {"capability": "exact-answer", "localities": ["local"], "granted": ["read", "test"],
            "min_accepted_percent": 75, "min_exact_percent": 75, "max_unsupported_claims": 0, "max_missed_exceptions": 0,
            "max_elapsed_seconds": 60}
    return {**base, **over}


class CompareCase(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)

    def write(self, routes, attempts, task_=None, unit="USD cents"):
        r = self.dir / "routes.toml"
        m = self.dir / "metering.toml"
        r.write_text(to_toml({"routes": compare_routes.ROUTES_VERSION, "task": task_ or task(), "route": routes}), encoding="utf-8", newline="\n")
        m.write_text(to_toml({"metering": compare_routes.METERING_VERSION, "unit": unit, "attempt": attempts}), encoding="utf-8", newline="\n")
        return r, m

    def run_(self, routes, attempts, task_=None, *extra):
        r, m = self.write(routes, attempts, task_)
        p = subprocess.run([sys.executable, str(SCRIPT), str(r), "--metering", str(m), *extra],
                           capture_output=True, text=True, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
                           timeout=60, encoding="utf-8")
        return p.returncode, p.stdout + p.stderr


class Eligibility(CompareCase):
    def test_a_route_without_permission_locality_capability_or_validation_is_excluded_with_its_reason(self):
        routes = [route("sparql"),
                  route("hosted-model", deterministic=False, locality="hosted"),
                  route("paid-model", deterministic=False, needs=("read", "network", "paid-call")),
                  route("summary", capabilities=("summary",)),
                  route("untested", validated=False)]
        attempts = [a for r in routes for a in passing(r["id"])]
        code, out = self.run_(routes, attempts)
        self.assertEqual(code, 0, out)
        self.assertIn("SELECTED sparql", out)
        self.assertIn("EXCLUDED hosted-model: its locality hosted is not one the task allows (local)", out)
        self.assertIn("EXCLUDED paid-model: it needs network, paid-call, which the task was not granted", out)
        self.assertIn("EXCLUDED summary: it cannot give exact-answer", out)
        self.assertIn("EXCLUDED untested: it is not validated", out)

    def test_no_qualifying_route_stops(self):
        routes = [route("hosted-model", deterministic=False, locality="hosted")]
        code, out = self.run_(routes, passing("hosted-model"))
        self.assertEqual(code, 1, out)
        self.assertIn("STOP no route qualifies", out)


class Measurement(CompareCase):
    def test_failed_and_rejected_attempts_and_reviewer_effort_count_against_a_route(self):
        # cheap-model costs 10 an attempt but needs three attempts a task; steady-model costs 20 and needs one.
        cheap = [attempt("cheap-model", f"{d}-{i}", d, outcome=o, cost=10, reviewer=5)
                 for d in ("loans", "weather") for i in (1, 2) for o in ("failed", "rejected", "accepted")]
        steady = passing("steady-model", cost=20, reviewer=1)
        routes = [route("cheap-model", deterministic=False), route("steady-model", deterministic=False)]
        code, out = self.run_(routes, cheap + steady)
        self.assertEqual(code, 0, out)
        self.assertIn("SELECTED steady-model", out)
        self.assertIn("COMPARED cheap-model: 4 of 4 tasks accepted in 12 attempts (4 failed, 4 rejected); "
                      "cost 120 USD cents, 30.00 per accepted result; reviewer 60 minutes, 15.00 per accepted "
                      "result", out)
        self.assertIn("COMPARED steady-model: 4 of 4 tasks accepted in 4 attempts (0 failed, 0 rejected); "
                      "cost 80 USD cents, 20.00 per accepted result", out)

    def test_a_deterministic_route_that_qualifies_is_chosen_over_a_cheaper_model(self):
        routes = [route("model", deterministic=False), route("sparql")]
        code, out = self.run_(routes, passing("model", cost=0) + passing("sparql", cost=5))
        self.assertEqual(code, 0, out)
        self.assertIn("SELECTED sparql (deterministic)", out)

    def test_a_deterministic_route_that_misses_the_bar_gives_way_to_a_qualifying_model(self):
        failing = [attempt("sparql", f"{d}-{i}", d, outcome="rejected", exact=False)
                   for d in ("loans", "weather") for i in (1, 2)]
        routes = [route("sparql"), route("model", deterministic=False)]
        code, out = self.run_(routes, failing + passing("model", cost=3))
        self.assertEqual(code, 0, out)
        self.assertIn("SELECTED model", out)
        self.assertIn("EXCLUDED sparql: it accepted 0 of 4 held-out tasks, below 75%", out)

    def test_each_quality_bar_excludes_a_route(self):
        cases = {
            "unsupported claims": ({"unsupported": 1}, "it made 1 unsupported claim, above 0"),
            "missed exceptions": ({"missed": 2}, "it missed 2 exceptions, above 0"),
            "elapsed time": ({"elapsed": 100}, "it took 100 seconds a task, above 60"),
        }
        for name, (over, reason) in cases.items():
            with self.subTest(name):
                attempts = [attempt("model", f"{d}-{i}", d, **(over if (d, i) == ("loans", 1) or name == "elapsed time"
                                                               else {})) for d in ("loans", "weather") for i in (1, 2)]
                code, out = self.run_([route("model", deterministic=False)], attempts)
                self.assertEqual(code, 1, out)
                self.assertIn(f"EXCLUDED model: {reason}", out)

    def test_a_route_with_no_accepted_task_never_qualifies_even_with_no_bar(self):
        rejected = [attempt("model", f"{d}-{i}", d, outcome="rejected") for d in ("loans", "weather") for i in (1, 2)]
        routes = [route("model", deterministic=False), route("other", deterministic=False)]
        code, out = self.run_(routes, rejected + passing("other", cost=9), task(min_accepted_percent=0))
        self.assertEqual(code, 0, out)
        self.assertIn("EXCLUDED model: it accepted none of its 4 held-out tasks", out)
        self.assertIn("SELECTED other", out)

    def test_a_route_without_exact_answers_misses_the_exact_bar(self):
        inexact = [attempt("parser", f"{d}-{i}", d, exact=False) for d in ("loans", "weather") for i in (1, 2)]
        routes = [route("parser"), route("model", deterministic=False)]
        code, out = self.run_(routes, inexact + passing("model"))
        self.assertEqual(code, 0, out)
        self.assertIn("EXCLUDED parser: it gave an exact accepted answer on 0 of 4 held-out tasks, below 75%", out)
        self.assertIn("SELECTED model", out)

    def test_held_out_tasks_from_one_domain_are_not_enough(self):
        attempts = [attempt("sparql", f"loans-{i}", "loans") for i in range(4)]
        code, out = self.run_([route("sparql")], attempts)
        self.assertEqual(code, 1, out)
        self.assertIn("EXCLUDED sparql: its held-out tasks cover one domain; two unrelated domains are needed", out)

    def test_a_route_with_no_held_out_results_is_not_compared(self):
        code, out = self.run_([route("sparql"), route("model", deterministic=False)], passing("model"))
        self.assertEqual(code, 0, out)
        self.assertIn("EXCLUDED sparql: it has no held-out results", out)
        self.assertIn("SELECTED model", out)


class Templates(unittest.TestCase):
    def test_the_templates_select_the_deterministic_route_and_exclude_the_rest(self):
        p = subprocess.run([sys.executable, str(SCRIPT), str(TEMPLATES / "routes.toml"), "--metering",
                            str(TEMPLATES / "metering.toml")], capture_output=True, text=True,
                           env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}, timeout=60, encoding="utf-8")
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("SELECTED sparql-check (deterministic)", p.stdout)
        self.assertIn("EXCLUDED hosted-model", p.stdout)


class InvalidInput(CompareCase):
    def test_malformed_inputs_are_refused(self):
        good_routes = [route("sparql")]
        good = passing("sparql")
        cases = {
            "a negative cost": (good_routes, [{**good[0], "cost": -1}] + good[1:]),
            "a cost above the cap": (good_routes, [{**good[0], "cost": compare_routes.INTEGER_LIMIT + 1}] + good[1:]),
            "a list as the route": (good_routes, [{**good[0], "route": ["sparql"]}] + good[1:]),
            "one task in two domains": (good_routes, good + [{**good[0], "domain": "weather"}]),
            "a fractional cost": (good_routes, [{**good[0], "cost": 1.5}] + good[1:]),
            "an unknown outcome": (good_routes, [{**good[0], "outcome": "maybe"}] + good[1:]),
            "an attempt for an unlisted route": (good_routes, good + [attempt("ghost", "t", "loans")]),
            "a route listed twice": (good_routes * 2, good),
            "an unknown action": ([route("sparql", needs=("read", "fly"))], good),
            "an unknown field": ([{**good_routes[0], "colour": "red"}], good),
            "a two-line task name": (good_routes, [{**good[0], "task": "a\nb"}] + good[1:]),
        }
        for name, (routes, attempts) in cases.items():
            with self.subTest(name):
                code, out = self.run_(routes, attempts)
                self.assertEqual(code, 2, out)
                self.assertIn("ERROR", out)

    def test_a_task_missing_a_bar_or_a_wrong_version_is_refused(self):
        for name, t in {"no capability": {k: v for k, v in task().items() if k != "capability"},
                        "a percent over 100": task(min_accepted_percent=101)}.items():
            with self.subTest(name):
                code, out = self.run_([route("sparql")], passing("sparql"), t)
                self.assertEqual(code, 2, out)
        r, m = self.write([route("sparql")], passing("sparql"))
        r.write_text(r.read_text(encoding="utf-8").replace(compare_routes.ROUTES_VERSION, "ontology-routes/9"), encoding="utf-8", newline="\n")
        p = subprocess.run([sys.executable, str(SCRIPT), str(r), "--metering", str(m)], capture_output=True,
                           text=True, timeout=60, encoding="utf-8")
        self.assertEqual(p.returncode, 2, p.stdout + p.stderr)


class Conduct(CompareCase):
    def test_the_comparison_reads_two_files_and_calls_nothing(self):
        r, m = self.write([route("sparql")], passing("sparql"))
        before = sorted(self.dir.iterdir())
        with mock.patch.object(socket, "socket", side_effect=AssertionError("network")), \
                mock.patch.object(subprocess, "run", side_effect=AssertionError("subprocess")):
            with contextlib.redirect_stdout(io.StringIO()) as out:
                self.assertEqual(compare_routes.main([str(r), "--metering", str(m)]), 0)
        self.assertIn("SELECTED sparql", out.getvalue())
        self.assertEqual(sorted(self.dir.iterdir()), before)

    def test_json_output_names_the_selection_and_every_exclusion(self):
        code, out = self.run_([route("sparql"), route("hosted", locality="hosted")],
                              passing("sparql") + passing("hosted"), None, "--json")
        self.assertEqual(code, 0, out)
        import json
        data = json.loads(out)
        self.assertEqual(data["selected"], "sparql")
        self.assertEqual([e["route"] for e in data["excluded"]], ["hosted"])


if __name__ == "__main__":
    unittest.main()
