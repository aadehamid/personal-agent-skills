"""Tests for reconcile.py: a document's clause beside a workbook's cell, joined by reviewed identifiers.

Run from this folder. With openpyxl (the pinned version in ../SOURCES.md):
    uv run --no-project --python=">=3.11" --with openpyxl==3.1.5 --with et-xmlfile==2.0.0 python -m unittest test_reconcile
Without it, the tests that need it skip and the rest run; REQUIRE_OPENPYXL=1 turns that skip into a failure.
"""
import datetime
import importlib.util
import itertools
import json
import os
import re
import subprocess
import sys
import unittest
import unittest.mock
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import extract  # noqa: E402
import reconcile  # noqa: E402
import test_workbook as tw  # noqa: E402
import workbook  # noqa: E402

FIRST = "The limit for account 00123 is five thousand dollars."
SECOND = "The limit for account 00456 is nine thousand dollars."
MEMO = f"# Credit policy\n\n{FIRST}\n{SECOND}\n"
TOGETHER = unittest.skipUnless(
    (tw.HAVE_OPENPYXL and importlib.util.find_spec("spacy")) or os.environ.get("REQUIRE_SPACY") == "1",
    "spaCy and openpyxl are not both installed (set REQUIRE_SPACY=1 to fail instead)")


def written(value):
    """A reading as the list gives it: its text and its type."""
    if isinstance(value, bool):
        return {"states": "true" if value else "false", "type": "boolean"}
    if isinstance(value, (int, float)):
        return {"states": repr(value), "type": "number"}
    if isinstance(value, str):
        return {"states": value, "type": "text"}
    return {"states": value.isoformat().replace("+00:00", "Z"), "type": type(value).__name__}


class Project(tw.Project):
    """A workbook, a memo, the candidates found in the memo and a reviewed list of identifiers."""

    def __init__(self, case, memo=MEMO, **book):
        super().__init__(case)
        self.workbook(**book)
        self.document("S1", "memo.md", memo)
        self.links = []

    def set_workbook(self, **book):
        """Replace the workbook with another version."""
        protected = self.sources[0].get("protected_columns", ())
        self.sources.pop(0)
        self.sources.insert(0, self.workbook(protected=book.pop("protected", protected), **book))
        self.sources.pop()

    def raw_book(self, cells, after="", **kwargs):
        """Replace the workbook with one whose row 2 is record 00123 and these cells, as sheet XML."""
        memo = self.sources.pop()
        self.sources.clear()
        self.raw(f'<row r="2"><c r="A2" t="inlineStr"><is><t>00123</t></is></c>{cells}</row>', after, **kwargs)
        self.sources.append(memo)
        return self

    def candidates(self, *texts, name="candidates.json"):
        """The report extract.py writes, made with its own functions so that no spaCy is needed."""
        source = extract.tc.read_sources(self.write_sources())["S1"]
        doc = extract.Text(source)
        items = []
        for n, text in enumerate(texts or (FIRST, SECOND), 1):
            a = doc.text.index(text)
            items.append({**extract.item(doc, "claim", a, a + len(text), {"P1"}), "n": n})
        report = {"candidates": extract.CANDIDATES_VERSION,
                  "source": {k: source[k] for k in ("id", "title", "version", "sha256")}, "extraction": "done",
                  "items": items, "to_review": []}
        return self.file(name, json.dumps(report, ensure_ascii=False))

    def link(self, text=FIRST, record="00123", column="B", **extra):
        memo = (self.dir / "memo.md").read_bytes().decode("utf-8")
        a = memo.index(text)
        if not isinstance(extra.get("states", ""), str) or ("states" in extra and "type" not in extra):
            extra.update(written(extra["states"]))
        self.links.append({"id": len(self.links) + 1, "chars": [a, a + len(text)], "text": text, "record": record,
                           "column": column, **extra})
        return self

    def with_chars(self, chars):
        if chars is not None:
            self.links[-1]["chars"] = chars
        return self

    def identifiers(self, **changed):
        if not (self.dir / "profile.toml").exists():
            self.profile()
        by_id = {s["id"]: s for s in self.sources}
        head = {"identifiers": "ontology-identifiers/1", "reviewed_by": "credit steward",
                "extraction_sha256": tw.sha((self.dir / "candidates.json").read_bytes()),
                "workbook_sha256": by_id["W1"]["sha256"],
                "protected_columns": by_id["W1"].get("protected_columns", []),
                "profile_sha256": workbook.read_profile(self.dir / "profile.toml")["sha256"], **changed}
        body = "".join(f"{k} = {tw.toml_value(v)}\n" for k, v in head.items())
        for link in self.links:
            body += "\n[[link]]\n" + "".join(f"{k} = {tw.toml_value(v)}\n" for k, v in link.items())
        return self.file("identifiers.toml", body)

    def reconcile(self, report="reconciled.json", env=None, previous=None, **changed):
        if not (self.dir / "candidates.json").exists():
            self.candidates()
        identifiers = self.identifiers(**changed)
        args = ["--sources", self.write_sources(), "--extraction", self.dir / "candidates.json", "--profile",
                self.dir / "profile.toml", "--identifiers", identifiers, "--report", self.dir / report]
        if previous:
            args += ["--previous", self.dir / previous]
        r = subprocess.run([sys.executable, "-c", tw.WRAPPER, str(HERE / "reconcile.py"), *map(str, args)],
                           capture_output=True, text=True, cwd=self.dir,
                           env={"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "PYTHONDONTWRITEBYTECODE": "1",
                                **(env or {})}, encoding="utf-8")
        self.case.assertNotIn("NETWORK ATTEMPT", r.stderr)
        self.case.assertNotIn("Traceback", r.stderr)
        path = self.dir / report
        self.written = path.read_text(encoding="utf-8") if r.returncode != 2 and path.exists() else ""
        return r.returncode, r.stdout + r.stderr, json.loads(self.written) if self.written else None


@tw.NEEDS_OPENPYXL
class Reconcile(unittest.TestCase):

    def one(self, project=None, **link):
        p = project or Project(self)
        code, out, report = p.link(**link).reconcile()
        self.assertIsNotNone(report, out)
        return code, out, report["pairs"][0], report

    # Both accounts, whole.

    def test_a_conflict_shows_both_accounts_whole_and_changes_neither(self):
        code, out, pair, report = self.one(states=4000, unit="USD")
        self.assertEqual((code, pair["outcome"], pair["status"]), (1, "conflicts", "proposed"), out)
        doc, cell = pair["document"], pair["workbook"]["cells"][0]
        self.assertEqual((doc["text"], doc["lines"], doc["labels"]), (FIRST, [3, 3], ["claim"]))
        self.assertEqual(MEMO[doc["chars"][0]:doc["chars"][1]], FIRST)
        self.assertEqual(MEMO.encode()[doc["bytes"][0]:doc["bytes"][1]].decode(), FIRST)
        self.assertEqual(doc["source"]["version"], "S1 issue 7")
        self.assertEqual((cell["cell"], cell["type"], cell["value"], cell["unit"]), ("B2", "number", 5000, "USD"))
        self.assertIn("number_format", cell)
        self.assertEqual((pair["workbook"]["source"]["version"], pair["workbook"]["sheet"]), ("W1 issue 7", "Limits"))
        self.assertEqual(pair["reading"], {"type": "number", "value": 4000, "unit": "USD",
                                           "reviewed_by": "credit steward"})
        self.assertTrue(any(line.startswith("link 1 conflicts (cell B2)") for line in report["to_review"]), out)
        self.assertIn("Nothing here is approved", out)

    def test_an_agreement_is_still_only_proposed(self):
        p = Project(self, protected=())
        code, out, pair, report = self.one(p, states=5000, unit="USD")
        self.assertEqual((code, pair["outcome"], pair["status"]), (0, "agrees", "proposed"), out)
        self.assertEqual(report["to_review"], [])

    def test_an_empty_cell_is_no_value_and_never_zero(self):
        for states in (0, 9000):
            code, out, pair, _ = self.one(text=SECOND, record="00456", states=states, unit="USD")
            self.assertEqual((code, pair["outcome"]), (1, "no value"), out)
            self.assertEqual((pair["workbook"]["cells"][0]["type"], pair["workbook"]["cells"][0]["value"]),
                             ("empty", None))

    # What is never called agreement.

    def test_without_a_reviewed_reading_nothing_is_compared(self):
        code, out, pair, _ = self.one()
        self.assertEqual((code, pair["outcome"], pair["reading"]), (1, "not compared", None), out)
        self.assertEqual(pair["workbook"]["cells"][0]["value"], 5000)

    def test_different_units_or_types_are_not_compared(self):
        for link in ({"states": 5000, "unit": "EUR"}, {"states": 5000}, {"states": "5000", "unit": "USD"},
                     {"states": True, "unit": "USD"}):
            code, out, pair, _ = self.one(**link)
            self.assertEqual((code, pair["outcome"]), (1, "not compared"), (link, out))
            self.assertTrue(pair["why"], link)

    def test_a_number_shown_scaled_is_not_compared(self):
        # 5000 shown as 500000% or as 5: the unit may be of the number shown, not of the one stored.
        for fmt in ("0%", "0.00%", "#,##0,", "#,##0,.0", '0.0,,"M"'):
            p = Project(self, formats={"B2": fmt})
            _, out, pair, _ = self.one(p, states=5000, unit="USD")
            self.assertEqual(pair["outcome"], "not compared", (fmt, out))

    def test_dates_booleans_and_text_compare_by_their_type(self):
        for column, states, expected in (("C", True, "agrees"), ("C", False, "conflicts"), ("A", "00123", "agrees"),
                                         ("A", "123", "conflicts"), ("D", datetime.date(2026, 3, 1), "agrees"),
                                         ("D", datetime.date(2026, 3, 2), "conflicts"),
                                         ("D", datetime.datetime(2026, 3, 1), "not compared")):
            _, out, pair, _ = self.one(column=column, states=states)
            self.assertEqual(pair["outcome"], expected, (column, states, out))

    def test_a_time_stored_more_finely_than_it_is_shown_is_not_compared(self):
        for serial, states, expected in (("46082.25000000463", datetime.datetime(2026, 3, 1, 6), "not compared"),
                                         ("46082.25", datetime.datetime(2026, 3, 1, 6), "agrees"),
                                         ("46082.2500115741", datetime.datetime(2026, 3, 1, 6, 0, 1), "agrees"),
                                         ("46082.25001157407", datetime.datetime(2026, 3, 1, 6, 0, 2), "conflicts"),
                                         ("46082.250011574071", datetime.datetime(2026, 3, 1, 6, 0, 1), "agrees"),
                                         ("46082.25000000005", datetime.datetime(2026, 3, 1, 6), "not compared"),
                                         ("46082.25", datetime.datetime(2026, 3, 1, 6, 0, 0, 4), "not compared")):
            p = Project(self).raw_book(f'<c r="D2" s="1"><v>{serial}</v></c>')
            _, out, pair, _ = self.one(p, column="D", states=states)
            self.assertEqual(pair["outcome"], expected, (serial, out))

    def test_a_time_of_day_is_held_to_the_digits_it_is_stored_with(self):
        # 06:00:00.000004 as openpyxl stores it: a time without a date keeps far more digits after the point.
        time = {"xl/styles.xml": lambda d: d.replace(b'formatCode="yyyy-mm-dd"', b'formatCode="hh:mm:ss"')}
        for serial, expected in (("0.2500000000462963", "not compared"), ("0.25", "agrees"),
                                 ("0.250011574074074", "conflicts")):
            p = Project(self).raw_book(f'<c r="D2" s="1"><v>{serial}</v></c>', parts=time)
            _, out, pair, _ = self.one(p, column="D", states=datetime.time(6))
            self.assertEqual(pair["outcome"], expected, (serial, out))

    def test_a_date_stored_as_text_is_compared_only_when_its_format_shows_it_unscaled(self):
        for code, expected in (("0%", "not compared"), ("0,", "not compared"), ("yyyy-mm-dd", "agrees"),
                               ("dddd, mmmm d, yyyy", "agrees"), ("General", "agrees"), ("hh:mm", "agrees"),
                               ("hh:mm;hh:mm;0%", "not compared"), ("yyyy;0%;yyyy", "not compared")):
            style = f'formatCode="{code}"'.encode()
            for value in (datetime.date(2026, 3, 1), datetime.time(0), datetime.time(6), datetime.date(1850, 1, 1)):
                p = Project(self).raw_book(f'<c r="D2" s="1" t="d"><v>{value.isoformat()}</v></c>', parts={
                    "xl/styles.xml": lambda d, style=style: d.replace(b'formatCode="yyyy-mm-dd"', style)})
                _, out, pair, _ = self.one(p, column="D", states=value)
                self.assertEqual(pair["outcome"], expected, (code, value, out))

    def test_a_time_stored_as_text_is_compared_to_the_millisecond_too(self):
        for stored, micro, expected in (("06:00:00.000", 4, "not compared"), ("06:00:00.000004", 4, "not compared"),
                                        ("06:00:00.000004", 0, "not compared"), ("06:00:00.500", 500000, "agrees"),
                                        ("06:00:00.500", 501000, "conflicts")):
            p = Project(self).raw_book(f'<c r="D2" s="1" t="d"><v>{stored}</v></c>')
            _, out, pair, _ = self.one(p, column="D", states=datetime.time(6, 0, 0, micro))
            self.assertEqual(pair["outcome"], expected, (stored, micro, out))

    def test_a_rule_that_changes_how_numbers_are_shown_stops_the_comparison(self):
        rule = '<conditionalFormatting sqref="B2"><cfRule type="expression" dxfId="{}" priority="1">' \
               '<formula>TRUE</formula></cfRule></conditionalFormatting>'
        styles = {"xl/styles.xml": lambda d: re.sub(
            rb"<dxfs[^>]*/>|<dxfs.*</dxfs>", b'<dxfs count="2"><dxf><font><b/></font></dxf><dxf><numFmt numFmtId="9" '
            b'formatCode="0%"/></dxf></dxfs>', d) if b"<dxfs" in d else d.replace(
            b"</styleSheet>", b'<dxfs count="2"><dxf><font><b/></font></dxf><dxf><numFmt numFmtId="9" '
            b'formatCode="0%"/></dxf></dxfs></styleSheet>')}
        cells = '<c r="B2"><v>5000</v></c><c r="D2" s="1"{}</v></c>'
        serial, iso = "><v>46082", ' t="d"><v>2026-03-01'   # a program may store a date as either
        for dxf, expected in ((1, "not compared"), ("01", "not compared"), (7, "not compared"), ("x", "not compared"),
                              (0, "agrees"), ("00", "agrees")):
            date = {"column": "D", "states": datetime.date(2026, 3, 1)}
            for link, stored in (({"states": 5000, "unit": "USD"}, serial), (date, serial), (date, iso)):
                p = Project(self).raw_book(cells.format(stored), rule.format(dxf), parts=styles)
                _, out, pair, report = self.one(p, **link)
                self.assertEqual(pair["outcome"], expected, (dxf, link, stored, out))
                self.assertEqual(any("changes how some numbers are shown" in x for x in report["to_review"]),
                                 expected == "not compared")
            _, out, pair, _ = self.one(Project(self).raw_book(cells.format(serial), rule.format(dxf), parts=styles),
                                       column="A", states="00123")
            self.assertEqual(pair["outcome"], "agrees", ("words are not scaled", dxf, out))

    def test_a_rule_kept_in_the_sheets_extensions_stops_the_comparison_too(self):
        # Newer kinds of rule hold their format in the sheet itself.
        rule = '<extLst><ext uri="newer" xmlns:x="urn:x14"><x:conditionalFormatting>' \
               '<x:cfRule type="expression"><x:dxf>{}</x:dxf></x:cfRule></x:conditionalFormatting></ext></extLst>'
        for dxf, expected in (('<numFmt numFmtId="9" formatCode="0%"/>', "not compared"), ("<font/>", "agrees")):
            p = Project(self).raw_book('<c r="B2"><v>5000</v></c>', rule.format(dxf))
            _, out, pair, _ = self.one(p, states=5000, unit="USD")
            self.assertEqual(pair["outcome"], expected, (dxf, out))

    def test_a_reading_a_spreadsheet_could_not_hold_as_written_is_refused(self):
        for states, kind in (("1e-400", "number"), ("1e400", "number"), ("0.10000000000000000001", "number"),
                             ("9007199254740993", "number"), ("1e9999999999999999999999", "number"),
                             ("0e9999999999999999999999", "number"), ("nan", "number"), ("5,000", "number"),
                             ("1" * 400, "number"), ("2026-03-01T06:00:00.0000001", "datetime"),
                             ("2026-03-01T06:00:00+01:00", "datetime")):
            code, out, _ = Project(self).link(states=states, type=kind, unit="USD").reconcile()
            self.assertEqual(code, 2, (states, out))

    def test_one_number_written_two_ways_is_one_number(self):
        for stored, states in (("5000", "5e3"), ("5000", "5000.0"), ("1.23456789012345E+18", "1234567890123450000"),
                               ("1234567890123450000", "1.23456789012345e18"), ("1.1000000000000001", "1.1"),
                               ("0", "-0")):
            p = Project(self).raw_book(f'<c r="B2"><v>{stored}</v></c>')
            _, out, pair, _ = self.one(p, states=states, type="number", unit="USD")
            self.assertEqual(pair["outcome"], "agrees", (stored, states, out))

    def test_text_the_workbook_can_hold_can_be_joined_and_compared(self):
        lines = '<c r="A3" t="inlineStr"><is><t>two\nlines</t></is></c>'
        cells = '<c r="B2" t="inlineStr"><is><t>a\nb</t></is></c><c r="C2" t="str"><f>""</f><v></v></c>'
        for record, column, states, expected in (("00123", "B", "a\nb", "agrees"), ("00123", "C", "", "agrees"),
                                                 ("two\nlines", "A", "two\nlines", "agrees")):
            p = Project(self).raw_book(f'{cells}</row><row r="3">{lines}', protected=())
            unit = {"unit": "USD"} if column == "B" else {}
            _, out, pair, _ = self.one(p, record=record, column=column, states=states, **unit)
            self.assertEqual(pair["outcome"], expected, (record, column, out))

    def test_a_time_with_a_zone_is_not_compared_with_one_without(self):
        zoned = '<c r="D2" t="d"><v>2026-03-01T06:00:00Z</v></c>'
        utc = datetime.timezone.utc
        for states, expected in ((datetime.datetime(2026, 3, 1, 6), "not compared"),
                                 (datetime.datetime(2026, 3, 1, 6, tzinfo=utc), "agrees"),
                                 (datetime.datetime(2026, 3, 1, 7, tzinfo=utc), "conflicts")):
            p = Project(self).raw_book(zoned)
            _, out, pair, _ = self.one(p, column="D", states=states)
            self.assertEqual(pair["outcome"], expected, (states, out))

    # Identifiers.

    def test_leading_zeros_are_part_of_an_identifier(self):
        code, out, pair, _ = self.one(record="123", states=5000, unit="USD")
        self.assertEqual((code, pair["outcome"], pair["workbook"]["cells"]), (1, "missing", []), out)

    def test_an_ambiguous_identifier_shows_every_row_and_joins_none(self):
        rows = [*tw.ROWS, ("00123", 7000, True, None, 1, "again")]
        code, out, pair, report = self.one(Project(self, rows=rows), states=5000, unit="USD")
        self.assertEqual((code, pair["outcome"]), (1, "held"), out)
        self.assertEqual([(c["cell"], c["value"]) for c in pair["workbook"]["cells"]], [("B2", 5000), ("B5", 7000)])
        self.assertTrue(any("B2 and B5" in line for line in report["to_review"]), report["to_review"])

    def test_one_row_is_not_the_only_one_while_another_rows_identifier_is_unknown(self):
        first = '<c r="B2"><v>5000</v></c></row><row r="3">{}<c r="B3"><v>7000</v></c>'
        formula = '<c r="A3" t="str"><f>"00"&amp;"123"</f><v>00123</v></c>'
        for key, after, expected in ((formula, "", "held"), ('<c r="A3" t="str"><f>X1</f></c>', "", "held"),
                                     ("", '<mergeCells><mergeCell ref="A2:A3"/></mergeCells>', "held"),
                                     ("", "", "agrees")):
            p = Project(self).raw_book(first.format(key), after)
            _, out, pair, _ = self.one(p, states=5000, unit="USD")
            self.assertEqual(pair["outcome"], expected, (key, after, out))

    def test_missing_claims_only_what_the_report_can_show(self):
        formula = '<c r="B2"><v>5000</v></c></row><row r="3"><c r="A3" t="str"><f>"9"</f><v>9</v></c>'
        _, out, pair, _ = self.one(Project(self).raw_book(formula), record="9")
        self.assertEqual(pair["outcome"], "missing", out)
        self.assertIn("no record the report can show has this identifier", out)

    def test_a_link_must_cite_a_candidate_the_extraction_report_holds(self):
        p = Project(self)
        p.candidates(FIRST)
        code, out, _ = p.link(text=SECOND, record="00456").reconcile()
        self.assertEqual(code, 2, out)
        self.assertIn("link table 1", out)
        self.assertNotIn("nine thousand", out)

    def test_a_link_whose_words_are_not_the_clauses_is_refused(self):
        p = Project(self).link()
        p.links[0]["text"] = FIRST.replace("five", "nine")
        code, out, _ = p.reconcile()
        self.assertEqual(code, 2, out)
        self.assertIn("link table 1", out)

    def test_one_link_given_twice_is_refused(self):
        for second in ({"states": 2}, {"column": "C", "id": 1}):
            code, out, _ = Project(self).link(states=1).link(**second).reconcile()
            self.assertEqual(code, 2, out)
            self.assertIn("link table 2", out)

    # Protected and restricted material.

    def test_a_protected_column_is_denied_without_its_letter_name_or_value(self):
        p = Project(self)
        code, out, pair, _ = self.one(p, column="E", states=91000, unit="USD")
        self.assertEqual((code, pair["outcome"], pair["workbook"]["cells"]), (1, "denied", []), out)
        self.assertIsNone(pair["reading"])
        for hidden in ("91000", "salary", '"E"', "E2"):
            self.assertNotIn(hidden, tw.shown(p.written))
            self.assertNotIn(hidden, out)

    def test_a_denied_column_is_denied_whether_or_not_the_record_exists_or_the_profile_lists_it(self):
        for record, columns in (("99999", tw.COLUMNS), ("00123", tw.COLUMNS[:4])):
            p = Project(self)
            p.profile(columns=columns)
            code, out, pair, _ = self.one(p, record=record, column="E")
            self.assertEqual((code, pair["outcome"]), (1, "denied"), out)

    def test_a_formula_beside_a_protected_column_is_no_value(self):
        p = Project(self, formulas={"B2": "=E2"})
        code, out, pair, _ = self.one(p, states=5000, unit="USD")
        self.assertEqual((code, pair["outcome"]), (1, "no value"), out)
        self.assertEqual(pair["workbook"]["cells"][0]["type"], "withheld")
        self.assertNotIn("=E2", tw.shown(p.written, out))

    def test_nothing_the_list_holds_is_shown_unless_the_workbook_shows_it(self):
        # A record or a reading may have been copied from a column that is protected now.
        p = Project(self, formulas={"B2": "=E2"})
        code, out, pair, _ = self.one(p, states=91000, unit="USD")
        self.assertEqual((pair["outcome"], pair["reading"]), ("no value", None), out)
        self.assertNotIn("91000", tw.shown(p.written, out))
        for column in ("B", "E"):
            p = Project(self)
            code, out, pair, _ = self.one(p, record="PAYROLL-55", column=column, states=91000, unit="USD")
            self.assertEqual(pair["outcome"], "missing" if column == "B" else "denied", out)
            self.assertNotIn("PAYROLL-55", tw.shown(p.written, out))
            self.assertNotIn("91000", tw.shown(p.written, out))

    def test_restricted_sources_are_refused(self):
        for k in (0, 1):
            p = Project(self).link()
            p.candidates()
            p.sources[k]["access"] = "restricted"
            code, out, _ = p.reconcile()
            self.assertEqual(code, 2, out)
            self.assertNotIn("limits.xlsx", out)
            self.assertFalse((p.dir / "reconciled.json").exists())

    def test_a_clause_restricted_since_it_was_extracted_is_refused(self):
        p = Project(self).link()
        p.candidates()
        p.sources[1]["restricted_lines"] = [[3, 3]]
        code, out, _ = p.reconcile()
        self.assertEqual(code, 2, out)
        self.assertNotIn("five thousand", out)

    def test_a_line_that_another_source_restricts_since_then_is_refused(self):
        memo = "Alpha cap red. Beta cap blue."
        p = Project(self, memo=f"# Memo\n\n{memo}\n").link("Alpha cap red.").link("Beta cap blue.")
        p.candidates("Alpha cap red.", "Beta cap blue.")
        self.assertEqual(p.reconcile(report="first.json")[0], 1)
        p.document("S9", "board.md", memo + "\n", access="restricted")
        code, out, _ = p.reconcile()
        self.assertEqual(code, 2, out)
        self.assertNotIn("cap", out)

    def test_another_sources_restricted_words_are_refused_and_a_person_is_asked_to_check(self):
        p = Project(self)
        p.document("S9", "board.md", tw.SECRET + "\n", access="restricted")
        code, out, pair, report = self.one(p, states=5000, unit="USD")
        self.assertEqual((code, pair["outcome"]), (1, "agrees"), out)
        self.assertTrue(any("must check this report" in line for line in report["to_review"]))
        p = Project(self)
        p.document("S9", "board.md", tw.SECRET + "\n", access="restricted")
        code, out, _ = p.link().reconcile(reviewed_by=tw.SECRET)
        self.assertEqual(code, 2, out)
        self.assertNotIn("chairman", out)

    # Versions.

    def test_a_list_reviewed_against_another_version_is_refused(self):
        for pin in ("extraction_sha256", "workbook_sha256", "profile_sha256", "protected_columns"):
            code, out, _ = Project(self).link().reconcile(**{pin: [] if pin == "protected_columns" else "0" * 64})
            self.assertEqual(code, 2, out)
            self.assertIn("reviewed against another version", out)

    def test_a_changed_file_is_refused(self):
        for name in ("limits.xlsx", "memo.md"):
            p = Project(self).link()
            p.candidates()
            with open(p.dir / name, "ab") as f:
                f.write(b"\n")
            code, out, _ = p.reconcile()
            self.assertEqual(code, 2, out)

    def test_the_protected_columns_reviewed_are_exactly_the_ones_protected(self):
        for listed, code in ((["D", "D"], 2), (["E"], 2), (["D", "E", "F"], 2), ([4, 5], 2), ("DE", 2),
                             (["E", "D"], 1)):
            got, out, _ = Project(self, protected=("D", "E")).link().reconcile(protected_columns=listed)
            self.assertEqual(got, code, (listed, out))

    def test_an_extraction_report_changed_since_the_review_is_refused(self):
        # Even one whose every item still replays: only the reviewed report says what the extraction found.
        p = Project(self).link(text=SECOND, record="00456")
        p.candidates(FIRST)
        reviewed = tw.sha((p.dir / "candidates.json").read_bytes())
        p.candidates(FIRST, SECOND)
        code, out, _ = p.reconcile(extraction_sha256=reviewed)
        self.assertEqual(code, 2, out)
        self.assertIn("reviewed against another version", out)

    def test_an_extraction_report_that_does_not_replay_is_refused(self):
        for old, new in (("five thousand", "four thousand"), ('"extraction": "done"', '"extraction": "skipped"'),
                         ('"sha256": "', '"sha256": "0')):
            p = Project(self).link()
            path = p.candidates()
            path.write_text(path.read_text(encoding="utf-8").replace(old, new), encoding="utf-8", newline="\n")
            code, out, _ = p.reconcile()
            self.assertEqual(code, 2, (new, out))
            self.assertNotIn("four thousand", out)

    def test_the_place_of_a_clause_is_worked_out_again(self):
        p = Project(self).link(states=5000, unit="USD")
        path = p.candidates()
        path.write_text(path.read_text(encoding="utf-8").replace('"lines": [3, 3]', '"lines": [88, 99]'), encoding="utf-8", newline="\n")
        _, out, report = p.reconcile()
        self.assertEqual(report["pairs"][0]["document"]["lines"], [3, 3], out)

    # Running again.

    def test_running_again_adds_nothing(self):
        p = Project(self).link(states=4000, unit="USD")
        p.reconcile("one.json")
        first = p.written
        p.reconcile("two.json")
        self.assertEqual(first, p.written)
        code, out, report = p.reconcile("three.json", previous="one.json")
        self.assertEqual((code, len(report["pairs"]), report["pairs"][0]["since_previous"]), (1, 1, "unchanged"), out)

    def test_a_changed_account_points_to_the_earlier_one_and_leaves_it(self):
        p = Project(self).link(states=5000, unit="USD")
        p.reconcile("one.json")
        first = p.written
        p.set_workbook(rows=[tw.ROWS[0], ("00123", 6000, True, None, 1, "raised")])
        code, out, report = p.reconcile("two.json", previous="one.json")
        pair = report["pairs"][0]
        self.assertEqual((code, pair["outcome"], pair["since_previous"]), (1, "conflicts", "changed"), out)
        self.assertEqual(report["previous"], {"sha256": tw.sha(first.encode())})
        self.assertTrue(any("link 1 changed" in line for line in report["to_review"]))
        self.assertEqual((p.dir / "one.json").read_text(encoding="utf-8"), first)

    def test_a_pair_is_known_by_its_links_name_whatever_changed(self):
        p = Project(self, protected=("D", "E"))
        p.link(states=5000, unit="USD").link(text=SECOND, states=5000, unit="USD").link(column="D")
        p.reconcile("one.json")
        # The second reading changes, the third link goes, and a fourth joins the same clause to another column.
        p.links[1]["states"] = "9000"
        p.links[2] = {**p.links[2], "id": 4, "column": "E"}
        _, out, report = p.reconcile("two.json", previous="one.json")
        self.assertEqual([(e["link"], e["since_previous"]) for e in report["pairs"]],
                         [(1, "unchanged"), (2, "changed"), (4, "new")], out)
        self.assertTrue(any("pair 3 of the previous report is not in this one" in line for line in report["to_review"]))

    def test_a_column_protected_since_is_a_changed_pair(self):
        p = Project(self, protected=())
        p.link(column="E", states=91000, unit="USD").reconcile("one.json")
        p.sources[0]["protected_columns"] = ["E"]
        _, out, report = p.reconcile("two.json", previous="one.json")
        pair = report["pairs"][0]
        self.assertEqual((pair["outcome"], pair["since_previous"]), ("denied", "changed"), out)

    def test_nothing_from_the_previous_report_is_shown(self):
        # Its cells may be protected since.
        p = Project(self, protected=())
        p.link(column="E", states=91000, unit="USD").reconcile("one.json")
        self.assertIn("91000", p.written)
        p.sources[0]["protected_columns"] = ["E"]
        code, out, report = p.reconcile("two.json", previous="one.json")
        self.assertEqual((code, report["pairs"][0]["outcome"]), (1, "denied"), out)
        for hidden in ("91000", "salary", "E2"):
            self.assertNotIn(hidden, tw.shown(p.written, out))

    def test_a_previous_report_of_another_kind_is_refused(self):
        p = Project(self).link()
        p.reconcile("one.json")
        whole = p.written
        for body in ("[]", "{", '{"reconciliation": "ontology-reconciliation/1"}', '{"pairs": []}',
                     '{"reconciliation": "ontology-reconciliation/1", "pairs": [{"document": 5}]}',
                     whole.replace('"value": 5000', '"value": 5001'), whole.replace("5000", "5000.0"),
                     whole.replace("\n", "\r\n"), whole + " ", whole.replace('"proposed"', '"approved"'),
                     whole.replace("reconciliation/1", "reconciliation/2")):
            self.assertNotEqual(body, whole)
            p.file("old.json", body)
            code, out, _ = p.reconcile("new.json", previous="old.json")
            self.assertEqual(code, 2, (body, out))

    def test_a_whole_previous_report_of_another_version_is_refused(self):
        p = Project(self).link()
        p.reconcile("one.json")
        data = json.loads(p.written)
        del data["digest"]
        data["reconciliation"] = "ontology-reconciliation/2"
        (p.dir / "old.json").write_bytes(reconcile.sealed(data))
        code, out, _ = p.reconcile("two.json", previous="old.json")
        self.assertEqual(code, 2, out)

    def test_a_run_without_openpyxl_checks_and_keeps_the_place_of_the_previous_report(self):
        p = Project(self).link()
        p.reconcile("one.json")
        first, blocked = p.written, {"BLOCK_OPENPYXL": "1"}
        code, out, report = p.reconcile("two.json", previous="one.json", env=blocked)
        self.assertEqual((code, report["previous"]), (3, {"sha256": tw.sha(first.encode())}), out)
        code, out, _ = p.reconcile("three.json", previous="two.json")
        self.assertEqual(code, 2, out)
        self.assertIn("compared nothing", out)
        for name in ("missing.json", "memo.md"):
            code, out, _ = p.reconcile("four.json", previous=name, env=blocked)
            self.assertEqual(code, 2, out)

    # Inputs and outputs.

    def test_a_report_too_large_to_read_again_is_not_written(self):
        p = Project(self).link()
        p.candidates()
        sources, listing = p.write_sources(), p.identifiers()
        with unittest.mock.patch.object(extract, "REPORT_LIMIT", 1500), self.assertRaises(reconcile.Invalid) as caught:
            reconcile.run(sources, p.dir / "candidates.json", p.dir / "profile.toml", listing, p.dir / "out.json")
        self.assertIn("larger", str(caught.exception))
        self.assertFalse((p.dir / "out.json").exists())

    def test_an_existing_report_is_never_replaced(self):
        p = Project(self).link()
        p.file("reconciled.json", "mine")
        code, out, _ = p.reconcile()
        self.assertEqual((code, (p.dir / "reconciled.json").read_text(encoding="utf-8")), (2, "mine"), out)

    def test_an_identifier_list_that_is_not_clear_is_refused(self):
        for link in ({"unit": "USD"}, {"type": "number"}, {"states": "5000", "type": "duration"},
                     {"states": "yes", "type": "boolean"}, {"states": "2026-02-30", "type": "date"},
                     {"states": "2026-03-01T06:00:00", "type": "date"}, {"states": "5000", "type": "time"}, {"id": 0},
                     {"id": True}, {"id": "PayrollCode"}, {"column": "b"},
                     {"column": "F"}, {"record": ""}, {"chars": [5, 2]}, {"chars": [0, True]}, {"outcome": "agrees"}):
            code, out, _ = Project(self).link(**{k: v for k, v in link.items() if k != "chars"}) \
                .with_chars(link.get("chars")).reconcile()
            self.assertEqual(code, 2, (link, out))
        for changed in ({}, {"identifiers": "ontology-identifiers/2"}):
            p = Project(self)
            code, out, _ = (p.link() if changed else p).reconcile(**changed)
            self.assertEqual(code, 2, out)

    def test_the_template_is_a_list_the_tool_accepts(self):
        p = Project(self).link()
        p.candidates()
        text = (HERE.parent / "templates" / "identifiers.toml").read_text(encoding="utf-8")
        self.assertIn("protected_columns = []", text)
        text = text.replace("protected_columns = []", 'protected_columns = ["E"]')
        for pin in ("extraction", "workbook", "profile"):
            line = next(x for x in p.identifiers().read_text(encoding="utf-8").splitlines() if x.startswith(pin))
            text = re.sub(rf"{pin}_sha256 = '0+'", line, text)
        filled = p.file("filled.toml", text)
        code, out = reconcile.run(p.write_sources(), p.dir / "candidates.json", p.dir / "profile.toml", filled,
                                  p.dir / "out.json")
        self.assertEqual(json.loads((p.dir / "out.json").read_text(encoding="utf-8"))["pairs"][0]["outcome"], "agrees", out)

    def test_a_clause_with_two_labels_is_one_account(self):
        p = Project(self).link()
        path = p.candidates(FIRST, FIRST)
        data = json.loads(path.read_text(encoding="utf-8"))
        data["items"][1]["label"] = "term"
        path.write_text(json.dumps(data), encoding="utf-8", newline="\n")
        _, out, report = p.reconcile()
        self.assertEqual((len(report["pairs"]), report["pairs"][0]["document"]["labels"]), (1, ["claim", "term"]), out)

    def test_what_the_workbook_leaves_to_settle_is_carried(self):
        p = Project(self, formats={"B2": "000000"})
        _, out, _, report = self.one(p, states=5000, unit="USD")
        self.assertTrue(any("leading zeros" in line for line in report["to_review"]), out)


class WithoutOpenpyxl(unittest.TestCase):
    def test_a_missing_openpyxl_is_reported_and_compares_nothing(self):
        p = tw.Project(self)
        with zipfile.ZipFile(p.dir / "limits.xlsx", "w") as z:
            z.writestr("xl/workbook.xml", "not opened without openpyxl")
        p.entry("W1", "limits.xlsx", "workbook")
        p.document("S1", "memo.md", MEMO)
        p.__class__, p.links = Project, []
        code, out, report = p.link(states=5000, unit="USD").reconcile(env={"BLOCK_OPENPYXL": "1"})
        self.assertEqual((code, report["intake"], report["pairs"]), (3, "skipped", []), out)
        self.assertIn("by hand", out)


@TOGETHER
class FromBothTools(unittest.TestCase):
    def test_a_spacy_candidate_joins_a_cell(self):
        p = Project(self)
        p.file("patterns.toml", 'patterns = "ontology-patterns/1"\nlanguage = "en"\napproved_by = "credit steward"\n'
                                '\n[[pattern]]\nid = "LIMIT"\nlabel = "claim"\nphrase = "limit for account"\n')
        code, out = extract.run(p.write_sources(), p.dir / "patterns.toml", "S1", p.dir / "candidates.json")
        self.assertEqual(code, 1, out)   # the protected column is noted for a person to check
        code, out, report = p.link(states=4000, unit="USD").reconcile()
        self.assertEqual((code, report["pairs"][0]["outcome"]), (1, "conflicts"), out)


# The outcome of a pair, over every combination of its facts.

def outcome_rule(denied: bool, rows: int, sure: bool, has_value: bool, comparable: bool, equal: bool) -> str:
    """Each combination of facts has exactly one outcome.

    pre: rows >= 0
    post: (__return__ == "denied") == denied
    post: (__return__ == "missing") == (not denied and rows == 0)
    post: (__return__ == "held") == (not denied and (rows > 1 or (rows == 1 and not sure)))
    post: denied or rows != 1 or not sure or (__return__ == "no value") == (not has_value)
    post: denied or rows != 1 or not sure or (__return__ == "not compared") == (has_value and not comparable)
    post: denied or rows != 1 or not sure or (__return__ == "agrees") == (has_value and comparable and equal)
    post: denied or rows != 1 or not sure or (__return__ == "conflicts") == (has_value and comparable and not equal)
    """
    return reconcile.outcome(denied, rows, sure, has_value, comparable, equal)


class Outcome(unittest.TestCase):
    def test_every_combination_has_the_outcome_expected(self):
        yes_no = (False, True)
        for denied, rows, sure, value, comparable, equal in itertools.product(yes_no, (0, 1, 2), *[yes_no] * 4):
            expected = ("denied" if denied else "missing" if rows == 0 else "held" if rows > 1 or not sure else
                        "no value" if not value else
                        "not compared" if not comparable else "agrees" if equal else "conflicts")
            self.assertEqual(outcome_rule(denied, rows, sure, value, comparable, equal), expected)


if __name__ == "__main__":
    unittest.main()
