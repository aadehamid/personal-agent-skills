"""A real read-only review through the specialist's entry: check the request, then check the answer.

Run: uv run --no-project --python=">=3.11" --with rdflib python -m unittest test_check_request
"""
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
XSD_INTEGER = "<http://www.w3.org/2001/XMLSchema#integer>"


def sha(data):
    return hashlib.sha256(data).hexdigest()


class ReadOnlyReview(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        (self.dir / "release").mkdir()
        (self.dir / "queries").mkdir()
        self.candidate = self.dir / "release" / "loans.ttl"
        self.candidate.write_bytes(b"<urn:ex:loan1> <urn:ex:threshold> 10 .\n")
        (self.dir / "queries" / "cq1.rq").write_text(
            "SELECT ?value WHERE { <urn:ex:loan1> <urn:ex:threshold> ?value }\n", encoding="utf-8", newline="\n")
        (self.dir / "cq1.toml").write_text(
            "contract = 'exact-answer/1'\nquestion = 'CQ1'\nquery = 'queries/cq1.rq'\nvariable = 'value'\n"
            f"expected = '\"10\"^^{XSD_INTEGER}'\nmultiplicity = 'exactly-one'\ncomparison = 'rdf-term'\n"
            "graph_scope = 'default'\ninference = 'none'\nbasis = 'The loan policy, clause 4, agreed before the run.'\n", encoding="utf-8", newline="\n")
        (self.dir / "authority.toml").write_text(
            "authority = 'ontology-authority/1'\n\n[[holder]]\nwho = 'steward'\n"
            "may_grant = ['read', 'test', 'draft', 'release', 'deploy']\n", encoding="utf-8", newline="\n")
        (self.dir / "tools.toml").write_text(
            "tools = 'ontology-tools/1'\n\n[[skill]]\nname = 'ontology-validation'\nversion = 'this checkout'\n", encoding="utf-8", newline="\n")

    def write_request(self, kind="review", actions=None, grants=("read", "test")):
        lines = ["request = 'ontology-request/1'", "id = 'REQ-7'", f"kind = '{kind}'", "caller = 'reviewer'",
                 "owner = 'steward'", "purpose = 'Check that the loans release answers CQ1 exactly'",
                 "scope = ['release/loans.ttl']"]
        if actions:
            lines.append("actions = [" + ", ".join(f"'{a}'" for a in actions) + "]")
        lines += ["", "[[target]]", "path = 'release/loans.ttl'", f"sha256 = '{sha(self.candidate.read_bytes())}'"]
        for g in grants:
            lines += ["", "[[grant]]", f"action = '{g}'", "granted_by = 'steward'"]
        (self.dir / "request.toml").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")

    def check_request(self):
        result = subprocess.run([sys.executable, str(HERE / "check_request.py"), "request.toml", "--authority",
                                 "authority.toml", "--tools", "tools.toml", "--json"],
                                cwd=self.dir, capture_output=True, text=True, encoding="utf-8")
        return result.returncode, json.loads(result.stdout) if result.returncode != 2 else result.stderr

    def snapshot(self):
        return {str(p.relative_to(self.dir)): p.read_bytes() for p in sorted(self.dir.rglob("*")) if p.is_file()}

    def test_a_routed_review_checks_the_pinned_candidate_and_changes_nothing(self):
        self.write_request()
        before = self.snapshot()
        code, route = self.check_request()
        self.assertEqual(code, 0, route)
        self.assertEqual(route["entry"]["skill"], "ontology-validation")
        self.assertEqual(route["allowed"], ["read", "test"])
        pinned = {t["path"]: t["sha256"] for t in route["targets"]}
        self.assertEqual(pinned["release/loans.ttl"], sha(self.candidate.read_bytes()))
        report = Path(tempfile.mkdtemp(dir=self.tmp.name, prefix="out-")) / "report.json"
        result = subprocess.run([sys.executable, str(HERE / "check_answer.py"), "--contract", "cq1.toml",
                                 "--report", str(report), "release/loans.ttl"],
                                cwd=self.dir, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(json.loads(report.read_text(encoding="utf-8"))["results"][0]["status"], "pass")
        after = {k: v for k, v in self.snapshot().items() if not k.startswith("out-")}
        self.assertEqual(after, before)   # no candidate edit, no release, no deployment: only the report is new

    def test_a_review_that_asks_to_release_or_deploy_stops_before_any_check(self):
        for action in ("draft", "release", "deploy"):
            with self.subTest(action):
                self.write_request(actions=["read", "test", action], grants=("read", "test", action))
                code, route = self.check_request()
                self.assertEqual(code, 1, route)
                self.assertEqual(route["allowed"], [])
                self.assertIn(f"a review never allows {action}", route["stops"])

    def test_the_specialist_sends_a_change_back_to_the_coordinator(self):
        self.write_request(kind="change", grants=("read", "draft", "test"))
        code, route = self.check_request()
        self.assertEqual(code, 1, route)
        self.assertTrue(any("route.py" in stop for stop in route["stops"]), route["stops"])


if __name__ == "__main__":
    unittest.main()
