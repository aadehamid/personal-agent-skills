"""Tests of read_around.py through its command line. They need Python 3.11 or later and nothing else."""
import subprocess
import sys
import unittest

import documents
from test_documents import para, run, table, word
from test_trace_claim import HERE, Project, basis

GUIDE = "\n".join(["# Orders", "", "Orders apply to stocked goods only.", "", "## Release", "", "Release needs a buyer.", "",
                   *[f"Filler {n}." for n in range(9, 25)], "A buyer releases an order.", *[f"After {n}." for n in range(26, 45)]]) + "\n"


class Around(unittest.TestCase):
    def setUp(self):
        self.p = Project(self)

    def read(self, *passages, claim=None, **extra):
        claim = claim or self.p.claim(passages, **extra)
        r = subprocess.run([sys.executable, str(HERE / "read_around.py"), "--sources", str(self.p.write_sources()),
                            "--claims", str(claim)], capture_output=True, text=True, encoding="utf-8")
        return r.returncode, r.stdout, r.stderr

    def cite(self, line, quote, source="S1", **extra):
        return {"source": source, "lines": [line, line], "quote": quote, **extra}

    def test_the_window_the_headings_and_the_section_start(self):
        self.p.source("S1", "guide.md", GUIDE)
        code, out, err = self.read(self.cite(25, "A buyer releases an order."), inference="It is one step.")
        self.assertEqual((code, err), (0, ""))
        lines = out.splitlines()
        self.assertEqual(lines[:4], ["CLAIM C1: A loan above one million dollars needs two approvals.", "inference: It is one step.", "",
                                     "basis 1: S1, lines 25-25, verified"])
        numbers = [int(line[4:9]) for line in lines[4:-1]]
        self.assertEqual(numbers, [1, 5, 7, *range(15, 41)])
        self.assertIn("  >    25  A buyer releases an order.", lines)

    def test_a_text_table_gives_its_headings_and_its_note(self):
        rows = "".join(f"| r{n} | {n} |\n" for n in range(40))
        self.p.source("S1", "t.md", "Intro.\n\n| Name | Days |\n| --- | --- |\n" + rows + "\nWorking days only.\n\nLater.\n")
        code, out, _ = self.read(self.cite(20, "| r15 | 15 |"))
        self.assertEqual(code, 0)
        self.assertIn("      3  | Name | Days |", out)
        self.assertIn("Working days only.", out)
        self.assertNotIn("Later.", out)
        self.assertNotIn("| r39 |", out)

    def test_a_word_table_gives_its_row_its_headings_and_its_note(self):
        rows = [["Name", "Days"]] + [[f"r{n}", str(n)] for n in range(30)]
        raw = word(para("Intro.") + table(rows) + para("Working days only.") + para("Later."))
        reading = documents.read(raw, "docx")
        self.p.source("S1", "t.docx", raw, format="docx", reading=reading.digest())
        n = reading.lines.index("r20") + 1
        code, out, err = self.read(self.cite(n, "r20"))
        self.assertEqual((code, err), (0, ""))
        for text in ("Name", "Days", "Working days only.", "[table 1, row 1, column 1]"):
            self.assertIn(text, out)
        self.assertNotIn("r2\n", out)

    def test_a_restricted_line_takes_the_numbers_away_and_is_not_named(self):
        self.p.source("S1", "guide.md", GUIDE.replace("After 30.", "The margin is nine."), restricted_lines=[[30, 30]])
        code, out, _ = self.read(self.cite(25, "A buyer releases an order."), self.cite(3, "Orders apply"))
        self.assertEqual(code, 1)
        self.assertNotIn("margin", out)
        first, second = out.split("basis 2:")
        self.assertIn("  > A buyer releases an order.\n", first)
        self.assertNotRegex(first.split("\n", 3)[3], r"(?m)^ .\s+\d+  ")
        self.assertIn("Some lines here may be withheld, or cannot be read", first)
        self.assertIn("  >     3  Orders apply", second)

    def test_text_that_repeats_another_restricted_source_is_left_out(self):
        self.p.source("S1", "guide.md", GUIDE.replace("After 30.", "The secret margin on steel is nine percent."))
        self.p.source("R1", "closed.md", "The secret margin on steel is nine percent.\n", access="restricted")
        code, out, _ = self.read(self.cite(25, "A buyer releases an order."), self.cite(1, "The secret margin", "R1"))
        self.assertEqual(code, 1)
        self.assertNotIn("margin", out)
        self.assertNotIn("R1", out)
        self.assertIn("basis 2: withheld; nothing is printed", out)

    def test_a_long_paragraph_is_printed_whole(self):
        long = "".join(f"Rule {n}.\n" for n in range(16)) + "Only in May.\n\n"
        for name, text, line in (("a.md", "# Policy\n" + long + "Filler.\n" * 11 + "Release\n", 30),
                                 ("b.md", "| Name |\n| Release |\n" + "| x |\n" * 16 + "\n" + long, 2)):
            self.p.sources.clear()
            self.p.source("S1", name, text)
            code, out, _ = self.read(self.cite(line, "Release"))
            self.assertEqual(code, 0)
            self.assertIn("Only in May.", out)

    def test_a_hidden_line_counts_as_a_possible_heading_or_row_whatever_it_holds(self):
        filler = "Filler\n" * 12 + "Release\n"
        seen = set()
        for n, line in enumerate(("# North", "  North", "", "| North |")):
            self.p.sources.clear()
            self.p.source("S1", f"{n}.md", f"{line}\n\n{filler}", restricted_lines=[[1, 1]])
            seen.add(self.read(self.cite(15, "Release"))[:2])
        self.assertEqual({code for code, _ in seen}, {1})
        self.assertEqual(len(seen), 1)

    def test_an_unreadable_line_does_not_end_a_section_or_a_table(self):
        for name, text, line, kept in (("a.md", b"# Policy\n\xff\nOnly in May.\n\n" + b"Filler\n" * 11 + b"Release\n", 16, "Only in May."),
                                       ("b.md", b"# Policy \xff\nText.\n\n" + b"Filler\n" * 11 + b"Release\n", 15, "Filler"),
                                       ("c.md", b"| Head |\n| Bad \xff |\n" + b"| Other |\n" * 11 + b"| Release |\n", 14, "| Head |")):
            self.p.sources.clear()
            self.p.source("S1", name, text)
            code, out, _ = self.read(self.cite(line, "Release"))
            self.assertEqual(code, 1, name)
            self.assertIn(kept, out)
            self.assertIn("may be withheld, or cannot be read", out)
            self.assertNotIn(f"lines {line}", out)

    def test_words_that_a_word_file_loses_are_told(self):
        formula = ('<m:oMath xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math"><m:r><m:t>100</m:t></m:r>'
                   "</m:oMath>")
        raw = word(table([["Limit"], ["Release"]]) + para("Only below ", formula, " units."))
        reading = documents.read(raw, "docx")
        self.p.source("S1", "t.docx", raw, format="docx", reading=reading.digest())
        code, out, _ = self.read(self.cite(reading.lines.index("Release") + 1, "Release"))
        self.assertEqual(code, 1)
        self.assertIn("S1: parts of the file were not read (", out)

    def test_the_note_under_a_table_that_ends_in_a_table(self):
        raw = word("<w:tbl><w:tr><w:tc>" + para("Head") + "</w:tc></w:tr><w:tr><w:tc>" + para("Release") + table([["nested"]] * 10)
                   + "</w:tc></w:tr></w:tbl>" + para("Only in May"))
        reading = documents.read(raw, "docx")
        self.p.source("S1", "t.docx", raw, format="docx", reading=reading.digest())
        code, out, _ = self.read(self.cite(reading.lines.index("Release") + 1, "Release"))
        self.assertEqual(code, 0)
        self.assertIn("Only in May", out)

    def test_a_table_or_hidden_words_within_the_cited_row(self):
        inner = {"docx": table([["pad"]] * 9 + [["Only in May"]]),
                 "hidden": "".join(para("pad") for _ in range(9)) + para(run("Only in May", "<w:vanish/>"))}
        for name, cell in inner.items():
            for limits, code in (([], 0), ([[23, 23]], 1)):
                raw = word("<w:tbl><w:tr><w:tc>" + para("Head") + "</w:tc></w:tr><w:tr><w:tc>" + para("Release") + "</w:tc><w:tc>"
                           + cell + "</w:tc></w:tr></w:tbl>" + para("After"))
                include = ["hidden"] if name == "hidden" else []
                reading = documents.read(raw, "docx", include)
                self.assertEqual(reading.lines[22], "Only in May")
                self.p.sources.clear()
                self.p.source("S1", f"{name}.docx", raw, format="docx", reading=reading.digest(), include=include or None,
                              restricted_lines=limits or None)
                got, out, _ = self.read(self.cite(reading.lines.index("Release") + 1, "Release"))
                self.assertEqual((got, "Only in May" in out, "After" in out), (code, code == 0, True), name)

    def test_a_table_at_the_start_of_a_row(self):
        inner = table([["Only in May"]] + [["pad"]] * 12)
        row = "<w:tr><w:tc>{}</w:tc></w:tr>".format
        for rows in (row(para("Head")) + row(para("Other")) + row(inner + para("Release")), row(inner) + row(para("Release")),
                     row(inner) + row(para("Other")) * 12 + row(para("Release"))):
            raw = word(para("Before") + "<w:tbl>" + rows + "</w:tbl>" + para("After"))
            reading = documents.read(raw, "docx")
            limit = reading.lines.index("Only in May") + 1
            for limits, code in (([], 0), ([[limit, limit]], 1)):
                self.p.sources.clear()
                self.p.source("S1", "t.docx", raw, format="docx", reading=reading.digest(), restricted_lines=limits or None)
                got, out, _ = self.read(self.cite(reading.lines.index("Release") + 1, "Release"))
                self.assertEqual((got, "Only in May" in out, "After" in out), (code, code == 0, True))

    def test_a_quotation_in_a_table_within_a_table(self):
        row = "<w:tr><w:tc>{}</w:tc></w:tr>".format
        raw = word("<w:tbl>" + row(para("Outer heading")) + row(para("Other row")) + row(para("pad")) * 9
                   + row(para("Only in May") + para("pad") * 5 + table([["Inner heading"], ["Release"]]) + para("Inner note"))
                   + "</w:tbl>" + para("Outer note"))
        reading = documents.read(raw, "docx")
        limit = reading.lines.index("Only in May") + 1
        for limits, code in (([], 0), ([[limit, limit]], 1)):
            self.p.sources.clear()
            self.p.source("S1", "t.docx", raw, format="docx", reading=reading.digest(), restricted_lines=limits or None)
            got, out, _ = self.read(self.cite(reading.lines.index("Release") + 1, "Release"))
            self.assertEqual((got, "Only in May" in out), (code, code == 0))
            for text in ("Outer heading", "Inner heading", "Inner note", "Outer note"):
                self.assertIn(text, out)
            self.assertNotIn("Other row", out)

    def word(self, raw, hidden, quote="Release"):
        """What is printed around a quotation in a Word file with some lines restricted."""
        reading = documents.read(raw, "docx")
        self.p.sources.clear()
        self.p.source("S1", "t.docx", raw, format="docx", reading=reading.digest(), restricted_lines=hidden or None)
        return self.read(self.cite(reading.lines.index(quote) + 1, quote))[:2]

    def test_a_restricted_blank_line_beside_a_table_hides_nothing_in_silence(self):
        row = "<w:tr><w:tc>{}</w:tc></w:tr>".format
        raw = word("<w:tbl>" + row(para("Outer heading"))
                   + row(para("Only in May") + table([["Inner heading"]] + [["pad"]] * 5 + [["Release"]]) + para(""))
                   + "</w:tbl>" + para("Outer note"))
        for hidden, may, code in (([], True, 0), ([[4, 4]], True, 1), ([[3, 4]], False, 1), ([[3, 3]], False, 1), ([[2, 2]], True, 0)):
            got, out = self.word(raw, hidden)
            self.assertEqual((got, "Only in May" in out, "Outer heading" in out, "Outer note" in out), (code, may, True, True), hidden)

    def test_a_table_beside_another_is_not_within_it(self):
        raw = word(table([["First"]] + [["pad"]] * 6) + table([["Second"], ["Release"]]) + para("After"))
        for hidden in ([], [[1, 1]]):
            code, out = self.word(raw, hidden)
            self.assertEqual((code, "First" in out, "Second" in out, "After" in out), (0, False, True, True))
        raw = word(table([["First"], ["Release"]]) + table([["pad"]] * 10 + [["Secret"]]) + para("After"))
        code, out = self.word(raw, [[25, 25]])
        self.assertEqual((code, "First" in out, "Secret" in out), (0, True, False))

    def test_tables_that_follow_each_other_share_the_paragraph_under_them(self):
        raw = word(table([["First"], ["Release"]] + [["pad"]] * 7) + table([["Second"], ["Secret"]]) + para("Only in May"))
        for hidden, may, code in (([], True, 0), ([[19, 19]], True, 0), ([[21, 21]], True, 0), ([[23, 23]], False, 1), ([[20, 20]], True, 1)):
            got, out = self.word(raw, hidden)
            self.assertEqual((got, "Only in May" in out, "Second" in out), (code, may, False), hidden)
        inner = table([["Inner"], ["Release"]] + [["pad"]] * 7) + table([["Beside it"]]) + para("Only for guests")
        raw = word("<w:tbl><w:tr><w:tc>" + inner + "</w:tc></w:tr></w:tbl>" + table([["Third"]]) + para("Only in May"))
        code, out = self.word(raw, [])
        self.assertEqual((code, "Only for guests" in out, "Only in May" in out, "Third" in out), (0, True, True, False))

    def test_tables_of_a_text_file_that_follow_each_other_share_the_paragraph_under_them(self):
        text = "| Release\n" + "| pad\n" * 15 + "\n| Second\n\nOnly in May\n"
        for hidden, may, code in (([], True, 0), ([[18, 18]], True, 1), ([[17, 17]], True, 1), ([[20, 20]], False, 1)):
            self.p.sources.clear()
            self.p.source("S1", "t.md", text.encode(), restricted_lines=hidden or None)
            got, out = self.read(self.cite(1, "Release"))[:2]
            # Without the line between them the two may be one table, and then "Second" is in the file's first paragraph.
            self.assertEqual((got, "Only in May" in out, "Second" in out), (code, may, hidden == [[17, 17]]), hidden)

    def test_two_claims_with_one_id_are_refused(self):
        self.p.source("S1", "guide.md", GUIDE)
        text = self.p.claim([self.cite(3, "Orders apply")]).read_text(encoding="utf-8")
        for name in ("a", "b"):
            self.p.file(f"claims/{name}.toml", text)
        code, out, err = self.read(claim=self.p.dir / "claims")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("claim 2 of 2: it has the same id as claim 1", err)

    def test_a_file_without_a_heading_gives_its_first_paragraph(self):
        self.p.source("S1", "a.md", "Only in May\n\n" + "pad\n" * 11 + "Release\n")
        self.assertIn("      1  Only in May\n", self.read(self.cite(14, "Release"))[1])

    def test_a_quotation_over_two_sections(self):
        self.p.source("S1", "a.md", "# Old\nRelease\n# New\n\n" + "pad\n" * 16 + "Only in May\n")
        out = self.read({"source": "S1", "lines": [2, 3], "quote": "Release # New"})[1]
        self.assertIn("     21  Only in May\n", out)

    def test_a_heading_of_any_depth(self):
        self.p.source("S1", "a.md", "####### Policy\nOnly in May\n\n" + "x\n" * 11 + "Release\n")
        out = self.read(self.cite(15, "Release"))[1]
        self.assertIn("####### Policy\n", out)
        self.assertIn("Only in May\n", out)

    def test_a_rejected_copy_gives_no_lines(self):
        self.p.source("S1", "a.md", "Release\nLimit\n")
        self.p.source("S2", "b.md", "Release\nSecret\n", kind="compiled", compiled_from="S1", method="by hand", restricted_lines=[[2, 2]])
        code, out, _ = self.read(self.cite(1, "Release", "S2"))
        self.assertEqual(code, 1)
        self.assertIn("basis 1: S2, rejected\n", out)
        self.assertNotIn("Secret", out)

    def test_the_tool_s_own_note_is_no_repeat(self):
        self.p.source("S1", "a.md", "Release\nSecret\nAfter\n", restricted_lines=[[2, 2]])
        self.p.source("R1", "closed.md", "Some lines here may be withheld, or cannot be read\n", access="restricted")
        code, out, err = self.read(self.cite(1, "Release"))
        self.assertEqual((code, err), (1, ""))
        self.assertNotIn("Secret", out)

    def test_an_unreadable_line_and_a_changed_file(self):
        self.p.source("S1", "guide.md", GUIDE.encode().replace(b"After 30.", b"\xff\xfe"))
        code, out, err = self.read(self.cite(25, "A buyer releases an order."), self.cite(30, "After 30."), self.cite(99, "After 99."))
        self.assertEqual((code, err), (1, ""))
        self.assertIn("Some lines here may be withheld, or cannot be read", out)
        self.assertEqual(out.count("The text around it is not printed"), 2)

    def test_a_wrong_quote_still_shows_what_stands_there(self):
        self.p.source("S1", "guide.md", GUIDE)
        code, out, _ = self.read(self.cite(25, "Nobody releases it."))
        self.assertEqual(code, 0)
        self.assertIn("lines 25-25, mismatch", out)
        self.assertIn("A buyer releases an order.", out)

    def test_invalid_input_prints_errors_alone(self):
        self.p.source("S1", "guide.md", GUIDE)
        self.p.source("R1", "closed.md", "The secret margin on steel is nine percent.\n", access="restricted")
        code, out, err = self.read(basis(), statement="The secret margin on steel is nine percent.")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("claim 1 of 1", err)
        self.assertNotIn("margin", err)


if __name__ == "__main__":
    unittest.main()
