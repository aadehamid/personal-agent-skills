"""Tests of claim_index.py through its command line, on reports that trace_claim.py wrote. They need Python 3.11 or later
and nothing else."""
import json
import subprocess
import sys
import unittest

import claim_index
from test_trace_claim import HERE, POLICY, Project, basis


class Index(unittest.TestCase):
    def setUp(self):
        self.p = Project(self)
        self.p.source("S1", "policy.md", POLICY, title="Loans | *the* rule")
        self.p.source("S2", "copy.md", POLICY, kind="compiled", compiled_from="S1", method="by hand")
        self.p.source("R1", "closed.md", "Nobody outside the board may read this line.\n", access="restricted")
        self.packets = self.p.dir / "packets.json"

    def add(self, cid, *passages, **extra):
        made = self.p.claim(passages or [basis()], **extra)
        self.p.file(f"claims/{cid}.toml", made.read_text(encoding="utf-8").replace('id = "C1"', f'id = "{cid}"'))

    def trace(self):
        self.packets.unlink(missing_ok=True)
        subprocess.run([sys.executable, str(HERE / "trace_claim.py"), "--sources", str(self.p.write_sources()), "--claims",
                        str(self.p.dir / "claims"), "--report", str(self.packets)], capture_output=True)

    def call(self, *args):
        r = subprocess.run([sys.executable, str(HERE / "claim_index.py"), "--packets", str(self.packets), *map(str, args)],
                           capture_output=True, text=True, encoding="utf-8")
        return r.returncode, r.stdout, r.stderr

    def test_the_index_says_what_the_claims_hold(self):
        closed = {"source": "R1", "lines": [1, 1], "quote": "Nobody outside the board"}
        self.add("C1", exception={"statement": "None.", "basis": [basis()]})
        self.add("C2", basis(source="S2"), closed, disposition="disputed", contrary=[{**basis(), "note": "It differs."}])
        self.add("C3", basis(quote="Three approvals."), disposition="rejected")
        self.trace()
        code, out, err = self.call()
        self.assertEqual((code, err), (0, ""))
        for line in ("3 claims. This index approves none of them.", "| open | 1 | C1 |", "| accepted-for-review | 0 | none |",
                     "| C1 | open | nobody | S1 | yes | 0 | 0 | 0 |", "| C2 | disputed | nobody | S2, S1 | no | 1 | 1 | 0 |",
                     "| C3 | rejected | nobody | S1 | no | 0 | 0 | 1 |",
                     r"| S1 | Loans \| \*the\* rule | S1 version 4 | C1, C3 | C2 | - |",
                     "| S2 (a copy of S1) | S2 title | S2 version 4 | C2 | none | - |"):
            self.assertIn(line, out.splitlines())
        self.assertNotIn("R1", out)

    def test_an_old_index_is_found_and_written_again(self):
        self.add("C1")
        self.trace()
        target = self.p.dir / "INDEX.md"
        self.assertEqual(self.call("--check", target)[0], 2)
        self.assertEqual(self.call("--write", target)[0], 0)
        self.assertEqual(self.call("--check", target)[0], 0)
        target.write_bytes(target.read_bytes().replace(b"\n", b"\r\n"))
        self.assertEqual(self.call("--check", target)[0], 0)
        self.add("C2")
        self.trace()
        before = target.read_bytes()
        self.assertEqual(self.call("--check", target)[0], 1)
        self.assertEqual(target.read_bytes(), before)
        self.assertEqual(self.call("--write", target)[0], 0)
        self.assertEqual(self.call("--check", target)[0], 0)

    def test_a_file_of_somebody_else_is_kept(self):
        self.add("C1")
        self.trace()
        notes = self.p.file("notes.md", "My notes.\n")
        code, out, err = self.call("--write", notes)
        self.assertEqual((code, out), (2, ""))
        self.assertIn("nothing is replaced", err)
        self.assertEqual(notes.read_text(encoding="utf-8"), "My notes.\n")

    def test_marks_and_pages(self):
        self.add("C1")
        self.trace()
        report = json.loads(self.packets.read_text(encoding="utf-8"))
        one = report["claims"][0]
        one["claim"]["mark"] = {"by": "R. Lee", "date": "2026-12-27", "current": False}
        one["basis"] = [{**one["basis"][0], "locator": {**one["basis"][0]["locator"], "places": [f"page {n}"]}} for n in (9, 2, 3, 4)]
        self.packets.write_text(json.dumps(report), encoding="utf-8")
        out = self.call()[1]
        self.assertIn("| R. Lee, 2026-12-27 (out of date) |", out)
        self.assertIn("| pages 2-4, 9 |", out)

    def test_another_file_is_refused(self):
        for text in ("{}", "[]", "no", '{"report": "ontology-traces/1", "claims": [{}]}', '{"report": "ontology-trace/1"}'):
            self.packets.write_text(text, encoding="utf-8")
            code, out, err = self.call()
            self.assertEqual((code, out), (2, ""), text)
            self.assertIn("not one that trace_claim.py writes", err)

    def test_spans(self):
        self.assertEqual(claim_index.spans({7, 1, 2, 3, 9, 10}), "1-3, 7, 9-10")


if __name__ == "__main__":
    unittest.main()
