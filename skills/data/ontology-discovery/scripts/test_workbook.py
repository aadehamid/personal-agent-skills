"""Tests for workbook.py: reading one sheet of a permitted workbook as typed, located evidence.

Run from this folder. With openpyxl (the pinned version in ../SOURCES.md):
    uv run --no-project --python=">=3.11" --with openpyxl==3.1.5 --with et-xmlfile==2.0.0 python -m unittest test_workbook
Without it, the tests that need it skip and the rest run; REQUIRE_OPENPYXL=1 turns that skip into a failure.
"""
import datetime
import hashlib
import importlib.util
import io
import itertools
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
import warnings
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import workbook  # noqa: E402

HAVE_OPENPYXL = importlib.util.find_spec("openpyxl") is not None
NEEDS_OPENPYXL = unittest.skipUnless(HAVE_OPENPYXL or os.environ.get("REQUIRE_OPENPYXL") == "1",
                                     "openpyxl is not installed (set REQUIRE_OPENPYXL=1 to fail instead)")

SECRET = "The chairman alone signs every secured loan for his own projects."

# Each run of workbook.py goes through this wrapper: it makes every network attempt fail and says so on stderr.
WRAPPER = r"""
import os, runpy, socket, sys
def refuse(*args, **kwargs):
    sys.stderr.write("NETWORK ATTEMPT\n")
    raise OSError("network denied by the test")
socket.socket.connect = refuse
socket.create_connection = refuse
socket.getaddrinfo = refuse
if os.environ.get("BLOCK_OPENPYXL"):
    sys.modules["openpyxl"] = None
script = sys.argv[1]
sys.argv = sys.argv[1:]
sys.path.insert(0, os.path.dirname(script))
runpy.run_path(script, run_name="__main__")
"""

# The sheet the tests use: an account key held as text with leading zeros, a limit in US dollars, a flag, a date,
# a protected column and a column the profile does not read.
ROWS = [
    ("Account", "Limit", "Secured", "Reviewed", "Owner salary", "Notes"),
    ("00123", 5000, True, datetime.date(2026, 3, 1), 91000, "first"),
    ("00456", None, False, datetime.date(2026, 4, 1), 87000, "limit not yet set"),
    ("00789", 12500.5, True, None, 99000, "third"),
]
COLUMNS = [("A", "account", "text", None), ("B", "limit", "number", "USD"), ("C", "secured", "boolean", None),
           ("D", "reviewed", "date", None), ("E", "owner salary", "integer", "USD")]


def sha(data):
    return hashlib.sha256(data).hexdigest()


def shown(report, out=""):
    """A report (its text, or its data) and the console, without the digests in the report's own digest fields: a run
    of digits can turn up in one by chance, which says nothing about the workbook."""
    text = report if isinstance(report, str) else json.dumps(report)
    return re.sub(r'"(sha256|digest)": "[0-9a-f]{64}"', r'"\1": ""', text) + out


def toml_value(v):
    if isinstance(v, str):
        return json.dumps(v, ensure_ascii=False)
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, list):
        return "[" + ", ".join(toml_value(x) for x in v) + "]"
    return str(v)


def make_workbook(path, rows=ROWS, sheet="Limits", formats=None, formulas=None):
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = sheet
    for r in rows:
        ws.append(list(r))
    for ref, fmt in (formats or {}).items():
        ws[ref].number_format = fmt
    for ref, formula in (formulas or {}).items():
        ws[ref] = formula
    wb.save(path)
    return path


PIVOT = '''<pivotTableDefinition xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" name="P"
 cacheId="1" dataCaption="Values"><location ref="B2:B3" firstHeaderRow="1" firstDataRow="1" firstDataCol="0"/>
</pivotTableDefinition>'''
PIVOT_CACHE = '''<pivotCacheDefinition xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"
 recordCount="0"><cacheSource type="worksheet"><worksheetSource ref="E1:E3" sheet="Limits"/></cacheSource>
<cacheFields count="1">
<cacheField name="Pay" numFmtId="0"><sharedItems/></cacheField></cacheFields></pivotCacheDefinition>'''
RELS = '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">{}</Relationships>'
REL = ('<Relationship Id="{}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/{}" '
       'Target="{}"/>')


def raw_workbook(path, cells, after="", pivot=False, twin=False, from_1904=False, strings=None, parts=None):
    """A workbook whose first sheet, Limits, holds the given sheet XML: for cells openpyxl never writes itself, such
    as a formula with a saved result or an array formula's spill. Style 1 is a date format, style 2 is 00000.
    pivot adds a pivot table to the sheet; twin adds a second sheet named limits; from_1904 counts days from 1904;
    strings is the shared-string table; parts maps a part's name to a function that changes its bytes, or to a
    second copy of it."""
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Limits"
    ws["A1"].number_format, ws["A2"].number_format = "yyyy-mm-dd", "00000"
    if twin:
        wb.create_sheet("other")
    if from_1904:
        wb.epoch = openpyxl.utils.datetime.CALENDAR_MAC_1904
    built, out = io.BytesIO(), io.BytesIO()
    wb.save(built)
    with zipfile.ZipFile(built) as src, zipfile.ZipFile(out, "w") as z:
        for info in src.infolist():
            data = src.read(info)
            if info.filename == "xl/worksheets/sheet1.xml":
                body = re.sub(r"<sheetData>.*</sheetData>", lambda _: f"<sheetData>{cells}</sheetData>{after}",
                              data.decode(), flags=re.S)
                data = body.encode()
            elif info.filename == "xl/workbook.xml":
                data = data.replace(b'name="other"', b'name="limits"')
                if pivot:
                    data = data.replace(b"</workbook>", b'<pivotCaches><pivotCache cacheId="1" xmlns:r="http://schemas.'
                                        b'openxmlformats.org/officeDocument/2006/relationships" r:id="rIdP"/>'
                                        b"</pivotCaches></workbook>")
            elif info.filename == "xl/_rels/workbook.xml.rels" and pivot:
                link = REL.format("rIdP", "pivotCacheDefinition", "/xl/pivotCache/pivotCacheDefinition1.xml")
                data = data.replace(b"</Relationships>", link.encode() + b"</Relationships>")
            if info.filename == "xl/_rels/workbook.xml.rels" and strings is not None:
                link = REL.format("rIdS", "sharedStrings", "/xl/sharedStrings.xml")
                data = data.replace(b"</Relationships>", link.encode() + b"</Relationships>")
            change = (parts or {}).get(info.filename)
            if callable(change):
                data = change(data)
            elif change is not None:
                z.writestr(info.filename, change)
            z.writestr(info, data)
        if strings is not None:   # openpyxl writes every text inside its cell, so it never makes this part
            items = "".join(f"<si><t>{t}</t></si>" for t in strings)
            z.writestr("xl/sharedStrings.xml", f'<sst xmlns="{workbook.MAIN[1:-1]}">{items}</sst>')
        if pivot:
            z.writestr("xl/pivotCache/pivotCacheDefinition1.xml", PIVOT_CACHE)
            z.writestr("xl/pivotTables/pivotTable1.xml", PIVOT)
            z.writestr("xl/worksheets/_rels/sheet1.xml.rels",
                       RELS.format(REL.format("rId1", "pivotTable", "/xl/pivotTables/pivotTable1.xml")))
            z.writestr("xl/pivotTables/_rels/pivotTable1.xml.rels",
                       RELS.format(REL.format("rId1", "pivotCacheDefinition",
                                              "/xl/pivotCache/pivotCacheDefinition1.xml")))
    path.write_bytes(out.getvalue())


class Project:
    """A temporary folder with a workbook, documents, a sources record and a workbook profile."""

    def __init__(self, case):
        self.case = case
        self.dir = Path(tempfile.mkdtemp())
        case.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)
        self.sources = []

    def file(self, name, data):
        path = self.dir / name
        path.write_bytes(data.encode("utf-8") if isinstance(data, str) else data)
        return path

    def entry(self, sid, name, kind, **extra):
        path = self.dir / name
        entry = {"id": sid, "path": name, "sha256": sha(path.read_bytes()), "version": f"{sid} issue 7",
                 "title": f"{sid} credit limits", "kind": kind, "access": "permitted", **extra}
        self.sources.append({k: v for k, v in entry.items() if v is not None})
        return self.sources[-1]

    def workbook(self, sid="W1", name="limits.xlsx", protected=("E",), **kwargs):
        make_workbook(self.dir / name, **kwargs)
        return self.entry(sid, name, "workbook", protected_columns=list(protected) if protected else None)

    def raw(self, cells, after="", protected=("E",), **kwargs):
        raw_workbook(self.dir / "limits.xlsx", cells, after, **kwargs)
        return self.entry("W1", "limits.xlsx", "workbook", protected_columns=list(protected) if protected else None)

    def document(self, sid, name, data, **extra):
        self.file(name, data)
        return self.entry(sid, name, "original", **extra)

    def write_sources(self):
        body = 'sources = "ontology-sources/1"\n'
        for s in self.sources:
            body += "\n[[source]]\n" + "".join(f"{k} = {toml_value(v)}\n" for k, v in s.items())
        return self.file("sources.toml", body)

    def profile(self, columns=COLUMNS, sheet="Limits", key="A", header_row=1, extra=""):
        body = (f'profile = "ontology-workbook-profile/1"\nsource = "W1"\nsheet = {toml_value(sheet)}\n'
                f'header_row = {header_row}\nkey = {toml_value(key)}\nreviewed_by = "credit steward"\n{extra}')
        for column, name, kind, unit in columns:
            body += (f"\n[[column]]\ncolumn = {toml_value(column)}\nname = {toml_value(name)}\n"
                     f"type = {toml_value(kind)}\n")
            if unit:
                body += f"unit = {toml_value(unit)}\n"
        return self.file("profile.toml", body)

    def run(self, *args, env=None):
        r = subprocess.run([sys.executable, "-c", WRAPPER, str(HERE / "workbook.py"), *map(str, args)],
                           capture_output=True, text=True, cwd=self.dir,
                           env={"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "PYTHONDONTWRITEBYTECODE": "1",
                                **(env or {})}, encoding="utf-8")
        self.case.assertNotIn("NETWORK ATTEMPT", r.stderr)
        self.case.assertNotIn("Traceback", r.stderr)
        return r.returncode, r.stdout + r.stderr

    def intake(self, report="cells.json", env=None, profile=True):
        if profile and not (self.dir / "profile.toml").exists():
            self.profile()
        code, out = self.run("--sources", self.write_sources(), "--profile", self.dir / "profile.toml",
                             "--report", self.dir / report, env=env)
        path = self.dir / report
        data = json.loads(path.read_text(encoding="utf-8")) if code != 2 and path.exists() else None
        return code, out, data


def record(report, rid):
    found = [r for r in report["records"] if r["id"] == rid]
    assert len(found) == 1, (rid, report["records"])
    return found[0]


@NEEDS_OPENPYXL
class Intake(unittest.TestCase):
    def test_only_digest_fields_are_left_out_of_a_search_for_a_protected_value(self):
        digest = "91000".ljust(64, "a")
        self.assertNotIn("91000", shown({"source": {"sha256": digest}, "digest": digest}))
        self.assertIn("91000", shown({"cells": {"notes": {"value": digest}}}))
        self.assertIn("91000", shown({}, f"cell B2: {digest}"))

    def test_types_leading_zeros_units_and_cell_references_are_kept(self):
        p = Project(self)
        w = p.workbook()
        code, out, report = p.intake()
        self.assertIn(code, (0, 1), out)
        self.assertEqual(report["workbook"], workbook.REPORT_VERSION)
        self.assertEqual(report["source"], {"id": "W1", "sha256": w["sha256"], "version": "W1 issue 7",
                                            "title": "W1 credit limits"})
        self.assertEqual(report["sheet"], "Limits")
        first = record(report, "00123")
        self.assertEqual(first["row"], 2)
        self.assertEqual(first["cells"]["account"], {"cell": "A2", "type": "text", "value": "00123",
                                                     "number_format": "General"})
        self.assertEqual(first["cells"]["limit"], {"cell": "B2", "type": "number", "value": 5000,
                                                   "number_format": "General", "unit": "USD"})
        self.assertEqual(first["cells"]["secured"]["value"], True)
        self.assertEqual(first["cells"]["secured"]["type"], "boolean")
        self.assertEqual(first["cells"]["reviewed"]["value"], "2026-03-01")
        self.assertEqual(first["cells"]["reviewed"]["type"], "date")
        self.assertEqual(record(report, "00789")["cells"]["limit"]["value"], 12500.5)

    def test_an_empty_cell_is_empty_never_zero(self):
        p = Project(self)
        p.workbook()
        code, out, report = p.intake()
        cell = record(report, "00456")["cells"]["limit"]
        self.assertEqual(cell, {"cell": "B3", "type": "empty", "value": None, "unit": "USD"})
        self.assertEqual(record(report, "00789")["cells"]["reviewed"]["type"], "empty")
        self.assertFalse([c for r in report["records"] for c in r["cells"].values()
                          if type(c["value"]) in (int, float) and c["value"] == 0])

    def test_a_number_shown_with_leading_zeros_keeps_its_value_and_format(self):
        rows = [ROWS[0], (123, 5000, True, None, 1, "x")]
        p = Project(self)
        p.workbook(rows=rows, formats={"A2": "00000"})
        code, out, report = p.intake()
        self.assertEqual(code, 1, out)
        r = record(report, "123")
        self.assertEqual(r["cells"]["account"], {"cell": "A2", "type": "number", "value": 123,
                                                 "number_format": "00000"})
        self.assertTrue(any("A2" in line and "display format" in line for line in report["to_review"]),
                        report["to_review"])

    def test_a_value_of_another_type_is_kept_as_it_is_and_listed(self):
        rows = [ROWS[0], ("00123", "five thousand", True, None, 1, "x")]
        p = Project(self)
        p.workbook(rows=rows)
        code, out, report = p.intake()
        self.assertEqual(code, 1, out)
        self.assertEqual(record(report, "00123")["cells"]["limit"]["value"], "five thousand")
        self.assertEqual(record(report, "00123")["cells"]["limit"]["type"], "text")
        self.assertTrue(any("B2" in line and "number" in line for line in report["to_review"]), report["to_review"])

    def test_a_formula_without_a_saved_result_is_unresolved(self):
        rows = [ROWS[0], ("00123", None, True, None, 1, "x")]
        p = Project(self)
        p.workbook(rows=rows, formulas={"B2": "=2500*2"}, protected=None)
        code, out, report = p.intake()
        self.assertEqual(code, 1, out)
        cell = record(report, "00123")["cells"]["limit"]
        self.assertEqual(cell["formula"], "=2500*2")
        self.assertEqual(cell["type"], "unresolved")
        self.assertIsNone(cell["value"])
        self.assertTrue(any("B2" in line and "formula" in line for line in report["to_review"]))

    def test_a_protected_column_is_denied_and_never_shown(self):
        p = Project(self)
        p.workbook()
        code, out, report = p.intake()
        blob = json.dumps(report) + out
        for value in ("91000", "87000", "99000", "Owner salary", "owner salary"):
            self.assertNotIn(value, blob)
        self.assertEqual(report["denied_columns"], 1)
        self.assertTrue(all("owner salary" not in r["cells"] for r in report["records"]))
        self.assertTrue(any("1 column is protected" in line for line in report["to_review"]), report["to_review"])

    def test_no_formula_result_is_shown_beside_a_protected_column(self):
        # B2 copies the salary, B3 copies it through B2, and C2 does not touch it: tracing which formulas do is a
        # list that is never finished, so none is shown, and neither is its text.
        p = Project(self)
        p.raw('<row r="1"/><row r="2"><c r="A2" t="inlineStr"><is><t>K1</t></is></c><c r="B2"><f>E2</f><v>91000</v></c>'
              '<c r="C2" t="b"><f>1=1</f><v>1</v></c><c r="E2"><v>91000</v></c></row>'
              '<row r="3"><c r="A3" t="inlineStr"><is><t>K2</t></is></c><c r="B3"><f>B2</f><v>91000</v></c></row>')
        code, out, report = p.intake()
        self.assertEqual(code, 1, out)
        self.assertNotIn("91000", shown(report, out))
        self.assertNotIn("=", json.dumps([r["cells"] for r in report["records"]]))
        for rid, name in (("K1", "limit"), ("K1", "secured"), ("K2", "limit")):
            self.assertEqual(record(report, rid)["cells"][name]["type"], "withheld")
        self.assertTrue(any("cells B2, C2 and B3" in line and "formula" in line for line in report["to_review"]),
                        report["to_review"])

    def test_an_array_result_beside_a_protected_column_is_withheld_in_every_cell_it_fills(self):
        # Only B2 holds the formula. B3 and B4 hold the salaries as plain numbers.
        rows = "".join(f'<row r="{n}"><c r="A{n}" t="inlineStr"><is><t>K{n}</t></is></c>{b}</row>' for n, b in (
            (2, '<c r="B2"><f t="array" ref="B2:B4">E2:E4</f><v>91000</v></c>'),
            (3, '<c r="B3"><v>87000</v></c>'), (4, '<c r="B4"><v>99000</v></c>'), (5, '<c r="B5"><v>12</v></c>')))
        p = Project(self)
        p.raw(rows)
        code, out, report = p.intake()
        for value in ("91000", "87000", "99000"):
            self.assertNotIn(value, shown(report, out))
        self.assertEqual(record(report, "K4")["cells"]["limit"]["type"], "withheld")
        self.assertEqual(record(report, "K5")["cells"]["limit"]["value"], 12)

    def test_a_data_table_result_beside_a_protected_column_is_withheld(self):
        # The data table starts in a column the profile does not read, and fills one it does.
        p = Project(self)
        p.raw('<row r="2"><c r="A2" t="inlineStr"><is><t>K1</t></is></c>'
              '<c r="C2"><f t="dataTable" ref="B2:C2" dt2D="0" dtr="0" r1="E1"/><v>1</v></c>'
              '<c r="B2"><v>91000</v></c></row>')
        p.profile(columns=COLUMNS[:2])
        code, out, report = p.intake()
        self.assertNotIn("91000", shown(report, out))
        self.assertEqual(record(report, "K1")["cells"]["limit"]["type"], "withheld")

    def test_a_warning_from_the_reader_never_shows_a_protected_value(self):
        # openpyxl warns, with the value, about a date it cannot convert.
        p = Project(self)
        p.raw('<row r="2"><c r="A2" t="inlineStr"><is><t>K1</t></is></c><c r="E2" s="1"><v>91000919191</v></c></row>')
        code, out, report = p.intake()
        self.assertIn(code, (0, 1), out)
        self.assertNotIn("91000919191", shown(report, out))

    def test_a_formula_keeps_its_text_and_saved_result_when_nothing_is_protected(self):
        p = Project(self)
        p.raw('<row r="2"><c r="A2" t="inlineStr"><is><t>K1</t></is></c><c r="B2"><f>2500*2</f><v>5000</v></c></row>',
              protected=None)
        code, out, report = p.intake()
        self.assertEqual(record(report, "K1")["cells"]["limit"],
                         {"cell": "B2", "type": "number", "value": 5000, "number_format": "General", "unit": "USD",
                          "formula": "=2500*2"})
        self.assertEqual(code, 0, report["to_review"])

    def test_a_cell_under_a_merged_cell_is_not_called_empty(self):
        rows = '<row r="2"><c r="A2" t="inlineStr"><is><t>K1</t></is></c><c r="B2"><v>5</v></c></row>' \
               '<row r="3"><c r="A3" t="inlineStr"><is><t>K2</t></is></c></row>'
        p = Project(self)
        p.raw(rows, after='<mergeCells count="1"><mergeCell ref="B2:B3"/></mergeCells>')
        code, out, report = p.intake()
        self.assertEqual(record(report, "K2")["cells"]["limit"]["type"], "merged")
        self.assertTrue(any("B3" in line and "merged" in line for line in report["to_review"]), report["to_review"])

    def test_a_number_or_date_the_reader_cannot_hold_is_unresolved(self):
        p = Project(self)
        p.raw('<row r="2"><c r="A2" t="inlineStr"><is><t>K1</t></is></c><c r="B2"><v>1E999</v></c>'
              '<c r="D2" s="1"><v>-5000</v></c></row>'
              '<row r="3"><c r="A3" t="inlineStr"><is><t>K2</t></is></c><c r="D3" s="1"><v>99999999999</v></c></row>')
        code, out, report = p.intake()
        self.assertEqual(code, 1, out)
        for rid, name in (("K1", "limit"), ("K1", "reviewed"), ("K2", "reviewed")):
            cell = record(report, rid)["cells"][name]
            self.assertEqual((cell["type"], cell["value"]), ("unresolved", None), (rid, name))

    def test_a_spreadsheet_error_is_shown_as_an_error(self):
        p = Project(self)
        p.raw('<row r="2"><c r="A2" t="inlineStr"><is><t>K1</t></is></c><c r="B2" t="e"><v>#N/A</v></c></row>')
        code, out, report = p.intake()
        cell = record(report, "K1")["cells"]["limit"]
        self.assertEqual((cell["type"], cell["value"]), ("error", "#N/A"))
        self.assertTrue(any("B2" in line and "error" in line for line in report["to_review"]))

    def test_a_date_with_a_time_keeps_the_time(self):
        rows = [ROWS[0], ("K1", 1, True, datetime.datetime(2026, 3, 1, 14, 30), 1, "x")]
        p = Project(self)
        p.workbook(rows=rows)
        code, out, report = p.intake()
        cell = record(report, "K1")["cells"]["reviewed"]
        self.assertEqual((cell["type"], cell["value"]), ("datetime", "2026-03-01T14:30:00"))
        self.assertTrue(any("D2" in line for line in report["to_review"]))

    def test_a_number_and_a_text_that_read_alike_are_one_identifier_and_held(self):
        rows = [ROWS[0], ("123", 1, True, None, 1, "x"), (123, 2, True, None, 1, "y")]
        p = Project(self)
        p.workbook(rows=rows)
        code, out, report = p.intake()
        self.assertEqual({r["status"] for r in report["records"]}, {"held: the identifier repeats"})

    def test_a_restricted_workbook_elsewhere_in_the_record_asks_a_person_to_check(self):
        p = Project(self)
        p.workbook()
        make_workbook(p.dir / "other.xlsx", rows=[("a",), ("b",)])
        p.entry("W2", "other.xlsx", "workbook", access="restricted")
        code, out, report = p.intake()
        self.assertEqual(code, 1, out)
        self.assertIn(workbook.tc.WORKBOOK_NOTE, report["to_review"])

    def test_a_sheet_with_more_rows_than_the_limit_is_refused(self):
        p = Project(self)
        p.workbook()
        old = workbook.ROW_LIMIT
        workbook.ROW_LIMIT = 3
        self.addCleanup(setattr, workbook, "ROW_LIMIT", old)
        with self.assertRaises(workbook.Invalid) as caught:
            workbook.run(p.write_sources(), p.profile(), p.dir / "cells.json")
        self.assertIn("rows", str(caught.exception))
        self.assertFalse((p.dir / "cells.json").exists())

    def test_a_workbook_the_reader_cannot_open_is_an_input_error_without_its_words(self):
        p = Project(self)
        with zipfile.ZipFile(p.dir / "limits.xlsx", "w") as z:
            z.writestr("chairman.xml", "<x/>")
        p.entry("W1", "limits.xlsx", "workbook")
        code, out, _ = p.intake()
        self.assertEqual(code, 2, out)
        self.assertNotIn("chairman", out)

    def test_columns_the_profile_does_not_name_are_not_read(self):
        p = Project(self)
        p.workbook()
        code, out, report = p.intake()
        self.assertNotIn("limit not yet set", shown(report, out))
        self.assertEqual(report["unread_columns"], 1)

    def test_repeat_intake_gives_the_same_records_and_approves_nothing(self):
        p = Project(self)
        p.workbook()
        code1, out1, first = p.intake("first.json")
        code2, out2, second = p.intake("second.json")
        self.assertEqual(first, second)
        ids = [r["id"] for r in first["records"]]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual({r["status"] for r in first["records"]}, {"proposed"})
        self.assertNotIn("approved", json.dumps(first))

    def test_a_repeated_identifier_is_held_and_not_merged(self):
        rows = [ROWS[0], ("00123", 5000, True, None, 1, "x"), ("00123", 7000, True, None, 1, "y")]
        p = Project(self)
        p.workbook(rows=rows)
        code, out, report = p.intake()
        self.assertEqual(code, 1, out)
        held = [r for r in report["records"] if r["id"] == "00123"]
        self.assertEqual([r["row"] for r in held], [2, 3])
        self.assertEqual({r["status"] for r in held}, {"held: the identifier repeats"})
        self.assertTrue(any("00123" not in line and "rows 2 and 3" in line for line in report["to_review"]),
                        report["to_review"])

    def test_a_row_without_an_identifier_is_listed_not_invented(self):
        rows = [ROWS[0], (None, 5000, True, None, 1, "x")]
        p = Project(self)
        p.workbook(rows=rows)
        code, out, report = p.intake()
        self.assertEqual(code, 1, out)
        self.assertEqual(report["records"], [])
        self.assertTrue(any("row 2" in line and "identifier" in line for line in report["to_review"]))

    def test_a_cell_repeating_another_restricted_source_is_withheld(self):
        p = Project(self)
        # The note on the last row repeats the restricted document's words.
        p.workbook(rows=[ROWS[0], ("00123", 5000, True, None, 1, "x"), ("00999", 1, True, None, 1, SECRET)])
        p.document("S9", "private.md", SECRET + "\n", access="restricted")
        p.profile(columns=[*COLUMNS[:4], ("F", "notes", "text", None)])
        code, out, report = p.intake()
        self.assertEqual(code, 1, out)
        self.assertNotIn("chairman", shown(report, out))
        self.assertEqual(record(report, "00999")["cells"]["notes"]["type"], "withheld")
        self.assertIn(workbook.SCREEN_NOTE, report["to_review"])

    def test_the_profile_template_reads_the_sheet_it_describes(self):
        p = Project(self)
        p.workbook(protected=None)
        shutil.copyfile(HERE.parent / "templates" / "workbook-profile.toml", p.dir / "profile.toml")
        code, out, report = p.intake()
        self.assertEqual(code, 0, out)
        self.assertEqual([c["header"]["value"] for c in report["columns"]], ["Account", "Limit"])
        self.assertEqual([r["id"] for r in report["records"]], ["00123", "00456", "00789"])

    def test_an_error_from_the_reader_never_quotes_the_file(self):
        # openpyxl names the missing part: There is no item named 'xl/chairman.xml' in the archive.
        p = Project(self)
        make_workbook(p.dir / "whole.xlsx")
        with zipfile.ZipFile(p.dir / "whole.xlsx") as src, zipfile.ZipFile(p.dir / "limits.xlsx", "w") as z:
            for info in src.infolist():
                z.writestr(info, src.read(info).replace(b"/xl/workbook.xml", b"/xl/chairman.xml"))
        p.entry("W1", "limits.xlsx", "workbook")
        code, out, _ = p.intake()
        self.assertEqual(code, 2, out)
        self.assertIn("cannot be read", out)
        self.assertNotIn("chairman", out)
        self.assertFalse((p.dir / "cells.json").exists())

    def test_a_protected_cell_is_not_even_decoded(self):
        # openpyxl refuses this cell and quotes it: invalid literal for int() with base 10: 'salary91000'.
        p = Project(self)
        p.raw('<row r="2"><c r="A2" t="inlineStr"><is><t>K1</t></is></c><c r="E2"><v>salary91000</v></c></row>')
        with unittest.mock.patch.object(workbook, "stored_value", wraps=workbook.stored_value) as decoded:
            report = p.dir / "cells.json"
            code, out = workbook.run(p.write_sources(), p.profile(), report)
        self.assertEqual(code, 1, out)
        self.assertNotIn("91000", shown(report.read_text(encoding="utf-8"), out))
        self.assertEqual([call.args[1] for call in decoded.call_args_list], [["K1"]])

    KEY = '<c r="A2" t="inlineStr"><is><t>K1</t></is></c>'
    KEY3 = '<c r="A3" t="inlineStr"><is><t>K2</t></is></c>'

    def test_an_array_formula_under_a_merged_cell_still_withholds_what_it_fills(self):
        # openpyxl drops a formula that a merged cell covers, and keeps the result it saved in C3.
        p = Project(self)
        p.raw(f'<row r="2">{self.KEY}<c r="C2"><f t="array" ref="C2:C3">E2:E3</f><v>94123</v></c></row>'
              f'<row r="3">{self.KEY3}<c r="C3"><v>94678</v></c></row>',
              '<mergeCells count="1"><mergeCell ref="B2:C2"/></mergeCells>')
        code, out, report = p.intake()
        self.assertEqual(code, 1, out)
        self.assertNotIn("94678", shown(report, out))
        self.assertEqual(record(report, "K2")["cells"]["secured"]["type"], "withheld")

    def test_a_range_written_backwards_is_still_filled(self):
        for ref in ("C3:C2", "D2:C3", "c2:$C$3"):
            p = Project(self)
            p.raw(f'<row r="2">{self.KEY}<c r="C2"><f t="array" ref="{ref}">E2:E3</f><v>94123</v></c></row>'
                  f'<row r="3">{self.KEY3}<c r="C3"><v>94678</v></c></row>')
            code, out, report = p.intake()
            self.assertEqual(code, 1, out)
            self.assertNotIn("94678", shown(report, out))
            self.assertEqual(record(report, "K2")["cells"]["secured"]["type"], "withheld")

    def test_a_shared_formula_and_a_formula_in_a_cell_without_a_reference_are_withheld(self):
        p = Project(self)
        p.raw(f'<row r="2">{self.KEY}<c r="B2"><f t="shared" ref="B2:B3" si="0">E2</f><v>94123</v></c></row>'
              f'<row r="3">{self.KEY3}<c r="B3"><f t="shared" si="0"/><v>94124</v></c>'
              '<c><f>E3</f><v>94125</v></c></row>')
        code, out, report = p.intake()
        self.assertEqual(code, 1, out)
        self.assertNotRegex(json.dumps(report) + out, "9412[345]")
        self.assertIn("cells B2, B3 and C3: " + workbook.FORMULA_WITHHELD, report["to_review"])

    def test_a_cell_the_file_gives_twice_is_refused(self):
        for cells in ('<c r="B2"><f>E2</f><v>94123</v></c><c r="B2"><v>94123</v></c>',
                      '<c r="B2"><f>E2</f><v>94123</v></c><c r="b2"><v>94123</v></c>'):
            p = Project(self)
            p.raw(f'<row r="2">{self.KEY}{cells}</row>')
            code, out, report = p.intake()
            self.assertEqual(code, 2, out)
            self.assertIn("one cell twice", out)
            self.assertNotIn("94123", out)

    def test_a_pivot_table_beside_a_protected_column_is_refused(self):
        # A pivot table copies values out of other columns, and its cells look typed.
        for protected, expected in ((("E",), 2), ((), 0)):
            p = Project(self)
            p.raw(f'<row r="2">{self.KEY}<c r="B2"><v>94123</v></c></row>', protected=protected, pivot=True)
            p.profile(columns=COLUMNS[:2])
            code, out, _ = p.intake()
            self.assertEqual(code, expected, out)
            self.assertNotIn("94123", out)
            self.assertEqual("pivot table" in out, bool(protected))

    def test_an_error_in_a_cell_with_a_date_format_is_an_error(self):
        p = Project(self)
        p.raw(f'<row r="2">{self.KEY}<c r="D2" s="1" t="e"><v>#N/A</v></c></row>', protected=())
        code, out, report = p.intake()
        cell = record(report, "K1")["cells"]["reviewed"]
        self.assertEqual((cell["type"], cell["value"]), ("error", "#N/A"))

    def test_a_day_the_spreadsheet_calendar_and_the_real_one_name_differently_is_unresolved(self):
        # Excel counts 29 February 1900, a day that never was, so a serial up to 60 has two readings.
        for serial, expected in (("0", "unresolved"), ("-1", "unresolved"), ("59", "unresolved"), ("60", "unresolved"),
                                 ("61", "date")):
            p = Project(self)
            p.raw(f'<row r="2">{self.KEY}<c r="D2" s="1"><v>{serial}</v></c></row>', protected=())
            code, out, report = p.intake()
            cell = record(report, "K1")["cells"]["reviewed"]
            self.assertEqual(cell["type"], expected, serial)
        self.assertEqual(cell["value"], "1900-03-01")

    def test_a_workbook_that_counts_from_1904_is_read_by_its_own_calendar(self):
        for serial, expected in (("-1", ("unresolved", None)), ("60", ("date", "1904-03-01"))):
            p = Project(self)
            p.raw(f'<row r="2">{self.KEY}<c r="D2" s="1"><v>{serial}</v></c></row>', protected=(), from_1904=True)
            code, out, report = p.intake()
            cell = record(report, "K1")["cells"]["reviewed"]
            self.assertEqual((cell["type"], cell["value"]), expected)

    def test_a_date_and_time_stored_as_such_stays_one_at_midnight(self):
        p = Project(self)
        p.raw(f'<row r="2">{self.KEY}<c r="D2" t="d"><v>2026-01-01T00:00:00</v></c></row>'
              f'<row r="3">{self.KEY3}<c r="D3" t="d"><v>1900-02-03</v></c></row>', protected=())
        code, out, report = p.intake()
        cells = [record(report, k)["cells"]["reviewed"] for k in ("K1", "K2")]
        self.assertEqual([(c["type"], c["value"]) for c in cells],
                         [("datetime", "2026-01-01T00:00:00"), ("date", "1900-02-03")])
        self.assertIn("cell D2: holds datetime where the profile expects date; kept as it is", report["to_review"])

    def test_a_formula_whose_saved_result_is_empty_text_has_a_result(self):
        p = Project(self)
        p.raw(f'<row r="2">{self.KEY}<c r="B2" t="str"><f>IF(A2="","x","")</f><v></v></c><c r="C2"><f>A9</f></c></row>',
              protected=())
        code, out, report = p.intake()
        cells = record(report, "K1")["cells"]
        self.assertEqual((cells["limit"]["type"], cells["limit"]["value"]), ("text", ""))
        self.assertEqual(cells["secured"]["type"], "unresolved")

    def test_two_sheets_with_one_name_are_refused(self):
        p = Project(self)
        p.raw(f'<row r="2">{self.KEY}</row>', protected=(), twin=True)
        code, out, _ = p.intake()
        self.assertEqual(code, 2, out)

    def one(self, cell, column="B", protected=(), columns=COLUMNS, **kwargs):
        """The report's entry for one stored cell of row 2, with the report and the console."""
        p = Project(self)
        p.raw(f'<row r="2">{self.KEY}{cell}</row>', protected=protected, **kwargs)
        p.profile(columns=columns)
        code, out, report = p.intake()
        name = next(c[1] for c in columns if c[0] == column)
        return code, out, report and record(report, "K1")["cells"][name], report

    COMMENTS = [(*c, True) for c in COLUMNS]

    def commented(self, comments, rows=ROWS, protected=("E",), columns=None, change=None, header_row=1,
                  name="limits.xlsx"):
        """The intake of a workbook with these comments, by cell. change alters or adds parts of the file."""
        import openpyxl
        from openpyxl.comments import Comment
        p = Project(self)
        path = make_workbook(p.dir / name, rows)
        wb = openpyxl.load_workbook(path)
        for ref, text in comments.items():
            wb["Limits"][ref].comment = Comment(text, "Ann Author")
        wb.save(path)
        if change:
            with zipfile.ZipFile(path) as z:
                parts = change({n: z.read(n) for n in z.namelist()})
            with zipfile.ZipFile(path, "w") as z:
                for part, data in parts.items():
                    z.writestr(part, data)
        p.entry("W1", name, "workbook", protected_columns=list(protected) if protected else None)
        body = p.profile([c[:4] for c in columns or self.COMMENTS], header_row=header_row).read_text(encoding="utf-8")
        for c in columns or self.COMMENTS:
            if c[4]:
                body = body.replace(f'column = "{c[0]}"\n', f'column = "{c[0]}"\ncomments = true\n')
        p.file("profile.toml", body)
        return p, *p.intake()

    def test_a_comment_is_given_beside_its_cell_and_its_header(self):
        _, code, out, report = self.commented({"B1": "Technical name: LIMIT_AMT\nThe credit limit.",
                                               "B2": "Set in March"})
        self.assertEqual(code, 1, out)    # the protected column asks for a check
        self.assertEqual(report["columns"][1]["header"]["comment"],
                         {"type": "text", "value": "Technical name: LIMIT_AMT\nThe credit limit."})
        cell = record(report, "00123")["cells"]["limit"]
        self.assertEqual((cell["cell"], cell["value"], cell["comment"]["value"]), ("B2", 5000, "Set in March"))
        self.assertNotIn("comment", record(report, "00789")["cells"]["limit"])
        self.assertNotIn("Ann Author", shown(report, out))
        self.assertTrue(report["sheet_has_comments"])

    def test_a_comment_nobody_asked_for_is_reported_as_there_and_not_shown(self):
        _, code, out, report = self.commented({"B2": "Set in March"}, protected=(),
                                              columns=[(*c, False) for c in COLUMNS])
        self.assertEqual(code, 0, out)
        self.assertNotIn("Set in March", shown(report, out))
        self.assertTrue(report["sheet_has_comments"])
        self.assertIs(self.commented({})[3]["sheet_has_comments"], False)

        def emptied(parts):
            return {n: re.sub(b"<comment .*</comment>", b"", d) if "comments/" in n else d for n, d in parts.items()}
        self.assertIs(self.commented({"B2": "x"}, change=emptied)[3]["sheet_has_comments"], False)
        # Comments that cannot be read stop only a profile that asks for them.
        damaged = lambda parts: {n: b"<comments" if "comments/" in n else d for n, d in parts.items()}
        _, code, out, report = self.commented({"B2": "x"}, protected=(), change=damaged,
                                              columns=[(*c, False) for c in COLUMNS])
        self.assertEqual((code, report["sheet_has_comments"]), (0, None), out)
        self.assertEqual(self.commented({"B2": "x"}, change=damaged)[1], 2)

    def test_one_link_the_library_cannot_read_hides_no_comment_and_no_pivot_table(self):
        rels = "xl/worksheets/_rels/sheet1.xml.rels"
        odd = b'<Relationship Id="bad" Type="urn:extra" Target="file.xml" bogus="x"/></Relationships>'

        def add(parts):
            return {**parts, rels: parts[rels].replace(b"</Relationships>", odd)}
        report = self.commented({"B2": "Set in March"}, change=add)[3]
        self.assertEqual(record(report, "00123")["cells"]["limit"]["comment"]["value"], "Set in March")

        def pivot(parts):
            link = REL.format("p1", "pivotTable", "../pivotTables/pivotTable1.xml").encode()
            return {**add(parts), rels: parts[rels].replace(b"</Relationships>", link + odd)}
        _, code, out, _ = self.commented({"B2": "x"}, change=pivot)
        self.assertEqual(code, 2, out)
        self.assertIn("pivot table", out)

        def renamed(parts):
            return {n.replace("sheets/sheet1", "sheets/SHEET1").replace("_rels/sheet1", "_rels/Sheet1"): d
                    for n, d in parts.items()}
        report = self.commented({"B2": "Set in March"}, change=renamed)[3]
        self.assertEqual(record(report, "00123")["cells"]["limit"]["comment"]["value"], "Set in March")
        self.assertIn("pivot table", self.commented({"B2": "x"}, change=lambda parts: renamed(pivot(parts)))[2])

        def outside(parts):
            return {**parts, rels: parts[rels].replace(b'comments/comment1.xml"', b'c.xml" TargetMode="External"')}
        self.assertEqual(self.commented({"B2": "x"}, change=outside)[1], 2)

    def test_a_cell_with_text_that_cannot_be_read_whole_is_unresolved(self):
        for cell in (*(f'<c r="B2" t="inlineStr"><is>{runs}</is></c>' for runs in (
                "<r><t>visible</t></r><r/>", "<t>visible</t><other/>", "<r><t>visible<other/>more</t></r>",
                "<r><rPr>lost</rPr><t>visible</t></r>", '<t xmlns="">visible</t>')),
                     '<c r="B2"><v>5<other/>6</v></c>'):
            code, out, entry, _ = self.one(cell)
            self.assertEqual((code, entry["type"], entry["value"]), (1, "unresolved", None), out)
        for cell in ('<c r="B2">5</c>', '<c r="B2"><v xmlns="">5</v></c>', '<c r="B2"><f>1<other/>+1</f><v>2</v></c>'):
            code, out, _, _ = self.one(cell)
            self.assertEqual(code, 2, out)

    def test_an_escape_does_not_reach_over_two_runs(self):
        runs = "<r><t>_x00</t></r><r><t>41_</t></r><r><t> _x0042_ secret</t></r>"
        self.assertEqual(self.one(f'<c r="B2" t="inlineStr"><is>{runs}</is></c>')[2]["value"], "_x0041_ B secret")
        report = self.commented({"B2": "x"}, change=lambda parts: {
            n: d.replace(b"<t>x</t>", runs.encode()) if "comments/" in n else d for n, d in parts.items()})[3]
        self.assertEqual(record(report, "00123")["cells"]["limit"]["comment"]["value"], "_x0041_ B secret")

    def test_a_comment_on_a_protected_column_is_not_decoded(self):
        _, code, out, report = self.commented({"E1": "PAY_SECRET", "E2": "raised to 91000", "B2": "Set in March"})
        self.assertEqual(code, 1, out)
        self.assertNotIn("PAY_SECRET", shown(report, out))
        self.assertNotIn("raised", shown(report, out))
        with unittest.mock.patch.object(workbook, "plain_text", side_effect=AssertionError("decoded")):
            import openpyxl
            import openpyxl.formula.translate
            import openpyxl.utils.datetime
            path = Project(self).dir / "w.xlsx"
            wb = openpyxl.Workbook()
            wb.active["E1"].comment = openpyxl.comments.Comment("PAY_SECRET", "x")
            wb.save(path)
            self.assertEqual(workbook.Sheet(openpyxl, path.read_bytes(), "Sheet", [2], True, {2}).comments, {})

    def test_a_comment_is_withheld_when_it_repeats_restricted_text_or_its_cell_is_withheld(self):
        p, *_ = self.commented({"B2": f"See: {SECRET}", "D2": "the result is 7"},
                               [*ROWS[:1], ("00123", 5000, True, "=E2", 91000, "")])
        p.document("S9", "minutes.txt", SECRET + "\n", access="restricted")
        code, out, report = p.intake("second.json")
        self.assertEqual(code, 1, out)
        cells = record(report, "00123")["cells"]
        self.assertEqual(cells["limit"]["value"], 5000)
        for name in ("limit", "reviewed"):
            self.assertEqual(cells[name]["comment"], {"type": "withheld", "value": None})
        self.assertNotIn(SECRET, shown(report, out))
        self.assertNotIn("the result is 7", shown(report, out))
        self.assertIn("cells B2 and D2: the comment repeats restricted material, or its cell is withheld", out)

    def test_a_comment_on_a_row_that_is_not_recorded_is_listed(self):
        rows = [("Report", None), *ROWS[:3], (None, 7)]
        _, code, out, report = self.commented({"B1": "above", "B5": "no identifier", "B9": "below"}, rows, (),
                                              header_row=2)
        self.assertEqual(code, 1, out)
        self.assertIn("cells B1, B5 and B9: holds a comment on a row that is not recorded", out)
        for text in ("above", "no identifier", "below"):
            self.assertNotIn(f'"{text}"', shown(report, out))

    def test_a_comment_the_file_does_not_state_clearly_is_not_guessed(self):
        def swap(old, new):
            return lambda parts: {n: d.replace(old, new) if "comments/" in n else d for n, d in parts.items()}
        _, code, out, report = self.commented({"B2": "hello"}, protected=(), change=swap(b"</text>", b"</text><text/>"))
        self.assertEqual(code, 1, out)
        self.assertEqual(record(report, "00123")["cells"]["limit"]["comment"], {"type": "unresolved", "value": None})
        self.assertIn("cell B2: the comment cannot be read", out)
        for text in (b"<r><t>hello</t></r><r/>", b"<t>hello</t><other/>", b"<r><t>hello</t><other/></r>",
                     b"<r><t>hello<other/>world</t></r>", b"<r><t>hello</t>world</r>", b"<t>hello</t>world",
                     b"<r><rPr>lost</rPr><t>hello</t></r>", b"<r><t>hello</t></r>&#160;<r><t>world</t></r>",
                     b'<t xmlns="">hello</t>', b"<t>hello</t></text>world<text><t>x</t>"):
            report = self.commented({"B2": "hello"}, change=swap(b"<t>hello</t>", text))[3]
            self.assertEqual(record(report, "00123")["cells"]["limit"]["comment"]["type"], "unresolved", text)
        for old, new in ((b"</commentList>", b"<other/></commentList>"), (b"<commentList>", b"<other/><commentList>"),
                         (b"</commentList>", b"words</commentList>"),
                         (b"</authors>", b'<comment xmlns="" ref="B3"><text><t>other</t></text></comment></authors>'),
                         (b"</comment>", b'<comment ref="B3"><text><t>other</t></text></comment></comment>'),
                         (b"</comment>", b'<comment xmlns="" ref="B3"><text><t>other</t></text></comment></comment>')):
            self.assertEqual(self.commented({"B2": "x"}, change=swap(old, new))[1], 2, new)
        # The look of a comment's box is no part of its text; anything else beside the text could be.
        look = (b'<mc:AlternateContent xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006">'
                b'<mc:Choice Requires="v2"><commentPr defaultSize="0"><anchor moveWithCells="1" '
                b'xmlns:x="http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing"><x:from><x:col>7</x:col>'
                b"<x:colOff>-15</x:colOff></x:from></anchor></commentPr></mc:Choice><mc:Fallback/></mc:AlternateContent></comment>")
        for beside, kind in ((look, "text"), (b"<other>words</other></comment>", "unresolved"),
                             (b"<extLst><t>words</t></extLst></comment>", "unresolved"),
                             (b'<extLst><n:note xmlns:n="urn:n">words</n:note></extLst></comment>', "unresolved"),
                             (look.replace(b">7<", b">words<"), "unresolved"), (look.replace(b"<x:from>", b"<x:from>7"), "unresolved"),
                             (look.replace(b"x:col>", b"x:text>"), "unresolved"), (b"<extLst/></comment>", "text"),
                             (b"<commentPr><text><t>12345</t></text></commentPr></comment>", "unresolved"),
                             (b"<extLst>7</extLst></comment>", "unresolved"),
                             (b'<extLst><n:subcomment xmlns:n="urn:n"/></extLst></comment>', "unresolved"),
                             (b"words</comment>", "unresolved")):
            report = self.commented({"B2": "hello"}, change=swap(b"</comment>", beside))[3]
            self.assertEqual(record(report, "00123")["cells"]["limit"]["comment"]["type"], kind, beside)
        for wrap in (b"extLst", b"authors"):
            def wrapped(parts):
                inside = b"<%s>\\1</%s>" % (wrap, wrap)
                return {n: re.sub(b"(<comment .*</comment>)", inside, d) if "comments/" in n else d
                        for n, d in parts.items()}
            self.assertEqual(self.commented({"B2": "x"}, change=wrapped)[1], 2, wrap)
        for old, new, why in ((b'ref="B3"', b'ref="B2"', "two comments"), (b'ref="B3"', b'ref="B"', "cannot find"),
                              (b"spreadsheetml/2006/main", b"spreadsheetml/2006/other", "markup")):
            _, code, out, _ = self.commented({"B2": "hello", "B3": "there"}, change=swap(old, new))
            self.assertEqual(code, 2, out)
            self.assertIn(why, out)

    def test_a_comment_in_the_form_spreadsheet_programs_write_is_read_whole(self):
        form = '<rPr>{}<sz val="9"/><color indexed="81"/><rFont val="Tahoma"/><family val="2"/></rPr>'
        body = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\r\n'
                '<comments xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" mc:Ignorable="xr" '
                'xmlns:xr="http://schemas.microsoft.com/office/spreadsheetml/2014/revision"><authors><author>Ann Author'
                '</author></authors><commentList><comment ref="B1" authorId="0" shapeId="0" '
                'xr:uid="{00000000-0006-0000-0000-000001000000}"><text><r>' + form.format("<b/>") +
                '<t>Steward:</t></r><r>' + form.format("") + '<t xml:space="preserve">\nTechnical name: LIMIT_AMT </t></r>'
                '</text></comment></commentList></comments>')
        _, code, out, report = self.commented({"B1": "x"}, protected=(), change=lambda parts: {
            n: body.encode() if "comments/" in n else d for n, d in parts.items()})
        self.assertEqual(code, 0, out)
        self.assertEqual(report["columns"][1]["header"]["comment"],
                         {"type": "text", "value": "Steward:\nTechnical name: LIMIT_AMT "})

    def test_a_threaded_comment_is_read_from_its_plain_copy_and_listed(self):
        link = ('<Relationship Id="t1" Type="http://schemas.microsoft.com/office/2017/10/relationships/'
                'threadedComment" Target="/xl/threadedComments/threadedComment1.xml"/>')

        def thread(parts, extra=""):
            rels = "xl/worksheets/_rels/sheet1.xml.rels"
            parts[rels] = parts[rels].replace(b"</Relationships>", link.encode() + b"</Relationships>")
            body = ('<ThreadedComments xmlns="urn:t"><threadedComment ref="B2"/><threadedComment ref="B2"/>{}'
                    '</ThreadedComments>')
            return {**parts, "xl/threadedComments/threadedComment1.xml": body.format(extra).encode()}

        def only_thread(parts):
            rels = "xl/worksheets/_rels/sheet1.xml.rels"
            return {**thread(parts), rels: RELS.format(link).encode()}
        _, code, out, report = self.commented({"B2": "[Threaded comment] Set in March"}, protected=(), change=thread)
        self.assertEqual(code, 1, out)
        self.assertEqual(record(report, "00123")["cells"]["limit"]["comment"]["value"],
                         "[Threaded comment] Set in March")
        self.assertIn("cell B2: the comment is the plain copy of a thread", out)
        # Nothing is said of a thread when no comment is shown.
        _, code, out, report = self.commented({"B2": "x"}, [*ROWS[:1], ("00123", "=E2", True, None, 91000, "")],
                                              change=thread)
        self.assertEqual(record(report, "00123")["cells"]["limit"]["comment"]["type"], "withheld", out)
        self.assertNotIn("thread", out)
        # A thread without a plain copy, or with an empty one, cannot be read, whatever other cells have.
        report = self.commented({"B2": "x"}, change=lambda parts: {
            n: d.replace(b"<t>x</t>", b"") if "comments/" in n else d for n, d in thread(parts).items()})[3]
        self.assertEqual(record(report, "00123")["cells"]["limit"]["comment"], {"type": "unresolved", "value": None})
        _, code, out, report = self.commented({"B2": "x"}, protected=(), change=only_thread)
        self.assertEqual(record(report, "00123")["cells"]["limit"]["comment"], {"type": "unresolved", "value": None})
        _, code, out, report = self.commented({"B2": "x"}, protected=(),
                                              change=lambda parts: thread(parts, '<threadedComment ref="B3"/>'))
        self.assertEqual(code, 1, out)
        self.assertIn("cell B3: the comment cannot be read", out)
        self.assertEqual(record(report, "00456")["cells"]["limit"]["comment"]["type"], "unresolved")

        def unknown(parts):
            return {n: b"<unknown/>" if "threadedComments/" in n else d for n, d in only_thread(parts).items()}
        plain = [(*c, False) for c in COLUMNS]
        _, code, out, report = self.commented({"B2": "x"}, protected=(), change=unknown, columns=plain)
        self.assertEqual((code, report["sheet_has_comments"]), (0, None), out)
        self.assertEqual(self.commented({"B2": "x"}, change=unknown)[1], 2)

    def test_a_macro_enabled_workbook_is_read_and_its_macros_are_left_alone(self):
        plain, macro = (b"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml",
                        b"application/vnd.ms-excel.sheet.macroEnabled.main+xml")

        def macros(parts):
            self.assertIn(plain, parts["[Content_Types].xml"])
            types = parts["[Content_Types].xml"].replace(plain, macro)
            return {**parts, "[Content_Types].xml": types, "xl/vbaProject.bin": b"not a real macro"}
        _, code, out, report = self.commented({"A1": "ACCOUNT_ID"}, protected=(), change=macros, name="limits.xlsm")
        self.assertEqual(code, 0, out)
        self.assertEqual(report["columns"][0]["header"]["comment"]["value"], "ACCOUNT_ID")

    def test_a_sheet_the_reader_would_rename_is_not_confused_with_another(self):
        # openpyxl names a sheet without a name "Sheet", and then renames the real Sheet to Sheet1.
        p = Project(self)
        p.raw(f'<row r="2">{self.KEY}<c r="B2"><f>E2</f><v>94123</v></c></row>', twin=True, parts={
            "xl/workbook.xml": lambda d: d.replace(b'name="Limits"', b'name=""').replace(b'name="limits"',
                                                                                        b'name="Sheet"')})
        p.profile(sheet="Sheet")
        code, out, report = p.intake()
        self.assertNotIn("94123", shown(report, out))

    def test_a_hyperlink_is_not_read_as_a_cells_value(self):
        # openpyxl writes a link's place into an empty cell, and moves a covered cell's link to the merge's first cell.
        link = '<hyperlinks><hyperlink ref="{}" location="Salary_Carp"/></hyperlinks>'
        merge = '<mergeCells count="1"><mergeCell ref="B2:E2"/></mergeCells>'
        for after in (merge + link.format("E2"), link.format("B2")):
            code, out, cell, report = self.one("", protected=("E",), after=after)
            self.assertNotIn("Carp", shown(report, out))
            self.assertEqual(cell["type"], "empty")
        code, out, cell, report = self.one('<c r="B2"><f>D2</f></c>', after=link.format("B2"))
        self.assertEqual(cell["type"], "unresolved")

    def test_an_index_that_points_nowhere_shows_nothing(self):
        # Python reads index -1 as the last entry, which can belong to a protected column.
        for index in ("-1", "2", "x", ""):
            code, out, cell, report = self.one(f'<c r="B2" t="s"><v>{index}</v></c>', protected=("E",),
                                               strings=["fine", "salary94123"])
            self.assertNotIn("94123", shown(report, out))
            self.assertEqual(cell["type"], "unresolved" if index else "empty")
        code, out, cell, report = self.one('<c r="B2" t="s"><v>1</v></c>', strings=["fine", "salary94123"])
        self.assertEqual(cell["value"], "salary94123")
        code, out, cell, report = self.one('<c r="B2" s="-1"><v>5</v></c>', protected=("E",))
        self.assertEqual(code, 2, out)

    def test_a_number_format_the_file_does_not_define_is_not_guessed(self):
        formats = lambda d: d.replace(b'numFmtId="165" formatCode', b'numFmtId="190" formatCode')
        code, out, cell, report = self.one('<c r="B2" s="2"><v>5</v></c>', parts={"xl/styles.xml": formats})
        self.assertEqual(cell["type"], "unresolved")

    def test_a_workbook_with_two_parts_of_one_name_is_refused(self):
        for name in ("xl/worksheets/sheet1.xml", "xl/worksheets/Sheet1.xml"):
            p = Project(self)
            p.raw(f'<row r="2">{self.KEY}<c r="B2"><v>94123</v></c></row>')
            with warnings.catch_warnings(), zipfile.ZipFile(p.dir / "limits.xlsx", "a") as z:
                warnings.simplefilter("ignore")
                z.writestr(name, "<a/>")
            p.sources[0]["sha256"] = sha((p.dir / "limits.xlsx").read_bytes())
            code, out, _ = p.intake()
            self.assertEqual(code, 2, out)
            self.assertIn("two parts with one name", out)

    def test_a_warning_from_the_reader_is_not_shown(self):
        # openpyxl warns about a sheet that names no part.
        import openpyxl
        extra = b'<sheet name="Salary" sheetId="9" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/' \
                b'relationships" r:id=""/></sheets>'
        p = Project(self)
        p.raw(f'<row r="2">{self.KEY}</row>', parts={"xl/workbook.xml": lambda d: d.replace(b"</sheets>", extra)})
        with warnings.catch_warnings(record=True) as shown:
            warnings.simplefilter("always")
            openpyxl.load_workbook(p.dir / "limits.xlsx")
            self.assertTrue(shown, "openpyxl gave no warning, so this file tests nothing")
            shown.clear()
            code, out = workbook.run(p.write_sources(), p.profile(), p.dir / "cells.json")
        self.assertEqual((code, shown), (1, []), out)

    def test_rows_a_merge_covers_below_the_last_cell_are_listed(self):
        code, out, _, report = self.one("", after='<mergeCells count="1"><mergeCell ref="A2:A4"/></mergeCells>')
        self.assertEqual(code, 1, out)
        self.assertTrue(any(line.startswith("rows 3 and 4 not recorded") for line in report["to_review"]), out)

    def test_a_protected_workbook_recorded_at_another_version_is_refused(self):
        # W2 is a copy of W1 with a protected column. Its stale digest hides that the two are the same bytes.
        p = Project(self)
        p.workbook(protected=None)
        shutil.copyfile(p.dir / "limits.xlsx", p.dir / "copy.xlsx")
        p.entry("W2", "copy.xlsx", "workbook", protected_columns=["E"], sha256="0" * 64)
        code, out, _ = p.intake()
        self.assertEqual(code, 2, out)
        self.assertIn("source 2", out)

    def test_every_merge_the_sheet_lists_counts(self):
        p = Project(self)
        p.raw(f'<row r="2">{self.KEY}</row><row r="3">{self.KEY3}</row>',
              '<mergeCells count="1"><mergeCell ref="A2:A3"/></mergeCells>'
              '<mergeCells count="1"><mergeCell ref="H8:H9"/></mergeCells>', protected=())
        code, out, report = p.intake()
        self.assertEqual([r["id"] for r in report["records"]], ["K1"])
        self.assertEqual(code, 1, out)

    def test_a_serial_date_is_read_by_the_files_calendar_and_format(self):
        day, moment, clock = "yyyy-mm-dd", "yyyy-mm-dd hh:mm", "hh:mm"
        for text, fmt, from_1904, expected in (
                ("0", day, True, ("date", "1904-01-01")), ("0.5", moment, True, ("datetime", "1904-01-01T12:00:00")),
                ("0.5", moment, False, None), ("60.9999999999", day, False, None),
                ("61", day, False, ("date", "1900-03-01")), ("0.5", clock, False, ("time", "12:00:00")),
                ("45000.5", clock, False, ("datetime", "2023-03-15T12:00:00")),
                ("45000", moment, False, ("datetime", "2023-03-15T00:00:00")),
                ("45000", "[Red]YYYY\\-MM", False, ("date", "2023-03-15")),
                ("45000.75", "mmm", False, ("datetime", "2023-03-15T18:00:00")),
                ("2.125", "[h]:mm", False, ("duration", "PT51H0M0S")),
                ("-0.5", "[h]:mm", False, ("duration", "-PT12H0M0S")),
                ("2958465", day, False, ("date", "9999-12-31")), ("2958466", day, False, None),
                ("2958465.99999999999", moment, False, None), ("1e300", day, False, None),
                ("1e300", "[h]:mm", False, None), ("0.99999999999", clock, False, None),
                ("-0.5", clock, False, None), ("-0.5", moment, True, None),
                ("45000", "mmm", False, ("date", "2023-03-15")),
                ("0.5", "[Red]h:mm", False, ("time", "12:00:00"))):
            shown = workbook.clock(fmt, float(text))
            self.assertEqual(workbook.from_serial(text, shown, from_1904), expected, (text, fmt))

    def test_a_format_shows_what_its_section_for_the_value_shows(self):
        for fmt, value, expected in (("[<100]yyyy-mm-dd;0", 45000, "unclear"),
                                     ("[<100]yyyy-mm-dd;hh:mm", 45000, "unclear"),
                                     ("[<100]yyyy-mm-dd;[Red]d mmm yy", 45000, "date"), ("[<100]0;0.00", 45000, None),
                                     ("0;yyyy-mm-dd", 45000, None), ("yyyy-mm-dd;0", -5, None),
                                     ("[h]:mm;-[h]:mm", -5, "duration"), ("yyyy-mm-dd;0;0", 0, None),
                                     ("yyyy-mm-dd;@", 0, "date"), ("yyyy-mm-dd;@", -5, "date"),
                                     ("yyyy-mm-dd;;;", 45000, "date")):
            self.assertEqual(workbook.clock(fmt, value), expected, (fmt, value))
        self.assertTrue(workbook.pads("00000;@", -123))
        conditional = {"xl/styles.xml": lambda d: d.replace(b'formatCode="yyyy-mm-dd"',
                                                            b'formatCode="[&lt;100]yyyy-mm-dd;0"')}
        code, out, cell, _ = self.one('<c r="D2" s="1"><v>45000</v></c>', column="D", parts=conditional)
        self.assertEqual((code, cell["type"]), (1, "unresolved"), out)

    def test_a_shared_text_of_a_protected_column_is_not_looked_up(self):
        with unittest.mock.patch.object(workbook, "plain_text", wraps=workbook.plain_text) as read:
            p = Project(self)
            p.raw('<row r="2"><c r="A2" t="s"><v>0</v></c><c r="E2" t="s"><v>1</v></c></row>',
                  strings=["K1", "salary94123"])
            code, out = workbook.run(p.write_sources(), p.profile(), p.dir / "cells.json")
        self.assertEqual(code, 1, out)
        self.assertEqual([call.args[0] for call in read.call_args_list], ["K1"])

    def test_a_format_is_read_by_its_tokens_and_an_unknown_letter_is_not_guessed(self):
        for fmt, expected in (("AM/PM", "time"), ("h:mm AM/PM", "time"), ("h:mm A/P", "time"),
                              ("d mmm h AM/PM", "datetime"),
                              ("0.00E+00", None), ("##0.0E-0", None), ("General;[Red]-General", None),
                              ('"due "General', None), ("[$-409]mmm d, yyyy;@", "date"), ("ggge", "unclear"),
                              ("bbbb", "unclear"), ("0 USD", "unclear"), ("[$-F400]h:mm:ss", "time")):
            self.assertEqual(workbook.clock(fmt, 45000), expected, fmt)

    def test_zeros_a_format_writes_before_the_number_are_listed(self):
        for fmt, value, expected in (('"00"0', 123, True), ("\\0\\00", 123, True), ("*0#", 123, True), ("0##", 5, True),
                                     ("[$00]0", 123, True), ('0"00"', 123, False), ("_00", 123, False),
                                     ("#,##0", 5, False),
                                     ("0,000", 5, True), ('"No. "0', 5, False), ("00-00", 123, True),
                                     ("0.000", 5, False)):
            self.assertEqual(workbook.pads(fmt, value), expected, (fmt, value))

    def test_zeros_in_a_number_shown_scaled_are_listed(self):
        # A comma after the last digit code divides by 1,000, and an exponent shows only the first digits.
        for fmt, value, expected in (("000,", 1000, True), ("000,,", 5_000_000, True), ("000,.0", 1000, True),
                                     ("000E+0", 1234, True), ("0,", 1000, False), ('0.0,,"M"', 5_000_000, False),
                                     ("0,000", 1000, False), ("0.00E+00", 1234, False), ("##0.0E+0", 1234, False),
                                     ('[>=1000]#,##0,"K";0', 1000, False)):
            self.assertEqual(workbook.pads(fmt, value), expected, (fmt, value))
        scaled = {"xl/styles.xml": lambda d: d.replace(b'formatCode="yyyy-mm-dd"', b'formatCode="000,"')}
        code, out, cell, report = self.one('<c r="B2" s="1"><v>1000</v></c>', parts=scaled)
        self.assertEqual((code, cell["type"], cell["value"]), (1, "number", 1000), out)
        self.assertTrue(any(line.startswith("cell B2: a number whose display") for line in report["to_review"]), out)

    def test_a_text_kept_in_the_wrong_place_is_unresolved(self):
        for cell in ('<c r="B2" t="inlineStr"><v>123</v></c>', '<c r="B2" t="str"><is><t>123</t></is></c>',
                     '<c r="B2"><v>5</v><is><t>123</t></is></c>'):
            code, out, entry, _ = self.one(cell)
            self.assertEqual((code, entry["type"]), (1, "unresolved"), cell)

    def test_a_header_with_an_error_or_hidden_zeros_is_listed(self):
        p = Project(self)
        p.raw(f'<row r="1"><c r="B1" t="e"><f>NA()</f><v>#N/A</v></c><c r="C1" s="2"><v>7</v></c></row>'
              f'<row r="2">{self.KEY}<c r="B2"><v>5</v></c></row>', protected=())
        code, out, report = p.intake()
        self.assertEqual(code, 1, out)
        self.assertTrue(any(line.startswith("cell B1: a spreadsheet error") for line in report["to_review"]), out)
        self.assertTrue(any(line.startswith("cell C1: a number whose display") for line in report["to_review"]), out)

    def test_a_conditional_format_leaves_this_tools_own_report_as_it_was(self):
        # reconcile.py asks a person about it, because only a comparison relies on how the number is shown.
        rule = '<conditionalFormatting sqref="B2"><cfRule type="expression" dxfId="0" priority="1">' \
               '<formula>TRUE</formula></cfRule></conditionalFormatting>'
        dxf = b'<dxfs count="1"><dxf><numFmt numFmtId="9" formatCode="0%"/></dxf></dxfs>'

        def styles(d):
            return re.sub(rb"<dxfs[^>]*/>", b"", d).replace(b"</cellStyles>", b"</cellStyles>" + dxf)
        reports = [self.one('<c r="B2"><v>5000</v></c>', after=after, parts={"xl/styles.xml": styles})
                   for after in ("", rule)]
        self.assertEqual(reports[0][0], reports[1][0])
        self.assertEqual(reports[0][3]["to_review"], reports[1][3]["to_review"])

    def test_a_number_format_is_found_by_its_number_not_its_spelling(self):
        def spell(d):
            self.assertIn(b'<numFmt numFmtId="164"', d)
            return d.replace(b'<numFmt numFmtId="164"', b'<numFmt numFmtId="0164"')

        def twice(d):
            return d.replace(b"</numFmts>", b'<numFmt numFmtId="164" formatCode="0%"/></numFmts>')
        for change, kind in ((spell, "date"), (twice, "unresolved")):
            _, out, cell, _ = self.one('<c r="D2" s="1"><v>46082</v></c>', column="D", parts={"xl/styles.xml": change})
            self.assertEqual(cell["type"], kind, out)

    def test_a_conditional_formats_number_format_is_not_taken_for_a_cells(self):
        dxf = b'<dxfs count="1"><dxf><numFmt numFmtId="164" formatCode="0%"/></dxf></dxfs>'

        def add(d):
            self.assertIn(b'numFmtId="164"', d)
            if b"<dxfs" in d:
                return re.sub(rb"<dxfs[^>]*/>", dxf, d)
            return d.replace(b"</styleSheet>", dxf + b"</styleSheet>")
        code, out, cell, _ = self.one('<c r="D2" s="1"><v>46082</v></c>', column="D", parts={"xl/styles.xml": add})
        self.assertEqual((cell["type"], cell["value"]), ("date", "2026-03-01"), out)
        self.assertEqual(cell["number_format"], "yyyy-mm-dd")

    def test_a_format_that_only_looks_like_a_date_is_a_number(self):
        for fmt in ("General", "0.00", "[Red]0", '0 "days"', "0\\d", "0_d", "[$USD-409]#,##0", "@"):
            self.assertIsNone(workbook.clock(fmt, 5), fmt)

    def test_a_duration_is_read_and_a_protected_one_is_withheld(self):
        # Style 1 becomes the elapsed-hours format.
        elapsed = {"xl/styles.xml": lambda d: d.replace(b"yyyy-mm-dd", b"[h]:mm:ss")}
        code, out, cell, _ = self.one('<c r="B2" s="1"><v>2.125</v></c>', parts=elapsed)
        self.assertEqual((cell["type"], cell["value"], cell["serial"]), ("duration", "PT51H0M0S", 2.125))
        code, out, cell, _ = self.one('<c r="B2" s="1"><f>E2</f><v>2.125</v></c>', parts=elapsed, protected=("E",))
        self.assertEqual(cell["type"], "withheld")

    def test_a_shared_formula_is_translated_to_the_cell_that_has_it(self):
        p = Project(self)
        p.raw(f'<row r="2">{self.KEY}<c><f t="shared" ref="B2:B3" si="0">D2</f><v>1</v></c></row>'
              f'<row r="3">{self.KEY3}<c><f t="shared" si="0"/><v>2</v></c></row>', protected=())
        code, out, report = p.intake()
        self.assertEqual([record(report, k)["cells"]["limit"]["formula"] for k in ("K1", "K2")], ["=D2", "=D3"])

    def test_a_text_is_the_same_however_the_file_stores_it(self):
        for stored, expected in (("IDx005F_009", "IDx005F_009"), ("ID_x005F_x0041_", "ID_x0041_"),
                                 ("a_x0009_b", "a\tb"),
                                 ("_xD83D__xDE00_", "\U0001F600"), (" 007 ", " 007 ")):
            for cell, strings in (('<c r="B2" t="s"><v>0</v></c>', [stored]),
                                  (f'<c r="B2" t="inlineStr"><is><t>{stored}</t></is></c>', None),
                                  (f'<c r="B2" t="inlineStr"><is><r><t>{stored}</t></r>'
                                   '<rPh sb="0" eb="1"><t>zz</t></rPh></is></c>', None),
                                  (f'<c r="B2" t="str"><v>{stored}</v></c>', None)):
                code, out, entry, _ = self.one(cell, strings=strings)
                self.assertEqual((entry["type"], entry["value"]), ("text", expected), cell)

    def test_a_format_with_conditions_is_listed_when_it_can_pad(self):
        self.assertTrue(workbook.pads("[<100]0;00000", 123))
        self.assertFalse(workbook.pads("[<100]0;0.00", 123))

    def test_a_stored_value_that_breaks_the_files_own_rules_is_unresolved(self):
        for t, v in (("b", "2"), ("mystery", "123"), ("d", "2026-01-01T00:00:00garbage"), ("d", "2026-02-30"),
                     ("d", "2026-01-01T00:00:00+05:00"),
                     ("n", "1e-999"), ("n", "1e999"), ("n", "9" * 311), ("n", "9" * 5000), ("n", "00123"), ("n", "NaN"),
                     ("n", "1_000"), ("n", "\u0661"), ("e", "salary"), ("str", "_xD83D_")):
            code, out, cell, _ = self.one(f'<c r="B2" t="{t}"><v>{v}</v></c>')
            self.assertEqual((code, cell["type"], cell["value"]), (1, "unresolved", None), (t, v[:20]))

    def test_a_sheet_with_markup_the_reader_does_not_know_is_refused(self):
        for cell in ('<c r="B9"><v>94123</v></c>', '<c r="2B"><v>94123</v></c>', '<c r="B2"><v>1</v><v>94123</v></c>',
                     '<c r="B2"><odd/><v>94123</v></c>', '<odd r="B2"><v>94123</v></odd>',
                     '<c r="B2"><f t="array">E2</f><v>94123</v></c>', '<c r="B2"><f t="odd">E2</f><v>94123</v></c>',
                     '<c r="B2"><f t="shared" si="4"/><v>94123</v></c>'):
            code, out, _, _ = self.one(cell)
            self.assertEqual(code, 2, cell + out)
            self.assertNotIn("94123", out)

    def test_a_time_hidden_by_a_date_format_is_kept(self):
        p = Project(self)
        p.raw('<row r="2"><c r="A2" t="inlineStr"><is><t>K1</t></is></c><c r="D2" s="1"><v>45000.5</v></c></row>')
        code, out, report = p.intake()
        cell = record(report, "K1")["cells"]["reviewed"]
        self.assertEqual((cell["type"], cell["value"]), ("datetime", "2023-03-15T12:00:00"))

    def test_a_fraction_in_a_column_of_whole_numbers_is_listed(self):
        p = Project(self)
        p.workbook(rows=[ROWS[0], ("K1", 2.5, True, None, 1, "x"), ("K2", 3, True, None, 1, "x")], protected=None)
        p.profile(columns=[COLUMNS[0], ("B", "limit", "integer", None)])
        code, out, report = p.intake()
        self.assertEqual(report["to_review"],
                         ["cell B2: holds number where the profile expects integer; kept as it is"])

    def test_a_profile_that_repeats_a_restricted_title_is_refused(self):
        p = Project(self)
        p.workbook()
        p.document("S9", "private.md", SECRET + "\n", access="restricted", title="Salary ledger")
        p.profile(columns=[COLUMNS[0], ("B", "salary ledger", "number", None)])
        code, out, _ = p.intake()
        self.assertEqual(code, 2, out)
        self.assertIn("the report would repeat a restricted source's title", out)
        self.assertNotIn("alary ledger", out)
        self.assertFalse((p.dir / "cells.json").exists())

    def test_a_profile_that_repeats_a_restricted_workbooks_title_is_refused(self):
        # The other workbook gives names to protect but no words, because its cells are not read.
        p = Project(self)
        p.workbook()
        make_workbook(p.dir / "pay.xlsx", rows=[ROWS[0], ("00001", 1, True, None, 1, "z")])
        p.entry("W9", "pay.xlsx", "workbook", access="restricted", title="Salary ledger")
        p.profile(columns=[COLUMNS[0], ("B", "salary ledger", "number", None)])
        code, out, _ = p.intake()
        self.assertEqual(code, 2, out)
        self.assertIn("the report would repeat a restricted source's title", out)
        self.assertNotIn("alary ledger", out)

    def test_a_protected_column_the_profile_leaves_out_is_counted_as_protected(self):
        p = Project(self)
        p.workbook()
        p.profile(columns=COLUMNS[:4])
        code, out, report = p.intake()
        self.assertEqual((report["denied_columns"], report["unread_columns"]), (1, 1))

    def test_an_existing_report_is_not_replaced(self):
        p = Project(self)
        p.workbook()
        p.file("cells.json", "keep me")
        code, out, _ = p.intake()
        self.assertEqual(code, 2, out)
        self.assertEqual((p.dir / "cells.json").read_text(encoding="utf-8"), "keep me")

    def test_a_workbook_that_is_not_the_recorded_version_is_refused(self):
        p = Project(self)
        p.workbook()
        p.sources[0]["sha256"] = "0" * 64
        code, out, _ = p.intake()
        self.assertEqual(code, 2, out)
        self.assertIn("not the version recorded", out)
        self.assertFalse((p.dir / "cells.json").exists())

    def test_a_restricted_workbook_is_refused_unread(self):
        p = Project(self)
        w = p.workbook()
        w["access"] = "restricted"
        code, out, _ = p.intake()
        self.assertEqual(code, 2, out)
        self.assertNotIn("Limits", out)
        self.assertFalse((p.dir / "cells.json").exists())

    def test_a_sheet_the_workbook_does_not_have_is_an_input_error(self):
        p = Project(self)
        p.workbook()
        p.profile(sheet="Nowhere")
        code, out, _ = p.intake()
        self.assertEqual(code, 2, out)
        self.assertNotIn("Nowhere", out)
        self.assertNotIn("Limits", out)

    def test_a_workbook_too_large_when_unpacked_is_refused_before_reading(self):
        p = Project(self)
        p.workbook()
        old = workbook.UNPACKED_LIMIT
        workbook.UNPACKED_LIMIT = 1000
        self.addCleanup(setattr, workbook, "UNPACKED_LIMIT", old)
        with self.assertRaises(workbook.Invalid) as caught:
            workbook.run(p.write_sources(), p.profile(), p.dir / "cells.json")
        self.assertIn("larger than", str(caught.exception))
        self.assertFalse((p.dir / "cells.json").exists())

    def test_without_openpyxl_the_intake_is_skipped_and_reported(self):
        p = Project(self)
        p.workbook()
        code, out, report = p.intake(env={"BLOCK_OPENPYXL": "1"})
        self.assertEqual(code, 3, out)
        self.assertEqual(report["records"], [])
        self.assertIn("openpyxl", report["skipped"])
        self.assertIn("by hand", report["skipped"])


class WithoutOpenpyxl(unittest.TestCase):
    """Input checks that run before openpyxl is needed."""

    def project(self):
        p = Project(self)
        p.file("limits.xlsx", b"PK not really a workbook")
        p.entry("W1", "limits.xlsx", "workbook")
        return p

    def test_the_profile_must_name_its_key_among_its_columns(self):
        p = self.project()
        p.profile(key="Z")
        code, out, _ = p.intake(env={"BLOCK_OPENPYXL": "1"})
        self.assertEqual(code, 2, out)
        self.assertIn("key", out)

    def test_a_column_type_must_be_one_the_tool_knows(self):
        p = self.project()
        p.profile(columns=[("A", "account", "text", None), ("B", "limit", "money", None)])
        code, out, _ = p.intake(env={"BLOCK_OPENPYXL": "1"})
        self.assertEqual(code, 2, out)
        self.assertIn("type", out)
        self.assertNotIn("money", out)

    def test_the_profile_must_name_a_workbook_source(self):
        p = self.project()
        p.document("S1", "memo.md", "A memo.\n")
        p.profile()
        body = (p.dir / "profile.toml").read_text(encoding="utf-8").replace('source = "W1"', 'source = "S1"')
        p.file("profile.toml", body)
        code, out, _ = p.intake(env={"BLOCK_OPENPYXL": "1"})
        self.assertEqual(code, 2, out)
        self.assertIn("source must be a workbook", out)

    def test_a_file_that_is_not_a_workbook_is_refused(self):
        p = self.project()
        p.profile()
        code, out, _ = p.intake(env={"BLOCK_OPENPYXL": "1"})
        self.assertEqual(code, 2, out)
        self.assertIn("not a workbook", out)

    def test_a_workbook_entry_is_valid_in_the_shared_sources_record(self):
        p = self.project()
        sources = workbook.tc.read_sources(p.write_sources())
        self.assertEqual(sources["W1"]["kind"], "workbook")
        self.assertEqual(sources["W1"]["protected"], [])

    def test_a_wrong_command_line_names_this_tools_options(self):
        r = subprocess.run([sys.executable, str(HERE / "workbook.py"), "--sources", "salary-91000.toml"],
                           capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(r.returncode, 2)
        self.assertIn("give --sources, --profile and --report", r.stderr)
        self.assertNotIn("91000", r.stderr)

    def test_comments_must_be_true_or_false(self):
        p = self.project()
        p.profile(extra="")
        p.file("profile.toml", (p.dir / "profile.toml").read_text(encoding="utf-8") + 'comments = "yes"\n')
        code, out, _ = p.intake()
        self.assertEqual(code, 2, out)
        self.assertIn("comments must be true or false", out)

    def test_a_column_or_a_name_given_twice_is_refused(self):
        for second in (("A", "other", "text", None), ("B", "account", "text", None)):
            p = self.project()
            p.profile(columns=[("A", "account", "text", None), second])
            code, out, _ = p.intake(env={"BLOCK_OPENPYXL": "1"})
            self.assertEqual(code, 2, out)
            self.assertIn("profile column 2", out)

    def test_one_workbook_recorded_twice_with_different_protected_columns_is_refused(self):
        p = self.project()
        p.sources[0]["protected_columns"] = ["E"]
        shutil.copyfile(p.dir / "limits.xlsx", p.dir / "copy.xlsx")
        p.entry("W2", "copy.xlsx", "workbook")
        with self.assertRaises(workbook.tc.Invalid) as caught:
            workbook.tc.read_sources(p.write_sources())
        self.assertIn("different restrictions", str(caught.exception))

    def test_the_key_column_may_not_be_protected(self):
        p = self.project()
        p.sources[0]["protected_columns"] = ["A"]
        p.profile()
        code, out, _ = p.intake(env={"BLOCK_OPENPYXL": "1"})
        self.assertEqual(code, 2, out)
        self.assertIn("protected", out)

    def test_a_column_letter_no_sheet_has_is_refused(self):
        # A protected column that cannot exist would protect nothing.
        for letter in ("XFE", "e", "5", ""):
            p = self.project()
            p.sources[0]["protected_columns"] = [letter]
            with self.assertRaises(workbook.tc.Invalid):
                workbook.tc.read_sources(p.write_sources())
        p = self.project()
        p.sources[0]["protected_columns"] = ["E", "XFD"]
        self.assertEqual(workbook.tc.read_sources(p.write_sources())["W1"]["protected"], ["E", "XFD"])

    def test_restricted_lines_belong_to_documents_and_protected_columns_to_workbooks(self):
        p = self.project()
        p.sources[0]["restricted_lines"] = [[1, 2]]
        with self.assertRaises(workbook.tc.Invalid):
            workbook.tc.read_sources(p.write_sources())
        p = self.project()
        p.document("S1", "memo.md", "A memo.\n", protected_columns=["E"])
        with self.assertRaises(workbook.tc.Invalid):
            workbook.tc.read_sources(p.write_sources())

    def test_a_protected_column_must_be_a_column_letter(self):
        p = self.project()
        p.sources[0]["protected_columns"] = ["Owner salary"]
        with self.assertRaises(workbook.tc.Invalid) as caught:
            workbook.tc.read_sources(p.write_sources())
        self.assertNotIn("Owner salary", str(caught.exception))


# What becomes of a cell, over every combination of its facts.

def treatment_rule(protected_column: bool, workbook_protects: bool, formula: bool, repeats: bool, covered: bool,
                   resolved: bool) -> str:
    """A cell's value is shown only when nothing forbids it, and a protected column is denied whatever else holds.

    post: (__return__ == "denied") == protected_column
    post: __return__ != "shown" or not (protected_column or repeats or covered or (formula and workbook_protects))
    post: __return__ != "shown" or resolved
    post: __return__ == "withheld" or protected_column or not (repeats or (formula and workbook_protects))
    """
    return workbook.treatment(protected_column, workbook_protects, formula, repeats, covered, resolved)


class TreatmentRule(unittest.TestCase):
    def test_every_combination(self):
        for facts in itertools.product((False, True), repeat=6):
            protected_column, workbook_protects, formula, repeats, covered, resolved = facts
            want = ("denied" if protected_column else
                    "withheld" if repeats or (formula and workbook_protects) else
                    "merged" if covered else
                    "shown" if resolved else "unresolved")
            self.assertEqual(workbook.treatment(*facts), want, facts)


class LeadingZeros(unittest.TestCase):
    def test_only_a_format_that_pads_this_number_is_flagged(self):
        for fmt, value, pads in (("00000", 123, True), ("00000", 12345, False), ("General", 5, False),
                                 ("0.00", 5, False), ("#,##0.00", 5, False), ("0,000", 5, True), ("0%", 0.05, False),
                                 ("000-00-0000", 1234567, True), ('"00"0', 5, True), ("00000;-00000", -7, True),
                                 ("00", 0, True), ("\\0\\00", 5, True), ("[$-409]00", 5, True)):
            self.assertEqual(workbook.pads(fmt, value), pads, (fmt, value))


class ZipCheck(unittest.TestCase):
    """The size check reads only the zip directory, so it needs no openpyxl."""

    def test_the_unpacked_size_is_the_sum_of_the_entries(self):
        p = Project(self)
        with zipfile.ZipFile(p.dir / "w.xlsx", "w", compression=zipfile.ZIP_DEFLATED) as z:
            z.writestr("xl/a.xml", "a" * 5000)
            z.writestr("xl/b.xml", "b" * 3000)
        self.assertEqual(workbook.unpacked_size(p.dir / "w.xlsx"), 8000)


if __name__ == "__main__":
    unittest.main()
