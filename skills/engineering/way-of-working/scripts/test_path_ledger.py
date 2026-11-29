#!/usr/bin/env python3
"""Tests for path-ledger.py, with a fake gh on PATH. The report tests skip where relate is missing."""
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
    labels = [{"name": f"path:{path}"}, {"name": f"agent:{agent}"}] + [{"name": n} for n in extra]
    return {
        "number": number, "body": body, "labels": labels,
        "commits": [{"authoredDate": "2026-11-01T10:00:00Z"}, {"authoredDate": "2026-11-01T10:05:00Z"}],
        "mergedAt": f"2026-11-01T{10 + minutes // 60:02d}:{minutes % 60:02d}:00Z",
        "additions": lines, "deletions": 0,
        "reviews": [{"body": b} for b in reviews], "comments": [{"body": b} for b in comments],
    }


# Expected, by hand:
#   full: a/x#1 60 min, 100 lines, 1 hold, fixed by a/x#3; a/y#4 30 min, 10 lines, 0 holds
#         -> 2 PRs, median 45 min, median 55 lines, 0.5 holds, 0.5 escaped
#   fast: a/x#2 10 min, 20 lines, 1 hold (behind an HTML comment), fixed by a/y#4;
#         a/x#3 20 min, 40 lines, 0 holds ("Fixed the HOLD" and MERGE do not count)
#         -> 2 PRs, median 15 min, median 30 lines, 0.5 holds, 0.5 escaped
PRS = {
    "a/x#1": pr(1, "full", 60, 100, reviews=["HOLD\nReviewed commit: abc", "MERGE"]),
    "a/x#2": pr(2, "fast", 10, 20, agent="codex", comments=["<!-- bot -->\n\nHOLD: the guard is loose"]),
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
        q = subprocess.run(["relate", "query", "--database", self.db, "--mode", "jsonl", "--command",
                            "MATCH (f:PR)-[:FIXES]->(c:PR) RETURN f.key AS f, c.key AS c ORDER BY f"],
                           capture_output=True, text=True, timeout=60)
        self.assertEqual([json.loads(x) for x in q.stdout.splitlines()],
                         [{"f": "a/x#3", "c": "a/x#1"}, {"f": "a/y#4", "c": "a/x#2"}])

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
        q = subprocess.run(["relate", "query", "--database", self.db, "--mode", "jsonl", "--command",
                            "MATCH (p:PR) RETURN count(p) AS n"], capture_output=True, text=True, timeout=60)
        self.assertEqual(json.loads(q.stdout), {"n": 2})
        self.assertEqual(sorted(os.listdir(self.tmp.name)), ["bin", "gh.json", "gh.log", "ledger.rl"])

    def test_since_and_owner_reach_the_search(self):
        self.give({"login": "a", "prs": {}})
        p = self.ledger("report", "--owner", "someone", "--since", "2026-11-28", "--db", self.db)
        self.assertEqual(p.returncode, 0, p.stderr)
        searches = [c for c in self.calls() if c[:2] == ["search", "prs"]]
        self.assertEqual(len(searches), 2)
        for c in searches:
            self.assertEqual(c[c.index("--owner") + 1], "someone")
            self.assertEqual(c[c.index("--merged-at") + 1], ">=2026-11-28")
        self.assertFalse(os.path.exists(self.db))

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
                   "prs": {"a/x#2": pr(2, "full", 10, 20)}})
        p = self.ledger("mark", "2", "--path", "fast", "--agent", "claude", "--repo", "a/x")
        self.assertEqual(p.returncode, 0, p.stderr)
        calls = self.calls()
        created = [c[2] for c in calls if c[:2] == ["label", "create"]]
        self.assertEqual(created, ["path:fast"])
        edit = [c for c in calls if c[:2] == ["pr", "edit"]][0]
        self.assertEqual(edit[edit.index("--add-label") + 1], "path:fast,agent:claude")
        self.assertEqual(edit[edit.index("--remove-label") + 1], "path:full")


if __name__ == "__main__":
    unittest.main()
