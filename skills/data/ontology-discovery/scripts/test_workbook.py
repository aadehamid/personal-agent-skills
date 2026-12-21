"""Tests for workbook.py: reading one sheet of a permitted workbook as typed, located evidence.

Run from this folder. With openpyxl (the pinned version in ../SOURCES.md):
    uv run --no-project --with openpyxl==3.1.5 --with et-xmlfile==2.0.0 python -m unittest test_workbook
Without it, the tests that need it skip and the rest run; REQUIRE_OPENPYXL=1 turns that skip into a failure.
"""
import datetime
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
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
            body += f"\n[[column]]\ncolumn = {toml_value(column)}\nname = {toml_value(name)}\ntype = {toml_value(kind)}\n"
            if unit:
                body += f"unit = {toml_value(unit)}\n"
        return self.file("profile.toml", body)

    def run(self, *args, env=None):
        r = subprocess.run([sys.executable, "-c", WRAPPER, str(HERE / "workbook.py"), *map(str, args)],
                           capture_output=True, text=True, cwd=self.dir,
                           env={"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "PYTHONDONTWRITEBYTECODE": "1",
                                **(env or {})})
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
        self.assertNotIn(0, [c["value"] for r in report["records"] for c in r["cells"].values()])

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
        p.workbook(rows=rows, formulas={"B2": "=2500*2"})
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

    def test_columns_the_profile_does_not_name_are_not_read(self):
        p = Project(self)
        p.workbook()
        code, out, report = p.intake()
        self.assertNotIn("limit not yet set", json.dumps(report) + out)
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
        rows = [ROWS[0], ("00123", 5000, True, None, 1, "x")]
        p = Project(self)
        p.workbook(rows=[*rows, ("00999", 1, True, None, 1, "y")])
        p.document("S9", "private.md", SECRET + "\n", access="restricted")
        p.profile(columns=[*COLUMNS[:4], ("F", "notes", "text", None)])
        # The note on the last row repeats the restricted document's words.
        make_workbook(p.dir / "limits.xlsx", rows=[*rows, ("00999", 1, True, None, 1, SECRET)])
        p.sources[0]["sha256"] = sha((p.dir / "limits.xlsx").read_bytes())
        code, out, report = p.intake()
        self.assertEqual(code, 1, out)
        self.assertNotIn("chairman", json.dumps(report) + out)
        self.assertEqual(record(report, "00999")["cells"]["notes"]["type"], "withheld")
        self.assertIn(workbook.SCREEN_NOTE, report["to_review"])

    def test_an_existing_report_is_not_replaced(self):
        p = Project(self)
        p.workbook()
        p.file("cells.json", "keep me")
        code, out, _ = p.intake()
        self.assertEqual(code, 2, out)
        self.assertEqual((p.dir / "cells.json").read_text(), "keep me")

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
        body = (p.dir / "profile.toml").read_text().replace('source = "W1"', 'source = "S1"')
        p.file("profile.toml", body)
        code, out, _ = p.intake(env={"BLOCK_OPENPYXL": "1"})
        self.assertEqual(code, 2, out)
        self.assertIn("workbook", out)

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

    def test_a_protected_column_must_be_a_column_letter(self):
        p = self.project()
        p.sources[0]["protected_columns"] = ["Owner salary"]
        with self.assertRaises(workbook.tc.Invalid) as caught:
            workbook.tc.read_sources(p.write_sources())
        self.assertNotIn("Owner salary", str(caught.exception))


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
