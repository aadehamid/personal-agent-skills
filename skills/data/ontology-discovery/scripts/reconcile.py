#!/usr/bin/env python3
"""Put a document's clause beside a workbook's cell, joined by identifiers a person reviewed, and show where they
disagree. Neither account is changed, preferred or approved.

    uv run --no-project --python=">=3.11" --with openpyxl==3.1.5 --with et-xmlfile==2.0.0 python reconcile.py --sources SOURCES.toml \\
        --extraction CANDIDATES.json --profile PROFILE.toml --identifiers IDENTIFIERS.toml --report RECONCILED.json \\
        [--previous EARLIER.json]
    a PDF source also needs: --with pypdf==7.4.2

SOURCES is the record trace_claim.py reads, CANDIDATES a report extract.py wrote, and PROFILE the profile workbook.py
reads. IDENTIFIERS (ontology-identifiers/1, templates/identifiers.toml) says who reviewed it, the sha256 of the
extraction report, workbook and profile it was reviewed against, the columns protected then, and one [[link]] per pair:
a number for the link (id), the candidate's chars and text, the record's identifier, the column's letter and,
optionally, what the clause states (states, as text, with its type and unit). The tool never works out what a clause
means: only a person's reading is compared, and the report shows the clause, the reading and the cell together. A
reading is decoded by the rules workbook.py uses for a cell.

Nothing is taken on trust. The candidates are replayed against the document, the clause's place is worked out again,
and the workbook is read again through its profile. A changed file, a list reviewed against another version of one, and
a list reviewed while other columns were protected are refused.

Each pair has one outcome:
  denied        the column is protected: nothing of it is shown, nor whether the record exists;
  missing       no row the report can show has this identifier, exactly as written: 123 is not 00123;
  held          several rows have it, or one does while another row's identifier cannot be read or shown, so it may not
                be the only one: every row found is shown, and none is chosen;
  no value      the cell is empty, merged, unresolved, withheld or an error. It is never read as zero;
  not compared  there is no reading, the types or units differ, the cell may be shown scaled (a percentage or
                thousands) or by a conditional format, or a time is finer than a millisecond (why says which);
  agrees        the reading and the cell are the same. Numbers are the same when a spreadsheet stores them alike: it
                keeps about 16 digits, and a reading that needs more is refused;
  conflicts     it does not.
Every pair stays "proposed": an agreement is not an approval. The list's own record and reading are shown only when a
cell of its own is, because they may have been copied from one that is protected now.

--previous names an earlier report of this tool. It is not changed, and nothing in it is shown again, because its
cells may be protected since. A pair is known by its link's id: it is new, unchanged (the report shows the same for it)
or changed. The earlier report must be, byte for byte, as it was written; its digest shows damage or an edit, not a
forgery.

Restricted material is screened as in workbook.py and extract.py: what the tools read as restricted never reaches the
report, and when the record holds any, the report asks a person with access to check it before it is shared.

Exit codes: 0 every pair agrees and nothing is left to settle; 1 the report is written and lists what to settle
(to_review); 2 invalid input or an existing report: nothing is written (if the system refuses to remove a file the run
created, the error says that it was left); 3 openpyxl is missing: a report saying nothing was compared is written.
"""
import datetime
import decimal
import hashlib
import json
import math
import os
import re
import sys

import extract
import trace_claim as tc
import workbook
from trace_claim import Invalid

IDENTIFIERS_VERSION = "ontology-identifiers/1"
REPORT_VERSION = "ontology-reconciliation/1"
TYPES = ("text", "number", "boolean", "date", "datetime", "time")
OUTCOMES = {
    "denied": "the column is protected; ask its owner",
    "missing": "no record the report can show has this identifier exactly as written",
    "held": "it is not certain that one record alone has this identifier; none is chosen",
    "no value": "the cell holds no value that can be compared; it is not zero",
    "not compared": "not compared",
    "agrees": "",
    "conflicts": "the clause, as reviewed, and the cell disagree; their owners decide, and neither is changed",
}
NO_VALUE = ("empty", "merged", "unresolved", "withheld", "error")
SEAL = re.compile(rb',\n  "digest": "([0-9a-f]{64})"\n}\n')
SEAL_LENGTH = len(b',\n  "digest": ""\n}\n') + 64
LINK_LIMIT = 9999       # a link's number says nothing about what it joins
RESTYLED_NOTE = ("a conditional format changes how some numbers are shown, which the number formats here do not say; a "
                 "person must check what the sheet shows")
SCREEN_NOTE = ("the sources record holds restricted material; the check for it here is best effort, so a person with "
               "access must check this report before it is shared")


def outcome(denied, rows, sure, has_value, comparable, equal):
    """What a pair shows. rows: how many records have the identifier. sure: no other row could have it too."""
    if denied:
        return "denied"
    if rows == 0:
        return "missing"
    if rows > 1 or not sure:
        return "held"
    if not has_value:
        return "no value"
    if not comparable:
        return "not compared"
    return "agrees" if equal else "conflicts"


# The reviewed identifiers.

def reading(link, where):
    """The type and the value of what a person says the clause states, decoded as a cell's stored text is."""
    if ("states" in link) != ("type" in link) or ("unit" in link and "states" not in link):
        raise Invalid(f"{where}: give states and type together, and a unit only with them")
    if "states" not in link:
        return None
    kind, text = link["type"], link["states"]
    if kind not in TYPES or not isinstance(text, str):
        raise Invalid(f"{where}: states must be text in quotes, and type one of {', '.join(TYPES)}")
    if kind == "text":
        return kind, text
    if kind == "boolean" and text in ("true", "false"):
        return kind, text == "true"
    if kind == "number":
        value = workbook.number(text)
        if value is not None and alike(text, value):
            return kind, value
    if workbook.stamp(text) == (kind, text):
        return kind, text
    raise Invalid(f"{where}: states is not a {kind} that a spreadsheet can store as it is written")


def alike(text, value):
    """Whether a spreadsheet's number, a double, stands for exactly the number written."""
    try:
        return decimal.Decimal(repr(float(value))) == decimal.Decimal(text)
    except (OverflowError, decimal.InvalidOperation):
        return False


def read_identifiers(path):
    data = tc.read_toml(path, "identifier list")
    tc.fields(data, "the identifier list", ("identifiers", "reviewed_by", "extraction_sha256", "workbook_sha256",
                                            "profile_sha256", "protected_columns", "link"))
    if data["identifiers"] != IDENTIFIERS_VERSION:
        raise Invalid(f"the identifier list must say identifiers = \"{IDENTIFIERS_VERSION}\"")
    protected = data["protected_columns"]
    if not isinstance(protected, list) or not all(isinstance(c, str) for c in protected):
        raise Invalid("the identifier list's protected_columns must be a list of column letters")
    links, ids, seen = [], set(), set()
    for k, link in enumerate(tc.table_list(data["link"], "link"), 1):
        where = f"link table {k}"
        tc.fields(link, where, ("id", "chars", "text", "record", "column"), ("states", "type", "unit"))
        lid = link["id"]
        if type(lid) is not int or not 1 <= lid <= LINK_LIMIT:
            raise Invalid(f"{where}: id must be a whole number from 1 to {LINK_LIMIT}")
        chars = link["chars"]
        if not (isinstance(chars, list) and len(chars) == 2 and all(type(n) is int for n in chars)
                and 0 <= chars[0] < chars[1]):
            raise Invalid(f"{where}: chars must be the candidate's [start, end]")
        # A clause and a cell can run over several lines, so these are only compared, never read as one line.
        if not isinstance(link["text"], str) or not isinstance(link["record"], str) or not link["record"].strip():
            raise Invalid(f"{where}: text must be the candidate's text, and record the row's identifier as text")
        if not isinstance(link["column"], str) or not tc.COLUMN.fullmatch(link["column"]):
            raise Invalid(f"{where}: column must be a column letter, such as 'B'")
        key = (*chars, link["record"], link["column"])
        if key in seen or lid in ids:
            raise Invalid(f"{where} has the id of an earlier link, or joins the same clause and cell")
        seen.add(key)
        ids.add(lid)
        links.append({"id": lid, "chars": chars, "text": link["text"], "record": link["record"],
                      "column": link["column"],
                      "states": reading(link, where),
                      "unit": tc.text(link["unit"], f"{where} unit") if "unit" in link else None})
    return {**data, "reviewed_by": tc.text(data["reviewed_by"], "the identifier list's reviewed_by"), "link": links}


# Comparing one reading with one cell.

def compare(states, unit, cell, restyled):
    """(why they cannot be compared or None, whether they are equal)."""
    if states is None:
        return "no person has said what the clause states", False
    kind, value = states
    if kind != cell["type"]:
        return f"the reading is a {kind} and the cell holds a {cell['type']}", False
    if unit != cell.get("unit"):
        return "the units differ, or only one of the two has a unit", False
    if kind in ("text", "boolean"):
        return None, value == cell["value"]
    # Every other cell is a number to a spreadsheet, a date stored as text included, so a format can scale it.
    if restyled:
        return "a conditional format in the sheet may show the cell another way", False
    # Midnight is zero and a date can be negative, so any section of the format may be the one that shows it.
    if any(workbook.rescales(cell["number_format"], n) for n in ([cell["value"]] if kind == "number" else (1, 0, -1))):
        return "the cell is shown scaled (a percentage or thousands), so its unit is not certain", False
    if kind == "number":
        return None, float(value) == float(cell["value"])
    if value.endswith("Z") != cell["value"].endswith("Z"):
        return "only one of the two times has a time zone", False
    ours, stored = (getattr(datetime, kind).fromisoformat(t.removesuffix("Z")) for t in (value, cell["value"]))
    if any(getattr(t, "microsecond", 0) % 1000 for t in (ours, stored)) or ("serial" in cell and finer(cell["serial"])):
        return "one of the two times is finer than a millisecond", False
    return None, ours == stored


def finer(serial):
    """Whether a day count says more than the millisecond it is shown to. Its last digit is rounded, and programs keep
    at least 15, so it may differ from a whole millisecond by half of that digit and the arithmetic behind it."""
    exact = decimal.Decimal(repr(serial))
    ms = (exact * workbook.DAY).to_integral_value()
    last = min(exact.as_tuple().exponent, exact.adjusted() - 14)
    noise = decimal.Decimal(10) ** last / 2 + 2 * decimal.Decimal(math.ulp(float(serial)))
    return abs(exact - ms / workbook.DAY) > noise


def clause(doc, source, link, items):
    """The clause as the document has it now, with the labels the extraction gave it."""
    labels = {i["label"] for i in items if i["chars"] == link["chars"] and i.get("label") in extract.LABELS}
    if not labels or doc.text[slice(*link["chars"])] != link["text"]:
        return None
    entry = extract.item(doc, "", *link["chars"], ())
    kept = {key: entry[key] for key in ("text", "normalized", "chars", "bytes", "lines") if key in entry}
    return {"source": identity(source), "labels": sorted(labels), **kept}


def identity(source):
    return {key: source[key] for key in ("id", "sha256", "version", "title")}


def pair(link, document, source, taken, facts, reviewer):
    """One clause beside the cells its identifier and column name, and what to settle, if anything."""
    denied = link["column"] in source["protected"]
    column = None if denied else next(c for c in taken["columns"] if c["column"] == link["column"])
    cells = [] if denied else [r["cells"][column["name"]] for r in taken["records"] if r["id"] == link["record"]]
    sure = facts["all_known"]
    has_value = len(cells) == 1 and sure and cells[0]["type"] not in NO_VALUE
    why, equal = compare(link["states"], link["unit"], cells[0], facts["restyled"]) if has_value else (None, False)
    result = outcome(denied, len(cells), sure, has_value, why is None, equal)
    # What the list says is shown only beside a cell that is shown: it may have been copied from a protected one.
    read = None
    if link["states"] and has_value:
        kind, value = link["states"]
        read = {"type": kind, "value": value,
                **({"unit": link["unit"]} if link["unit"] else {}), "reviewed_by": reviewer}
    entry = {"link": link["id"], "status": "proposed", "outcome": result,
             **({"why": why} if result == "not compared" else {}), "document": document, "reading": read,
             "workbook": {"source": identity(source), "sheet": taken["sheet"],
                          **({"record": link["record"]} if cells else {}),
                          **({} if denied else {"column": link["column"], "name": column["name"]}), "cells": cells}}
    if result == "agrees":
        return entry, None
    refs = [c["cell"] for c in cells]
    at = f" ({'cell' if len(refs) == 1 else 'cells'} {workbook.listed(refs)})" if refs else ""
    return entry, f"link {link['id']} {result}{at}: {why if result == 'not compared' else OUTCOMES[result]}"


# An earlier report.

def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=True, sort_keys=True).encode("ascii")).hexdigest()


def sealed(report):
    """The report's bytes, with the digest of all that stands before it as the last field."""
    body = json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False).encode("utf-8").removesuffix(b"\n}")
    return body + b',\n  "digest": "' + hashlib.sha256(body).hexdigest().encode("ascii") + b'"\n}\n'


def read_sealed(path, key, version):
    """An earlier report, byte for byte as sealed gave it, whose key names this version; and its file's digest."""
    raw, data = extract.read_json(path, "previous report")
    body = raw[:-SEAL_LENGTH]
    seal = SEAL.fullmatch(raw[-SEAL_LENGTH:])
    if not seal or hashlib.sha256(body).hexdigest().encode("ascii") != seal[1] or \
            not isinstance(data, dict) or data.get(key) != version:
        raise Invalid("the previous report is not one this tool wrote, or it was changed since")
    return hashlib.sha256(raw).hexdigest(), data


def read_previous(path):
    digest, data = read_sealed(path, "reconciliation", REPORT_VERSION)
    if data["intake"] != "done":
        raise Invalid("the previous report compared nothing; give the one before it")
    return digest, data["pairs"]


def since(before, pairs):
    """Marks each pair as new, unchanged or changed since the earlier report, and returns what to review. Nothing in
    that report is given but places: its words and values may be restricted now."""
    old = {entry["link"]: digest({k: v for k, v in entry.items() if k != "since_previous"}) for entry in before}
    notes = []
    for entry in pairs:
        same = old.get(entry["link"]) == digest(entry)
        entry["since_previous"] = "new" if entry["link"] not in old else "unchanged" if same else "changed"
        if entry["since_previous"] == "changed":
            notes.append(f"link {entry['link']} changed: the previous report still holds the earlier account")
    now = {entry["link"] for entry in pairs}
    gone = [k for k, entry in enumerate(before, 1) if entry["link"] not in now]
    if gone:
        one = len(gone) == 1
        notes.append(f"{'pair' if one else 'pairs'} {workbook.listed(gone)} of the previous report "
                     f"{'is' if one else 'are'} not in this one; that report still holds {'it' if one else 'them'}")
    return notes


def console(report):
    lines = [f"{extract.plural(len(report['pairs']), 'pair', 'pairs')} reconciled"]
    if report["intake"] == "skipped":
        lines = ["the workbook was not read, so nothing was compared"]
    for name in OUTCOMES:
        count = sum(entry["outcome"] == name for entry in report["pairs"])
        if count:
            lines.append(f"{name}: {count}")
    lines += [f"to review: {line}" for line in report["to_review"]]
    lines.append("Nothing here is approved: each pair shows what the two sources say, for a person to review.")
    return "".join(tc.visible(line) + "\n" for line in lines)


def run(sources_path, extraction_path, profile_path, identifiers_path, report_path, previous_path=None):
    sources = tc.read_sources(sources_path)
    profile = workbook.read_profile(profile_path)
    listing = read_identifiers(identifiers_path)
    book = workbook.permitted_workbook(sources, profile)
    source, sha256, items, extraction = extract.read_candidates(extraction_path, sources)
    if os.path.lexists(report_path):
        raise Invalid("the report path already exists; nothing is replaced")
    if extraction is None:
        raise Invalid("the extraction report holds no extraction to reconcile")
    for what, reviewed, current in (("extraction report", listing["extraction_sha256"], extraction),
                                    ("workbook", listing["workbook_sha256"], book["sha256"]),
                                    ("workbook profile", listing["profile_sha256"], profile["sha256"])):
        if reviewed != current:
            raise Invalid(f"the identifier list was reviewed against another version of the {what}; a person must "
                          "review it again")
    if sorted(listing["protected_columns"]) != sorted(book["protected"]):
        raise Invalid("the identifier list was reviewed against another version of the workbook's protected columns; a "
                      "person must review it again")
    earlier, before = read_previous(previous_path) if previous_path else (None, [])
    code, _ = extract.check_items(source, sha256, items, sources)
    if code:
        raise Invalid("the extraction report does not match the document and its restrictions now; "
                      "extract.py --replay says which items")
    doc = extract.Text(source)
    letters = {c["column"] for c in profile["columns"]} | set(book["protected"])
    clauses = []
    for k, link in enumerate(listing["link"], 1):
        clauses.append(clause(doc, source, link, items))
        if clauses[-1] is None:
            raise Invalid(f"link table {k}: the extraction report has no candidate with this text at these characters")
        if link["column"] not in letters:
            raise Invalid(f"link table {k}: its column is not in the workbook profile")
    docs = tc.restricted_docs(sources, sources)
    names, runs = tc.restricted_material(sources, docs)
    taken, _, _, code, facts = workbook.take_in(sources, profile)
    report = {"reconciliation": REPORT_VERSION, "intake": taken["intake"],
              "identifiers": {"reviewed_by": listing["reviewed_by"]}, "profile": taken["profile"],
              **({"previous": {"sha256": earlier}} if earlier else {})}
    pairs, to_review = [], []
    if taken["intake"] == "done":
        for link, document in zip(listing["link"], clauses):
            entry, settle = pair(link, document, book, taken, facts, listing["reviewed_by"])
            pairs.append(entry)
            if settle:
                to_review.append(settle)
        if earlier:
            to_review += since(before, pairs)
    to_review += [f"workbook: {line}" for line in taken["to_review"]]
    if facts.get("restyled"):
        to_review.append(f"workbook: {RESTYLED_NOTE}")
    if names or docs or tc.unread_workbooks(sources):
        to_review.append(SCREEN_NOTE)
    report.update({"pairs": pairs, "to_review": to_review})
    summary = console(report)
    tc.refuse_repeats("report", [*tc.strings(report), summary], names, runs)
    data = sealed(report)
    if len(data) > extract.REPORT_LIMIT:
        raise Invalid(f"the report would be larger than {extract.REPORT_LIMIT} bytes, too large to read again; give "
                      "fewer links; nothing was written")
    extract.write_new(report_path, data, "report")
    return 3 if code == 3 else 1 if to_review else 0, summary


class Arguments(tc.Arguments):
    needs = "--sources, --extraction, --profile, --identifiers and --report, each with one path (--previous may follow)"


def main(argv=None):
    parser = Arguments(description=__doc__.splitlines()[0])
    for name in ("sources", "extraction", "profile", "identifiers", "report"):
        parser.add_argument(f"--{name}", required=True)
    parser.add_argument("--previous")
    for stream, errors in ((sys.stdout, "backslashreplace"), (sys.stderr, "backslashreplace")):   # the same bytes on every host
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors=errors)
    args = parser.parse_args(argv)
    try:
        code, summary = run(args.sources, args.extraction, args.profile, args.identifiers, args.report, args.previous)
    except Invalid as exc:
        print(f"ERROR {tc.visible(str(exc))}", file=sys.stderr)
        return 2
    sys.stdout.write(summary)
    return code


if __name__ == "__main__":
    sys.exit(main())
