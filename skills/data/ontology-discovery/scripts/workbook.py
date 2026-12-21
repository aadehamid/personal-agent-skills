"""Read one sheet of a permitted workbook (.xlsx) as typed evidence, each value with its cell, and approve nothing.

  uv run --no-project --with openpyxl==3.1.5 --with et-xmlfile==2.0.0 python workbook.py --sources sources.toml \\
      --profile workbook-profile.toml --report cells.json

The sources record (contract ontology-sources/1, see trace_claim.py) holds the workbook as kind 'workbook', with its
sha256, access and protected_columns. The profile (contract ontology-workbook-profile/1, template
templates/workbook-profile.toml) names the sheet, the header row, the column that identifies each row, and each
column to read with its name, expected type and unit. A person reviews it.

The report has one record per row, identified by the text of its key cell, so reading the same rows again gives the
same identifiers. Each cell keeps its reference, type, value, number format and unit:
  - text, number, boolean, date, datetime, time, duration, or error (a spreadsheet error such as #N/A);
  - empty: the cell holds nothing. It is never read as zero;
  - merged: the cell is covered by a merged cell, so it is not empty and its own value is not known;
  - unresolved: a formula with no saved result, a number or date the reader cannot hold, or a serial date before
    1 March 1900, which spreadsheets and the calendar count differently;
  - withheld: it repeats restricted material, or it is a formula in a workbook with protected columns.
Values are kept as stored and never converted: a cell of another type than the profile expects is listed in
to_review. A formula's value is the result saved in the file; nothing is recalculated. Hidden rows and columns are
read like any other. Rows that share an identifier are held, not merged.

Guaranteed: a restricted workbook is not read into a report. Nothing read from a protected column is shown: not its
values, its header or the name the profile gives it. A formula can carry a protected value into any cell, directly,
through other cells or across an array, so in a workbook with protected columns no formula and no formula's result is
shown, and a sheet with a pivot table is refused. What a formula fills is what the file says it fills. Screened, best
effort: a cell that repeats another source's restricted text or name is withheld, and the report asks a person with
access to check. A protected value that a person, a macro or a query put in an unprotected column as a plain value is
shown: the owner who protects a column must protect every column that holds it.

The limits on size and rows stop a workbook too large to read; they do not make a hostile file safe to open.

Exit codes: 0 the report is written with nothing to settle; 1 it is written and lists what to settle (to_review);
2 invalid input or an existing report: nothing is written (if the system refuses to remove a file the run created,
the error says that it was left); 3 openpyxl is missing: a report saying the workbook was not read is written, with
the manual route.
"""
import bisect
import contextlib
import datetime
import functools
import hashlib
import io
import json
import math
import os
import re
import sys
import warnings
import zipfile

import extract
import trace_claim as tc
from trace_claim import Invalid

PROFILE_VERSION = "ontology-workbook-profile/1"
REPORT_VERSION = "ontology-workbook/1"
TYPES = ("text", "number", "integer", "boolean", "date", "datetime", "time", "duration")
UNPACKED_LIMIT = 32 << 20      # the workbook's parts once unpacked; near it, reading takes under 1 GB of memory
ROW_LIMIT = 100_000            # the last row a sheet may reach
SCREEN_NOTE = ("the sources record holds restricted material from other sources; the check for it in this workbook "
               "is best effort, so a person with access must check the records before they are shared")
MANUAL = ("record the cells by hand, each with its sheet, cell reference, type, value, number format and unit, or "
          "run again with openpyxl (the command is in SKILL.md)")
HELD = "held: the identifier repeats"
FORMULA_WITHHELD = ("formulas in a workbook with protected columns, whose results can come from one; ask the owner for "
                    "the values")
REPEAT_WITHHELD = "repeats restricted material and is withheld; a person with access must check it"


# The rules.

def treatment(protected_column, workbook_protects, formula, repeats, covered, resolved):
    """What becomes of a cell. formula: it holds a formula or is filled by one. repeats: it repeats restricted
    material. covered: a merged cell covers it. resolved: its value could be read."""
    if protected_column:
        return "denied"
    if repeats or (formula and workbook_protects):
        return "withheld"
    if covered:
        return "merged"
    return "shown" if resolved else "unresolved"


def fits(kind, value, expected):
    """Whether a value of this kind is what the profile expects."""
    if expected == "integer":
        return kind == "number" and value == int(value)
    return kind == expected


def pads(number_format, value):
    """Whether the format shows this number with leading zeros the stored number does not have."""
    plain = re.sub(r'"[^"]*"|\\.|[_*].|\[[^\]]*\]', "", number_format)
    sections = plain.split(";")
    section = sections[1] if value < 0 and len(sections) > 1 else \
        sections[2] if value == 0 and len(sections) > 2 else sections[0]
    return re.split(r"[.Ee]", section)[0].count("0") > len(str(int(abs(value))))


# The inputs.

def read_profile(path):
    data = tc.read_toml(path, "workbook profile")
    tc.fields(data, "the workbook profile",
              ("profile", "source", "sheet", "header_row", "key", "reviewed_by", "column"))
    if data["profile"] != PROFILE_VERSION:
        raise Invalid(f"the workbook profile must say profile = \"{PROFILE_VERSION}\"")
    header_row = data["header_row"]
    if type(header_row) is not int or not 1 <= header_row <= ROW_LIMIT:
        raise Invalid(f"the workbook profile's header_row must be a whole number from 1 to {ROW_LIMIT}")
    columns, letters, names = [], set(), set()
    for i, c in enumerate(tc.table_list(data["column"], "column"), 1):
        where = f"profile column {i}"
        tc.fields(c, where, ("column", "name", "type"), ("unit",))
        if not isinstance(c["column"], str) or not tc.COLUMN.fullmatch(c["column"]):
            raise Invalid(f"{where}: column must be a column letter, such as 'B'")
        name = tc.text(c["name"], f"{where} name")
        if c["column"] in letters or name in names:
            raise Invalid(f"{where}: its column or its name is given to an earlier column too")
        letters.add(c["column"])
        names.add(name)
        if c["type"] not in TYPES:
            raise Invalid(f"{where}: type must be one of {', '.join(TYPES)}")
        unit = {"unit": tc.text(c["unit"], f"{where} unit")} if "unit" in c else {}
        columns.append({"column": c["column"], "name": name, "type": c["type"], **unit})
    if data["key"] not in letters:
        raise Invalid("the workbook profile's key must be the letter of one of its columns")
    canonical = json.dumps(data, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return {"source": data["source"], "sheet": tc.text(data["sheet"], "the workbook profile's sheet"),
            "header_row": header_row, "key": data["key"], "columns": columns,
            "reviewed_by": tc.text(data["reviewed_by"], "the workbook profile's reviewed_by"),
            "sha256": hashlib.sha256(canonical).hexdigest()}


def unpacked_size(file):
    """The bytes a zip's parts take once unpacked, from its directory: Python reads no part past that size."""
    with zipfile.ZipFile(file) as z:
        return sum(info.file_size for info in z.infolist())


def read_bytes(source):
    """The workbook's bytes, if they are the version recorded and small enough to read."""
    try:
        raw = tc.read_regular(source["real"], tc.SOURCE_LIMIT)
    except OSError:
        raise Invalid("the workbook is missing or cannot be opened") from None
    except ValueError:
        raise Invalid(f"the workbook is not a regular file of at most {tc.SOURCE_LIMIT} bytes") from None
    if hashlib.sha256(raw).hexdigest() != source["sha256"]:
        raise Invalid("the workbook is not the version recorded (its sha256 differs)")
    try:
        size = unpacked_size(io.BytesIO(raw))
    except (zipfile.BadZipFile, ValueError, NotImplementedError):
        raise Invalid("the file is not a workbook (.xlsx)") from None
    if size > UNPACKED_LIMIT:
        raise Invalid(f"the workbook is larger than {UNPACKED_LIMIT} bytes once unpacked; split it")
    return raw


# The sheet.

@contextlib.contextmanager
def reader_errors():
    """Run openpyxl without its words: its warnings and errors can quote a cell, even one that is protected."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        try:
            yield
        except Invalid:
            raise
        except Exception as exc:   # a file openpyxl cannot parse can raise almost anything
            raise Invalid(f"the workbook cannot be read ({type(exc).__name__})") from None


def merged_spans(spans):
    """Row spans as sorted, separate [first, last] pairs."""
    out = []
    for first, last in sorted(spans):
        if out and first <= out[-1][1] + 1:
            out[-1][1] = max(out[-1][1], last)
        else:
            out.append([first, last])
    return out


def stored_cells(openpyxl, book, shared_strings, part, wanted):
    """What the sheet's file says of each cell in the wanted columns, before openpyxl arranges the cells: (row,
    column) -> (stored type, whether a result is saved, formula or None). Also each column's filled row spans.
    openpyxl drops a formula that a merged cell covers or a second entry for the cell replaces, though the results the
    formula saved elsewhere stay, so no formula is looked for in the arranged sheet."""
    from openpyxl.worksheet._reader import FORMULA_TAG, VALUE_TAG, WorkSheetParser
    seen, stored, spans = set(), {}, {n: [] for n in wanted}

    class Parser(WorkSheetParser):
        def parse_cell(self, element):
            cell = super().parse_cell(element)
            at = cell["row"], cell["column"]
            if at in seen:
                raise Invalid("the sheet gives one cell twice, so which one holds is unknown")
            seen.add(at)
            formula = None
            for f in element.findall(FORMULA_TAG):
                # An array formula or a data table fills the cells of its ref: only its first cell says so, and the
                # rest look like plain values. A shared formula is written in each cell that has it.
                if f.get("t") in ("array", "dataTable") or (f.get("ref") and f.get("t") != "shared"):
                    left, top, right, bottom = openpyxl.utils.cell.range_boundaries(f.get("ref"))
                    for n in wanted:
                        if min(left, right) <= n <= max(left, right):
                            spans[n].append((min(top, bottom), max(top, bottom)))
                if formula is None:
                    value = self.parse_formula(element)
                    formula = getattr(value, "text", value if isinstance(value, str) else "") or ""
            if at[1] in spans:
                stored[at] = element.get("t", "n"), element.find(VALUE_TAG) is not None, formula
            return cell

    parser = Parser(part, shared_strings, data_only=True, epoch=book.epoch, date_formats=book._date_formats,
                    timedelta_formats=book._timedelta_formats)
    for _ in parser.parse():
        pass
    return stored, {n: merged_spans(s) for n, s in spans.items()}


class Sheet:
    """One sheet's cells: the results saved in the file, and what the file says of each cell."""

    def __init__(self, openpyxl, raw, name, wanted, protects):
        from openpyxl.reader.excel import ExcelReader
        self.openpyxl = openpyxl
        reader = ExcelReader(io.BytesIO(raw), data_only=True, keep_links=False)
        reader.read()
        parts = [(sheet.name, rel.target) for sheet, rel in reader.parser.find_sheets()]
        if len({title.casefold() for title, _ in parts}) != len(parts):
            raise Invalid("two sheets of the workbook have the same name")
        self.cells = next((ws for ws in reader.wb.worksheets if ws.title == name), None)
        part = dict(parts).get(name)
        if self.cells is None or part is None:
            raise Invalid("the workbook has no worksheet with the name the profile gives")
        if protects and self.cells._pivots:
            raise Invalid("the sheet holds a pivot table, which can copy values from a protected column; ask the owner "
                          "for a sheet without one")
        self.last_row, self.last_column = self.cells.max_row, self.cells.max_column
        if self.last_row > ROW_LIMIT:
            raise Invalid(f"the sheet reaches past {ROW_LIMIT} rows; split it, or remove the formatting below its data")
        with zipfile.ZipFile(io.BytesIO(raw)) as z, z.open(part) as f:
            self.stored, self.filled = stored_cells(openpyxl, reader.wb, reader.shared_strings, f, wanted)
        # Excel's 1900 calendar has a 29 February that never was, so the days before 1 March 1900 have two readings.
        epoch = reader.wb.epoch
        self.first_day = datetime.datetime(1900, 3, 1) if epoch == openpyxl.utils.datetime.WINDOWS_EPOCH else epoch

    def is_filled(self, row, n):
        spans = self.filled[n]
        k = bisect.bisect_right(spans, row, key=lambda span: span[0])
        return k > 0 and row <= spans[k - 1][1]

    def read(self, row, n):
        """The cell's kind and value, its number format, and its formula ('' for a cell another formula fills)."""
        stored, saved, formula = self.stored.get((row, n), ("n", False, None))
        if formula is None and self.is_filled(row, n):
            formula = ""
        cell = self.cells.cell(row, n)
        if isinstance(cell, self.openpyxl.cell.cell.MergedCell):
            return "merged", None, None, formula
        kind, value = self.typed(cell, stored)
        if formula is not None and kind == "empty":
            # A formula can give an empty text, which openpyxl reads as no value.
            kind, value = ("text", "") if stored == "str" and saved else ("unresolved", None)
        return kind, value, cell.number_format, formula

    def typed(self, cell, stored):
        value, shown_as = cell.value, self.openpyxl.styles.numbers.is_datetime(cell.number_format)
        if value is None:
            return "empty", None
        if cell.data_type == "e":
            # openpyxl also writes an error of its own, over a serial number it cannot turn into a date.
            return ("error", str(value)) if stored == "e" else ("unresolved", None)
        if isinstance(value, bool):
            return "boolean", value
        if isinstance(value, (int, float)):
            return ("number", value) if math.isfinite(value) else ("unresolved", None)
        if stored != "d":
            # A date kept as a serial number, whose format says which part of it is meant.
            if isinstance(value, datetime.datetime):
                if value < self.first_day:
                    return "unresolved", None
                if value.time() == datetime.time() and shown_as != "datetime":
                    value = value.date()
            elif isinstance(value, datetime.time) and shown_as == "date":
                return "unresolved", None
        if isinstance(value, datetime.datetime):
            return "datetime", value.isoformat()
        if isinstance(value, datetime.date):
            return "date", value.isoformat()
        if isinstance(value, datetime.time):
            return "time", value.isoformat()
        if isinstance(value, datetime.timedelta):
            return "duration", self.openpyxl.utils.datetime.to_ISO8601(value)
        return "text", str(value)


# The report.

def listed(items):
    items = [str(i) for i in items]
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


class Intake:
    """Reads the profile's columns row by row, and gathers what a person must settle."""

    def __init__(self, sheet, source, profile, columns, names, runs):
        self.sheet, self.source, self.profile, self.columns = sheet, source, profile, columns
        self.key = next(c for c in columns if c["column"] == profile["key"])
        # Most cells share a few strings, such as their number format.
        self.repeats = functools.lru_cache(maxsize=4096)(lambda text: tc.repeated(text, names, runs))
        self.found = {}          # cells to settle: (order, reason) -> their references
        self.unidentified = []   # rows without an identifier
        self.shared = []         # lists of rows that share one

    def note(self, order, reason, ref):
        self.found.setdefault((order, reason), []).append(ref)

    def cell(self, row, column):
        """The report's entry for one cell."""
        kind, value, number_format, formula = self.sheet.read(row, column["n"])
        ref = f"{column['column']}{row}"
        repeats = any(self.repeats(s) for s in (value, formula, number_format) if isinstance(s, str) and s)
        outcome = treatment(False, bool(self.source["protected"]), formula is not None, repeats,
                            kind == "merged", kind != "unresolved")
        unit = {"unit": column["unit"]} if "unit" in column else {}
        if outcome != "shown":
            if outcome == "withheld":
                self.note(1, FORMULA_WITHHELD if formula is not None and self.source["protected"] else REPEAT_WITHHELD,
                          ref)
            elif outcome == "merged":
                self.note(2, "covered by a merged cell, so not empty; a person must say what value applies", ref)
            else:
                self.note(3, "a formula with no saved result, or a number or date that cannot be read", ref)
            shown = {"formula": formula} if outcome == "unresolved" and formula else {}
            return {"cell": ref, "type": outcome, "value": None, **unit, **shown}
        if kind == "empty":
            return {"cell": ref, "type": "empty", "value": None, **unit}
        filled = {} if formula is None else {"formula": formula or "filled by a formula in another cell"}
        return {"cell": ref, "type": kind, "value": value, "number_format": number_format, **unit, **filled}

    def settle_types(self, cells):
        for column in self.columns:
            c = cells[column["name"]]
            if c["type"] == "error":
                self.note(4, "a spreadsheet error, not a value", c["cell"])
            elif c["type"] in TYPES and not fits(c["type"], c["value"], column["type"]):
                self.note(5, f"holds {c['type']} where the profile expects {column['type']}; kept as it is", c["cell"])
            if c["type"] == "number" and pads(c["number_format"], c["value"]):
                self.note(6, "a number whose leading zeros are only in its display format, not in the stored value",
                          c["cell"])

    def records(self):
        rows, by_id = [], {}
        for row in range(self.profile["header_row"] + 1, self.sheet.last_row + 1):
            cells = {c["name"]: self.cell(row, c) for c in self.columns}
            if all(c["type"] in ("empty", "merged") for c in cells.values()):
                if any(c["type"] == "merged" for c in cells.values()):
                    self.unidentified.append(row)
                continue
            self.settle_types(cells)
            key = cells[self.key["name"]]
            if key["type"] == "text" and key["value"].strip():
                rid = key["value"]
            elif fits(key["type"], key["value"], "integer"):
                rid = str(int(key["value"]))
            else:
                self.unidentified.append(row)
                continue
            rows.append({"id": rid, "row": row, "status": "proposed", "cells": cells})
            by_id.setdefault(rid, []).append(rows[-1])
        for same in by_id.values():
            if len(same) > 1:
                for r in same:
                    r["status"] = HELD
                self.shared.append([r["row"] for r in same])
        return rows

    def to_review(self):
        out = [f"{'cell' if len(refs) == 1 else 'cells'} {listed(refs)}: {reason}"
               for (_, reason), refs in sorted(self.found.items())]
        if self.unidentified:
            out.append(f"{'row' if len(self.unidentified) == 1 else 'rows'} {listed(self.unidentified)} not recorded: "
                       "the identifier cell holds no text or whole number that can be shown")
        return out + [f"rows {listed(rows)} share one identifier: they are held, not merged" for rows in self.shared]


def console(report):
    lines = [f"{report['source']['id']} ({report['source']['title']}, {report['source']['version']})"]
    if report["intake"] == "skipped":
        lines.append("the workbook was not read")
    else:
        held = sum(r["status"] == HELD for r in report["records"])
        lines.append(f"sheet {report['sheet']}: {extract.plural(len(report['records']), 'record', 'records')}, "
                     f"{held} held")
    lines += [f"to review: {line}" for line in report["to_review"]]
    lines.append("Nothing here is approved: a record is what the workbook says, for a person to review.")
    return "".join(tc.visible(line) + "\n" for line in lines)


def run(sources_path, profile_path, report_path):
    sources = tc.read_sources(sources_path)
    profile = read_profile(profile_path)
    source = sources.get(profile["source"]) if isinstance(profile["source"], str) else None
    if source is None or source["kind"] != "workbook":
        raise Invalid("the workbook profile's source must be a workbook in the sources record")
    if source["restricted"]:
        raise Invalid("the workbook is restricted: it was not read, and nothing was written")
    if profile["key"] in source["protected"]:
        raise Invalid("the workbook profile's key column is protected, so no row can be identified")
    if os.path.lexists(report_path):
        raise Invalid("the report path already exists; nothing is replaced")
    raw = read_bytes(source)
    others = {sid: s for sid, s in sources.items() if sid != source["id"]}
    docs = tc.restricted_docs(others, sources)
    names, runs = tc.restricted_material(others, docs)
    report = {"workbook": REPORT_VERSION,
              "source": {key: source[key] for key in ("id", "sha256", "version", "title")},
              "sheet": profile["sheet"],
              "profile": {"sha256": profile["sha256"], "reviewed_by": profile["reviewed_by"]}}
    notes = []
    if source["protected"]:
        count = extract.plural(len(source["protected"]), "column is", "columns are")
        notes.append(f"{count} protected and not shown; a person with access must check that no other column repeats "
                     "the values")
    if names or docs:
        notes.append(SCREEN_NOTE)
    if tc.unread_workbooks(others):
        notes.append(tc.WORKBOOK_NOTE)
    try:
        import openpyxl
        import openpyxl.utils.datetime
    except ImportError:
        skipped = f"openpyxl is not installed, so the workbook was not read: {MANUAL}"
        report.update({"intake": "skipped", "skipped": skipped, "records": [], "to_review": [skipped] + notes})
        return finish(report, names, runs, report_path, 3)
    index = openpyxl.utils.cell.column_index_from_string
    # From here on only these columns are read, so a protected one reaches nothing below.
    allowed = [{**c, "n": index(c["column"])} for c in profile["columns"] if c["column"] not in source["protected"]]
    with reader_errors():
        sheet = Sheet(openpyxl, raw, profile["sheet"], [c["n"] for c in allowed], bool(source["protected"]))
    intake = Intake(sheet, source, profile, allowed, names, runs)
    columns = [{key: c[key] for key in ("column", "name", "type", "unit") if key in c}
               | {"header": intake.cell(profile["header_row"], c)} for c in allowed]
    records = intake.records()
    seen = {index(c) for c in source["protected"]} | {index(c["column"]) for c in profile["columns"]}
    unread = sum(n not in seen for n in range(1, sheet.last_column + 1))
    to_review = intake.to_review()
    if not records:
        to_review.append("no record was read below the header row; this does not show that the sheet holds none")
    report.update({"intake": "done", "tool": {"openpyxl": openpyxl.__version__}, "columns": columns,
                   "denied_columns": len(source["protected"]), "unread_columns": unread, "records": records,
                   "to_review": to_review + notes})
    return finish(report, names, runs, report_path, 1 if report["to_review"] else 0)


def finish(report, names, runs, report_path, code):
    summary = console(report)
    tc.refuse_repeats("report", [*tc.strings(report), summary], names, runs)
    data = (json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")
    extract.write_new(report_path, data, "report")
    return code, summary


class Arguments(tc.Arguments):
    needs = "--sources, --profile and --report, each with one path"


def main(argv=None):
    parser = Arguments(description=__doc__.splitlines()[0])
    parser.add_argument("--sources", required=True)
    parser.add_argument("--profile", required=True)
    parser.add_argument("--report", required=True)
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
    try:
        code, summary = run(args.sources, args.profile, args.report)
    except Invalid as exc:
        print(f"ERROR {tc.visible(str(exc))}", file=sys.stderr)
        return 2
    sys.stdout.write(summary)
    return code


if __name__ == "__main__":
    sys.exit(main())
