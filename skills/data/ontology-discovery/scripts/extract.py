#!/usr/bin/env python3
"""Find candidate terms, claims and exceptions in one permitted document with spaCy's blank pipeline and approved
rules, keeping each one's place in the original file. Nothing here establishes a fact or approves anything.

    uv run --no-project --python=">=3.11" --with spacy==3.8.21 python extract.py --sources SOURCES.toml --patterns PATTERNS.toml \\
        --source ID --report CANDIDATES.json [--draft-claim CLAIM.toml]
    uv run --no-project --python=">=3.11" python extract.py --replay CANDIDATES.json --sources SOURCES.toml
    a PDF source also needs: --with pypdf==7.4.2

SOURCES is the record trace_claim.py reads (ontology-sources/1). The chosen source must be a permitted original
whose file is the version recorded and is UTF-8 text throughout, or a file with a format (docx, pptx, eml, pdf, vtt), whose
text is then its reading (documents.py): each item also gives its places in the file, and offsets count in the reading. PATTERNS (ontology-patterns/1,
templates/patterns.toml) gives a language, who approved the patterns, and [[pattern]] tables, each an id, a label
(term, claim or exception) and a phrase, matched as words, ignoring case. Leave approved_by out while nobody has
approved them: the report is then a draft and says so, and so does a drafted claim. With --authority AUTHORITY, the
roster of check_request.py, a person who may not approve is refused. The report keeps the state of the approval: none,
not checked, or checked. The roster says who may approve. It cannot say that they did.

Guaranteed: spaCy never reads a restricted source, a compiled copy of restricted material, or the chosen source's
restricted_lines, and the report, the console, errors and replay never carry restricted material the tool reads.
Screened, best effort: other sources' restricted material inside the chosen document. Any line whose words repeat
restricted text from another source (six words in a row, or all of a shorter restricted passage) or hold a restricted
source's name, with or without letters or digits, is withheld before processing and reported only as a count, and a
pattern that repeats restricted material is refused before spaCy builds the pipeline, since spaCy reads every pattern.
The screen matches text, so it cannot catch a paraphrase: when the record holds restricted material from other sources,
the report says that a person with access must check the candidates before they are shared. The text is matched in its
NFC form, built one character and its combining marks at a time so that every match maps back to the original text.
Where that cannot give the NFC form of a whole block (decomposed Hangul, for one), the block is matched as written, and
the report lists it for review. Blocks of text are processed apart: a blank line ends a block, and a heading line
(starting with #) is a block of its own. A file named .csv or .tsv is a table: each record is a block of its own, also
when a quoted field runs over several lines, because rows are not sentences. The fields of a .csv file may be separated
by commas, semicolons or tabs: each of these that occurs must give the same records. Where they do not, where the
quotation marks do not fit, or where lines with quotation marks follow a withheld line, lines that follow each other
are read as one text, and the report says so.

spaCy runs as spacy.blank(language) with a sentencizer and a span ruler, and nothing else: no trained component,
model download or network. Each match is kept, including nested and competing ones:
  term       the words a term pattern matched;
  claim      the sentence holding a claim pattern's match;
  exception  from an exception pattern's match to the end of its sentence.
Every item gives its text as it is in the file, its code-point and UTF-8 byte offsets (start included, end
excluded), its lines and the patterns behind it, and, where it differs, its NFC form. Overlapping matches with
different labels are listed for review as ambiguous, never merged. An item is a candidate for review: a match is
not a fact, and no match does not show the source lacks a term or makes no claim.

--draft-claim writes the first claim candidate, with any exception inside its sentence, as an ontology-claim/1
file with disposition "open", for trace_claim.py to check. --replay checks a report against the files: each
item's offsets must give its text in the version the report names, in lines that extraction would still read with
the sources record as it is now, and nothing else may have been restricted or opened since. It needs no spaCy.

Lines are counted as trace_claim.py counts them: a line ends at LF, CRLF or a lone CR. An error names the field and
the position, never a value, name or path from the inputs or the command line.

Exit codes: 0 the report is written with nothing for the reviewer to settle beyond its candidates; 1 it is
written and lists what to settle (to_review); 2 invalid input or an existing output: nothing is written
(if the system refuses to remove a file the run created, the error says that it was left);
3 spaCy or its language data is missing: a report saying extraction was skipped is written, with the manual route.
Replay: 0 every item replays, 1 some do not, or what may be read has changed since; 2 invalid input.
"""
import bisect
import csv
import hashlib
import json
import os
import re
import sys
import tomllib
import unicodedata

import documents
import request
import trace_claim as tc
from trace_claim import Invalid

LOADED = sys._getframe().f_code     # terms.py of ontology-discovery takes the version of this script from it

PATTERNS_VERSION = "ontology-patterns/1"
CANDIDATES_VERSION = "ontology-candidates/1"
SCREEN_NOTE = ("the sources record holds restricted material from other sources; the check for it in this document "
               "is best effort, so a person with access must check the candidates before they are shared")
PHRASE_LIMIT = 1000     # characters in one pattern phrase; spaCy reads each phrase as a text of its own
LABELS = ("term", "claim", "exception")
PIPELINE = ("sentencizer", "span_ruler")
LANGUAGE = re.compile(r"[a-z]{2,3}")
HEADING = re.compile(r"\s*#")
BROKEN_NOTE = ("this table does not show where each record ends, so lines that follow each other were read as one text; a limit "
               "that is listed for a claim may belong to another row, and a person must say which")
REPORT_LIMIT = 64 << 20
MANUAL = ("record the source in the sources record, write the claim by hand from templates/claim.toml and check it "
          "with trace_claim.py, which needs no spaCy")
NOTE = ("Each item is a candidate for review, not a fact. No match does not show that the source lacks a term or "
        "makes no claim.")


class Skipped(Exception):
    """The optional component is missing: extraction is skipped and reported (exit 3)."""


# The rules, as pure functions.

def permitted_runs(n, ranges):
    """The runs of lines 1..n, as (first, last), that no restricted range [a, b] touches."""
    runs, start = [], 1
    for a, b in sorted(ranges):
        if a > start:
            runs.append((start, min(a - 1, n)))
        start = max(start, b + 1)
    if start <= n:
        runs.append((start, n))
    return [(first, last) for first, last in runs if first <= last]


def normalize(text):
    """The NFC form of the text, built one unit (a character and its combining marks) at a time, with, for each
    character of the result, where its unit starts and ends in the original. A span on unit boundaries maps back
    exactly; one that cuts a unit is widened to the whole unit. If the units do not give the NFC form of the whole
    (as with Hangul jamo), the text is kept as it is, mapped one to one."""
    if text.isascii():
        return text, list(range(len(text))), list(range(1, len(text) + 1))
    out, starts, ends = [], [], []
    i = 0
    while i < len(text):
        j = i + 1
        while j < len(text) and unicodedata.combining(text[j]) and not text[i].isspace():
            j += 1
        for ch in unicodedata.normalize("NFC", text[i:j]):
            out.append(ch)
            starts.append(i)
            ends.append(j)
        i = j
    normalized = "".join(out)
    if normalized != unicodedata.normalize("NFC", text):
        return text, list(range(len(text))), list(range(1, len(text) + 1))
    return normalized, starts, ends


def plural(n, one, many):
    return f"{n} {one if n == 1 else many}"


# Who approved a file of words.

def approvers(path):
    """The people whom the authority roster lets approve. One whom it limits to named files is not among them: a
    ruling, a profile or a file of words is not one of those files."""
    try:
        roster = request.read_roster(tc.read_toml(path, "authority roster"))
        return {who for who, may in roster.items() if "approve" in may["actions"] and may["targets"] is None}
    except request.Invalid:   # its message can repeat a name
        raise Invalid("the authority roster is not valid; check_request.py says what is wrong with it") from None


def approval(approved_by, authority_path, what):
    """What is known of the approval of a file: none, when it names nobody; not checked, without a roster; or checked,
    when the roster lets that person approve. The roster cannot say that they did."""
    allowed = approvers(authority_path) if authority_path is not None else None
    if approved_by is None:
        return "none"
    if allowed is None:
        return "not checked"
    if approved_by not in allowed:
        raise Invalid(f"the authority roster does not let the person in the {what}'s approved_by approve, or limits them "
                      "to named files; leave approved_by out while nobody has approved the file")
    return "checked"


def is_draft(report):
    """Whether a candidates report says that nobody approved its patterns, by its state or by a name left empty. A report
    of another tool, or one from before the state was kept, says neither."""
    profile = report.get("profile")
    patterns = profile.get("patterns") if isinstance(profile, dict) else None
    unnamed = isinstance(patterns, dict) and "approved_by" in patterns and not patterns["approved_by"]
    return unnamed or report.get("approval", "not checked") not in ("not checked", "checked")


def unapproved(what):
    return f"a draft: nobody has approved the {what}; a person who may approve it signs it before anyone relies on this"


APPROVAL = {"none": "none: this is a draft", "not checked": "not checked: give --authority to check the name in approved_by",
            "checked": "checked: the authority roster lets the person in approved_by approve"}


# Reading inputs.

def read_patterns(path):
    data, sha256 = tc.toml_and_digest(path, "patterns file")
    tc.fields(data, "the patterns file", ("patterns", "language", "pattern"), ("approved_by",))
    if data["patterns"] != PATTERNS_VERSION:
        raise Invalid(f"the patterns file must say patterns = \"{PATTERNS_VERSION}\"")
    if not isinstance(data["language"], str) or not LANGUAGE.fullmatch(data["language"]):
        raise Invalid("the patterns file's language must be a two- or three-letter language code, such as en")
    approved_by = tc.text(data["approved_by"], "the patterns file's approved_by") if "approved_by" in data else None
    patterns, seen = [], set()
    for i, p in enumerate(tc.table_list(data["pattern"], "pattern"), 1):
        where = f"pattern {i}"
        tc.fields(p, where, ("id", "label", "phrase"))
        pid = tc.ident(p["id"], f"{where} id")
        if pid in seen:
            raise Invalid(f"{where}: its id is given to an earlier pattern too")
        seen.add(pid)
        if p["label"] not in LABELS:
            raise Invalid(f"{where}: label must be one of {', '.join(LABELS)}")
        phrase = tc.text(p["phrase"], f"{where} phrase")
        if not any(ch.isalnum() for ch in phrase):
            raise Invalid(f"{where}: the phrase must hold a letter or digit")
        if len(phrase) > PHRASE_LIMIT:
            raise Invalid(f"{where}: the phrase is longer than {PHRASE_LIMIT} characters")
        patterns.append({"id": pid, "label": p["label"], "phrase": unicodedata.normalize("NFC", tc.spaced(phrase))})
    return {"language": data["language"], "approved_by": approved_by, "patterns": patterns,
            "file": os.path.basename(path), "sha256": sha256}


class Text:
    """The chosen source as text, with each line's place in characters and bytes."""

    def __init__(self, source, then="extract", manual=f"extraction needs the whole file as text, so {MANUAL}"):
        try:
            self.raw = tc.read_regular(source["real"], tc.SOURCE_LIMIT)
        except (OSError, ValueError) as exc:
            raise Invalid(f"the chosen source cannot be read ({type(exc).__name__})") from None
        self.sha256 = hashlib.sha256(self.raw).hexdigest()
        if self.sha256 != source["sha256"]:
            raise Invalid("the chosen source is not the version recorded (sha256); record the version you mean to "
                          f"read, then {then}")
        self.document = None
        if "format" in source:         # the text is the reading's, line by line, and so are all offsets
            self.document = tc.Document(source)
            if not self.document.readable() or not self.document.current:
                raise Invalid(f"the chosen source cannot be read as recorded: "
                              f"{self.document.error or self.document.stale()}")
            self.raw = "".join(f"{tc.REPLACEMENT if line is None else line}\n"
                               for line in self.document.lines).encode("utf-8")
        try:
            self.text = self.raw.decode("utf-8")
        except UnicodeDecodeError:
            self.text = None
        if self.text is None or tc.REPLACEMENT in self.text:
            raise Invalid(f"the chosen source holds bytes that are not UTF-8 text; {manual}")
        # A line ends at LF, CRLF or a lone CR, as trace_claim.split_lines counts lines.
        self.starts, self.ends = [], []
        start = 0
        for end in re.finditer(r"\r\n|\r|\n", self.text):
            self.starts.append(start)
            self.ends.append(end.start())
            start = end.end()
        if start < len(self.text):
            self.starts.append(start)
            self.ends.append(len(self.text))
        self.byte_starts, byte, previous = [], 0, 0
        for start in self.starts:
            byte += len(self.text[previous:start].encode("utf-8"))
            self.byte_starts.append(byte)
            previous = start
        # The separators that a table may have, or none for a text. A table has records, and no headings.
        self.table = "" if self.document else {".csv": ",;\t", ".tsv": "\t"}.get(source["path"].lower()[-4:], "")
        self.broken = False         # blocks() sets it: a table does not show where its records end

    def heading(self, n):
        return not self.table and HEADING.match(self.line(n))

    def line(self, n):
        """Line n (from 1) without its line break, or the byte-order mark in front of the file."""
        return self.text[self.first(n):self.ends[n - 1]]

    def first(self, n):
        """Where the text of line n starts. A byte-order mark is not text, though offsets count it."""
        return self.starts[n - 1] + (n == 1 and self.text.startswith(tc.BOM))

    def line_of(self, char):
        """The line (from 1) holding the character at this offset."""
        return bisect.bisect_right(self.starts, char)

    def byte(self, char):
        n = self.line_of(char)
        return self.byte_starts[n - 1] + len(self.text[self.starts[n - 1]:char].encode("utf-8"))


# Choosing what spaCy may read.

def repeating_lines(doc, first, last, runs, names=()):
    """The lines first..last whose words take part in a run of restricted words, or that hold a restricted name as
    the tracer finds one (so a name with no letters or digits counts too)."""
    found, words, numbers = set(), [], []
    if not runs and not names:
        return found
    for n in range(first, last + 1):
        if names and tc.repeated(doc.line(n), names, ()):
            found.add(n)
        line_words = tc.words(doc.line(n))
        words += line_words
        numbers += [n] * len(line_words)
    for k in {len(run) for run in runs}:
        for i in range(len(words) - k + 1):
            if tuple(words[i:i + k]) in runs:
                found.update(numbers[i:i + k])
    return found


def records(lines, separators):
    """The records in the lines of a table, as (first, last) from 1, or None when that is not certain. A quoted field may
    run over several lines, and which marks quote a field depends on the separator. So each of separators, the ones that
    occur in the table, is tried, and all of them must give the same records."""
    found, before = set(), csv.field_size_limit(tc.SOURCE_LIMIT)
    try:
        for separator in separators:
            out, reader = [], csv.reader((line + "\n" for line in lines), delimiter=separator, strict=True)
            for _ in reader:
                out.append((out[-1][1] + 1 if out else 1, reader.line_num))
            found.add(tuple(out))
    except csv.Error:
        return None
    finally:
        csv.field_size_limit(before)
    return list(found.pop()) if len(found) == 1 else None


def paragraphs(lines):
    """The stretches of lines without a blank one, as (first, last) from 1."""
    out = []
    for n, line in enumerate(lines, 1):
        if line.strip():
            if out and out[-1][1] == n - 1:
                out[-1] = (out[-1][0], n)
            else:
                out.append((n, n))
    return out


def table_blocks(doc, source, runs, names):
    """blocks() for a table: each record is a block. Only lines that may be read say where a record ends, so that nothing
    shows what a withheld line holds. Where that is not certain, lines that follow each other are read as one text: a
    limit may then be listed for another row, and none is lost."""
    withheld, seen = set(), []
    for first, last in permitted_runs(len(doc.starts), source["ranges"]):
        repeating = repeating_lines(doc, first, last, runs, names)
        withheld |= repeating
        seen += [n for n in range(first, last + 1) if n not in repeating]
    quoted, out, start = any('"' in doc.line(n) for n in seen), [], 0
    separators = [s for s in doc.table if any(s in doc.line(n) for n in seen)] or doc.table[:1]
    for i in range(1, len(seen) + 1):
        if i == len(seen) or seen[i] != seen[i - 1] + 1:
            lines = [doc.line(n) for n in seen[start:i]]
            # Lines that follow a withheld one may stand within a quoted field that began there.
            found = None if quoted and seen[start] != 1 else records(lines, separators)
            if found is None:
                found = paragraphs(lines)
                doc.broken |= len(lines) > 1
            out += [(seen[start + a - 1], seen[start + b - 1]) for a, b in found]
            start = i
    return [(a, b) for a, b in out if any(doc.line(n).strip() for n in range(a, b + 1))], withheld


def blocks(doc, source, runs, names=()):
    """The blocks of lines spaCy may read, as (first, last), and the lines withheld for repeating restricted words.
    A blank line ends a block, a heading line is a block of its own, and a withheld line ends a block. In a table each
    record is a block."""
    if doc.table:
        return table_blocks(doc, source, runs, names)
    out, withheld = [], set()
    for first, last in permitted_runs(len(doc.starts), source["ranges"]):
        repeating = repeating_lines(doc, first, last, runs, names)
        withheld |= repeating
        start = None
        for n in range(first, last + 2):
            line = doc.line(n) if n <= last else ""
            heading = HEADING.match(line)
            stop = n > last or n in repeating or not line.strip() or heading
            if stop and start is not None:
                out.append((start, n - 1))
                start = None
            if n <= last and heading and n not in repeating:
                out.append((n, n))
            elif not stop and start is None:
                start = n
    return out, withheld


# Running spaCy.

def pipeline(patterns):
    try:
        import spacy
    except ImportError:
        raise Skipped("spaCy is not installed; it is optional") from None
    try:
        nlp = spacy.blank(patterns["language"])
    except (ImportError, KeyError, ValueError, OSError):
        raise Skipped(f"spaCy has no language data for '{patterns['language']}'") from None
    nlp.add_pipe("sentencizer")
    ruler = nlp.add_pipe("span_ruler", config={"spans_key": "candidates", "phrase_matcher_attr": "LOWER",
                                               "validate": True})
    ruler.add_patterns([{"label": p["label"], "pattern": p["phrase"], "id": p["id"]} for p in patterns["patterns"]])
    return spacy.__version__, nlp


def trim(doc, a, b):
    while a < b and doc.text[a].isspace():
        a += 1
    while b > a and doc.text[b - 1].isspace():
        b -= 1
    return a, b


def mapped(doc, first, last):
    """The text of lines first..last as it is matched, how a span of it maps back to the original file, and whether
    its NFC form could not be mapped back."""
    base = doc.first(first)
    block = doc.text[base:doc.ends[last - 1]]
    normalized, starts, ends = normalize(block)

    def original(a, b):
        return base + starts[a], base + ends[b - 1]

    return normalized, original, normalized != unicodedata.normalize("NFC", block)


def extract_block(nlp, doc, first, last):
    """The matches (label, pattern id, start, end) and the items of one block, offsets in the original file, and
    whether its NFC form could not be mapped back; None when the block is longer than spaCy reads at once."""
    normalized, original, fell_back = mapped(doc, first, last)
    if len(normalized) > nlp.max_length:
        return None
    spacy_doc = nlp(normalized)
    matches = [(span.label_, span.id_, *original(span.start_char, span.end_char))
               for span in spacy_doc.spans["candidates"]]
    sentences = [original(s.start_char, s.end_char) for s in spacy_doc.sents if s.text.strip()]
    found = []
    for label, pid, a, b in matches:
        sentence = next(((sa, sb) for sa, sb in sentences if sa <= a and b <= sb), (a, b))
        if label == "term":
            found.append(("term", pid, a, b))
        elif label == "claim":
            found.append(("claim", pid, *trim(doc, *sentence)))
        else:
            found.append(("exception", pid, *trim(doc, a, sentence[1])))
    return matches, found, fell_back


def item(doc, label, a, b, pids):
    text = doc.text[a:b]
    entry = {"label": label, "text": text, "chars": [a, b], "bytes": [doc.byte(a), doc.byte(b)],
             "lines": [doc.line_of(a), doc.line_of(b - 1)], "patterns": sorted(pids), "status": "candidate"}
    nfc = unicodedata.normalize("NFC", text)
    if nfc != text:
        entry["normalized"] = nfc
    if doc.document:
        entry["places"] = doc.document.places_of(*entry["lines"])
    return entry


def ambiguities(doc, matches):
    """One line for each pair of overlapping matches with different labels."""
    out = []
    for i, (l1, p1, a1, b1) in enumerate(matches):
        for l2, p2, a2, b2 in matches[i + 1:]:
            if l1 != l2 and a1 < b2 and a2 < b1:
                a, b = min(a1, a2), max(b1, b2)
                (la, pa), (lb, pb) = sorted([(l1, p1), (l2, p2)])
                out.append(f"ambiguous: \"{tc.spaced(doc.text[a:b])}\" (lines {doc.line_of(a)}-{doc.line_of(b - 1)}) "
                           f"matches {la} ({pa}) and {lb} ({pb}); the steward decides, nothing is merged")
    return out


# The draft claim.

def toml_string(value):
    return json.dumps(value, ensure_ascii=False)


def draft_claim(source_id, items, open_points=()):
    """The text of a draft claim from the first claim candidate, or None with the reason."""
    claims = [i for i in items if i["label"] == "claim"]
    if not claims:
        return None, "no draft claim was written: there is no claim candidate"
    claim = claims[0]
    inside = [i for i in items if i["label"] == "exception"
              and claim["chars"][0] <= i["chars"][0] and i["chars"][1] <= claim["chars"][1]]
    parts = [("basis", claim)] + ([("exception", inside[0])] if inside else [])
    for _, part in parts:
        try:
            tc.text(tc.spaced(part["text"]), "a draft quote")
        except Invalid:
            return None, f"no draft claim was written: item {part['n']} is not text on one line"
    claim_id = f"C-{source_id}-{claim['n']}"
    body = ("# A draft from extract.py: proposed wording for review, not an approved claim. Check it with\n"
            "# trace_claim.py, then edit the statement into the claim you mean.\n"
            f"claim = \"ontology-claim/1\"\nid = {toml_string(claim_id)}\n"
            f"statement = {toml_string(tc.spaced(claim['text']))}\ndisposition = \"open\"\n")
    if open_points:
        body += f"open_points = [{', '.join(map(toml_string, open_points))}]\n"
    body += (f"\n[[basis]]\nsource = {toml_string(source_id)}\nlines = {json.dumps(claim['lines'])}\n"
             f"quote = {toml_string(tc.spaced(claim['text']))}\n")
    if inside:
        e = inside[0]
        body += (f"\n[exception]\nstatement = {toml_string(tc.spaced(e['text']))}\n\n[[exception.basis]]\n"
                 f"source = {toml_string(source_id)}\nlines = {json.dumps(e['lines'])}\n"
                 f"quote = {toml_string(tc.spaced(e['text']))}\n")
    tomllib.loads(body)
    return body, None


# Running.

def console(report):
    s = report["source"]
    lines = [f"Source {s['id']} ({s['title']}, {s['version']})", f"APPROVAL {APPROVAL[report['approval']]}"]
    if report["extraction"] == "skipped":
        lines.append(f"Local extraction SKIPPED: {report['reason']}")
    else:
        p = report["profile"]
        lines.append(f"spaCy {p['version']}, blank '{p['language']}' pipeline: "
                     f"{plural(len(report['items']), 'candidate', 'candidates')} for review. {NOTE}")
        for i in report["items"]:
            lines.append(f"{i['n']}. {i['label'].upper()} lines {i['lines'][0]}-{i['lines'][1]} chars "
                         f"{i['chars'][0]}-{i['chars'][1]}: \"{i['text']}\"")
    lines += [f"SKIPPED {line}" for line in report["skipped"]]
    lines += [f"TO REVIEW {line}" for line in report["to_review"]]
    return "".join(tc.visible(line) + "\n" for line in lines)


def write_new(path, data, what):
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    except FileExistsError:
        raise Invalid(f"the {what} path already exists; nothing is replaced") from None
    except OSError:
        raise Invalid(f"cannot create the {what}: its folder is missing or cannot be written") from None
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
    except OSError:
        raise Invalid(f"cannot write the {what} in full; " + tc.discard(path, "the part written")) from None


def write_report(report, path, reader="replay reads", advice="narrow the patterns or extract from a shorter document"):
    """Write the report as a new file, if replay could read it back."""
    data = (json.dumps(report, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    if len(data) > REPORT_LIMIT:
        raise Invalid(f"the report would be larger than {reader} ({REPORT_LIMIT} bytes); {advice}; nothing was "
                      "written")
    write_new(path, data, "report")


def permitted_original(sources, chosen, action="extract from"):
    """The chosen source, when it is an original document that may be read."""
    if chosen not in sources:
        raise Invalid("the chosen source is not in the sources record")
    source = sources[chosen]
    if source["restricted"]:
        raise Invalid("the chosen source is restricted: nothing was read or written")
    if source["kind"] != "original":
        raise Invalid(f"{action} an original document: offsets in a compiled copy or a transcript record are "
                      "not the original's")
    return source


def screened(doc, source, sources):
    """The parts of the document spaCy may read, the lines withheld from it, the restricted names and runs of words,
    and whether another source holds restricted material."""
    # Only sources with restricted material are read to protect it, chosen by the tracer's own rule, so a compiled
    # copy of restricted material is read too.
    docs = tc.restricted_docs(sources, sources)
    names, runs = tc.restricted_material(sources, docs)
    # A restricted name, read as its words, is withheld before spaCy like a run of restricted words, so a line that
    # names a restricted source, or a name wrapped across two lines, never reaches it.
    name_runs = {tuple(tc.words(name)) for _, name in names} - {()}
    parts, withheld_lines = blocks(doc, source, runs | name_runs, names)
    return parts, withheld_lines, names, runs, bool(names) or any(sid != source["id"] for sid in docs)


def read_sha256(doc, parts):
    """A digest of what may be read, so that a later run can tell that the restrictions changed. It holds no line
    numbers."""
    return hashlib.sha256("\n\n".join(doc.text[doc.first(a):doc.ends[b - 1]] for a, b in parts).encode()).hexdigest()


def screen(names, runs):
    """A check of one text that spaCy may read: what it repeats of the restricted material, or None. As in a line of the
    document, spacing does not matter, and a name counts by its words too, however many it has."""
    given = [(what, tc.spaced(name)) for what, name in names]
    by_words = [(what, f" {' '.join(tc.words(name))} ") for what, name in names if tc.words(name)]

    def hit(value):
        value = tc.spaced(value)
        mine = f" {' '.join(tc.words(value))} "
        return tc.repeated(value, given, runs) or next((what for what, name in by_words if name in mine), None)
    return hit


def named(value, names):
    """Whether an id is a restricted name written another way: the same words, and no others."""
    words = tc.words(value)
    return bool(words) and any(words == tc.words(name) for _, name in names)


def withheld_notes(source, sources, withheld_lines, elsewhere, broken=False):
    """What was skipped as restricted, and what a person with access must check. broken: the document is a table whose
    records could not be told apart."""
    skipped, to_review = [], [BROKEN_NOTE] if broken else []
    if source["ranges"]:
        skipped.append(plural(len(source["ranges"]), "restricted passage was", "restricted passages were")
                       + " withheld before processing")
    if withheld_lines:
        to_review.append(plural(len(withheld_lines), "line was withheld before processing: it repeats",
                                "lines were withheld before processing: they repeat")
                         + " restricted material; a person with access must check it")
    # The screen of other sources' restricted material is best effort, so a person with access checks the candidates.
    if elsewhere:
        to_review.append(SCREEN_NOTE)
    if tc.unread_workbooks(sources):
        to_review.append(tc.WORKBOOK_NOTE)
    return skipped, to_review


def run(sources_path, patterns_path, chosen, report_path, draft_path=None, authority_path=None):
    sources = tc.read_sources(sources_path)
    patterns = read_patterns(patterns_path)
    state = approval(patterns["approved_by"], authority_path, "patterns file")
    source = permitted_original(sources, chosen)
    for path, what in [(report_path, "report")] + ([(draft_path, "draft claim")] if draft_path else []):
        if os.path.lexists(path):
            raise Invalid(f"the {what} path already exists; nothing is replaced")
    doc = Text(source)
    parts, withheld_lines, names, runs, elsewhere = screened(doc, source, sources)
    # spaCy reads every pattern when it builds the pipeline, so a pattern that repeats restricted material is refused
    # before it is built.
    hit = screen(names, runs)
    for k, pattern in enumerate(patterns["patterns"], 1):
        if hit(pattern["phrase"]) or tc.repeated(pattern["id"], names, runs) or named(pattern["id"], names):
            raise Invalid(f"pattern {k} repeats restricted material; ask the steward to remove it; nothing was "
                          "written")
    skipped, to_review = withheld_notes(source, sources, withheld_lines, elsewhere, doc.broken)
    first_line = [unapproved("patterns file")] if state == "none" else []
    report = {"candidates": CANDIDATES_VERSION, "approval": state,
              "source": {"id": source["id"], "title": source["title"], "version": source["version"],
                         "sha256": doc.sha256, "read_sha256": read_sha256(doc, parts)}}
    if doc.document:
        report["source"] |= {"format": source["format"], "reading": source["reading"]}
        left_out = documents.leftovers(doc.document.reading)
        if left_out:
            to_review.append(f"parts of the file were not read ({'; '.join(left_out)}); look at them in the file")
    try:
        version, nlp = pipeline(patterns)
    except Skipped as exc:
        report.update({"extraction": "skipped", "reason": str(exc), "profile": None, "skipped": skipped,
                       "items": [], "to_review": first_line + [f"local extraction was skipped ({exc}): {MANUAL}"] + to_review})
        return finish(report, names, runs, report_path, None, 3)
    to_review = first_line + to_review
    found, ambiguous, too_long, unmapped = {}, [], [], 0
    for first, last in parts:
        result = extract_block(nlp, doc, first, last)
        if result is None:
            too_long.append(f"lines {first}-{last} were not read: the block is longer than spaCy reads at once "
                            f"({nlp.max_length} characters); a person must check them")
            continue
        block_matches, block_items, fell_back = result
        # Matches in different blocks never overlap, so each block's are compared only with each other.
        ambiguous += ambiguities(doc, block_matches)
        unmapped += fell_back
        for label, pid, a, b in block_items:
            if a < b:
                found.setdefault((label, a, b), set()).add(pid)
    items, dropped = [], 0
    for (label, a, b), pids in sorted(found.items(), key=lambda kv: (kv[0][1], kv[0][2], LABELS.index(kv[0][0]))):
        entry = item(doc, label, a, b, pids)
        if tc.repeated(entry["text"], names, runs):
            dropped += 1
            continue
        items.append(entry)
    for n, entry in enumerate(items, 1):
        entry["n"] = n
    to_review += ambiguous
    if dropped:
        to_review.append(plural(dropped, "candidate was withheld: it repeats", "candidates were withheld: they repeat")
                         + " restricted material; a person with access must check it")
    if unmapped:
        to_review.append(plural(unmapped, "block was matched without NFC normalization: its NFC form cannot",
                                "blocks were matched without NFC normalization: their NFC form cannot")
                         + " be mapped back to the original")
    to_review += too_long
    if not any(i["label"] == "claim" for i in items):
        to_review.append("no claim candidate was found; this does not show the source makes no claim")
    draft = None
    if draft_path:
        draft, reason = draft_claim(source["id"], items, ["nobody has approved the patterns that found this claim"]
                                    if state == "none" else [])
        if reason:
            to_review.append(reason)
    report.update({"extraction": "done",
                   "profile": {"tool": "spaCy", "version": version, "language": patterns["language"],
                               "pipeline": list(nlp.pipe_names),
                               "trained_components": [p for p in nlp.pipe_names if p not in PIPELINE],
                               "patterns": {"file": patterns["file"], "sha256": patterns["sha256"],
                                            "approved_by": patterns["approved_by"],
                                            "count": len(patterns["patterns"])},
                               "normalization": "NFC, one character and its combining marks at a time, mapped back "
                                                "to the original text; a block listed in to_review as matched "
                                                "without NFC normalization is matched as written",
                               "offsets": "chars are code points and bytes are UTF-8 bytes of the "
                                          + ("reading of the file (documents.py), one line feed after each line; "
                                             if doc.document else "original file; ")
                                          + "start included, end excluded",
                               "blocks": "a blank line ends a block and a heading line is a block of its own; in a .csv or "
                                         ".tsv file that shows where its records end, each record is a block instead; a "
                                         "sentence ends at spaCy's sentencizer punctuation"},
                   "note": NOTE, "skipped": skipped, "items": items, "to_review": to_review})
    return finish(report, names, runs, report_path, (draft_path, draft) if draft else None,
                  1 if to_review else 0)


def finish(report, names, runs, report_path, draft, code):
    summary = console(report)
    tc.refuse_repeats("report", [*tc.strings(report), summary] + ([draft[1]] if draft else []), names, runs)
    write_report(report, report_path)
    if draft:
        try:
            write_new(draft[0], draft[1].encode("utf-8"), "draft claim")
        except Invalid as exc:
            raise Invalid(f"{exc}; for the report, " + tc.discard(report_path, "the report")) from None
    return code, summary


class Repeated(Exception):
    """A JSON object gives one field twice."""


def one_each(pairs):
    if len({k for k, _ in pairs}) != len(pairs):
        raise Repeated
    return dict(pairs)


def read_json(path, what):
    """A report's bytes and data. An error never quotes the file."""
    try:
        raw = tc.read_regular(path, REPORT_LIMIT)
    except OSError:
        raise Invalid(f"cannot read the {what}: the file is missing or cannot be opened") from None
    except ValueError:
        raise Invalid(f"cannot read the {what}: it is not a regular file of at most {REPORT_LIMIT} bytes") from None
    try:
        return raw, json.loads(raw.decode("utf-8"), object_pairs_hook=one_each)
    except Repeated:
        raise Invalid(f"cannot read the {what}: it gives a field twice, so its meaning is not certain") from None
    except (ValueError, RecursionError):   # UnicodeDecodeError and JSONDecodeError are ValueErrors
        raise Invalid(f"cannot read the {what}: it is not UTF-8 JSON") from None


def read_candidates(report_path, sources):
    """The permitted original a report names, the digest it gives for it, its items, not yet checked, and the report
    file's own digest, or None when extraction was skipped."""
    raw, report = read_json(report_path, "report")
    source, sha256, items = candidates_in(report, sources)
    return source, sha256, items, hashlib.sha256(raw).hexdigest() if report.get("extraction") == "done" else None


def candidates_in(report, sources):
    """The permitted original that a report's data names, the digest it gives for it, and its items, not yet checked."""
    if not isinstance(report, dict) or report.get("candidates") != CANDIDATES_VERSION:
        raise Invalid(f"the report must say candidates = \"{CANDIDATES_VERSION}\"")
    named = report.get("source") if isinstance(report.get("source"), dict) else {}
    source = sources.get(named.get("id")) if isinstance(named.get("id"), str) else None
    items = report.get("items")
    if source is None or not isinstance(items, list):
        raise Invalid("the report must name a source in the sources record and list its items")
    if source["restricted"]:
        raise Invalid("the report's source is restricted: nothing was read")
    if source["kind"] != "original":
        raise Invalid("the report's source is not an original document: offsets in a compiled copy or a transcript "
                      "record are not the original's")
    return source, named.get("sha256"), items


def replay(report_path, sources_path):
    """Check every item of a report against the file it names. Returns (exit code, lines to print)."""
    return replay_data(read_json(report_path, "report")[1], tc.read_sources(sources_path))


def replay_data(report, sources):
    """replay, for a report that was read already."""
    source, sha256, items = candidates_in(report, sources)
    code, lines = check_items(source, sha256, items, sources)
    then = report["source"].get("read_sha256")
    if code == 0 and then is None:
        return 1, [*lines, "UNCHECKED an earlier extract.py wrote this report, which does not say what could be "
                           "read then; run extract.py again"]
    if code == 0:
        doc = Text(source)
        if then != read_sha256(doc, screened(doc, source, sources)[0]):
            return 1, ["FAILED what may be read of the source has changed since the report; run extract.py again"]
    return code, lines


def check_items(source, sha256, items, sources):
    try:
        raw = tc.read_regular(source["real"], tc.SOURCE_LIMIT)
    except (OSError, ValueError) as exc:
        return 1, [f"FAILED the file cannot be read ({type(exc).__name__})"]
    if sha256 != source["sha256"]:
        return 1, ["FAILED the sources record names another version of the file than the report (sha256): every "
                   "offset is unchecked"]
    if hashlib.sha256(raw).hexdigest() != sha256:
        return 1, ["FAILED the file is not the version the report names (sha256): every offset is unchecked"]
    try:
        text = raw.decode("utf-8") if "format" not in source else ""
    except UnicodeDecodeError:
        text = None
    if text is None or tc.REPLACEMENT in text:
        return 1, ["FAILED the file is not text (it holds bytes that are not UTF-8), so its offsets cannot be checked"]
    doc = Text(source)
    raw, text = doc.raw, doc.text
    parts = screened(doc, source, sources)[0]
    out, failed = [], 0
    for k, entry in enumerate(items, 1):
        # An item is named by its place in the list, never by a value the report holds.
        reason = replay_item(entry, raw, text) or not_read_now(entry, doc, parts)
        if not reason and doc.document and entry.get("places") != doc.document.places_of(*entry_lines(entry, doc)):
            reason = "its places are not where its text stands in the file"
        if reason:
            failed += 1
            out.append(f"FAILED item {k}: {reason}")
        else:
            out.append(f"OK item {k}")
    return (1 if failed else 0), out


def replay_item(entry, raw, text):
    def span(key, limit):
        v = entry.get(key)
        if not (isinstance(v, list) and len(v) == 2 and all(type(x) is int for x in v) and 0 <= v[0] < v[1] <= limit):
            return None
        return v
    if not isinstance(entry, dict) or not isinstance(entry.get("text"), str):
        return "the item has no text"
    chars, byts = span("chars", len(text)), span("bytes", len(raw))
    if chars is None or byts is None:
        return "its offsets are not a range inside the file"
    if text[chars[0]:chars[1]] != entry["text"]:
        return "the characters at its offsets are not its text"
    try:
        at_bytes = raw[byts[0]:byts[1]].decode("utf-8")
    except UnicodeDecodeError:
        at_bytes = None
    if at_bytes != entry["text"]:
        return "the bytes at its offsets are not its text"
    if len(raw[:byts[0]].decode("utf-8", errors="replace")) != chars[0]:
        return "its character and byte offsets point to different places"
    if "normalized" in entry and unicodedata.normalize("NFC", entry["text"]) != entry["normalized"]:
        return "its NFC form is not the one recorded"
    return None


def entry_lines(entry, doc):
    return doc.line_of(entry["chars"][0]), doc.line_of(entry["chars"][1] - 1)


def not_read_now(entry, doc, parts):
    """Why an item that replays may not stand: with the sources record as it is now, extraction would not read its
    lines. They are restricted, repeat what another source restricts, or are not in one block."""
    first, last = entry_lines(entry, doc)
    i = bisect.bisect_right(parts, first, key=lambda p: p[0]) - 1
    if i >= 0 and last <= parts[i][1]:
        return None
    return "its lines are restricted now, or extraction does not read them as one block"


class Arguments(tc.Arguments):
    needs = "--sources with --patterns, --source and --report, or with --replay"


def main(argv=None):
    parser = Arguments(description=__doc__.splitlines()[0])
    parser.add_argument("--sources", required=True)
    parser.add_argument("--patterns")
    parser.add_argument("--source")
    parser.add_argument("--report")
    parser.add_argument("--draft-claim")
    parser.add_argument("--authority")
    parser.add_argument("--replay", metavar="CANDIDATES")
    for stream, errors in ((sys.stdout, "backslashreplace"), (sys.stderr, "backslashreplace")):   # the same bytes on every host
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors=errors)
    args = parser.parse_args(argv)
    try:
        if args.replay:
            code, lines = replay(args.replay, args.sources)
            sys.stdout.write("".join(tc.visible(line) + "\n" for line in lines))
            return code
        if not (args.patterns and args.source and args.report):
            raise Invalid("give --patterns, --source and --report, or --replay")
        code, summary = run(args.sources, args.patterns, args.source, args.report, args.draft_claim, args.authority)
    except Invalid as exc:
        print(f"ERROR {tc.visible(str(exc))}", file=sys.stderr)
        return 2
    sys.stdout.write(summary)
    return code


if __name__ == "__main__":
    sys.exit(main())
