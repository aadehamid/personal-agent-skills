"""Tests for check_identity_table.py: the template passes, and each failure is found alone.

    uv run --no-project --python=">=3.11" python -m unittest test_identity_table
"""
import contextlib
import csv
import io
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

import check_identity_table as tool

HERE = pathlib.Path(__file__).resolve().parent
TEMPLATE = HERE.parent / "templates" / "identity-table.csv"
BASE = "https://id.example.org/library/"
HEADER = "iri,kind,scheme,notation,slug_source,label,prior_label,rename_record,from,note"   # what projects have in their files


def row(**changes):
    values = {"iri": BASE + "Loan", "kind": "class", "slug_source": "minted 2026-10-22 from the label", "label": "Loan", **changes}
    return [values.get(name, "") for name in tool.COLUMNS]


CODE = {"iri": BASE + "overdue", "kind": "code value", "scheme": BASE + "loan-state", "notation": "LS-2", "label": "Overdue"}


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

    def command(self, *args):
        return subprocess.run([sys.executable, str(HERE / "check_identity_table.py"), *map(str, args)], capture_output=True, timeout=30,
                              env={**os.environ, "PYTHONIOENCODING": "ascii"})

    def test_the_template_passes(self):
        code, out, _ = self.run_tool(TEMPLATE, "--base", BASE, *self.glossary("T001", "T002", "T003", "T004", "T005"))
        self.assertEqual((code, out), (0, "identity table passes: 2 concept, 1 class, 1 property, 1 code value, 1 left out\n"))

    def test_each_failure_is_found_alone(self):
        for name, fragment, *rows in (
                ("kind", "'thing' is no kind", row(kind="thing")), ("kind", "no kind", row(kind="")),
                ("kind", "needs the IRI of its scheme", row(**{**CODE, "scheme": ""})),
                *(("kind", "names no scheme", row(kind=kind, scheme=BASE + "loan-state")) for kind in (
                    "class", "property", "metadata property", "reference individual")),
                ("kind", "names no scheme", row(kind="left out", iri="", note="x", scheme=BASE + "loan-state")),
                ("iri", "no IRI", row(iri="")), ("iri", "start with the base", row(iri="https://other.example/Loan")),
                ("iri", "nothing after the base", row(iri=BASE)),
                *(("iri", "well-formed", row(iri=iri)) for iri in (
                    "lib:Loan", BASE + "a loan", BASE + "a%2", BASE + "loan#one#two", BASE + "loan[1]", BASE + "loan\ue000", BASE + "a<b")),
                ("iri", "the scheme", row(**{**CODE, "scheme": "https://other.example/x"})),
                ("iri", "left out has no IRI", row(kind="left out", note="not in scope")),
                ("repeated", "stands in line 2 too", row(), row(label="Loan again")),
                ("repeated", "the notation LS-2", row(**CODE), row(**{**CODE, "iri": BASE + "lost"})),
                ("repeated", "the notation C", row(notation="C"), row(iri=BASE + "Copy", notation="C")),
                *(("version", "looks like", row(iri=BASE + part)) for part in (
                    "v2/Loan", "1.2.0/Loan", "1.0.0-rc.1/Loan", "Loan?v=v2", "Loan-v2", "Loan/2026-01", "Loan-2026-01-31", "V2", "loan-1.2.0",
                    "loan-v1.2.0-rc.1")),
                ("version", "looks like", row(iri=BASE + "v2", notation="V2")),
                ("version", "the scheme", row(**{**CODE, "iri": BASE + "model-v2", "scheme": BASE + "states-v2", "note": "Not a version: a name"})),
                ("version", "library/model-v2", row(**{**CODE, "iri": BASE + "model-v2", "scheme": BASE + "states-v2",
                                                       "note": "Scheme not a version: a name"})),
                ("kind", "line 3: a concept without a scheme, and the one in line 2", row(kind="concept", scheme=BASE + "s", notation="C1"),
                 row(kind="concept", iri=BASE + "b", notation="C1")),
                ("version", "the scheme", row(**{**CODE, "scheme": BASE + "loan-state-v2"})),
                *(("slug", "slug_source must be", row(slug_source=text)) for text in (
                    "", "from the label", "minted from the label", "minted 2026-01-31", "source ID",
                    "source ID ; note", "source ID V2;", "source ID V2 ; note", "source ID V2;note", "source ID  V2")),
                ("version", "looks like", row(iri=BASE + "v2", notation="V20", slug_source="source ID V2")),
                ("version", "looks like", row(iri=BASE + "v2", notation="V2", slug_source="source ID V2 East")),
                ("version", "looks like", row(iri=BASE + "v2/loan", notation="V2 Loan", slug_source="source ID V2 Loan")),
                ("slug", "is no day", row(slug_source="minted 2026-02-30 from the label")),
                ("label", "no label", row(label="")), ("label", "a rename needs both", row(prior_label="Lending")),
                ("label", "a rename needs both", row(rename_record="D-4")),
                ("left-out", "no reason", row(kind="left out", iri="")),
                ("left-out", "'T1' is left out in line 3 and a node in line 2", row(**{"from": "T1"}),
                 row(kind="left out", iri="", note="x", **{"from": "T1"})),
                ("columns", "9 cells", row()[:9]), ("columns", "3 cells", row(), ["a", "", ""]), ("columns", "no row"),
                ("columns", "an empty row", row(), [""] * 10), ("columns", "an empty row", row(), [], row(iri=BASE + "Copy")), ("columns", "the cell iri", row(iri=BASE + "Loan\n")),
                ("columns", "the cell label", row(label=" Loan")), ("columns", "the cell kind", row(kind="bad\nFAIL iri: invented"))):
            with self.subTest(fragment, rows=str(rows)[:120]):
                found = self.fails(*rows)
                self.assertEqual(len(found), 1, found)
                self.assertTrue(found[0].startswith(f"{name}: ") and fragment in found[0], found)

    def test_what_is_no_failure(self):
        for name, rows in (
                ("one notation in two lists", [row(**CODE), row(**{**CODE, "iri": BASE + "lost", "scheme": BASE + "copy-state"})]),
                ("one notation in two schemes of concepts", [
                    row(kind="concept", iri=BASE + part, scheme=BASE + part + "-scheme", notation="C1") for part in ("a", "b")]),
                ("one label for an activity and a class", [row(**{"from": "T1"}), row(iri=BASE + "loan", kind="concept", **{"from": "T1"})]),
                ("a local ID that looks like a version", [row(iri=BASE + "10.2.1", notation="10.2.1", slug_source="source ID 10.2.1; of the process list")]),
                *(("a local ID before a slash or a fragment", [row(iri=BASE + "1.2.3" + end, notation="1.2.3", slug_source="source ID 1.2.3")])
                  for end in ("/", "#record")),
                ("a local ID in another case", [row(iri=BASE + "v2", notation="V2", slug_source="source ID V2")]),
                ("a local ID with numbers", [row(iri=BASE + "a.1.2", notation="A.1.2", slug_source="source ID A.1.2"),
                                                 row(iri=BASE + "lnd-1.2", notation="LND 1.2", slug_source="source ID LND 1.2; of the list")]),
                ("a source ID with a note after a semicolon", [row(iri=BASE + "v2", notation="V2", slug_source="source ID V2; East; list 1")]),
                ("a single-character source ID with a note", [row(iri=BASE + "a", notation="A", slug_source="source ID A; list 1")]),
                ("a name that a person looked at", [row(iri=BASE + "model-v2", note="Not a version: the product is called V2")]),
                ("a scheme that a person looked at", [row(**{**CODE, "scheme": BASE + "states-v2", "note": "scheme not a version: a name"})]),
                ("a source ID beside a minted notation", [row(**{**CODE, "slug_source": "source ID OD"})]),
                ("a rename", [row(prior_label="Lending", rename_record="D-4")]),
                ("a letter outside ASCII", [row(iri=BASE + "prêt", label="Prêt")]),
                ("a long IRI", [row(iri=BASE + "a" * 5000)])):
            with self.subTest(name):
                self.assertEqual(self.fails(*rows), [])

    def test_the_base(self):
        for base, good in (("https://id.example.org#", True), ("https://id.example.org/library#", True), ("http://id.example.org/", True),
                           ("https://id.example.org:8080/x/", True), ("https://id.example.org:/", True), ("https://id.example.org:bad/", False), ("https:///", False), ("https://[v1.a]/library/", True),
                           ("https://id.example.org/library/term-", True), ("https://[2001:db8::1]/library/", True), ("https://[:::]/", False), ("https://id!example.org/", True), ("HTTPS://id.example.org/x/", True),
                           ("https://id.example.org/v2/", True), ("urn:x:", False), ("", False)):
            with self.subTest(base):
                code, out, err = self.run_tool(self.table(row(iri=base + "Loan")), "--base", base)
                self.assertEqual((code, "Traceback" in err), (0 if good else 2, False), out + err)

    def test_a_base_that_is_only_a_host(self):
        for iri, code in (("https://id.example.org/Loan", 0), ("https://id.example.org#Loan", 0), ("https://id.example.org.other.example/Loan", 1),
                          ("https://id.example.org", 1)):
            with self.subTest(iri):
                self.assertEqual(self.run_tool(self.table(row(iri=iri)), "--base", "https://id.example.org")[0], code)

    def test_a_large_glossary_is_read(self):
        more = self.glossary("T1")
        with open(more[1], "a", encoding="utf-8") as f:
            f.write("# " + "x" * (1 << 20) + "\n")
        self.assertEqual(self.fails(row(**{"from": "T1"}), more=more), [])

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
        (self.dir / "quote.csv").write_text(",".join(tool.COLUMNS) + '\n"a"b\n', encoding="utf-8")
        head = "glossary = 'ontology-glossary/1'\n"
        damaged = {"entry": "entry = 1\n", "digits": head + "x = " + "9" * 5000 + "\n", "deep": head + ".".join("a" * 3000) + " = 1\n",
                   "twice": head + "[[entry]]\nid = 'T1'\n" * 2, "version": "[[entry]]\nid = 'T1'\n", "returns": head.replace("\n", "\r\r\n") + "[[entry]]\nid = 'T1'\n", "space": head + "[[entry]]\nid = 'T 1'\n",
                   "dot": head + "[[entry]]\nid = 'T.1'\n", "case": head + "[[entry]]\nid = 'T1'\n[[entry]]\nid = 't1'\n",
                   "escape": head + '[[entry]]\nid = "T1\\u001b[2J"\n'}
        for name, text in damaged.items():
            (self.dir / f"{name}.toml").write_bytes(text.encode())
        for args in ([self.dir / "none.csv", "--base", BASE], [self.dir / "bytes.csv", "--base", BASE], [self.dir / "quote.csv", "--base", BASE],
                     [self.dir, "--base", BASE], ["a\0b", "--base", BASE], [good], [good, "--base", BASE, "--gloss", "x"],
                     *([good, "--base", BASE, "--glossary", path] for path in ("", self.dir / "none.toml", *(
                         self.dir / f"{name}.toml" for name in damaged)))):
            with self.subTest(str(args[-1])[-20:]):
                code, out, err = self.run_tool(*args)
                self.assertEqual((code, out, "Traceback" in err), (2, "", False))

    @unittest.skipUnless(hasattr(os, "mkfifo"), "this system has no named pipes")
    def test_a_named_pipe_does_not_hang(self):
        os.mkfifo(self.dir / "pipe")
        self.assertEqual(self.command(self.dir / "pipe", "--base", BASE).returncode, 2)

    def test_the_header_is_the_one_that_projects_have(self):
        self.assertEqual(",".join(tool.COLUMNS), HEADER)
        self.assertEqual(TEMPLATE.read_text(encoding="utf-8").splitlines()[0], HEADER)
        path = self.dir / "late.csv"
        path.write_text("\n" + HEADER + "\n" + ",".join(row()) + "\n", encoding="utf-8")
        self.assertIn("the first line must be", self.run_tool(path, "--base", BASE)[1])

    def test_a_table_with_very_many_failures_stops(self):
        path = self.dir / "many.csv"
        path.write_text(HEADER + "\n" + "x\n" * 5000, encoding="utf-8")
        code, out, err = self.run_tool(path, "--base", BASE)
        self.assertEqual((code, len(out.splitlines()), err), (1, 1000, "more than 1000 failures\n"))
        path.write_text(HEADER + "\n" + "x\n" * (tool.LINES - 1) + "x", encoding="utf-8")
        self.assertEqual(self.run_tool(path, "--base", BASE)[0], 2)
        path.write_bytes((HEADER + "\n" + "x\n" * (tool.LINES // 2) + "x\r" * (tool.LINES // 2)).encode())
        self.assertEqual(self.run_tool(path, "--base", BASE)[0], 2)
        path.write_text(HEADER + '\n"' + "\n" * (tool.LINES + 1) + '"\n', encoding="utf-8")
        self.assertEqual(self.run_tool(path, "--base", BASE)[0], 2)
        out = self.run_tool(self.table(row(**{"from": "X " * 5000 + "X"})), "--base", BASE, *self.glossary("T1"))[1].splitlines()
        self.assertEqual(len(out), 1000)

    def test_a_table_that_excel_saved_is_read(self):
        path = self.dir / "excel.csv"
        path.write_bytes(b"\xef\xbb\xbf" + "\r\n".join(",".join(r) for r in (tool.COLUMNS, row())).encode() + b"\r\n")
        self.assertEqual(self.run_tool(path, "--base", BASE)[0], 0)

    def test_the_command_line_gives_the_same_bytes_everywhere(self):
        r = self.command(self.table(row(label="Prêt", prior_label="x"), row(iri=BASE + "b", kind="prêt")), "--base", BASE)
        self.assertEqual((r.returncode, r.stdout.decode("utf-8"), r.stderr), (1, (
            "FAIL label: line 2: a rename needs both the prior label and its record\n"
            "FAIL kind: line 3: 'prêt' is no kind; use one of: concept, class, property, metadata property, code value, "
            "reference individual, left out\n"), b"2 failure(s)\n"))
        self.assertIn("NOTE the base", self.run_tool(self.table(row(iri="https://v2.example.org/Loan")), "--base", "https://v2.example.org/")[1])
        base = "https://id.example.org/v2/"
        r = self.command(self.table(row(iri=base + "Loan")), "--base", base)
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, (
            b"NOTE the base looks like it holds a version or a date; the owner decides on the base\nidentity table passes: 1 class\n"), b""))


if __name__ == "__main__":
    unittest.main()
