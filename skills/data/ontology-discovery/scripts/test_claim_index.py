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
        for line in ("3 claims. This index approves none of them.", "| open | 1 | C1 |", "| accepted-for-review | 0 | - |",
                     "| C1 | open | - | S1 | yes | 0 | 0 | 0 |", "| C2 | disputed | - | S2, S1 | no | 1 | 1 | 1 |",
                     "| C3 | rejected | - | S1 | no | 0 | 1 | 0 |",
                     r"| S1 | Loans \| \*the\* rule | S1 version 4 | C1, C2, C3 | C2 | - |",
                     "| S2 (a copy of S1) | S2 title | S2 version 4 | C2 | - | - |"):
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
        for text in (claim_index.FIRST + "\nPrivate notes\n", self.call()[1].replace("# Claims\n", "# Claims\n\nMy note.\n"), ""):
            notes.write_text(text, encoding="utf-8")
            self.assertEqual(self.call("--write", notes)[0], 2)
            self.assertEqual(notes.read_text(encoding="utf-8"), text)
        before = sorted(self.p.dir.iterdir())
        for path in ("", self.p.dir / "missing" / "x.md", f"{self.p.dir}/missing/../notes.md"):
            # Windows drops "missing/.." and opens notes.md, which is no index. Other systems find no such folder.
            opened = sys.platform == "win32" and str(path).endswith("notes.md")
            self.assertEqual(self.call("--check", path)[0], 1 if opened else 2)
            self.assertEqual(self.call("--write", path)[:2], (2, ""))
        self.assertEqual(sorted(self.p.dir.iterdir()), before)

    def test_a_small_change_in_a_version_is_found(self):
        self.add("C1")
        seen = set()
        for version in ("v  2", "v 2", "v\u200b2", r"v\u200b2"):
            self.p.sources[0]["version"] = version
            self.trace()
            seen.add(self.call()[1])
        self.assertEqual(len(seen), 4)

    @unittest.skipIf(sys.platform == "win32", "Windows files have no such permissions")
    def test_an_index_keeps_its_permissions_and_a_link_stays(self):
        target = self.p.dir / "INDEX.md"
        self.add("C1")
        self.trace()
        self.call("--write", target)
        target.chmod(0o600)
        self.assertEqual(self.call("--write", target)[0], 0)
        self.assertEqual(target.stat().st_mode & 0o777, 0o600)
        link = self.p.dir / "alias.md"
        link.symlink_to(target.name)
        self.add("C2")
        self.trace()
        self.assertEqual(self.call("--write", link)[0], 0)
        self.assertTrue(link.is_symlink())
        self.assertEqual(self.call("--check", target)[0], 0)
        target.chmod(0o400)
        before = sorted(self.p.dir.iterdir())
        self.assertEqual(self.call("--write", target)[:2], (2, ""))
        self.assertEqual(sorted(self.p.dir.iterdir()), before)

    @unittest.skipIf(sys.platform == "win32", "Windows reads these paths in another way")
    def test_a_path_through_a_link_leads_where_the_system_says(self):
        d = self.p.dir
        self.add("C1")
        self.trace()
        for folder in ("real/sub", "real/out"):
            (d / folder).mkdir(parents=True)
        (d / "link").symlink_to("real/sub")
        (d / "alias.md").symlink_to("missing/../index.md")
        (d / "later.md").symlink_to("real/later.md")
        (d / "round.md").symlink_to("round.md")
        through = f"{d}/link/../out/index.md"
        for path in (d / "index.md", through, d / "later.md"):
            self.assertEqual(self.call("--write", path)[0], 0, path)
        self.assertTrue((d / "real/later.md").is_file() and (d / "later.md").is_symlink())
        self.add("C2")
        self.trace()
        before = (d / "index.md").read_bytes()
        for path in (d / "alias.md", d / "round.md"):
            self.assertEqual(self.call("--write", path)[:2], (2, ""))
        self.assertEqual((d / "index.md").read_bytes(), before)
        self.assertEqual(self.call("--write", through)[0], 0)
        self.assertEqual(self.call("--check", d / "real/out/index.md")[0], 0)
        self.assertEqual([p.name for p in (d / "real/out").iterdir()], ["index.md"])

    def test_an_id_keeps_its_characters(self):
        self.add("C-__ONE__")
        self.add("LO_C2")
        self.trace()
        out = self.call()[1]
        self.assertIn(r"C-\_\_ONE\_\_, LO_C2", out)

    def test_marks_and_pages(self):
        self.add("C1")
        self.trace()
        report = json.loads(self.packets.read_text(encoding="utf-8"))
        one = report["claims"][0]
        one["claim"]["mark"] = {"by": "R. Lee", "date": "2026-12-27", "current": False, "disposition": "rejected"}
        one["basis"] = [{**one["basis"][0], "locator": {**one["basis"][0]["locator"], "places": [n]}}
                        for n in ("page 9", "comment 1 on page 2", "pages 3, 4", "page header 7", "page 12, which holds invisible text")]
        self.packets.write_text(json.dumps(report), encoding="utf-8")
        out = self.call()[1]
        self.assertIn("| R. Lee, 2026-12-27 (out of date, as rejected) |", out)
        self.assertIn("| pages 2-4, 9, 12 |", out)

    def test_another_file_is_refused(self):
        for text in ("{}", "[]", "no", '{"report": "ontology-traces/1", "claims": [{}]}', '{"report": "ontology-trace/1"}'):
            self.packets.write_text(text, encoding="utf-8")
            code, out, err = self.call()
            self.assertEqual((code, out), (2, ""), text)
            self.assertIn("not one that trace_claim.py writes", err)

    def test_a_report_that_no_trace_wrote_is_refused(self):
        self.add("C1")
        self.trace()
        good = json.loads(self.packets.read_text(encoding="utf-8"))
        for change in (lambda r: r["claims"].clear(), lambda r: r["claims"].append(r["claims"][0]),
                       lambda r: r["claims"][0].update(basis=[]), lambda r: r["claims"][0].update(withheld=3),
                       lambda r: r["claims"][0]["claim"].update(id="C|D"), lambda r: r["claims"][0]["claim"].update(disposition="approved"),
                       lambda r: r["claims"][0]["basis"][0]["locator"].update(title="\ud800")):
            bad = json.loads(json.dumps(good))
            change(bad)
            self.packets.write_text(json.dumps(bad), encoding="utf-8")
            target = self.p.dir / "new.md"
            self.assertEqual(self.call("--write", target)[:2], (2, ""))
            self.assertFalse(target.exists())

    def test_spans(self):
        self.assertEqual(claim_index.spans({7, 1, 2, 3, 9, 10}), "1-3, 7, 9-10")


if __name__ == "__main__":
    unittest.main()
