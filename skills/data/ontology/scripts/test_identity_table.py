"""Tests for check_identity_table.py: the template passes, and each failure is found alone.

    uv run --no-project --python=">=3.11" python -m unittest test_identity_table
"""
import contextlib
import csv
import io
import pathlib
import tempfile
import unittest

import check_identity_table as tool

HERE = pathlib.Path(__file__).resolve().parent
TEMPLATE = HERE.parent / "templates" / "identity-table.csv"
BASE = "https://id.example.org/library/"


def row(**changes):
    values = {"iri": BASE + "Loan", "kind": "class", "slug_source": "minted 2026-10-22 from the label", "label": "Loan", **changes}
    return [values.get(name, "") for name in tool.COLUMNS]


CODE = {"iri": BASE + "overdue", "kind": "code value", "list": BASE + "loan-state", "notation": "LS-2", "label": "Overdue"}


class IdentityTable(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = pathlib.Path(folder.name)

    def run_tool(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = tool.main([str(a) for a in args])
            except SystemExit as exc:
                code = exc.code
        return code, out.getvalue(), err.getvalue()

    def table(self, *rows, header=tool.COLUMNS):
        path = self.dir / "table.csv"
        with open(path, "w", encoding="utf-8", newline="") as f:
            csv.writer(f).writerows([header, *rows])
        return path

    def fails(self, *rows, more=(), **kw):
        code, out, err = self.run_tool(self.table(*rows, **kw), "--base", BASE, *more)
        self.assertIn(code, (0, 1), err)
        found = [line.removeprefix("FAIL ") for line in out.splitlines() if line.startswith("FAIL ")]
        self.assertEqual(code, 1 if found else 0)
        return found

    def glossary(self, *ids):
        path = self.dir / "glossary.toml"
        path.write_text("glossary = 'ontology-glossary/1'\n" + "".join(f"[[entry]]\nid = '{i}'\n" for i in ids), encoding="utf-8")
        return "--glossary", path

    def test_the_template_passes(self):
        code, out, _ = self.run_tool(TEMPLATE, "--base", BASE, *self.glossary("T001", "T002", "T003", "T004", "T005"))
        self.assertEqual((code, out), (0, "identity table passes: 2 concept, 1 class, 1 property, 1 code value, 1 left out\n"))

    def test_each_failure_is_found_alone(self):
        for name, fragment, *rows in (
                ("kind", "'thing' is no kind", row(kind="thing")), ("kind", "no kind", row(kind="")),
                ("kind", "needs the IRI of its list", row(**{**CODE, "list": ""})),
                ("kind", "names no list", row(list=BASE + "loan-state")),
                ("iri", "no IRI", row(iri="")), ("iri", "not below the base", row(iri="https://other.example/Loan")),
                ("iri", "not below the base", row(iri="lib:Loan")), ("iri", "nothing after the base", row(iri=BASE)),
                ("iri", "a character", row(iri=BASE + "a loan")), ("iri", "a character", row(iri=BASE + "a%2")),
                ("iri", "longer than", row(iri=BASE + "1." * 60000)),
                ("iri", "the list", row(**{**CODE, "list": "https://other.example/x"})),
                ("iri", "left out has no IRI", row(kind="left out", note="not in scope")),
                ("repeated", "stands in line 2 too", row(), row(label="Loan again")),
                ("repeated", "the notation LS-2", row(**CODE), row(**{**CODE, "iri": BASE + "lost"})),
                ("repeated", "the notation C", row(notation="C"), row(iri=BASE + "Copy", notation="C")),
                *(("version", "a version or a date", row(iri=BASE + part)) for part in (
                    "v2/Loan", "1.2.0/Loan", "Loan-v2", "Loan/2026-01", "Loan-2026-01-31", "V2")),
                ("version", "the list", row(**{**CODE, "list": BASE + "loan-state-v2"})),
                ("slug", "where the slug came from", row(slug_source="")),
                ("slug", "needs its day", row(slug_source="minted from the label")),
                ("slug", "needs its day", row(slug_source="minted 2026-02-30 from the label")),
                ("label", "no label", row(label="")), ("label", "a rename needs both", row(prior_label="Lending")),
                ("label", "a rename needs both", row(rename_record="D-4")),
                ("left-out", "no reason", row(kind="left out", iri="")),
                ("columns", "9 cells", row()[:9]), ("columns", "no row")):
            with self.subTest(fragment, rows=str(rows)[:120]):
                found = self.fails(*rows)
                self.assertEqual(len(found), 1, found)
                self.assertTrue(found[0].startswith(f"{name}: ") and fragment in found[0], found)

    def test_what_is_no_failure(self):
        for name, rows in (
                ("one notation in two lists", [row(**CODE), row(**{**CODE, "iri": BASE + "lost", "list": BASE + "copy-state"})]),
                ("two names that differ in case", [row(), row(iri=BASE + "loan", kind="concept")]),
                ("a local ID that looks like a version", [row(iri=BASE + "10.2.1", notation="10.2.1", slug_source="process code 10.2.1")]),
                ("a local ID with numbers", [row(iri=BASE + "LND-1-2", notation="LND 1.2", slug_source="LND 1.2")]),
                ("a rename", [row(prior_label="Lending", rename_record="D-4")]),
                ("a letter outside ASCII", [row(iri=BASE + "prêt", label="Prêt")])):
            with self.subTest(name):
                self.assertEqual(self.fails(*rows), [])

    def test_the_header_is_exact(self):
        self.assertIn("the first line must be", self.fails(row(), header=tool.COLUMNS[::-1])[0])

    def test_a_glossary_and_the_table_cover_each_other(self):
        rows = [row(**{"from": "T1 T2"}), row(iri=BASE + "lending", kind="concept", **{"from": "T1"}),
                row(kind="left out", iri="", slug_source="", note="not in scope", **{"from": "T3"})]
        self.assertEqual(self.fails(*rows, more=self.glossary("T1", "T2", "T3")), [])
        self.assertEqual(self.fails(*rows, more=self.glossary("T1", "T2", "T3", "T4")), ["glossary: the entry 'T4' has no row"])
        self.assertEqual(self.fails(*rows, more=self.glossary("T1", "T2")), ["glossary: line 4: 'T3' is no entry of the glossary"])

    def test_what_cannot_be_read_exits_2(self):
        good = self.table(row())
        (self.dir / "bytes.csv").write_bytes(b"\xff\xfe\x00")
        (self.dir / "bad.toml").write_text("entry = 1\n", encoding="utf-8")
        for args in ([self.dir / "none.csv", "--base", BASE], [self.dir / "bytes.csv", "--base", BASE], [good],
                     [good, "--base", "https://id.example.org/library"], [good, "--base", "urn:x:"], [good, "--base", BASE + "v2/"],
                     [good, "--base", BASE, "--glossary", self.dir / "bad.toml"], [good, "--base", BASE, "--gloss", "x"],
                     [good, "--base", BASE, "--glossary", self.dir / "none.toml"]):
            with self.subTest(str(args[1:])):
                code, out, err = self.run_tool(*args)
                self.assertEqual((code, out, "Traceback" in err), (2, "", False))

    def test_a_table_that_excel_saved_is_read(self):
        path = self.dir / "excel.csv"
        path.write_bytes(b"\xef\xbb\xbf" + "\r\n".join(",".join(r) for r in (tool.COLUMNS, row())).encode() + b"\r\n")
        self.assertEqual(self.run_tool(path, "--base", BASE)[0], 0)


if __name__ == "__main__":
    unittest.main()
