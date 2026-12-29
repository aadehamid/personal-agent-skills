#!/usr/bin/env python3
"""Trace one proposed claim to the passages it cites, and write a review packet. Nothing here approves anything.

    uv run --no-project --python=">=3.11" python trace_claim.py --sources SOURCES.toml --claim CLAIM.toml --report PACKET.json
    uv run --no-project --python=">=3.11" python trace_claim.py --sources SOURCES.toml --claims PATH [PATH ...] --report PACKETS.json
    add --quotations to either to gate on the quotations alone (see the exit codes)
    a PDF source also needs: --with pypdf==7.4.2

The sources record and one claim file go in, or many claim files, all TOML; nothing is changed and one new file is
written.

SOURCES (ontology-sources/1, templates/sources.toml) records each source the claim may cite:
  id, path (relative to the sources file, inside its folder), sha256 (of the file as recorded), version, title,
  kind (original, compiled or interview), access (permitted or restricted; anything else, or no access field, is
  restricted), and optionally restricted_lines, a list of [first, last] line ranges withheld from a permitted
  source. A compiled source (a converted copy) also gives compiled_from, the id of an original source, and
  method, how it was made. An interview source (a transcript) also gives speaker, attribution (named or withheld),
  date (YYYY-MM-DD) and scope. An original or an interview that is a Word, PowerPoint, email, PDF or WebVTT file
  also gives format, reading and optionally include, which documents.py prints and explains: its lines are then the lines of that
  reading, and the packet names the place of each cited line in the file.

CLAIM (ontology-claim/1, templates/claim.toml) is one proposal for review:
  id, statement (the claim in the proposer's words), disposition (open, disputed, accepted-for-review or rejected;
  never approved), optionally inference (what the proposer concludes beyond the quoted words), glossary and
  decision (links to the glossary entry and decision record, relative to the claim file, with an optional
  #heading), open_points (what a person must still settle, such as a sign-off: each one is listed in to_review), then one or more [[basis]] tables, an optional [exception] table with its own statement and
  [[exception.basis]], and optional [[contrary]] tables, each with a note. A basis or contrary table names a
  source, lines = [first, last] and quote, the exact words it relies on. A claim that cites an interview must
  give both glossary and decision.
  Optionally a [mark] table says who gave the claim its disposition: by (a person, or an agent with its model name),
  date (YYYY-MM-DD), disposition (what they marked) and content_sha256 (what they read), and optionally note. The
  packet gives the claim's content_sha256 to copy. It covers what the packet shows of the claim: id, statement,
  inference, exception, basis, contrary and open points, and of each passage its status, source, lines, words and
  note. So it changes with any of them, also when a withheld passage is shown, and stays the same when only the
  disposition, a link, the mark or the space between words does, or words of the source that the packet does not show. When a mark is not for what the
  packet shows, or its disposition is not the claim's, to_review says so. To compute the digest: make a JSON object of
  id, statement, inference (or null), exception (null, or statement and basis), basis, contrary and open_points. A
  passage holds status, and source, lines, original_wording, text_at_locator and note as far as the packet gives them;
  a withheld one holds its status alone. Trim each text and make each run of whitespace in it, no-break spaces
  included, one space. Write ASCII JSON with sorted keys and nothing between the tokens, and take its SHA-256.
  The tool cannot tell whether the named person gave the mark, and a mark approves nothing.

Each cited passage gets one status, decided in this order:
  withheld    the source is restricted, the lines overlap restricted_lines, the passage comes from a compiled
              copy of an original with any restriction, or the text the packet would show repeats restricted
              text (six words in a row, or all of a shorter restricted passage). The packet says only that
              evidence was withheld: no id, title, path, version, digest, locator or text.
  unresolved  the file cannot be read, is not the version recorded (sha256), the lines run past its end, or a
              cited line holds bytes that are not UTF-8 or a replacement character (unreadable material). For a
              compiled copy, the copy and its original must both be readable in full, and the original must be
              the version recorded. For a file with a format, the reading must be the one recorded. Unresolved
              material is listed, never dropped.
  rejected    a compiled copy whose words differ from its original's in any way: a changed, dropped or added
              word (spacing and line breaks aside). Cite the original instead.
  verified    the quote, with spacing normalized, appears in the cited lines starting and ending on word
              boundaries; an apostrophe between letters (can't) and a point or comma between digits (5.5) are
              inside a word. Only a verified quote is shown as original wording.
  mismatch    otherwise; the packet shows the text that is at the cited lines.
The claim's statement and inference are always reported as proposed wording, never as a quotation. A line ends
at LF, CRLF or a lone CR. The packet lists only the sources of the passages it shows.

Guaranteed: nothing the tool copies from restricted material reaches the packet, the console or an error. A
withheld passage leaves no trace of its source: no id, title, path, version, digest, kind, locator or text. A
compiled copy of an original with any restriction is restricted too. Restricted material that cannot be checked as
recorded (a restricted file, or a file with restricted_lines, that cannot be read in full, is not the version
recorded, or ends before its restricted_lines) is refused, and so are two entries for the same file and the same
bytes recorded twice with different restrictions. A glossary or decision link into a file that holds restricted
material (by any path or link, or a byte-for-byte copy of it) is reported as not resolving, whatever it holds. An
error names the field, and the source, basis or pattern by its position; it never repeats a value, a name or a path
from the inputs or the command line.

Screened, best effort: before writing, every string of the packet and the console summary, the claim author's own
words included, is checked against each restricted source's id, title, path (also in its normalized form),
version and digest and each withheld speaker's name, each as a whole word, and against the restricted text: six
words in a row, or all of a shorter restricted passage, where a word is a run of letters and digits after NFKC
normalization and case folding, and adjacent restricted ranges read as one passage. A claim whose own words
repeat any of it is refused, and nothing is written. The screen cannot catch a paraphrase: a person with access
confirms the claim's own wording before the packet is shared.

When the claim's own words name another claim by its id, to_review says where: this tool checks quotations, not what one
claim says of another. An id counts when it has the form of the claim's own id with other digits, such as C7 beside C1,
so an id without a digit is not found. Of a range such as C3-C5, only the two ends are. The note of a withheld passage is not searched.

With --claims, one run traces many claims against one reading of the sources. Each PATH is a claim file, or a folder
whose .toml files are all claims (its subfolders and hidden files are not read). The report is {"report":
"ontology-traces/1", "claims": [...]}, with the packet that a run of its own gives for each claim, in the order given,
the files of a folder by name. The console prints one line for each claim, one for
each passage that is not verified, one for each claim that is named and not in the run (without the lines that would repeat restricted material), and a total; what a person must settle is in the report. If any claim is not
valid, the errors of all of them are listed and nothing is written.

A source that holds the code of a web page is read as plain text, so tags, widths and ids count as words. The console
names each such source that the report shows, once, and its entry under sources carries page_code. This is a notice: it is
no line to review and changes no exit code, because the quotations were compared with the file as it is.

Exit codes: 0 the packet is written and every cited passage is verified, with nothing for the reviewer to settle;
1 the packet is written and lists what the reviewer must settle (to_review); 2 invalid input, an existing report,
restricted material that cannot be checked, or a claim that repeats restricted material: nothing is written (if the
system refuses to remove a file the run created, the error says that it was left). With --quotations, 0 means that
every cited passage is verified, whatever else waits for a person, and 1 that at least one is not: it is withheld,
unresolved, rejected or a mismatch. The report still lists everything to settle, and 0 accepts no claim.
"""
import argparse
import datetime
import functools
import hashlib
import json
import os
import posixpath
import re
import stat
import sys
import tomllib
import unicodedata
from pathlib import Path

if str(Path(__file__).parent) not in sys.path:     # also when this file is run or loaded by its path
    sys.path.insert(0, str(Path(__file__).parent))
import documents  # noqa: E402

LOADED = sys._getframe().f_code     # terms.py of ontology-discovery takes the version of this script from it

SOURCES_VERSION = "ontology-sources/1"
CLAIM_VERSION = "ontology-claim/1"
PACKET_VERSION = "ontology-trace/1"
PACKETS_VERSION = "ontology-traces/1"
INPUT_LIMIT = 1 << 20          # a sources record or a claim
SOURCE_LIMIT = 16 << 20        # a cited document
WINDOW = 6                     # words in a row that count as repeating restricted text
MARK_IS = "as the claim's file says; the tool cannot tell who wrote it, and a mark approves nothing"
KINDS = ("original", "compiled", "interview", "workbook")
DISPOSITIONS = ("open", "disputed", "accepted-for-review", "rejected")
ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}")
SHA256 = re.compile(r"[0-9a-f]{64}")
DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
COLUMN = re.compile(r"[A-Z]{1,2}|[A-W][A-Z]{2}|X[A-E][A-Z]|XF[A-D]")   # A to XFD, the last a sheet can have
ONE_LINE_BREAKERS = re.compile("[\x00-\x1f\x7f-\x9f\u2028\u2029]")
OPEN_OK = "([{\"'‘“«—–"        # a quotation may start after one of these, or after a space
CLOSE_OK = ".,;:!?)]}\"'’”»—–"  # and end before one of these, or before a space
REPLACEMENT = "\ufffd"
BOM = "\ufeff"
APOSTROPHES = "'’‘ʼ"


class Invalid(Exception):
    """An input that is not valid: exit 2, nothing written."""


# The rules, as pure functions.

def status(restricted, readable, current, in_range, copy_lossless, found):
    """A cited passage's status from its facts: withheld, unresolved, rejected, verified or mismatch."""
    if restricted:
        return "withheld"
    if not (readable and current and in_range):
        return "unresolved"
    if not copy_lossless:
        return "rejected"
    return "verified" if found else "mismatch"


def folded(text):
    """The text as the leak check compares it: compatibility-normalized (NFKC) and case folded, so equivalent
    spellings of a letter compare equal."""
    return unicodedata.normalize("NFKC", text).casefold()


def slashed(text):
    """The text with one forward slash for each run of slashes of either kind."""
    return re.sub(r"[\\/]+", "/", text)


def words(text):
    """The words of a text for the leak check: runs of letters and digits in its folded form. Punctuation and
    spacing both separate words, so "Decision:Approve" is two."""
    return re.findall(r"[^\W_]+", folded(text))


def windows(passage):
    """Every run of WINDOW words of a passage, or the whole passage when it is shorter."""
    ws = words(passage)
    k = min(WINDOW, len(ws))
    return {tuple(ws[i:i + k]) for i in range(len(ws) - k + 1)} if k else set()


def repeats(text, runs):
    """Whether the text holds any of the runs of words, as whole words. The runs come from windows, so none is longer
    than WINDOW; a large record holds too many to measure on each call."""
    if not runs:
        return False
    ws = words(text)
    for k in range(1, min(WINDOW, len(ws)) + 1):
        for i in range(len(ws) - k + 1):
            if tuple(ws[i:i + k]) in runs:
                return True
    return False


def leaks(text, passage):
    """Whether the text repeats the passage: six of its words in a row, or all of it when shorter."""
    return repeats(text, windows(passage))


def spaced(text):
    return " ".join(text.split())


def wordlike(ch):
    """A letter, a digit or a combining mark: part of a word."""
    return unicodedata.category(ch)[0] in "LNM"


def joins(text, j):
    """Whether the character at j holds a word together: an apostrophe between word characters (can't), or a
    point or comma between digits (5.5)."""
    if not 0 < j < len(text) - 1:
        return False
    if text[j] in APOSTROPHES:
        return wordlike(text[j - 1]) and wordlike(text[j + 1])
    return text[j] in ".," and text[j - 1].isdigit() and text[j + 1].isdigit()


def found_in(quote, passage):
    """Whether the quote, spacing normalized, appears in the passage starting and ending on word boundaries."""
    q, t = spaced(quote), spaced(passage)
    start = t.find(q)
    while start != -1:
        if whole(t, start, start + len(q)):
            return True
        start = t.find(q, start + 1)
    return False


def whole(t, start, end):
    """Whether the stretch of t from start to end starts and ends on word boundaries."""
    opens = start == 0 or t[start - 1].isspace() or (t[start - 1] in OPEN_OK and not joins(t, start - 1))
    return opens and (end == len(t) or t[end].isspace() or (t[end] in CLOSE_OK and not joins(t, end)))


# Reading inputs.

def read_regular(path, limit):
    """The bytes of a regular file of at most limit bytes; OSError or ValueError otherwise."""
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0))
    with os.fdopen(fd, "rb") as f:
        if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
            raise ValueError("not a regular file")
        raw = f.read(limit + 1)
    if len(raw) > limit:
        raise ValueError(f"over {limit} bytes")
    return raw


def read_toml(path, what, sha256=None):
    """The TOML file's data, from the one reading that has this digest when one is given."""
    return toml_and_digest(path, what, sha256)[0]


def toml_and_digest(path, what, sha256=None, limit=INPUT_LIMIT):
    """The TOML file's data and its sha256, both from one reading, which must have this digest when one is given. An
    error gives only the kind of fault and its place, never the file's words: a TOML message can quote a key, and a file
    system message the path."""
    try:
        raw = read_regular(path, limit)
    except OSError:
        raise Invalid(f"cannot read the {what}: the file is missing or cannot be opened") from None
    except ValueError:
        raise Invalid(f"cannot read the {what}: it is not a regular file of at most {limit} bytes") from None
    found = hashlib.sha256(raw).hexdigest()
    if sha256 is not None and found != sha256:
        raise Invalid(f"cannot read the {what}: it is not the version expected (its sha256 differs)")
    try:
        return tomllib.loads(raw.decode("utf-8")), found
    except UnicodeDecodeError:
        raise Invalid(f"cannot read the {what}: it is not UTF-8 text") from None
    except RecursionError:
        raise Invalid(f"cannot read the {what}: it is nested too deeply") from None
    except tomllib.TOMLDecodeError as exc:
        at = re.search(r"\(at (line \d+, column \d+|end of document)\)$", str(exc))
        raise Invalid(f"cannot read the {what}: it is not valid TOML{f' (at {at.group(1)})' if at else ''}") from None
    except ValueError:   # a value tomllib cannot convert, such as an integer of thousands of digits
        raise Invalid(f"cannot read the {what}: it is not valid TOML") from None


def fields(table, where, required, optional=()):
    if not isinstance(table, dict):
        raise Invalid(f"{where} must be a table")
    unknown = sorted(set(table) - set(required) - set(optional))
    if unknown:
        raise Invalid(f"{where} has a field this tool does not know; its fields are "
                      f"{', '.join(sorted(set(required) | set(optional)))}")
    missing = [k for k in required if k not in table]
    if missing:
        raise Invalid(f"{where}: missing field {missing[0]}")
    return table


def text(value, where):
    if not isinstance(value, str) or not value.strip() or ONE_LINE_BREAKERS.search(value):
        raise Invalid(f"{where} must be text on one line")
    return value


def ident(value, where):
    if not isinstance(value, str) or not ID.fullmatch(value):
        raise Invalid(f"{where} must be an id: letters, digits, '_' and '-', starting with a letter or digit")
    return value


def line_range(value, where):
    if (not isinstance(value, list) or len(value) != 2 or not all(type(n) is int for n in value)
            or not 1 <= value[0] <= value[1] <= 10**9):
        raise Invalid(f"{where} must be lines = [first, last], whole numbers with 1 <= first <= last")
    return tuple(value)


def table_list(value, where, nonempty=True):
    if not isinstance(value, list) or not all(isinstance(v, dict) for v in value) or (nonempty and not value):
        raise Invalid(f"{where} must be a{' non-empty' if nonempty else ''} list of tables")
    return value


def inside(base, relative, where):
    """The real path of a relative path that stays inside base, after following links. A root, a backslash and a
    colon in the first part (it can name a drive on Windows) are refused on every
    host."""
    if (not isinstance(relative, str) or not relative or relative.startswith("/") or "\\" in relative
            or ":" in relative.split("/")[0] or ONE_LINE_BREAKERS.search(relative)):
        raise Invalid(f"{where} must be a relative path written with '/', without a colon in its first part")
    real = os.path.realpath(os.path.join(base, relative))
    try:
        held = os.path.commonpath([real, base]) == base
    except ValueError:   # on another Windows drive, where docs/a:b leads too
        held = False
    if not held:
        raise Invalid(f"{where} leaves its folder")
    return real


def read_sources(path, sha256=None):
    data = read_toml(path, "sources record", sha256)
    fields(data, "the sources record", ("sources", "source"))
    if data["sources"] != SOURCES_VERSION:
        raise Invalid(f"the sources record must say sources = \"{SOURCES_VERSION}\"")
    base = os.path.realpath(os.path.dirname(os.path.abspath(path)))
    sources = {}
    for i, s in enumerate(table_list(data["source"], "source"), 1):
        where = f"source {i}"
        if not isinstance(s, dict) or s.get("kind") not in KINDS:
            raise Invalid(f"{where}: kind must be one of {', '.join(KINDS)}")
        extra = {"original": (), "compiled": ("compiled_from", "method"),
                 "interview": ("speaker", "attribution", "date", "scope"), "workbook": ()}[s["kind"]]
        if "format" in s:
            extra += ("format", "reading")
        # A workbook has columns, not lines: its owner protects whole columns instead.
        optional = ("access", "protected_columns") if s["kind"] == "workbook" else ("access", "restricted_lines")
        if "format" in s:
            if s["kind"] not in ("original", "interview") or s["format"] not in documents.FORMATS:
                raise Invalid(f"{where}: format is for an original or an interview, and is one of "
                              f"{', '.join(documents.FORMATS)}")
            optional += ("include",)
        fields(s, where, ("id", "path", "sha256", "version", "title", "kind") + extra, optional)
        sid = ident(s["id"], f"{where} id")
        if sid in sources:
            raise Invalid(f"{where}: its id is given to an earlier source too")
        if not isinstance(s["sha256"], str) or not SHA256.fullmatch(s["sha256"]):
            raise Invalid(f"{where}: sha256 must be 64 lowercase hex digits")
        if "format" in s and not (isinstance(s["reading"], str) and SHA256.fullmatch(s["reading"])):
            raise Invalid(f"{where}: reading must be the 64 lowercase hex digits that documents.py prints")
        include = s.get("include", [])
        if not isinstance(include, list) or not all(isinstance(p, str) and p in documents.PARTS for p in include) \
                or len(set(include)) != len(include):
            raise Invalid(f"{where} include must be a list of {', '.join(documents.PARTS)}, each once")
        for key in ("version", "title") + tuple(k for k in extra if k not in ("compiled_from", "format", "reading")):
            text(s[key], f"{where} {key}")
        if s["kind"] == "interview":
            if s["attribution"] not in ("named", "withheld"):
                raise Invalid(f"{where}: attribution must be named or withheld")
            if not DATE.fullmatch(s["date"]):
                raise Invalid(f"{where}: date must be YYYY-MM-DD")
        ranges = s.get("restricted_lines", [])
        if not isinstance(ranges, list):
            raise Invalid(f"{where} restricted_lines must be a list of [first, last] ranges")
        protected = s.get("protected_columns", [])
        if not isinstance(protected, list) or not all(isinstance(c, str) and COLUMN.fullmatch(c) for c in protected) \
                or len(set(protected)) != len(protected):
            raise Invalid(f"{where} protected_columns must be a list of different column letters, such as ['E']")
        sources[sid] = {**s, "position": i, "real": inside(base, s["path"], f"{where} path"),
                        "restricted": s.get("access") != "permitted",
                        "ranges": [line_range(r, f"{where} restricted_lines") for r in ranges],
                        "protected": sorted(protected, key=lambda c: (len(c), c)), "include": sorted(include)}
    for sid, s in sources.items():
        if s["kind"] == "compiled":
            origin = sources.get(s["compiled_from"]) if isinstance(s["compiled_from"], str) else None
            if origin is None or origin["kind"] != "original":
                raise Invalid(f"source {s['position']}: compiled_from must name an original source in this record")
    # One file, or the same bytes, under two entries could carry two different restrictions, and the looser one
    # would show what the other withholds. A compiled copy takes its original's restrictions, so the restrictions
    # compared are the ones in force (a hard link to a restricted compiled copy is the same bytes, withheld).
    # A file is known by its identity on disk, so two hard links to it are one file whatever digests they record.
    by_path, by_digest = {}, {}
    for s in sources.values():
        key = file_identity(s["real"])
        if key in by_path:
            raise Invalid(f"source {s['position']} records the same file as source {by_path[key]['position']}; "
                          "record each file once")
        for other in by_digest.get(s["sha256"], []):
            if in_force(s, sources) != in_force(other, sources) and \
                    other["id"] != s.get("compiled_from") and s["id"] != other.get("compiled_from"):
                raise Invalid(f"source {s['position']} holds the same bytes as source {other['position']} with "
                              "different restrictions; record the file once, or give both the same restrictions")
        by_path[key] = s
        by_digest.setdefault(s["sha256"], []).append(s)
    return sources


def file_identity(real):
    """The file's device and inode, or its resolved path when it cannot be found."""
    try:
        st = os.stat(real)
    except OSError:
        return real
    return st.st_dev, st.st_ino


def is_current(source):
    """Whether the source's file can be read and is the version recorded."""
    try:
        return hashlib.sha256(read_regular(source["real"], SOURCE_LIMIT)).hexdigest() == source["sha256"]
    except (OSError, ValueError):
        return False


def in_force(source, sources):
    """The restrictions in force on a source: withheld whole, the lines withheld, the columns protected, or the parts
    of a file that are read although its readers do not see them at once."""
    return withheld_whole(source, sources), source["ranges"], source["protected"], source["include"]


def read_passages(tables, where, sources, note=False):
    out = []
    for i, b in enumerate(tables, 1):
        w = f"{where} {i}"
        fields(b, w, ("source", "lines", "quote") + (("note",) if note else ()))
        if not isinstance(b["source"], str) or b["source"] not in sources:
            raise Invalid(f"{w}: its source is not in the sources record")
        if sources[b["source"]]["kind"] == "workbook":
            raise Invalid(f"{w}: its source is a workbook, which has cells, not lines; read it with workbook.py")
        if isinstance(b["quote"], str) and ONE_LINE_BREAKERS.search(b["quote"]):
            raise Invalid(f"{w} quote must be text on one line: write a line break or tab in the source as one space, and cite "
                          "every line the words are on")
        quote = text(b["quote"], f"{w} quote")
        if sum(ch.isalnum() for ch in quote) < 3:
            raise Invalid(f"{w}: the quote must hold at least three letters or digits to be checked")
        out.append({"source": b["source"], "lines": line_range(b["lines"], f"{w} lines"), "quote": quote,
                    **({"note": text(b["note"], f"{w} note")} if note else {})})
    return out


def read_claim(path, sources):
    c, digest = toml_and_digest(path, "claim")
    if digest in {s["sha256"] for s in sources.values()}:     # it may be restricted, and a claim is no evidence for itself
        raise Invalid("the claim's file is a recorded source, or a copy of one: write the claim in a file of its own")
    fields(c, "the claim", ("claim", "id", "statement", "disposition", "basis"),
           ("inference", "glossary", "decision", "exception", "contrary", "open_points", "mark"))
    if c["claim"] != CLAIM_VERSION:
        raise Invalid(f"the claim must say claim = \"{CLAIM_VERSION}\"")
    if c["disposition"] == "approved":
        raise Invalid("a discovery claim is never approved: approval belongs to its owner, outside this packet; "
                      f"dispositions are {', '.join(DISPOSITIONS)}")
    if c["disposition"] not in DISPOSITIONS:
        raise Invalid(f"the claim's disposition must be one of {', '.join(DISPOSITIONS)}")
    claim = {"id": ident(c["id"], "the claim id"), "statement": text(c["statement"], "the claim statement"),
             "disposition": c["disposition"], "inference": None, "glossary": None, "decision": None,
             "folder": os.path.realpath(os.path.dirname(os.path.abspath(path)))}
    for key in ("inference", "glossary", "decision"):
        if key in c:
            claim[key] = text(c[key], f"the claim {key}")
    points = c.get("open_points", [])
    if not isinstance(points, list) or ("open_points" in c and not points):
        raise Invalid("the claim's open_points must be a non-empty list")
    claim["open_points"] = [text(p, f"the claim's open point {i}") for i, p in enumerate(points, 1)]
    if len(set(claim["open_points"])) != len(points):
        raise Invalid("the claim's open_points must not repeat one")
    claim["basis"] = read_passages(table_list(c["basis"], "basis"), "basis", sources)
    claim["exception"] = None
    if "exception" in c:
        e = fields(c["exception"], "the exception", ("statement", "basis"))
        claim["exception"] = {"statement": text(e["statement"], "the exception statement"),
                              "basis": read_passages(table_list(e["basis"], "exception basis"), "exception basis",
                                                     sources)}
    claim["contrary"] = read_passages(table_list(c.get("contrary", []), "contrary", nonempty=False), "contrary",
                                      sources, note=True)
    # Only an interview whose passages can be shown: a withheld source's kind stays hidden, and the person with
    # access who checks its passage checks the links too.
    if any(sources[b["source"]]["kind"] == "interview" and not withheld_whole(sources[b["source"]], sources)
           and not overlaps(b["lines"], sources[b["source"]]["ranges"]) for b in cited(claim)):
        for key, name in (("glossary", "glossary entry"), ("decision", "decision record")):
            if claim[key] is None:
                raise Invalid(f"a claim that cites an interview must link its {name} ({key} = ...)")
    claim["mark"] = read_mark(c["mark"]) if "mark" in c else None
    return claim


def read_mark(table):
    fields(table, "the mark", ("by", "date", "disposition", "content_sha256"), ("note",))
    if table["disposition"] not in DISPOSITIONS:
        raise Invalid(f"the mark's disposition must be one of {', '.join(DISPOSITIONS)}")
    if not isinstance(table["content_sha256"], str) or not SHA256.fullmatch(table["content_sha256"]):
        raise Invalid("the mark's content_sha256 must be 64 lowercase hexadecimal digits")
    return {"by": text(table["by"], "the mark's by"), "date": day(table["date"]),
            "disposition": table["disposition"], "content_sha256": table["content_sha256"],
            "note": text(table["note"], "the mark's note") if "note" in table else None}


def day(value):
    """A day of the calendar as YYYY-MM-DD, quoted in the file or not."""
    if type(value) is datetime.date:
        return value.isoformat()
    if isinstance(value, str) and DATE.fullmatch(value) and value.isascii():
        try:
            return datetime.date.fromisoformat(value).isoformat()
        except ValueError:
            pass
    raise Invalid("the mark's date must be a day as YYYY-MM-DD")


def content_digest(claim, basis, exception, contrary):
    """What a mark is about: what the packet shows of the claim and its passages, without the disposition, the links and
    the mark. It is built from the packet's own entries, so it can tell nothing about a withheld passage."""
    def plain(value):
        if isinstance(value, dict):
            return {k: plain(v) for k, v in value.items()}
        if isinstance(value, (list, tuple)):
            return [plain(v) for v in value]
        return " ".join(value.split()) if isinstance(value, str) else value

    def passages_of(items):
        return [{"status": item["status"], **{k: item["locator"][k] for k in ("source", "lines") if "locator" in item},
                 **{k: item[k] for k in ("original_wording", "text_at_locator", "note") if k in item}} for item in items]
    content = plain({"id": claim["id"], "statement": claim["statement"], "inference": claim["inference"],
                     "exception": exception and {"statement": exception["statement"], "basis": passages_of(exception["basis"])},
                     "basis": passages_of(basis), "contrary": passages_of(contrary), "open_points": claim["open_points"]})
    return hashlib.sha256(json.dumps(content, sort_keys=True, separators=(",", ":")).encode("ascii")).hexdigest()


def mark_problems(claim, digest):
    mark = claim["mark"]
    if mark is None:
        return []
    who = f"{mark['disposition']} by {mark['by']}, {mark['date']}"
    out = []
    if mark["content_sha256"] != digest:
        out.append(f"its mark ({who}) is not for what this packet shows: it needs a new one")
    if mark["disposition"] != claim["disposition"]:
        out.append(f"the claim's disposition is {claim['disposition']}, but its mark says {who}")
    return out


def named_claims(claim, contrary):
    """Each other claim that a claim's own words name, as (where, id). contrary: the traced passages, because the note of
    a withheld one is not shown."""
    if not re.search(r"[0-9]", claim["id"]):
        return []
    form = re.sub(r"[0-9]+", "[0-9]+", claim["id"])     # an id needs no escape: see ID
    span = re.compile(f"({form})(?:-({form}))?")        # C3-C5 names both ends

    def ids(text):
        tokens = re.findall(r"[\w-]+", text or "")          # whole, because an id may hold and end in "-" or "_"
        whole = (span.fullmatch(t) or span.fullmatch(re.sub(r"^(_+)(.*)\1$", r"\2", t)) for t in tokens)    # _C3_ is emphasis
        return dict.fromkeys(one for found in whole if found for one in found.groups()
                             if one and one != claim["id"] and ID.fullmatch(one))

    words = [("statement", claim["statement"]), ("inference", claim["inference"]),
             ("exception's statement", claim["exception"] and claim["exception"]["statement"]),
             *((f"open point {i}", p) for i, p in enumerate(claim["open_points"], 1)),
             *((f"note on contrary evidence {i}", p.get("note")) for i, p in enumerate(contrary, 1)),
             ("mark's note", claim["mark"] and claim["mark"]["note"])]
    return [(where, found) for where, text in words for found in ids(text)]


def cited(claim):
    return claim["basis"] + claim["contrary"] + (claim["exception"]["basis"] if claim["exception"] else [])


# Opening documents.

def split_lines(data):
    """The lines of a file's bytes or text: a line ends at LF, CRLF or a lone CR, and a final line end adds no
    line."""
    if not data:
        return []
    nl = "\n" if isinstance(data, str) else b"\n"
    cr = "\r" if isinstance(data, str) else b"\r"
    lines = data.replace(cr + nl, nl).replace(cr, nl).split(nl)
    return lines[:-1] if not lines[-1] else lines


class Document:
    """A source file's lines as read: each line's text, or None where its bytes are not readable text. A file with a
    format has the lines of its reading (documents.py), with the place of each in places."""

    def __init__(self, source):
        self.reading, self.places, self.missing = None, None, False
        self.error, self.lines, self.digest, self.current = None, [], None, False
        self.loose = []        # every line, its unreadable bytes read as spaces: for spotting restricted words
        self._words = None
        try:
            raw = read_regular(source["real"], SOURCE_LIMIT)
        except (OSError, ValueError) as exc:
            self.error = f"the file cannot be read ({type(exc).__name__})"
            return
        self.digest = hashlib.sha256(raw).hexdigest()
        self.current = self.digest == source["sha256"]
        if "format" in source:
            if self.current:       # another version of the file may have any lines, and none of them is trusted
                self.read_as(source, raw)
            return
        for line in split_lines(raw):
            try:
                decoded = line.decode("utf-8")
            except UnicodeDecodeError:
                decoded = None
            self.lines.append(None if decoded is None or REPLACEMENT in decoded else decoded)
            self.loose.append(line.decode("utf-8", errors="replace").replace(REPLACEMENT, " "))
        # A byte-order mark in front of a file is not part of its text.
        for kept in (self.lines, self.loose):
            if kept and kept[0]:
                kept[0] = kept[0].removeprefix(BOM)

    def read_as(self, source, raw):
        try:
            self.reading = documents.read(raw, source["format"], source["include"])
        except documents.Unreadable as exc:
            self.missing = isinstance(exc, documents.Missing)
            self.error = f"the file cannot be read as {source['format']}: {exc}"
            return
        self.lines, self.loose, self.places = self.reading.lines, self.reading.loose, self.reading.places
        self.current = self.reading.digest() == source["reading"]

    def stale(self):
        """Why a readable file is not the one recorded."""
        if self.reading:
            return ("documents.py now gives another reading of the file than the one recorded, so its line numbers can "
                    "mean other lines; record the source again")
        return "the file is not the version recorded (its sha256 differs)"

    def readable(self):
        return self.error is None

    def all_readable(self):
        return self.error is None and None not in self.lines and not (self.reading and self.reading.holes)

    def places_of(self, first, last):
        """Where lines first..last stand in a file that was read by its format, each place once."""
        return list(dict.fromkeys(p for p in self.places[first - 1:last] if p))

    def text(self, first=1, last=None):
        return " ".join(line for line in self.lines[first - 1:last] if line is not None)

    def loose_text(self, first=1, last=None):
        """The text of the lines with any unreadable bytes as spaces. Restricted lines are protected by what can
        be read of them, even when a byte in them cannot."""
        return " ".join(self.loose[first - 1:last])

    def words(self):
        """The whole file's words, split once: every passage cited from a compiled copy compares them."""
        if self._words is None:
            self._words = self.text().split()
        return self._words


def overlap(first, last, a, b):
    """Whether lines first..last share a line with lines a..b."""
    return first <= b and a <= last


def overlaps(lines, ranges):
    return any(overlap(lines[0], lines[1], a, b) for a, b in ranges)


def trace(passage, sources, docs, runs):
    """The packet entry for one cited passage."""
    source = sources[passage["source"]]
    origin = sources[source["compiled_from"]] if source["kind"] == "compiled" else None
    first, last = passage["lines"]
    doc = docs[source["id"]]
    original = docs[origin["id"]] if origin else None
    # A compiled copy is compared with its original word for word, so both must be readable in full.
    readable = doc.readable() and (origin is None or (doc.all_readable() and original.all_readable()))
    current = readable and doc.current and (origin is None or original.current)
    in_range = readable and last <= len(doc.lines)
    lines = doc.lines[first - 1:last] if in_range else []
    readable = readable and None not in lines
    shown = spaced(" ".join(line for line in lines if line is not None))
    restricted = (withheld_whole(source, sources) or overlaps(passage["lines"], source["ranges"])
                  or repeats(shown, runs))
    # A withheld passage never reaches the copy check, so a restricted copy is not compared.
    lossless = origin is None or (not restricted and readable and current and doc.words() == original.words())
    result = status(restricted, readable, current, in_range, lossless, in_range and found_in(passage["quote"], shown))
    if result == "withheld":
        return {"status": "withheld", "reason": "restricted evidence"}
    item = {"status": result, "locator": {"source": source["id"], "lines": [first, last],
                                          "version": source["version"], "title": source["title"]}}
    if doc.places and in_range and current:
        item["locator"]["places"] = doc.places_of(first, last)
    if source["kind"] == "interview":
        item["interview"] = {"speaker": source["speaker"] if source["attribution"] == "named" else "withheld",
                             "date": source["date"], "scope": source["scope"]}
    if origin is not None:
        item["compiled_from"] = {"source": origin["id"], "version": origin["version"], "title": origin["title"]}
        item["compiled_by"] = source["method"]
    if result == "unresolved":
        item["reason"] = unresolved_reason(doc, origin, original, current, in_range)
    elif result == "rejected":
        item["reason"] = f"lossy compiled copy: its words differ from {origin['id']}'s; cite the original instead"
    elif result == "verified":
        item["original_wording"] = passage["quote"]
    else:
        item["reason"] = "the quote is not at the cited lines"
        item["text_at_locator"] = shown
    if "note" in passage:
        item["note"] = passage["note"]
    return item


def unresolved_reason(doc, origin, original, current, in_range):
    if not doc.readable():
        return doc.error
    if origin is not None and not doc.all_readable():
        return ("the copy holds unreadable material (bytes that are not text), so it cannot be checked against its "
                "original")
    if origin is not None and not original.all_readable():
        return f"its original {origin['id']} cannot be read in full, so the copy cannot be checked against it"
    if not current:
        return doc.stale() if not doc.current else original.stale()
    if not in_range:
        return f"the cited lines run past the end of the file ({len(doc.lines)} lines)"
    if doc.reading:
        return "unreadable material in the cited lines (characters that the file does not say how to read)"
    return "unreadable material in the cited lines (bytes that are not text)"


# The restricted material nothing in the packet may repeat.

def unchecked(doc, ranges):
    """Why a file's restricted material cannot be checked as recorded, or None."""
    if not doc.readable():
        return "the file cannot be read in full" + (", since pypdf is not installed" if doc.missing else "")
    if not doc.current:
        return doc.stale()
    if any(b > len(doc.loose) for _, b in ranges):
        return "its restricted_lines run past the end of the file"
    return None


def restricted_material(sources, docs):
    """Names (label, string) and runs of words that no string in the packet may repeat. Restricted material that
    cannot be checked as recorded is refused: the check never passes on what it could not read."""
    names, runs = [], set()
    for s in sources.values():
        if s["kind"] == "interview" and s["attribution"] == "withheld":
            names.append(("a withheld speaker's name", s["speaker"]))
        hidden = withheld_whole(s, sources)
        if s["protected"] and not hidden and not is_current(s):
            # A copy of this workbook could be recorded without the protection, and only a true digest shows that.
            raise Invalid(f"source {s['position']}: its protected columns cannot be checked: the file cannot be read "
                          "or is not the version recorded; nothing was written")
        if not (hidden or s["ranges"]):
            continue
        doc = docs[s["id"]]
        why = unchecked(doc, s["ranges"])
        if why:
            raise Invalid(f"source {s['position']}: its restricted material cannot be checked: {why}; nothing was "
                          "written")
        if hidden:
            names += [(f"a restricted source's {key}", s[key]) for key in ("id", "title", "path", "version", "sha256")]
            names.append(("a restricted source's path", posixpath.normpath(slashed(s["path"]))))
            # A workbook's bytes are compressed, so they hold no words to compare; unread_workbooks says so.
            if s["kind"] != "workbook":
                runs |= windows(doc.loose_text())
        ranges = sorted(s["ranges"])
        for a, b in ranges:
            runs |= windows(doc.loose_text(a, b))
        # What the reading left out, such as a comment, is not for this audience either, except where it only repeats
        # what this audience may see.
        if doc.reading:
            seen = "" if hidden else " ".join(line for n, line in enumerate(doc.loose, 1) if not overlaps((n, n), ranges))
            whole, plain = windows(seen), f" {' '.join(words(seen))} "
            for passage in doc.reading.unread:
                # A passage of one word stays out: a hidden "no" would withhold every line that holds this word.
                runs |= {run for run in windows(passage) - whole if len(run) == WINDOW or (
                    len(run) > 1 and f" {' '.join(run)} " not in plain)}
        # The ranges read one after another as well, so a run of words across adjacent ranges, or across a gap of
        # blank lines, counts.
        runs |= windows(" ".join(doc.loose_text(a, b) for a, b in ranges))
    return names, runs


def unread_workbooks(sources):
    """Whether the record holds a restricted workbook or protected columns, whose cells only workbook.py reads."""
    return any(s["kind"] == "workbook" and (s["restricted"] or s["protected"]) for s in sources.values())


WORKBOOK_NOTE = ("the sources record holds a restricted workbook or protected columns, whose cells this tool does not "
                 "read; a person with access must check that nothing here repeats them")


DOCUMENT_NOTE = ("the sources record holds a restricted file with parts that are not read (such as comments, notes, "
                 "hidden words or pictures); a person with access must check that nothing here repeats them")


def unread_parts(sources, docs):
    """Whether a file with restricted material has parts that its reading leaves out, so nothing could be compared
    with them."""
    return any(docs[sid].reading and docs[sid].reading.left_out for sid, s in sources.items()
               if withheld_whole(s, sources) or s["ranges"])


# How a web page starts: a comment or an XML line may stand before its first tag.
PAGE_START = re.compile(r"\ufeff?\s*(?:<\?xml[^>]*>\s*)?(?:<!--(?:(?!-->).)*-->\s*)*<(?:!doctype\s+html|html|head|body)(?=[\s>])",
                        re.IGNORECASE | re.DOTALL)
TAG = re.compile(r"</?[a-z][^<>]*>", re.IGNORECASE)
PAGE_NOTE = ("the file is the code of a web page and was read as plain text, so tags, widths and ids count as words, and one "
             "sentence can run over several cells; record a copy of the page as text or PDF, and cite that")


def page_code(source, lines, hidden):
    """Whether a source that is read as text is the code of a web page: it starts as one, or its name ends as one and a tag
    stands in it. Only lines that may be read count, so the answer tells nothing of a withheld line. lines: the text of each
    line, or None; hidden: the numbers of the lines that are withheld."""
    if "format" in source:
        return False
    before = min(hidden, default=len(lines) + 1)
    if PAGE_START.match(" ".join(line or "" for line in lines[:min(before - 1, 200)])[:4096]):
        return True
    return source["path"].lower().endswith((".html", ".htm", ".xhtml")) and any(
        TAG.search(line) for n, line in enumerate(lines, 1) if line and n not in hidden)


def discard(path, what):
    """Remove a file this run created, and say whether it is gone, without naming the path."""
    try:
        os.unlink(path)
    except OSError:
        return f"{what} could not be removed: delete it before using that folder again"
    return "nothing was kept"


def withheld_whole(source, sources):
    """Whether every passage of the source is withheld: it is restricted, or it is a compiled copy of an original
    with any restriction."""
    if source["restricted"]:
        return True
    origin = sources[source["compiled_from"]] if source["kind"] == "compiled" else None
    return origin is not None and (origin["restricted"] or bool(origin["ranges"]))


def restricted_docs(sources, record):
    """The text of each of these sources that holds restricted material, by the whole record's restrictions."""
    return {sid: Document(s) for sid, s in sources.items() if withheld_whole(s, record) or s["ranges"]}


def repeated(value, names, runs):
    """What the value repeats of the restricted material, or None."""
    texts = {folded(value), slashed(folded(value))}   # a text may name a file with either slash, or with both
    for label, name in names:
        if any(bounded(name).search(text) for text in texts):
            return label
    return "restricted text" if repeats(value, runs) else None


def refuse_repeats(what, values, names, runs):
    """Refuse to write a packet or report when any of its strings repeats restricted material."""
    if not (names or runs):
        return
    for value in dict.fromkeys(values):
        hit = repeated(value, names, runs)
        if hit:
            raise Invalid(f"the {what} would repeat {hit}; nothing was written")


@functools.lru_cache(maxsize=1024)
def bounded(name):
    """The name, folded, where it stands as a whole word: no letter, digit, '_' or '-' just before an end of the name
    that is a letter or digit, or just after one. A restricted id S1 is found in "see S1." but not in a permitted id
    S10, and a name of punctuation alone, such as "!!!", is found wherever it appears, even in "approval!!!"."""
    f = folded(name)
    before = r"(?<![\w-])" if re.match(r"\w", f) else ""
    after = r"(?![\w-])" if re.search(r"\w\Z", f) else ""
    return re.compile(before + re.escape(f) + after)


def strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for k, v in value.items():
            yield k
            yield from strings(v)
    elif isinstance(value, list):
        for v in value:
            yield from strings(v)


# The packet.

def build(claim, sources, docs, runs):
    basis = [trace(b, sources, docs, runs) for b in claim["basis"]]
    exception = None
    if claim["exception"]:
        exception = {"statement": claim["exception"]["statement"],
                     "basis": [trace(b, sources, docs, runs) for b in claim["exception"]["basis"]]}
    contrary = [trace(b, sources, docs, runs) for b in claim["contrary"]]
    exception_basis = exception["basis"] if exception else []
    to_review = [f"open point {i}: {p}" for i, p in enumerate(claim["open_points"], 1)]
    for role, items in (("basis", basis), ("exception basis", exception_basis), ("contrary evidence", contrary)):
        for i, item in enumerate(items, 1):
            if item["status"] == "withheld":
                to_review.append(f"{role} {i}: withheld as restricted evidence; a person with access must check it")
            elif item["status"] != "verified":
                to_review.append(f"{role} {i}: {item['status']}: {item['reason']}")
    if contrary:
        to_review.append(f"contrary evidence: {len(contrary)} passage(s) cited against the claim; settle them")
    if claim["disposition"] == "disputed":
        to_review.append("the claim is disputed: the disagreement stays open until its owner settles it")
    # Judged on the passages the packet shows: a withheld passage's kind stays hidden.
    if not any(item["status"] == "withheld" for item in basis) and \
            all(sources[b["source"]]["kind"] == "interview" for b in claim["basis"]):
        to_review.append("the claim rests only on interviews: it needs an authoritative source before it can be "
                         "accepted")
    digest = content_digest(claim, basis, exception, contrary)
    to_review += mark_problems(claim, digest)
    named = named_claims(claim, contrary)
    to_review += [f"the {where} names the claim {other}: a person compares what it says with that claim" for where, other in named]
    for key in ("glossary", "decision"):
        if claim[key] is not None and not link_resolves(claim[key], claim["folder"], unreadable_links(sources)):
            to_review.append(f"the {key} link {claim[key]} does not resolve")
    if unread_workbooks(sources):
        to_review.append(WORKBOOK_NOTE)
    if unread_parts(sources, docs):
        to_review.append(DOCUMENT_NOTE)
    every = basis + exception_basis + contrary
    shown = [item for item in every if item["status"] != "withheld"]
    for sid in sorted({item["locator"]["source"] for item in shown}
                      | {item["compiled_from"]["source"] for item in shown if "compiled_from" in item}):
        left_out = documents.leftovers(docs[sid].reading) if docs[sid].reading else []
        if left_out:
            to_review.append(f"{sid}: parts of the file were not read ({'; '.join(left_out)}); look at them in the file")
    code = {sid for sid in {item["locator"]["source"] for item in shown}
            if page_code(sources[sid], docs[sid].lines, {n for a, b in sources[sid]["ranges"] for n in range(a, b + 1)})}
    return {
        "packet": PACKET_VERSION,
        "claim": {"id": claim["id"], "status": "proposed", "statement": claim["statement"],
                  "statement_is": "proposed wording, not a quotation", "inference": claim["inference"],
                  "open_points": claim["open_points"],
                  "disposition": claim["disposition"], "glossary": claim["glossary"], "decision": claim["decision"],
                  "content_sha256": digest,
                  # Without the mark's own digest: one that is out of date may be of words that are withheld now.
                  **({"mark": {**{k: v for k, v in claim["mark"].items() if k != "content_sha256"},
                               "current": claim["mark"]["content_sha256"] == digest, "mark_is": MARK_IS}} if claim["mark"] else {})},
        "basis": basis,
        "exception": exception,
        "contrary": contrary,
        "unresolved": [dict(item) for item in every if item["status"] == "unresolved"],
        "withheld": sum(item["status"] == "withheld" for item in every),
        "to_review": to_review,
        "names_claims": list(dict.fromkeys(other for _, other in named)),
        # Only the sources of passages the packet shows: a withheld passage leaves no trace of its source.
        "sources": [{"id": sid, "kind": sources[sid]["kind"], "version": sources[sid]["version"],
                     "title": sources[sid]["title"], "sha256": docs[sid].digest,
                     **({"page_code": True} if sid in code else {})}
                    for sid in sorted({item["locator"]["source"] for item in every if item["status"] != "withheld"})],
    }


def slug(heading):
    t = re.sub(r"[^\w\- ]", "", unicodedata.normalize("NFKC", heading).strip().casefold())
    return t.replace(" ", "-")


def unreadable_links(sources):
    """The digests a link may not be read from: those of every file that holds restricted material. Such a file
    must be the version recorded or the run is refused, so its digest finds it by any path or link, and a
    byte-for-byte copy of it too."""
    return {s["sha256"] for s in sources.values() if withheld_whole(s, sources) or s["ranges"]}


def link_resolves(link, folder, blocked):
    """Whether the link names a readable file, and a heading in it when it has an anchor. A link into restricted
    material is reported as not resolving, whatever the file holds, so the answer tells nothing about it."""
    path, _, anchor = link.partition("#")
    try:
        raw = read_regular(inside(folder, path, "link"), SOURCE_LIMIT)
        if hashlib.sha256(raw).hexdigest() in blocked:
            return False
        body = raw.decode("utf-8")
    except (Invalid, OSError, ValueError):   # UnicodeDecodeError is a ValueError
        return False
    return not anchor or anchor in headings(body)


def headings(markdown):
    """The anchors of a Markdown file's headings as a reader sees them: an ATX heading ("## Title", up to three
    spaces in) or a Setext heading (a line underlined with = or -), outside fenced code blocks and HTML
    comments."""
    out, fence, comment, previous = set(), None, False, None
    for line in split_lines(markdown.removeprefix(BOM)):
        indent = len(line) - len(line.lstrip(" "))
        mark = re.match(r" {0,3}(`{3,}|~{3,})", line)
        if comment:
            comment, previous = "-->" not in line, None
        elif fence is not None:
            if mark and mark.group(1)[0] == fence[0] and len(mark.group(1)) >= len(fence) \
                    and not line.strip()[len(mark.group(1)):].strip():
                fence = None
            previous = None
        elif mark:
            fence, previous = mark.group(1), None
        elif indent <= 3 and line.lstrip(" ").startswith("<!--"):
            comment, previous = "-->" not in line.lstrip(" ")[4:], None
        elif re.match(r" {0,3}#{1,6}\s+(.+?)\s*#*\s*$", line):
            out.add(slug(re.match(r" {0,3}#{1,6}\s+(.+?)\s*#*\s*$", line).group(1)))
            previous = None
        elif previous is not None and re.fullmatch(r" {0,3}(=+|-+)\s*", line):
            out.add(slug(previous.strip()))
            previous = None
        else:
            previous = line if line.strip() and indent <= 3 else None
    return out


def console(packet):
    """The summary printed for the person, one line per item, with control characters made visible."""
    c = packet["claim"]
    lines = [f"Claim {c['id']} ({c['status']}, {c['disposition']}): {c['statement']}",
             "  The statement is proposed wording, not a quotation."]
    if c["inference"]:
        lines.append(f"  Inference (proposed): {c['inference']}")
    if "mark" in c:
        m = c["mark"]
        lines.append(f"  The claim's file says: marked {m['disposition']} by {m['by']}, {m['date']}"
                     + ("" if m["current"] else "; not for what this packet shows") + (f"; note: {m['note']}" if m["note"] else ""))
        lines.append("  The tool cannot tell who wrote the mark, and a mark approves nothing.")
    sections = [("Basis", packet["basis"]), ("Contrary evidence", packet["contrary"])]
    if packet["exception"]:
        lines.append(f"Exception (proposed): {packet['exception']['statement']}")
        sections.insert(1, ("Exception basis", packet["exception"]["basis"]))
    else:
        lines.append("Exception: none recorded")
    for title, items in sections:
        for i, item in enumerate(items, 1):
            if item["status"] == "withheld":
                lines.append(f"{title} {i}: WITHHELD restricted evidence")
                continue
            loc = item["locator"]
            at = "".join(f", {place}" for place in loc.get("places", ()))
            where = f"{loc['source']} lines {loc['lines'][0]}-{loc['lines'][1]}{at} ({loc['title']}, {loc['version']})"
            if item["status"] == "verified":
                lines.append(f"{title} {i}: VERIFIED {where}: original wording \"{item['original_wording']}\"")
            else:
                lines.append(f"{title} {i}: {item['status'].upper()} {where}: {item['reason']}")
                if "text_at_locator" in item:
                    lines.append(f"  text at the cited lines: \"{item['text_at_locator']}\"")
    lines += [f"TO REVIEW {line}" for line in packet["to_review"]]
    return "".join(visible(line) + "\n" for line in lines)


def visible(line):
    return "".join(f"\\u{ord(ch):04x}" if unicodedata.category(ch) in ("Cc", "Cf", "Zl", "Zp") else ch
                   for ch in line)


def passages(packet):
    """Every cited passage of a packet, each with its role and number."""
    exception = packet["exception"]["basis"] if packet["exception"] else []
    return [(f"{role} {i}", item) for role, items in (("basis", packet["basis"]), ("exception basis", exception),
                                                      ("contrary evidence", packet["contrary"]))
            for i, item in enumerate(items, 1)]


def unverified(packet):
    return [(where, item) for where, item in passages(packet) if item["status"] != "verified"]


def line_for(packet):
    """One claim in a run of many: a line for the claim, and one for each passage that is not verified."""
    c, bad, every = packet["claim"], unverified(packet), len(passages(packet))
    old = ", mark out of date" if "mark" in c and not c["mark"]["current"] else ""
    out = [f"{c['id']} {c['disposition']}{old}: {every - len(bad)} of {every} quotations verified, "
           f"{len(packet['to_review'])} to review"]
    for where, item in bad:
        why = f": {item['reason']}" if item["status"] != "withheld" else ""
        out.append(f"  NOT VERIFIED {where}: {item['status']}{why}")
    return "".join(visible(line) + "\n" for line in out)


def page_notice(packets):
    """One line that names the shown sources that are the code of a web page, or nothing."""
    code = sorted({s["id"] for p in packets for s in p["sources"] if "page_code" in s})
    return f"NOTICE {', '.join(code)}: {PAGE_NOTE}\n" if code else ""


def total(packets):
    every, bad = sum(len(passages(p)) for p in packets), sum(len(unverified(p)) for p in packets)
    waiting = sum(bool(p["to_review"]) for p in packets)
    return (f"TOTAL {len(packets)} claim{'s' * (len(packets) != 1)}: {every - bad} of {every} quotations verified; "
            f"{waiting} with something for a person to settle\n")


def claim_files(given):
    """The claim files that --claims names, each file and the .toml files of each folder by name, and what is wrong with
    the paths."""
    files, wrong = [], []
    for i, path in enumerate(given, 1):
        if not os.path.isdir(path):
            files.append(path)
            continue
        try:
            names = sorted(name for name in os.listdir(path) if name.endswith(".toml") and not name.startswith(".")
                           and not os.path.isdir(os.path.join(path, name)))
        except OSError:
            wrong.append(f"path {i} of --claims is a folder that cannot be read")
            continue
        if not names:
            wrong.append(f"path {i} of --claims is a folder without a .toml file; its subfolders are not read")
        files += [os.path.join(path, name) for name in names]
    if len({os.path.realpath(f) for f in files}) != len(files):
        wrong.append("--claims names the same file twice")
    return files, wrong


def read_claims(given, sources, many):
    """The claim files that were given, the claims in them, each with its number, what is wrong with a claim, and what is
    wrong with the paths. Two claims with one id are wrong."""
    files, wrong = claim_files(given) if many else (given, [])
    claims, errors, first = [], [], {}
    for i, path in enumerate(files, 1):
        try:
            claim = read_claim(path, sources)
        except Invalid as exc:
            errors.append((i, exc))
            continue
        claims.append((i, claim))
        if first.setdefault(claim["id"], i) != i:
            errors.append((i, f"it has the same id as claim {first[claim['id']]}"))
    return files, claims, errors, wrong


def all_wrong(files, errors, wrong):
    """One error that lists what is wrong with every claim of a run."""
    told = [f"claim {i} of {len(files)}: {why}" for i, why in sorted(errors, key=lambda e: e[0])]
    return Invalid("\n".join([*wrong, *told, "claims are counted in the order given, the files of a folder by name; "
                                             "nothing was written"]))


def run(sources_path, claim_paths, report_path, many=False, quotations=False):
    """Trace one claim, or with many the claims of a list of files and folders, and write the report: the exit code
    and the console text. With many, the error lists what is wrong with every claim."""
    sources = read_sources(sources_path)
    files, claims, errors, wrong = read_claims(claim_paths, sources, many)
    packets = []
    if errors and not many:
        raise errors[0][1]
    try:
        docs = {sid: Document(s) for sid, s in sources.items()}
        names, runs = restricted_material(sources, docs)
    except Invalid as exc:
        if not many:
            raise
        wrong.append(str(exc))
        claims = []
    for i, claim in claims:
        try:
            packets.append(examine(claim, sources, docs, names, runs))
        except Invalid as exc:
            if not many:
                raise
            errors.append((i, exc))
    if errors or wrong:
        raise all_wrong(files, errors, wrong)
    report = {"report": PACKETS_VERSION, "claims": packets} if many else packets[0]
    ids = {p["claim"]["id"] for p in packets}
    absent = [f"NOT IN THIS RUN {p['claim']['id']} names the claim {other}\n" for p in packets if many
              for other in p["names_claims"] if other not in ids]
    lines, last = [*map(line_for if many else console, packets)], total(packets) if many or quotations else ""
    refuse_repeats("report", [*strings(report), "".join(lines) + last], names, runs)      # as a whole, with what stands around the packets
    # The absent claims never decide whether the report is written: a line that would repeat restricted material, alone or
    # with the line printed before it or, for the last one, with the total, is not printed. The report names these claims
    # all the same.
    kept = []
    for line in absent:
        if not repeated("".join([*[*lines, *kept][-1:], line]), names, runs):
            kept.append(line)
    while kept and repeated("".join([*lines, *kept][-2:]) + last, names, runs):
        kept.pop()
    text = "".join([*lines, *kept]) + last
    if repeated(text, names, runs):
        text = "".join(lines) + last
    # Nor does the notice: the report holds page_code all the same.
    if not repeated(text + page_notice(packets), names, runs):
        text += page_notice(packets)
    write_new(report_path, report)
    return (1 if any(unverified(p) if quotations else p["to_review"] for p in packets) else 0), text


def refuse_words(claim, names, runs):
    """Refuse a claim whose own words repeat restricted material, and name the field."""
    own = [("id", claim["id"]), ("statement", claim["statement"]), ("inference", claim["inference"]),
           ("glossary link", claim["glossary"]), ("decision link", claim["decision"]),
           ("exception statement", claim["exception"]["statement"] if claim["exception"] else None)]
    own += [(f"mark's {key}", claim["mark"][key]) for key in ("by", "date", "note") if claim["mark"]]
    own += [(f"open point {i}", p) for i, p in enumerate(claim["open_points"], 1)]
    own += [(f"contrary note {i}", c["note"]) for i, c in enumerate(claim["contrary"], 1)]
    for where, value in own:
        hit = value and repeated(value, names, runs)
        if hit:
            raise Invalid(f"the claim's {where} repeats {hit}; rewrite it without the restricted material")


def examine(claim, sources, docs, names, runs):
    """The packet of one claim, once nothing in it or in its summary repeats restricted material."""
    refuse_words(claim, names, runs)
    packet = build(claim, sources, docs, runs)
    # The full summary, also when a shorter one is printed: a run of many refuses what a run of one refuses.
    refuse_repeats("packet", [*strings(packet), console(packet)], names, runs)
    return packet


def write_new(report_path, report):
    write_file(report_path, (json.dumps(report, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))


def write_file(report_path, data, what="report"):
    """Write a new file, whole or not at all."""
    try:
        fd = os.open(report_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    except FileExistsError:
        raise Invalid(f"the {what} path already exists; nothing is replaced") from None
    except OSError:
        raise Invalid(f"cannot create the {what}: its folder is missing or cannot be written") from None
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
    except OSError:
        # The file was created by this run, so removing it loses nothing; a part of a packet would mislead.
        raise Invalid(f"cannot write the {what} in full; " + discard(report_path, "the part written")) from None


class Arguments(argparse.ArgumentParser):
    """The command line parser, whose error never repeats an argument."""

    needs = "--sources and --report, each with one path, and --claim with one path or --claims with one or more"

    def error(self, message):
        print(f"ERROR the command line is not valid: give {self.needs}; see --help", file=sys.stderr)
        sys.exit(2)


def main(argv=None):
    parser = Arguments(description=__doc__.splitlines()[0])
    parser.add_argument("--sources", required=True)
    which = parser.add_mutually_exclusive_group(required=True)
    which.add_argument("--claim", action="append")
    which.add_argument("--claims", nargs="+", action="extend")
    parser.add_argument("--report", required=True)
    parser.add_argument("--quotations", action="store_true")
    for stream, errors in ((sys.stdout, "backslashreplace"), (sys.stderr, "backslashreplace")):   # the same bytes on every host
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors=errors)
    args = parser.parse_args(argv)
    if args.claim and len(args.claim) > 1:
        parser.error("")
    try:
        code, summary = run(args.sources, args.claims or args.claim, args.report, bool(args.claims), args.quotations)
    except Invalid as exc:
        for line in str(exc).split("\n"):
            print(f"ERROR {visible(line)}", file=sys.stderr)
        return 2
    sys.stdout.write(summary)
    return code


if __name__ == "__main__":
    sys.exit(main())
