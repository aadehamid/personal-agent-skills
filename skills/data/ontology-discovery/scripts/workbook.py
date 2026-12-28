"""Read one sheet of a permitted workbook (.xlsx, .xlsm) as typed evidence, value by cell, and approve nothing.

  uv run --no-project --python=">=3.11" --with openpyxl==3.1.5 --with et-xmlfile==2.0.0 python workbook.py --sources sources.toml \\
      --profile workbook-profile.toml --report cells.json
  a PDF source also needs: --with pypdf==7.4.2

The sources record (contract ontology-sources/1, see trace_claim.py) holds the workbook as kind 'workbook', with its
sha256, access and protected_columns. The profile (contract ontology-workbook-profile/1, template
templates/workbook-profile.toml) names the sheet, the header row, the column that identifies each row, and each
column to read with its name, expected type and unit. A person reviews it.

The report has one record per row, identified by the text of its key cell, so reading the same rows again gives the
same identifiers. Each cell keeps its reference, type, value, number format and unit:
  - text, number, boolean, date, datetime, time, duration, or error (a spreadsheet error such as #N/A);
  - empty: the cell holds nothing. It is never read as zero;
  - merged: the cell is covered by a merged cell, so it is not empty and its own value is not known;
  - unresolved: a formula with no saved result, a stored value that breaks the file format's rules or uses a number
    format the file does not define or that does not tell a date from a number, or a serial date before 1 March
    1900, which spreadsheets and the calendar count differently;
  - withheld: it repeats restricted material, or it is a formula in a workbook with protected columns.
Values are read from the file itself by strict rules and never guessed. A date, time or duration kept as a day count
is shown with that count (serial). A cell of another type than the profile expects is kept as it is and listed in
to_review. A formula's value is the result saved in the file; nothing is recalculated. Hidden rows and columns are
read like any other. Rows that share an identifier are held, not merged. No macro of an .xlsm file is run or read.

A column of the profile with comments = true also gives the comment on each of its cells, the header included: the
cell's entry then has a comment with a type (text, unresolved or withheld) and a value. The text is as the file stores
it, without the author that the file names beside it. A comment is withheld when it repeats restricted material or
when its cell is withheld. One on a row that the report does not record is listed by its cell. sheet_has_comments
says whether the sheet has any, asked for or not; null means that it cannot be told.

Guaranteed: a restricted workbook is not read into a report. A protected column's cells are skipped when the sheet
is read, and nothing of it is shown: not its values, its header, its comments or the name the profile gives it. A
formula can carry a protected value into any cell, directly, through other cells or across an array, so in a workbook
with protected columns no formula and no formula's result is shown, and a sheet with a pivot table is refused. What a
formula fills is what the file says it fills. Screened, best effort: a cell that repeats another source's restricted
text or name is withheld, and the report asks a person with access to check. A protected value that a person, a
macro or a query put in an unprotected column as a plain value or a comment is shown: the owner who protects a column
must protect every column that holds it.

The limits on size and rows stop a workbook too large to read; they do not make a hostile file safe to open.

Exit codes: 0 the report is written with nothing to settle; 1 it is written and lists what to settle (to_review);
2 invalid input or an existing report: nothing is written (if the system refuses to remove a file the run created,
the error says that it was left); 3 openpyxl is missing: a report saying the workbook was not read is written, with
the manual route.
"""
import bisect
import contextlib
import datetime
import decimal
import functools
import hashlib
import io
import json
import math
import os
import posixpath
import re
import sys
import warnings
import xml.etree.ElementTree as ET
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


LITERAL = re.compile(r'"[^"]*"|\\.|[_*].|\[(?!h+\]|m+\]|s+\])[^\]]*\]', re.I | re.S)
WRITTEN_ZERO, MERIDIEM = "\x01", "\x02"


def literal(match):
    """What is kept of a part of a number format that is not a code: a mark when it writes a zero. '_' only leaves a
    space, and a bracket writes only its currency sign."""
    text = match[0]
    shown = "" if text[0] == "_" else text[2:].partition("-")[0] if text[:2] == "[$" else "" if text[0] == "[" else text
    return WRITTEN_ZERO if "0" in shown else ""


def sections(number_format, value):
    """The sections of a number format that can show this number, holding only its codes and marks for what it writes.
    Elapsed time ([h], [mm]) stays. A format with conditions of its own ([<100]) picks its section by them, so all its
    sections for numbers are given."""
    parts = LITERAL.sub(literal, number_format).lower().split(";")
    # A fourth section, or a last one with @, is for text.
    parts = parts[:-1] if "@" in parts[-1] else parts[:3]
    if not parts or re.search(r"\[[<>=]", number_format):
        return parts
    return [parts[1] if value < 0 and len(parts) > 1 else parts[2] if value == 0 and len(parts) > 2 else parts[0]]


SCALING_COMMA = re.compile(r"[0#?][^0#?]*,[^0#?]*$")


def rescales(number_format, value):
    """Whether the format can show this number multiplied or divided: a percentage, thousands or millions."""
    return any("%" in part or SCALING_COMMA.search(part.split(".")[0]) or SCALING_COMMA.search(part)
               for part in sections(number_format, value))


def pads(number_format, value):
    """Whether the format can show this number with leading zeros the stored number does not have."""
    for part in sections(number_format, value):
        whole = re.split(r"\.|e[+-]", part)[0]
        # From its first 0 on, each digit code shows a digit. A comma after the last code, or an exponent, shows the
        # number scaled, so its stored digits do not say how many are shown.
        codes = len(re.findall("[0#?]", whole[whole.find("0"):] if "0" in whole else ""))
        scaled = SCALING_COMMA.search(whole) or re.search("e[+-]", part)
        if WRITTEN_ZERO in re.split("[0#?]", whole)[0] or codes > (1 if scaled else len(str(int(abs(value))))):
            return True
    return False


def clock(number_format, value):
    """What the format shows this number as: 'date', 'time', 'datetime', 'duration' or None for a plain number.
    'unclear' when it uses a letter that is none of these codes, or its own conditions choose between two of them."""
    kinds = set()
    for part in sections(number_format, value):
        part = re.sub("am/pm|a/p", MERIDIEM, part.replace("general", ""))
        letters = set(re.findall("[a-z]", re.sub("e[+-]", "", part)))
        time = bool(letters & set("hs")) or MERIDIEM in part
        date = bool(letters & set("dy")) or ("m" in letters and not time)
        kinds.add("unclear" if letters - set("dmyhs") else "duration" if re.search(r"\[[hms]+\]", part) else
                  "datetime" if date and time else "date" if date else "time" if time else None)
    return kinds.pop() if len(kinds) == 1 else "unclear" if kinds else None


# Stored values. Each function takes the file's own text and returns None for what breaks the format's rules, so
# nothing is guessed: a cell it cannot read is unresolved.

NUMBER = re.compile(r"-?((0|[1-9][0-9]*)(\.[0-9]*)?|\.[0-9]+)([eE][+-]?[0-9]+)?")
STAMPS = {"datetime": re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(\.[0-9]{1,6})?Z?"),
          "date": re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}"),
          "time": re.compile(r"[0-9]{2}:[0-9]{2}:[0-9]{2}(\.[0-9]{1,6})?")}
DAY = 86_400_000               # milliseconds
LAST_SERIAL = 2_958_465        # 31 December 9999 in the 1900 calendar


def number(text):
    """The number the text writes, whole when it is written whole. Too large, or too small to tell from zero: None."""
    if not NUMBER.fullmatch(text):
        return None
    value = float(text)
    if not math.isfinite(value) or (value == 0 and re.search("[1-9]", re.split("[eE]", text)[0])):
        return None
    return int(text) if re.fullmatch("-?[0-9]+", text) else value


def plain_text(*runs):
    """The text of these runs with their _xHHHH_ escapes read, once each. No escape reaches over two runs."""
    text = "".join(re.sub("_x([0-9A-Fa-f]{4})_", lambda m: chr(int(m[1], 16)), run) for run in runs)
    try:
        return text.encode("utf-16", "surrogatepass").decode("utf-16")
    except UnicodeDecodeError:   # half of a character pair
        return None


def stamp(text):
    """The kind of a date or time stored as text, which is kept as written."""
    for kind, pattern in STAMPS.items():
        if pattern.fullmatch(text):
            try:
                getattr(datetime, kind).fromisoformat(text.removesuffix("Z"))
            except ValueError:
                return None
            return kind, text
    return None


def from_serial(text, shown, from_1904):
    """The date, time or duration a stored day count means, by the file's calendar and what the format shows. Excel's
    1900 calendar has a 29 February that never was, so its days before 1 March 1900 have two readings: None."""
    if abs(float(text)) > LAST_SERIAL + 1:
        return None
    serial = decimal.Decimal(text)
    if shown == "duration":
        ms = int((abs(serial) * DAY).to_integral_value(decimal.ROUND_HALF_UP))
        rest = f"{ms % 60_000 // 1000}" + (f".{ms % 1000:03}" if ms % 1000 else "")
        return "duration", f"{'-' if serial < 0 and ms else ''}PT{ms // 3_600_000}H{ms // 60_000 % 60}M{rest}S"
    if serial < 0:
        return None
    whole = int(serial)
    ms = int(((serial - whole) * DAY).to_integral_value(decimal.ROUND_HALF_UP))
    if shown == "time" and whole == 0:
        return None if ms == DAY else ("time", (datetime.datetime.min + datetime.timedelta(milliseconds=ms)).time()
                                       .isoformat())
    if whole < (0 if from_1904 else 61):
        return None
    first = datetime.datetime(1904, 1, 1) if from_1904 else datetime.datetime(1899, 12, 30)
    try:
        at = first + datetime.timedelta(days=whole, milliseconds=ms)
    except OverflowError:
        return None
    if shown == "date" and at.time() == datetime.time():
        return "date", at.date().isoformat()
    return "datetime", at.isoformat()


def stored_value(kind, text, number_format, strings, from_1904):
    """A cell's type, its value and, for a date, the day count stored for it."""
    if kind == "n":
        text = text.strip()
        value = number(text)
        if value is None or number_format is None:
            return None
        shown = clock(number_format, value)
        if shown is None:
            return "number", value, None
        if shown == "unclear":
            return None
        read = from_serial(text, shown, from_1904)
        return read and (*read, value)
    if kind == "s":
        known = re.fullmatch("[0-9]{1,9}", text) and int(text) < len(strings) and strings[int(text)] is not None
        value = plain_text(*strings[int(text)]) if known else None
    elif kind == "inlineStr":
        value = plain_text(*text)
    elif kind == "str":
        value = plain_text(text)
    elif kind == "b":
        return ("boolean", text == "1", None) if text in ("0", "1") else None
    elif kind == "e":
        return ("error", text, None) if re.fullmatch("#[A-Z0-9/_]+[!?]?", text) else None
    elif kind == "d":
        read = stamp(text)
        return read and (*read, None)
    else:
        return None
    return None if value is None else ("text", value, None)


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
        tc.fields(c, where, ("column", "name", "type"), ("unit", "comments"))
        if not isinstance(c["column"], str) or not tc.COLUMN.fullmatch(c["column"]):
            raise Invalid(f"{where}: column must be a column letter, such as 'B'")
        name = tc.text(c["name"], f"{where} name")
        if c["column"] in letters or name in names:
            raise Invalid(f"{where}: its column or its name is given to an earlier column too")
        letters.add(c["column"])
        names.add(name)
        if c["type"] not in TYPES:
            raise Invalid(f"{where}: type must be one of {', '.join(TYPES)}")
        if type(c.get("comments", False)) is not bool:
            raise Invalid(f"{where}: comments must be true or false")
        unit = {"unit": tc.text(c["unit"], f"{where} unit")} if "unit" in c else {}
        comments = {"comments": True} if c.get("comments") else {}
        columns.append({"column": c["column"], "name": name, "type": c["type"], **unit, **comments})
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
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            names = [name.casefold() for name in z.namelist()]
    except (zipfile.BadZipFile, ValueError, NotImplementedError):
        raise Invalid("the file is not a workbook (.xlsx or .xlsm)") from None
    if len(set(names)) != len(names):
        raise Invalid("the workbook holds two parts with one name, so which one holds is unknown")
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


MAIN = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
CELL = re.compile("([A-Za-z]{1,3})([1-9][0-9]{0,6})")
RANGE = re.compile(r"\$?([A-Za-z]{1,3})\$?([1-9][0-9]{0,6})(?::\$?([A-Za-z]{1,3})\$?([1-9][0-9]{0,6}))?")


def loose_text(element):
    """Whether the element has words of its own between its children, where the format allows none."""
    return any((s or "").strip(" \t\r\n") for s in (element.text, *(child.tail for child in element)))


def run_text(element):
    """The text of a t element, or of a run with one t element and its formatting; None for anything else."""
    if element.tag == MAIN + "r":
        texts = element.findall(MAIN + "t")
        others = [e for e in element if e.tag != MAIN + "t"]
        if len(texts) != 1 or loose_text(element) or any(
                e.tag != MAIN + "rPr" or "".join(e.itertext()).strip(" \t\r\n") for e in others):
            return None
        element = texts[0]
    return element.text or "" if element.tag == MAIN + "t" and not len(element) else None


def rich_text(element):
    """The texts of a string item, one for each run, or None when it holds something that could be text and cannot be
    read. How to pronounce it is left out."""
    parts = [run_text(child) for child in element if child.tag not in (MAIN + "rPh", MAIN + "phoneticPr")]
    return None if None in parts or loose_text(element) else parts


# What a comment may hold beside its text: how its box looks, which some programs wrap in a choice of two forms.
# Its only words are the numbers that place the box, each in an element of its own.
BESIDE_TEXT = (MAIN + "commentPr",
               "{http://schemas.openxmlformats.org/markup-compatibility/2006}AlternateContent")
PLACES = {"{http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing}" + name
          for name in ("col", "colOff", "row", "rowOff")}


def only_looks(element):
    """Whether something beside a comment's text says only how its box looks, or is an empty list of extensions."""
    if element.tag == MAIN + "extLst":
        return not len(element) and not loose_text(element)
    return element.tag in BESIDE_TEXT and all(
        not loose_text(e) or e.tag in PLACES and not len(e) and re.fullmatch(r"\s*-?[0-9]+\s*", e.text, re.ASCII)
        for e in element.iter())


def comment_text(comment):
    """A comment's text, or None when it has no text that can be read or holds something that could be more of it."""
    if comment is None or loose_text(comment):
        return None
    texts = comment.findall(MAIN + "text")
    others = [e for e in comment if e.tag != MAIN + "text"]
    if len(texts) != 1 or not all(map(only_looks, others)):
        return None
    runs = rich_text(texts[0])
    return None if runs is None else plain_text(*runs)


def children(element, allowed):
    """The element's children by name. One it may not have, or has twice, refuses the file: it could hide a cell."""
    found = {}
    if loose_text(element):
        raise Invalid("the sheet holds markup this tool does not read")
    for child in element:
        name = child.tag.removeprefix(MAIN) if child.tag.startswith(MAIN) else None
        if name not in allowed or name in found:
            raise Invalid("the sheet holds markup this tool does not read")
        found[name] = child
    return found


def whole(text):
    """A number the workbook uses to point at something, however it is spelled: 0164 is 164."""
    if not re.fullmatch("[0-9]{1,9}", text or ""):
        raise Invalid("the workbook holds a format number this tool cannot read")
    return int(text)


class Package:
    """The workbook's parts. openpyxl finds them; the strings and formats are read as the file has them, because
    openpyxl changes some strings and accepts an index that points nowhere."""

    def __init__(self, openpyxl, raw):
        from openpyxl.packaging.relationship import get_rels_path
        from openpyxl.reader.excel import ExcelReader
        self.builtin = openpyxl.styles.numbers.BUILTIN_FORMATS
        reader = ExcelReader(io.BytesIO(raw), keep_links=False)
        reader.read_manifest()
        reader.read_workbook()
        self.archive = reader.archive
        # read_bytes refused a file with two names that differ only in case.
        self.names = {name.casefold(): name for name in self.archive.namelist()}
        self.from_1904 = reader.wb.epoch != openpyxl.utils.datetime.WINDOWS_EPOCH
        self.sheets = [(sheet.name, rel) for sheet, rel in reader.parser.find_sheets()]
        self.links = reader.parser.rels.values()
        self.strings = [rich_text(si) for si in self.items("/sharedStrings", "si")]
        self.formats = self.read_formats() or ["General"]
        self.rels_path = get_rels_path

    def dependents(self, part):
        """The parts that a part links to, as (type, path), with None for one outside the file. openpyxl drops every
        link of a part when it cannot read one, so they are read here."""
        path = self.part(self.rels_path(part))
        if path is None:
            return []
        out = []
        for e in ET.fromstring(self.archive.read(path)):
            kind, target = e.get("Type"), e.get("Target")
            if not e.tag.endswith("}Relationship") or not kind or not target:
                raise Invalid("the sheet holds a link to another part that this tool cannot read")
            path = posixpath.normpath(posixpath.join("/", posixpath.dirname(part), target)).lstrip("/")
            out.append((kind, None if e.get("TargetMode") == "External" else path))
        return out

    def part(self, path):
        """The part's name as the file has it, or None. Part names are the same whatever their case."""
        return self.names.get(path.casefold())

    def items(self, link, *tags):
        """Each element with one of the tags in the one part of this kind, if the workbook has it."""
        parts = [rel.target for rel in self.links if rel.Type.endswith(link)]
        if len(parts) > 1:
            raise Invalid("the workbook has two parts where one is allowed")
        for part in parts:
            with self.archive.open(self.part(part) or part) as f:
                yield from (e for _, e in ET.iterparse(f) if e.tag in [MAIN + tag for tag in tags])

    def read_formats(self):
        """The number format of each cell style, or None for one the file does not define. A conditional format (dxf)
        can give a number format of its own under the same id, so it is kept apart: restyles says which of them do."""
        own, styles = {}, []
        self.restyles = []
        for e in self.items("/styles", "numFmts", "cellXfs", "dxfs"):
            if e.tag == MAIN + "numFmts":
                for f in e:
                    n, code = whole(f.get("numFmtId")), f.get("formatCode")
                    own[n] = code if own.get(n, code) == code else None   # one id, two formats: neither is known
            elif e.tag == MAIN + "cellXfs":
                styles += [whole(xf.get("numFmtId", "0")) for xf in e]
            else:
                self.restyles += [dxf.find(MAIN + "numFmt") is not None for dxf in e]
        return [own[n] if n in own else self.builtin.get(n) for n in styles]

    def can_restyle(self, rule):
        """Whether a conditional format may change how a number is shown. One whose format cannot be found may."""
        dxf = rule.get("dxfId")
        if dxf is None:
            return False
        known = re.fullmatch("[0-9]{1,9}", dxf) and int(dxf) < len(self.restyles)
        return self.restyles[int(dxf)] if known else True

    def sheet_part(self, name):
        if len({title.casefold() for title, _ in self.sheets}) != len(self.sheets):
            raise Invalid("two sheets of the workbook have the same name")
        for title, rel in self.sheets:
            if title == name and rel.Type.endswith("/worksheet"):
                return rel.target
        raise Invalid("the workbook has no worksheet with the name the profile gives")


class Sheet:
    """One sheet's cells in the wanted columns, decoded from the file itself. Cells of other columns are skipped, except
    that a formula of theirs can fill or be shared with a wanted cell."""

    def __init__(self, openpyxl, raw, name, wanted, protects, commented=()):
        self.index = openpyxl.utils.cell.column_index_from_string
        self.translator = openpyxl.formula.translate.Translator
        self.package = Package(openpyxl, raw)
        part = self.package.sheet_part(name)
        if protects and any(kind.endswith("/pivotTable") for kind, _ in self.package.dependents(part)):
            raise Invalid("the sheet holds a pivot table, which can copy values from a protected column; ask the owner "
                          "for a sheet without one")
        self.cells, self.seen, self.shared = {}, set(), {}
        self.filled, self.merged = {n: [] for n in wanted}, {n: [] for n in wanted}
        self.last_row = self.last_column = row = 0
        self.restyled = False   # whether a rule of the sheet (conditional formatting) can change a number's format
        with self.package.archive.open(self.package.part(part) or part) as f:
            for _, element in ET.iterparse(f):
                if element.tag == MAIN + "row":
                    row = self.read_row(element, row)
                    element.clear()
                elif element.tag.endswith("}numFmt") or \
                        (element.tag == MAIN + "cfRule" and self.package.can_restyle(element)):
                    self.restyled = True
                elif element.tag == MAIN + "mergeCell":
                    left, top, right, bottom = self.box(element.get("ref"))
                    for n in wanted:
                        if left <= n <= right:
                            # The first cell of a merge holds its value; the rest are covered.
                            self.merged[n].append((top + (n == left), bottom))
                            self.last_row = max(self.last_row, bottom)
        if element.tag != MAIN + "worksheet":
            raise Invalid("the sheet holds markup this tool does not read")
        if self.last_row > ROW_LIMIT:
            raise Invalid(f"the sheet reaches past {ROW_LIMIT} rows; split it, or remove the formatting below its data")
        self.filled = {n: merged_spans(s) for n, s in self.filled.items()}
        self.merged = {n: merged_spans((a, b) for a, b in s if a <= b) for n, s in self.merged.items()}
        self.comments, self.threads, self.has_comments = {}, set(), None
        try:
            plain, self.threads = (self.linked(part, *kind) for kind in (
                ("/comments", MAIN + "comments", MAIN + "comment"),
                ("/threadedComment", "}ThreadedComments", "}threadedComment")))
            self.has_comments = bool(plain or self.threads)
            # Only the comments on these columns are decoded. A thread without words in a plain copy cannot be read.
            self.comments = {at: comment_text(plain.get(at)) for at in {*plain, *self.threads} if at[1] in commented}
            for at in self.comments:
                if at in self.threads and not (self.comments[at] or "").strip(" \t\r\n"):
                    self.comments[at] = None
        except Exception:   # a profile that asks for no comment does not depend on them
            if commented:
                raise

    def linked(self, part, kind, root, item):
        """The comments in the one part of this kind that the sheet links to, by cell. Anything else in it could be a
        comment that would be missed, so it refuses the part."""
        paths = [path for k, path in self.package.dependents(part) if k.endswith(kind)]
        if len(paths) > 1 or None in paths:
            raise Invalid("the sheet's comments are in two parts or outside the file, so they cannot be read")
        out = {}
        for path in paths:
            top = ET.fromstring(self.package.archive.read(self.package.part(path)))
            lists = [e for e in top if e.tag == MAIN + "commentList"] if kind == "/comments" else [top]
            items = [e for e in lists[0] if e.tag.endswith(item)] if len(lists) == 1 else []
            # Beside the comments, only the authors and one kind of extension may stand, with no comment inside.
            aside = {*top, *(lists[0] if lists else ())} - {*lists, *items}
            # No comment may stand inside another one.
            name = item.rpartition("}")[2]
            nested = any(inner is not e and inner.tag.rpartition("}")[2] == name for e in items for inner in e.iter())
            if not top.tag.endswith(root) or len(lists) != 1 or nested or any(map(loose_text, {top, *lists})) or any(
                    not (e.tag == MAIN + "authors" or e.tag.endswith("}extLst")) or
                    any(inner.tag.rpartition("}")[2] == name for inner in e.iter()) for e in aside):
                raise Invalid("the sheet holds comments in markup this tool does not read")
            for e in items:
                m = CELL.fullmatch(e.get("ref", ""))
                if not m:
                    raise Invalid("the sheet holds a comment on a cell this tool cannot find")
                at = int(m[2]), self.index(m[1].upper())
                if at in out and kind == "/comments":   # a thread has one entry for each reply
                    raise Invalid("the sheet gives one cell two comments, so which one holds is unknown")
                out[at] = e
        return out

    def box(self, ref):
        """A range as (left, top, right, bottom), whichever corner it starts from."""
        m = RANGE.fullmatch(ref or "")
        if not m:
            raise Invalid("the sheet holds a range this tool cannot read")
        columns = sorted(self.index(c.upper()) for c in (m[1], m[3] or m[1]))
        rows = sorted(int(r) for r in (m[2], m[4] or m[2]))
        return columns[0], rows[0], columns[1], rows[1]

    def read_row(self, element, previous):
        """Read a row's cells. A row or cell without a reference follows the one before it."""
        given = element.get("r")
        if given is not None and not re.fullmatch("[1-9][0-9]{0,6}", given):
            raise Invalid("the sheet holds a row number this tool cannot read")
        row, n = int(given) if given else previous + 1, 0
        for c in element:
            if c.tag == MAIN + "extLst":
                continue
            m = CELL.fullmatch(c.get("r", "A1"))
            if c.tag != MAIN + "c" or not m:
                raise Invalid("the sheet holds markup this tool does not read")
            if c.get("r") is not None:
                n = self.index(m[1].upper())
                if int(m[2]) != row:
                    raise Invalid("the sheet holds a cell outside its own row")
            else:
                n += 1
            if (row, n) in self.seen:
                raise Invalid("the sheet gives one cell twice, so which one holds is unknown")
            self.seen.add((row, n))
            self.last_row, self.last_column = max(self.last_row, row), max(self.last_column, n)
            self.read_cell(c, row, n)
        return row

    def read_cell(self, element, row, n):
        found = children(element, ("f", "v", "is", "extLst"))
        formula = self.read_formula(found["f"], f"{self.letter(n)}{row}") if "f" in found else None
        if n not in self.filled:
            return
        style = element.get("s", "0")
        if not re.fullmatch("[0-9]{1,6}", style) or int(style) >= len(self.package.formats):
            raise Invalid("a cell names a style the workbook does not have")
        number_format = self.package.formats[int(style)]
        kind = element.get("t", "n")
        # An inline text is kept in is, and every other value in v.
        place, other = ("is", "v") if kind == "inlineStr" else ("v", "is")
        text = None if place not in found else rich_text(found["is"]) if place == "is" else \
            None if len(found["v"]) else found["v"].text or ""
        if other in found or (text is None and place in found):
            value = "unresolved", None, None
        elif text is None or (text == "" and kind not in ("str", "inlineStr")):
            value = ("empty" if formula is None else "unresolved"), None, None
        else:
            value = stored_value(kind, text, number_format, self.package.strings, self.package.from_1904) or \
                ("unresolved", None, None)
        self.cells[row, n] = *value, number_format, formula

    def letter(self, n):
        out = ""
        while n:
            n, rest = divmod(n - 1, 26)
            out = chr(65 + rest) + out
        return out

    def read_formula(self, f, ref):
        """The formula's text as this cell has it. The cells an array formula or a data table fills are noted: only its
        first cell says so, and the rest look like plain values."""
        kind, text = f.get("t", "normal"), f.text or ""
        if len(f):
            raise Invalid("the sheet holds markup this tool does not read")
        if kind in ("array", "dataTable"):
            left, top, right, bottom = self.box(f.get("ref"))
            for n in self.filled:
                if left <= n <= right:
                    self.filled[n].append((top, bottom))
        elif kind == "shared":
            if text:
                self.shared.setdefault(f.get("si"), self.translator("=" + text, ref))
            elif f.get("si") in self.shared:
                return self.shared[f.get("si")].translate_formula(ref)
            else:
                raise Invalid("a cell shares a formula the sheet does not hold")
        elif kind != "normal":
            raise Invalid("the sheet holds a kind of formula this tool does not read")
        return "=" + text if text else ""

    def read(self, row, n):
        """The cell's kind, its value, the day count stored for a date, its number format, and its formula ('' for a
        cell another formula fills)."""
        kind, value, serial, number_format, formula = self.cells.get((row, n), ("empty", None, None, "General", None))
        if formula is None and inside(self.filled[n], row):
            formula = ""
            kind = "unresolved" if kind == "empty" else kind
        if inside(self.merged[n], row):
            return "merged", None, None, None, formula
        return kind, value, serial, number_format, formula


def inside(spans, row):
    """Whether one of the sorted, separate spans holds the row."""
    k = bisect.bisect_right(spans, row, key=lambda span: span[0])
    return k > 0 and row <= spans[k - 1][1]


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
        self.all_known = True    # whether each of those is known to have none, and not one that cannot be shown
        self.shared = []         # lists of rows that share one

    def note(self, order, reason, ref):
        self.found.setdefault((order, reason), []).append(ref)

    def cell(self, row, column):
        """The report's entry for one cell, with its comment when the profile asks for it."""
        entry = self.value(row, column)
        at = row, column["n"]
        if at not in self.sheet.comments:
            return entry
        text = self.sheet.comments[at]
        repeats = entry["type"] == "withheld" or bool(text and self.repeats(text))
        outcome = treatment(False, False, False, repeats, False, text is not None)
        if outcome == "withheld":
            self.note(7, "the comment repeats restricted material, or its cell is withheld, so it is withheld too; a "
                         "person with access must check it", entry["cell"])
        elif outcome == "unresolved":
            self.note(8, "the comment cannot be read", entry["cell"])
        elif at in self.sheet.threads:
            self.note(10, "the comment is the plain copy of a thread, which the file keeps for older programs; a "
                          "person must compare it with the thread", entry["cell"])
        return {**entry, "comment": {"type": "text", "value": text} if outcome == "shown" else
                {"type": outcome, "value": None}}

    def value(self, row, column):
        """The entry for the cell itself."""
        kind, value, serial, number_format, formula = self.sheet.read(row, column["n"])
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
                self.note(3, "a formula with no saved result, or a stored value that cannot be read", ref)
            shown = {"formula": formula} if outcome == "unresolved" and formula else {}
            return {"cell": ref, "type": outcome, "value": None, **unit, **shown}
        if kind == "empty":
            return {"cell": ref, "type": "empty", "value": None, **unit}
        if kind == "error":
            self.note(4, "a spreadsheet error, not a value", ref)
        if kind == "number" and pads(number_format, value):
            self.note(6, "a number whose display format can show leading zeros that the stored value does not have",
                      ref)
        filled = {} if formula is None else {"formula": formula or "filled by a formula in another cell"}
        stored = {} if serial is None else {"serial": serial}
        return {"cell": ref, "type": kind, "value": value, **stored, "number_format": number_format, **unit, **filled}

    def settle_types(self, cells):
        for column in self.columns:
            c = cells[column["name"]]
            if c["type"] in TYPES and not fits(c["type"], c["value"], column["type"]):
                self.note(5, f"holds {c['type']} where the profile expects {column['type']}; kept as it is", c["cell"])

    def unidentify(self, row, key):
        self.unidentified.append(row)
        self.all_known = self.all_known and key["type"] == "empty"

    def records(self):
        rows, by_id = [], {}
        for row in range(self.profile["header_row"] + 1, self.sheet.last_row + 1):
            cells = {c["name"]: self.cell(row, c) for c in self.columns}
            if all(c["type"] in ("empty", "merged") for c in cells.values()):
                if any(c["type"] == "merged" for c in cells.values()):
                    self.unidentify(row, cells[self.key["name"]])
                continue
            self.settle_types(cells)
            key = cells[self.key["name"]]
            if key["type"] == "text" and key["value"].strip():
                rid = key["value"]
            elif fits(key["type"], key["value"], "integer"):
                rid = str(int(key["value"]))
            else:
                self.unidentify(row, key)
                continue
            rows.append({"id": rid, "row": row, "status": "proposed", "cells": cells})
            by_id.setdefault(rid, []).append(rows[-1])
        for same in by_id.values():
            if len(same) > 1:
                for r in same:
                    r["status"] = HELD
                self.shared.append([r["row"] for r in same])
        return rows

    def stray_comments(self, records):
        """List the comments on rows that the report does not record."""
        recorded = {self.profile["header_row"], *(r["row"] for r in records)}
        letters = {c["n"]: c["column"] for c in self.columns}
        for row, n in sorted(self.sheet.comments):
            if row not in recorded:
                self.note(9, "holds a comment on a row that is not recorded, so the comment is not shown",
                          f"{letters[n]}{row}")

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
    permitted_workbook(sources, profile)
    if os.path.lexists(report_path):
        raise Invalid("the report path already exists; nothing is replaced")
    report, names, runs, code, _ = take_in(sources, profile)
    return finish(report, names, runs, code, report_path)


def permitted_workbook(sources, profile):
    source = sources.get(profile["source"]) if isinstance(profile["source"], str) else None
    if source is None or source["kind"] != "workbook":
        raise Invalid("the workbook profile's source must be a workbook in the sources record")
    if source["restricted"]:
        raise Invalid("the workbook is restricted: it was not read, and nothing was written")
    if profile["key"] in source["protected"]:
        raise Invalid("the workbook profile's key column is protected, so no row can be identified")
    return source


def take_in(sources, profile):
    """What one sheet says: the report, what no string in it may repeat (names, runs), the exit code, and what
    comparing its cells must also know: whether a rule can change how numbers are shown (restyled), and whether every
    row's identifier is known (all_known)."""
    source = permitted_workbook(sources, profile)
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
        import openpyxl.formula.translate
        import openpyxl.utils.datetime
    except ImportError:
        skipped = f"openpyxl is not installed, so the workbook was not read: {MANUAL}"
        report.update({"intake": "skipped", "skipped": skipped, "records": [], "to_review": [skipped] + notes})
        return report, names, runs, 3, {}
    index = openpyxl.utils.cell.column_index_from_string
    # From here on only these columns are read, so a protected one reaches nothing below.
    allowed = [{**c, "n": index(c["column"])} for c in profile["columns"] if c["column"] not in source["protected"]]
    with reader_errors():
        sheet = Sheet(openpyxl, raw, profile["sheet"], [c["n"] for c in allowed], bool(source["protected"]),
                      {c["n"] for c in allowed if "comments" in c})
    intake = Intake(sheet, source, profile, allowed, names, runs)
    columns = [{key: c[key] for key in ("column", "name", "type", "unit", "comments") if key in c}
               | {"header": intake.cell(profile["header_row"], c)} for c in allowed]
    records = intake.records()
    intake.stray_comments(records)
    seen = {index(c) for c in source["protected"]} | {index(c["column"]) for c in profile["columns"]}
    unread = sum(n not in seen for n in range(1, sheet.last_column + 1))
    to_review = intake.to_review()
    if not records:
        to_review.append("no record was read below the header row; this does not show that the sheet holds none")
    report.update({"intake": "done", "tool": {"openpyxl": openpyxl.__version__}, "columns": columns,
                   "denied_columns": len(source["protected"]), "unread_columns": unread,
                   "sheet_has_comments": sheet.has_comments, "records": records,
                   "to_review": to_review + notes})
    return report, names, runs, 1 if report["to_review"] else 0, {"restyled": sheet.restyled,
                                                                  "all_known": intake.all_known}


def finish(report, names, runs, code, report_path):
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
    for stream, errors in ((sys.stdout, "backslashreplace"), (sys.stderr, "backslashreplace")):   # the same bytes on every host
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors=errors)
    args = parser.parse_args(argv)
    try:
        code, summary = run(args.sources, args.profile, args.report)
    except Invalid as exc:
        print(f"ERROR {tc.visible(str(exc))}", file=sys.stderr)
        return 2
    sys.stdout.write(summary)
    return code


if __name__ == "__main__":
    sys.exit(main())
