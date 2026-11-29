#!/usr/bin/env python3
"""Tests for path-ledger.py, with a fake gh on PATH. The report tests skip where relate is missing."""
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
LEDGER = os.path.join(HERE, "path-ledger.py")
HAVE_RELATE = shutil.which("relate") is not None

# The fake gh answers from a JSON file named by FAKE_GH and logs each call to FAKE_GH_LOG.
FAKE_GH = r'''#!/usr/bin/env python3
import json, os, sys
a = sys.argv[1:]
data = json.load(open(os.environ["FAKE_GH"]))
with open(os.environ["FAKE_GH_LOG"], "a") as fh:
    fh.write(json.dumps(a) + "\n")
def arg(name):
    return a[a.index(name) + 1] if name in a else None
if data.get("fail"):
    sys.stderr.write("HTTP 502\n"); sys.exit(1)
if a[:2] == ["api", "user"]:
    print(data["login"])
elif a[:2] == ["search", "prs"]:
    label = arg("--label")
    print(json.dumps([{"repository": {"nameWithOwner": k.split("#")[0]}, "number": int(k.split("#")[1])}
                      for k, pr in data["prs"].items() if label in [l["name"] for l in pr["labels"]]]))
elif a[:2] == ["pr", "view"]:
    key = (arg("--repo") or data.get("repo", "")) + "#" + a[2]
    print(json.dumps(data["prs"][key]))
elif a[:2] == ["label", "list"]:
    print(json.dumps([{"name": n} for n in data.get("labels", [])]))
elif a[:2] in (["label", "create"], ["pr", "edit"]):
    pass
else:
    sys.stderr.write("fake gh: unexpected " + " ".join(a) + "\n"); sys.exit(1)
'''


def pr(number, path, minutes, lines, agent="claude", body="", reviews=(), comments=(), extra=()):
    """PR number N starts on 2026-11-0N at 10:00, so a higher number merges later."""
    labels = [{"name": f"path:{path}"}, {"name": f"agent:{agent}"}] + [{"name": n} for n in extra]
    day = f"2026-11-{number:02d}"
    return {
        "number": number, "author": {"login": "writer"}, "body": body, "labels": labels,
        "commits": [{"authoredDate": f"{day}T10:05:00Z"}, {"authoredDate": f"{day}T10:00:00Z"}],
        "mergedAt": f"{day}T{10 + minutes // 60:02d}:{minutes % 60:02d}:00Z",
        "additions": lines - 1, "deletions": 1,
        "reviews": [{"body": b} for b in reviews],
        "comments": [c if isinstance(c, dict) else {"author": {"login": "bot"}, "body": c} for c in comments],
    }


# Expected, by hand:
#   full: a/x#1 60 min, 100 lines, 1 hold, fixed by a/x#3; a/y#4 30 min, 10 lines, 0 holds
#         -> 2 PRs, median 45 min, median 55 lines, 0.5 holds, 0.5 escaped
#   fast: a/x#2 10 min, 20 lines, 1 hold (behind an HTML comment), fixed by a/y#4; its own
#         "Fixes a defect from #3" does not count, because #3 merged after it;
#         a/x#3 20 min, 40 lines, 0 holds ("Fixed the HOLD" and MERGE do not count)
#         -> 2 PRs, median 15 min, median 30 lines, 0.5 holds, 0.5 escaped
PRS = {
    "a/x#1": pr(1, "full", 60, 100, reviews=["HOLD\nReviewed commit: abc", "MERGE"]),
    "a/x#2": pr(2, "fast", 10, 20, agent="codex", body="Fixes a defect from #3",
                comments=["<!-- pi -->\n\nHOLD: the guard is loose\nReviewed commit: abc1234", "HOLD fixed in def5678."]),
    "a/x#3": pr(3, "fast", 20, 40, body="Fixes a defect from #1", comments=["Fixed the HOLD above", "MERGE"]),
    "a/y#4": pr(4, "full", 30, 10, body="Fixes a defect from a/x#2"),
}


class Ledger(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        bin_dir = os.path.join(self.tmp.name, "bin")
        os.mkdir(bin_dir)
        gh = os.path.join(bin_dir, "gh")
        with open(gh, "w") as fh:
            fh.write(FAKE_GH)
        os.chmod(gh, 0o755)
        self.data = os.path.join(self.tmp.name, "gh.json")
        self.log = os.path.join(self.tmp.name, "gh.log")
        self.db = os.path.join(self.tmp.name, "ledger.rl")
        self.env = dict(os.environ, PATH=bin_dir + os.pathsep + os.environ["PATH"],
                        FAKE_GH=self.data, FAKE_GH_LOG=self.log, PYTHONDONTWRITEBYTECODE="1")
        self.give({"login": "a", "prs": PRS})

    def tearDown(self):
        self.tmp.cleanup()

    def give(self, data):
        with open(self.data, "w") as fh:
            json.dump(data, fh)

    def ledger(self, *args):
        return subprocess.run([sys.executable, LEDGER, *args], env=self.env, capture_output=True, text=True, timeout=120)

    def query(self, cypher):
        q = subprocess.run(["relate", "query", "--database", self.db, "--mode", "jsonl", "--command", cypher],
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(q.returncode, 0, q.stderr)
        return [json.loads(x) for x in q.stdout.splitlines()]

    def calls(self):
        with open(self.log) as fh:
            return [json.loads(line) for line in fh]

    @unittest.skipUnless(HAVE_RELATE, "relate is not installed")
    def test_report_compares_the_paths(self):
        p = self.ledger("report", "--db", self.db)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stdout.splitlines(), [
            "path\tprs\tmedian_minutes\tmedian_lines\tholds_per_pr\tescaped_per_pr",
            "fast\t2\t15.0\t30.0\t0.5\t0.5",
            "full\t2\t45.0\t55.0\t0.5\t0.5",
        ])
        self.assertIn("4 merged pull requests of a with a path label", p.stderr)
        self.assertEqual(self.query("MATCH (f:PR)-[:FIXES]->(c:PR) RETURN f.key AS f, c.key AS c ORDER BY f"),
                         [{"f": "a/x#2", "c": "a/x#3"}, {"f": "a/x#3", "c": "a/x#1"}, {"f": "a/y#4", "c": "a/x#2"}])

    @unittest.skipUnless(HAVE_RELATE, "relate is not installed")
    def test_report_by_agent(self):
        p = self.ledger("report", "--by-agent", "--db", self.db)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stdout.splitlines()[1:], [
            "fast\tclaude\t1\t20.0\t40.0\t0.0\t0.0",
            "fast\tcodex\t1\t10.0\t20.0\t1.0\t1.0",
            "full\tclaude\t2\t45.0\t55.0\t0.5\t0.5",
        ])

    @unittest.skipUnless(HAVE_RELATE, "relate is not installed")
    def test_two_path_labels_leave_one_out_and_each_run_replaces_the_graph(self):
        self.assertEqual(self.ledger("report", "--db", self.db).returncode, 0)
        prs = dict(PRS)
        prs["a/x#2"] = pr(2, "fast", 10, 20, extra=["path:full"])
        del prs["a/y#4"]
        self.give({"login": "a", "prs": prs})
        p = self.ledger("report", "--db", self.db)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("left out: a/x#2 needs exactly one label", p.stderr)
        self.assertEqual(p.stdout.splitlines()[1:], ["fast\t1\t20.0\t40.0\t0.0\t0.0", "full\t1\t60.0\t100.0\t1.0\t1.0"])
        self.assertEqual(self.query("MATCH (p:PR) RETURN count(p) AS n"), [{"n": 2}])
        self.assertEqual(sorted(os.listdir(self.tmp.name)), ["bin", "gh.json", "gh.log", "ledger.rl"])

    @unittest.skipUnless(HAVE_RELATE, "relate is not installed")
    def test_an_empty_report_replaces_an_old_graph(self):
        self.assertEqual(self.ledger("report", "--db", self.db).returncode, 0)
        self.give({"login": "a", "prs": {}})
        p = self.ledger("report", "--db", self.db)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stdout.splitlines()[1:], [])
        self.assertEqual(self.query("MATCH (n) RETURN count(n) AS n"), [{"n": 0}])

    @unittest.skipUnless(HAVE_RELATE, "relate is not installed")
    def test_since_and_owner_reach_the_search(self):
        self.give({"login": "a", "prs": {}})
        p = self.ledger("report", "--owner", "someone", "--since", "2026-11-28", "--db", self.db)
        self.assertEqual(p.returncode, 0, p.stderr)
        searches = [c for c in self.calls() if c[:2] == ["search", "prs"]]
        self.assertEqual(len(searches), 2)
        for c in searches:
            self.assertEqual(c[c.index("--owner") + 1], "someone")
            self.assertEqual(c[c.index("--merged-at") + 1], ">=2026-11-28")
        self.assertEqual(self.query("MATCH (n) RETURN count(n) AS n") if HAVE_RELATE else [{"n": 0}], [{"n": 0}])

    def test_bad_arguments_exit_2(self):
        for args in (["report", "--db", "x.db"], ["report", "--since", "28/11/2026"],
                     ["mark", "5", "--path", "fast", "--agent", "Claude Code"], ["mark", "5", "--path", "quick", "--agent", "x"]):
            with self.subTest(args):
                self.assertEqual(self.ledger(*args).returncode, 2)

    def test_gh_failure_exits_1(self):
        self.give({"fail": True})
        p = self.ledger("report", "--db", self.db)
        self.assertEqual(p.returncode, 1)
        self.assertIn("HTTP 502", p.stderr)

    def test_mark_creates_missing_labels_and_swaps_a_stale_path(self):
        self.give({"repo": "a/x", "labels": ["agent:claude"],
                   "prs": {"a/x#2": pr(2, "full", 10, 20, extra=["bug"])}})
        p = self.ledger("mark", "2", "--path", "fast", "--agent", "codex", "--repo", "a/x")
        self.assertEqual(p.returncode, 0, p.stderr)
        calls = self.calls()
        created = [c[2] for c in calls if c[:2] == ["label", "create"]]
        self.assertEqual(created, ["path:fast", "agent:codex"])
        edit = [c for c in calls if c[:2] == ["pr", "edit"]][0]
        self.assertEqual(edit[edit.index("--add-label") + 1], "path:fast,agent:codex")
        self.assertEqual(edit[edit.index("--remove-label") + 1], "path:full,agent:claude")


def load():
    spec = importlib.util.spec_from_file_location("path_ledger", LEDGER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Facts(unittest.TestCase):
    """facts() without gh or relate, so CI checks every figure the report is built from."""

    def setUp(self):
        self.m = load()

    def test_figures_of_one_pull_request(self):
        f = self.m.facts("A/X", pr(3, "fast", 20, 40, agent="codex"))
        self.assertEqual(f, {
            "key": "a/x#3", "repo": "a/x", "number": 3, "path": "fast", "agent": "codex",
            "startedAt": "2026-11-03T10:00:00+00:00", "mergedAt": "2026-11-03T10:20:00+00:00",
            "minutes": 20.0, "lines": 40, "holds": 0, "fixes": []})

    def test_holds_in_every_form_the_bot_writes(self):
        reviews = ["HOLD", "HOLD: the guard", "**HOLD**. Fix it.", "Held. The count is wrong.", "**Held.** x",
                   "<!-- cursor -->\r\n\r\nHOLD\r\nReviewed commit: abc1234",
                   "Held pending CI", "Fixed the HOLD", "MERGE", "HOLDING", "> HOLD", ""]
        comments = ["HOLD\nReviewed commit: abc1234\nrun-mark", "HOLD\r\nReviewed commit: 0123456789abcdef\r\nx",
                    "HOLD fixed in abc1234.", "HOLD findings addressed:\n- one", "MERGE\nReviewed commit: abc1234"]
        f = self.m.facts("a/x", pr(2, "full", 10, 10, reviews=reviews, comments=comments))
        self.assertEqual(f["holds"], 6 + 2)

    def test_defect_lines_count_only_as_their_own_line_outside_quotes(self):
        body = "\n".join([
            "Fixes a defect from #1",
            "Fixes a defect from A/Y#7.",
            "See: Fixes a defect from #8",
            "<!-- Fixes a defect from #9 -->",
            "```text", "Fixes a defect from #10", "````",
            "Fixes a defect from #12",
            "~~~", "Fixes a defect from #13", "~~~",
            "Fixes a defect from #5",
        ]).replace("\n", "\r\n")
        comments = [{"author": {"login": "writer"}, "body": "Fixes a defect from #4"},
                    {"author": {"login": "bot"}, "body": "Fixes a defect from #11"}]
        f = self.m.facts("a/x", pr(5, "fast", 10, 10, body=body, comments=comments))
        self.assertEqual(f["fixes"], ["a/x#1", "a/x#12", "a/x#4", "a/y#7"])

    def test_a_pull_request_with_no_commits_is_refused(self):
        p = pr(2, "fast", 10, 10)
        p["commits"] = []
        with self.assertRaisesRegex(self.m.Failed, "a/x#2 lists no commits"):
            self.m.facts("a/x", p)

    def test_two_agent_labels_read_as_unknown(self):
        self.assertEqual(self.m.facts("a/x", pr(2, "fast", 10, 10, extra=["agent:codex"]))["agent"], "unknown")


if __name__ == "__main__":
    unittest.main()
