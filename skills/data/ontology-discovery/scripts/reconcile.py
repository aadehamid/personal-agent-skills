#!/usr/bin/env python3
"""Put a document's clause beside a workbook's cell, joined by identifiers a person reviewed, and show where they
disagree. Neither account is changed, preferred or approved.

    uv run --no-project --with openpyxl==3.1.5 --with et-xmlfile==2.0.0 python reconcile.py --sources SOURCES.toml \\
        --extraction CANDIDATES.json --profile PROFILE.toml --identifiers IDENTIFIERS.toml --report RECONCILED.json \\
        [--previous EARLIER.json]

SOURCES is the record trace_claim.py reads, CANDIDATES a report extract.py wrote, and PROFILE the profile workbook.py
reads. IDENTIFIERS (ontology-identifiers/1, templates/identifiers.toml) says who reviewed it, the sha256 of the
document, workbook and profile it was reviewed against, and one [[link]] per pair: the candidate's chars and text, the
record's identifier, the column's letter and, optionally, what the clause states (states, with its unit). The tool never
works out what a clause means: only a person's reading is compared, and the report shows the clause, the reading and
the cell together.

Nothing is taken on trust. The candidates are replayed against the document, the clause's place is worked out again,
and the workbook is read again through its profile. A changed file, or a list reviewed against another version of one,
is refused.

Each pair has one outcome:
  denied        the column is protected: nothing of it is shown, nor whether the record exists;
  missing       no row has this identifier, exactly as written: 123 is not 00123;
  held          several rows have it: every one is shown, and none is chosen;
  no value      the cell is empty, merged, unresolved, withheld or an error. It is never read as zero;
  not compared  there is no reading, the types or units differ, or the cell is shown scaled (a percentage or
                thousands), so its unit is not certain (why says which);
  agrees        the reading equals the stored value exactly;
  conflicts     it does not.
Every pair stays "proposed": an agreement is not an approval.

--previous names an earlier report of this tool. It is not changed, and nothing in it is shown again, because its
cells may be protected since. Each pair says whether it is unchanged, changed or new, and gives the earlier pairs'
places.

Restricted material is screened as in workbook.py and extract.py: what the tools read as restricted never reaches the
report, and when the record holds any, the report asks a person with access to check it before it is shared.

Exit codes: 0 every pair agrees and nothing is left to settle; 1 the report is written and lists what to settle
(to_review); 2 invalid input or an existing report: nothing is written (if the system refuses to remove a file the run
created, the error says that it was left); 3 openpyxl is missing: a report saying nothing was compared is written.
"""
import datetime
import hashlib
import json
import math
import os
import sys

import extract
import trace_claim as tc
import workbook
from trace_claim import Invalid

IDENTIFIERS_VERSION = "ontology-identifiers/1"
REPORT_VERSION = "ontology-reconciliation/1"
OUTCOMES = {
    "denied": "the column is protected; ask its owner",
    "missing": "no record has this identifier exactly as written",
    "held": "several records share this identifier; every one is shown and none is chosen",
    "no value": "the cell holds no value that can be compared; it is not zero",
    "not compared": "not compared",
    "agrees": "",
    "conflicts": "the clause, as reviewed, and the cell disagree; their owners decide, and neither is changed",
}
NO_VALUE = ("empty", "merged", "unresolved", "withheld", "error")
SCREEN_NOTE = ("the sources record holds restricted material; the check for it here is best effort, so a person with "
               "access must check this report before it is shared")


def outcome(denied, rows, has_value, comparable, equal):
    """What a pair shows. rows: how many records have the identifier."""
    if denied:
        return "denied"
    if rows != 1:
        return "held" if rows else "missing"
    if not has_value:
        return "no value"
    if not comparable:
        return "not compared"
    return "agrees" if equal else "conflicts"


# The reviewed identifiers.

def reading(value, where):
    """The type and the value of what a person says the clause states."""
    if isinstance(value, bool):
        return "boolean", value
    if isinstance(value, int) or (isinstance(value, float) and math.isfinite(value)):
        return "number", value
    if isinstance(value, str):
        return "text", tc.text(value, where)
    for kind in ("datetime", "date", "time"):
        if isinstance(value, getattr(datetime, kind)):
            return kind, value
    raise Invalid(f"{where} must be text, a finite number, true or false, a date or a time")


def read_identifiers(path):
    data = tc.read_toml(path, "identifier list")
    tc.fields(data, "the identifier list", ("identifiers", "reviewed_by", "document_sha256", "workbook_sha256",
                                            "profile_sha256", "link"))
    if data["identifiers"] != IDENTIFIERS_VERSION:
        raise Invalid(f"the identifier list must say identifiers = \"{IDENTIFIERS_VERSION}\"")
    links, seen = [], set()
    for k, link in enumerate(tc.table_list(data["link"], "link"), 1):
        where = f"link {k}"
        tc.fields(link, where, ("chars", "text", "record", "column"), ("states", "unit"))
        chars = link["chars"]
        if not (isinstance(chars, list) and len(chars) == 2 and all(type(n) is int for n in chars)
                and 0 <= chars[0] < chars[1]):
            raise Invalid(f"{where}: chars must be the candidate's [start, end]")
        # A clause can run over several lines, so its text is only compared, never read as one line.
        if not isinstance(link["text"], str) or not isinstance(link["column"], str) \
                or not tc.COLUMN.fullmatch(link["column"]):
            raise Invalid(f"{where}: text must be the candidate's text, and column a column letter, such as 'B'")
        if "unit" in link and "states" not in link:
            raise Invalid(f"{where}: a unit needs what the clause states (states)")
        key = (*chars, tc.text(link["record"], f"{where} record"), link["column"])
        if key in seen:
            raise Invalid(f"{where} joins the same clause and cell as an earlier link")
        seen.add(key)
        links.append({"chars": chars, "text": link["text"], "record": link["record"], "column": link["column"],
                      "states": reading(link["states"], f"{where} states") if "states" in link else None,
                      "unit": tc.text(link["unit"], f"{where} unit") if "unit" in link else None})
    return {**data, "reviewed_by": tc.text(data["reviewed_by"], "the identifier list's reviewed_by"), "link": links}


# Comparing one reading with one cell.

def compare(states, unit, cell):
    """(why they cannot be compared or None, whether they are equal)."""
    if states is None:
        return "no person has said what the clause states", False
    kind, value = states
    if kind != cell["type"]:
        return f"the reading is a {kind} and the cell holds a {cell['type']}", False
    if unit != cell.get("unit"):
        return "the units differ, or only one of the two has a unit", False
    if kind == "number" and workbook.rescales(cell["number_format"], cell["value"]):
        return "the cell is shown scaled (a percentage or thousands), so its unit is not certain", False
    if kind not in ("datetime", "date", "time"):
        return None, value == cell["value"]
    stored = getattr(datetime, kind).fromisoformat(cell["value"])
    if (getattr(value, "tzinfo", None) is None) != (getattr(stored, "tzinfo", None) is None):
        return "only one of the two times has a time zone", False
    return None, value == stored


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


def pair(link, document, source, taken, reviewer):
    """One clause beside the cells its identifier and column name, and what to settle, if anything."""
    denied = link["column"] in source["protected"]
    column = None if denied else next(c for c in taken["columns"] if c["column"] == link["column"])
    cells = [] if denied else [r["cells"][column["name"]] for r in taken["records"] if r["id"] == link["record"]]
    has_value = len(cells) == 1 and cells[0]["type"] not in NO_VALUE
    why, equal = compare(link["states"], link["unit"], cells[0]) if has_value else (None, False)
    result = outcome(denied, len(cells), has_value, why is None, equal)
    # A reading beside a denied column may have been copied from it, so it is left out.
    read = None
    if link["states"] and not denied:
        kind, value = link["states"]
        read = {"type": kind, "value": value.isoformat() if kind in ("datetime", "date", "time") else value,
                **({"unit": link["unit"]} if link["unit"] else {}), "reviewed_by": reviewer}
    entry = {"status": "proposed", "outcome": result, **({"why": why} if result == "not compared" else {}),
             "document": document, "reading": read,
             "workbook": {"source": identity(source), "sheet": taken["sheet"], "record": link["record"],
                          **({} if denied else {"column": link["column"], "name": column["name"]}), "cells": cells}}
    if result == "agrees":
        return entry, None
    refs = [c["cell"] for c in cells]
    at = f" ({'cell' if len(refs) == 1 else 'cells'} {workbook.listed(refs)})" if refs else ""
    return entry, f"{result}{at}: {why if result == 'not compared' else OUTCOMES[result]}"


# An earlier report.

def place(entry):
    """What a pair joins, whatever its accounts say."""
    book = entry["workbook"]
    return entry["document"]["source"]["id"], book["source"]["id"], book["sheet"], book["record"], book.get("column")


def same(entry):
    return json.dumps({k: v for k, v in entry.items() if k not in ("since_previous", "earlier")}, sort_keys=True)


def since(previous_path, pairs):
    """Marks each pair as unchanged, changed or new since the earlier report. Returns that report's digest and what to
    review. Only places in it are given: its words and values may be restricted now."""
    raw, data = extract.read_json(previous_path, "previous report")
    try:
        if data["reconciliation"] != REPORT_VERSION:
            raise ValueError
        before = [(place(entry), same(entry)) for entry in data["pairs"]]
        hash(tuple(before))
    except (KeyError, TypeError, ValueError, AttributeError):
        raise Invalid("the previous report is not one this tool wrote") from None
    now = {same(entry) for entry in pairs}
    notes, used = [], set()
    for k, entry in enumerate(pairs, 1):
        equal = [n for n, (_, whole) in enumerate(before, 1) if whole == same(entry)]
        earlier = equal or [n for n, (where, whole) in enumerate(before, 1)
                            if where == place(entry) and whole not in now]
        used.update(earlier)
        entry["since_previous"] = "unchanged" if equal else "changed" if earlier else "new"
        if earlier:
            entry["earlier"] = earlier
        if earlier and not equal:
            notes.append(f"pair {k} changed: the earlier account is pair {workbook.listed(earlier)} of the previous "
                         "report, which stays as it was")
    gone = [n for n in range(1, len(before) + 1) if n not in used]
    if gone:
        notes.append(f"{'pair' if len(gone) == 1 else 'pairs'} {workbook.listed(gone)} of the previous report "
                     f"{'is' if len(gone) == 1 else 'are'} not in this one; that report still holds "
                     f"{'it' if len(gone) == 1 else 'them'}")
    return hashlib.sha256(raw).hexdigest(), notes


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
    source, sha256, items = extract.read_candidates(extraction_path, sources)
    if os.path.lexists(report_path):
        raise Invalid("the report path already exists; nothing is replaced")
    for what, reviewed, current in (("document", listing["document_sha256"], source["sha256"]),
                                    ("workbook", listing["workbook_sha256"], book["sha256"]),
                                    ("workbook profile", listing["profile_sha256"], profile["sha256"])):
        if reviewed != current:
            raise Invalid(f"the identifier list was reviewed against another version of the {what}; a person must "
                          "review it again")
    code, _ = extract.check_items(source, sha256, items)
    if code:
        raise Invalid("the extraction report does not match the document; extract.py --replay says which items")
    doc = extract.Text(source)
    letters = {c["column"] for c in profile["columns"]} | set(book["protected"])
    clauses = []
    for k, link in enumerate(listing["link"], 1):
        clauses.append(clause(doc, source, link, items))
        if clauses[-1] is None:
            raise Invalid(f"link {k}: the extraction report has no candidate with this text at these characters")
        if link["column"] not in letters:
            raise Invalid(f"link {k}: its column is not in the workbook profile")
    docs = tc.restricted_docs(sources, sources)
    names, runs = tc.restricted_material(sources, docs)
    taken, _, _, code = workbook.take_in(sources, profile)
    report = {"reconciliation": REPORT_VERSION, "intake": taken["intake"],
              "identifiers": {"reviewed_by": listing["reviewed_by"]}, "profile": taken["profile"]}
    pairs, to_review = [], []
    if taken["intake"] == "done":
        for k, (link, document) in enumerate(zip(listing["link"], clauses), 1):
            entry, settle = pair(link, document, book, taken, listing["reviewed_by"])
            pairs.append(entry)
            if settle:
                to_review.append(f"pair {k} {settle}")
        if previous_path:
            digest, notes = since(previous_path, pairs)
            report["previous"] = {"sha256": digest}
            to_review += notes
    to_review += [f"workbook: {line}" for line in taken["to_review"]]
    if names or docs or tc.unread_workbooks(sources):
        to_review.append(SCREEN_NOTE)
    report.update({"pairs": pairs, "to_review": to_review})
    summary = console(report)
    tc.refuse_repeats("report", [*tc.strings(report), summary], names, runs)
    data = (json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")
    extract.write_new(report_path, data, "report")
    return 3 if code == 3 else 1 if to_review else 0, summary


class Arguments(tc.Arguments):
    needs = "--sources, --extraction, --profile, --identifiers and --report, each with one path (--previous may follow)"


def main(argv=None):
    parser = Arguments(description=__doc__.splitlines()[0])
    for name in ("sources", "extraction", "profile", "identifiers", "report"):
        parser.add_argument(f"--{name}", required=True)
    parser.add_argument("--previous")
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
    try:
        code, summary = run(args.sources, args.extraction, args.profile, args.identifiers, args.report, args.previous)
    except Invalid as exc:
        print(f"ERROR {tc.visible(str(exc))}", file=sys.stderr)
        return 2
    sys.stdout.write(summary)
    return code


if __name__ == "__main__":
    sys.exit(main())
