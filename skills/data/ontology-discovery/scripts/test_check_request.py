"""A real discovery request through the specialist's entry and through the coordinator: check the request, then
trace a claim to the pinned document.

Run: uv run --no-project --python=">=3.11" python -m unittest test_check_request
"""
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
COORDINATOR = HERE.parent.parent / "ontology-engineering" / "scripts" / "route.py"
POLICY = b"# Credit policy\n\nA loan above one million dollars needs two approvals.\n"


def sha(data):
    return hashlib.sha256(data).hexdigest()


class NewWork(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        (self.dir / "evidence").mkdir()
        (self.dir / "evidence" / "policy.md").write_bytes(POLICY)
        (self.dir / "sources.toml").write_text(
            "sources = 'ontology-sources/1'\n\n[[source]]\nid = 'S1'\npath = 'evidence/policy.md'\n"
            f"sha256 = '{sha(POLICY)}'\nversion = 'issue 4'\ntitle = 'Credit policy'\nkind = 'original'\n"
            "access = 'permitted'\n", encoding="utf-8", newline="\n")
        (self.dir / "claim.toml").write_text(
            "claim = 'ontology-claim/1'\nid = 'C1'\nstatement = 'Large loans need two approvals.'\n"
            "disposition = 'open'\n\n[[basis]]\nsource = 'S1'\nlines = [3, 3]\n"
            "quote = 'A loan above one million dollars needs two approvals.'\n", encoding="utf-8", newline="\n")
        (self.dir / "authority.toml").write_text(
            "authority = 'ontology-authority/1'\n\n[[holder]]\nwho = 'steward'\n"
            "may_grant = ['read', 'extract', 'draft', 'test', 'approve']\n", encoding="utf-8", newline="\n")
        self.tools(companion=False)

    def tools(self, companion):
        text = "tools = 'ontology-tools/1'\n\n[[skill]]\nname = 'ontology-discovery'\nversion = 'this checkout'\n"
        if companion:
            text += "\n[[companion]]\nname = 'grill-with-docs'\nversion = 'pinned revision'\n"
        (self.dir / "tools.toml").write_text(text, encoding="utf-8", newline="\n")

    def write_request(self, kind="new-work", actions=None, grants=("read", "extract", "draft"), interview=False):
        lines = ["request = 'ontology-request/1'", "id = 'REQ-9'", f"kind = '{kind}'", "caller = 'analyst'",
                 "owner = 'steward'", "purpose = 'Propose the approval rule from the credit policy'",
                 "scope = ['evidence/policy.md']"]
        if actions:
            lines.append("actions = [" + ", ".join(f"'{a}'" for a in actions) + "]")
        lines += ["", "[[target]]", "path = 'evidence/policy.md'", f"sha256 = '{sha(POLICY)}'"]
        for g in grants:
            lines += ["", "[[grant]]", f"action = '{g}'", "granted_by = 'steward'"]
        if interview:
            lines += ["", "[interview]", "wanted = true", "decisions_span_sessions = false",
                      "decisions_have_dependencies = false"]
        (self.dir / "request.toml").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")

    def route(self, script):
        result = subprocess.run([sys.executable, str(script), "request.toml", "--authority", "authority.toml",
                                 "--tools", "tools.toml", "--json"], cwd=self.dir, capture_output=True, text=True,
                                env={"PATH": "/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1"}, encoding="utf-8")
        return result.returncode, json.loads(result.stdout) if result.returncode != 2 else result.stderr

    def snapshot(self):
        return {p.relative_to(self.dir).as_posix(): p.read_bytes() for p in sorted(self.dir.rglob("*")) if p.is_file()}

    def test_new_work_routes_to_discovery_and_traces_a_claim_without_changing_its_evidence(self):
        self.write_request()
        before = self.snapshot()
        code, route = self.route(HERE / "check_request.py")
        self.assertEqual(code, 0, route)
        self.assertEqual(route["entry"]["skill"], "ontology-discovery")
        self.assertEqual(route["allowed"], ["draft", "extract", "read"])
        self.assertEqual(self.route(COORDINATOR), (code, route))   # the coordinator gives the same route
        (self.dir / "out").mkdir()
        result = subprocess.run([sys.executable, str(HERE / "trace_claim.py"), "--sources", "sources.toml",
                                 "--claim", "claim.toml", "--report", "out/packet.json"],
                                cwd=self.dir, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        packet = json.loads((self.dir / "out" / "packet.json").read_text(encoding="utf-8"))
        self.assertEqual((packet["claim"]["status"], packet["basis"][0]["status"]), ("proposed", "verified"))
        after = {k: v for k, v in self.snapshot().items() if not k.startswith("out/")}
        self.assertEqual(after, before)   # no evidence edit and no approval: only the packet is new

    def test_new_work_that_asks_to_approve_stops_before_any_trace(self):
        self.write_request(actions=["read", "extract", "draft", "approve"],
                           grants=("read", "extract", "draft", "approve"))
        code, route = self.route(HERE / "check_request.py")
        self.assertEqual(code, 1, route)
        self.assertEqual(route["allowed"], [])
        self.assertIn("new work never allows approve", route["stops"])
        self.assertEqual(self.route(COORDINATOR), (code, route))

    def test_the_specialist_sends_a_review_back_to_the_coordinator(self):
        self.write_request(kind="review", grants=("read", "test"))
        code, route = self.route(HERE / "check_request.py")
        self.assertEqual(code, 1, route)
        self.assertTrue(any("route.py" in stop for stop in route["stops"]), route["stops"])

    def test_an_interview_offers_grill_with_docs_and_falls_back_to_a_manual_record(self):
        self.write_request(interview=True)
        code, route = self.route(HERE / "check_request.py")
        self.assertEqual(code, 0, route)
        self.assertEqual((route["interview"]["companion"], route["interview"]["available"]), ("grill-with-docs", False))
        self.assertIn("not installed", route["interview"]["limitation"])
        self.assertEqual(route["allowed"], ["draft", "extract", "read"])   # the missing companion stops nothing
        self.tools(companion=True)
        code, offered = self.route(HERE / "check_request.py")
        self.assertEqual((code, offered["interview"]["available"]), (0, True))
        self.assertEqual(offered["allowed"], route["allowed"])   # the companion adds no action
        self.assertIn("explicit yes", offered["interview"]["consent"])


if __name__ == "__main__":
    unittest.main()
