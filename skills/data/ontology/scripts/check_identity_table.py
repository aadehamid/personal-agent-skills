#!/usr/bin/env python3
"""Step 2: check an identity table: one row for each node, with its IRI, its kind and where its slug came from.

    uv run --no-project --python=">=3.11" python check_identity_table.py identity-table.csv --base IRI [--glossary glossary.toml]

The rules are in references/identity-taxonomy.md, "Step 2", and references/domain-model.md, rule 1. The table is a CSV
file (UTF-8) with exactly these columns, as in templates/identity-table.csv:
  iri            the whole IRI, no prefix
  kind           concept, class, property, metadata property, code value, reference individual, or left out
  list           for a code value, the whole IRI of its list; empty for every other kind
  notation       the source's local ID or a minted notation; may be empty
  slug_source    the local ID that the slug came from, or "minted YYYY-MM-DD" and what it came from
  label          the present label
  prior_label    the label before a rename, with rename_record, the record that decided it; both empty when never renamed
  rename_record
  from           the ids of the glossary entries that the row stands for, with a space between two; may be empty
  note           free text. A row that is left out says here why
A term that does not become a node has a row of the kind "left out", with no iri, so that nobody has to guess whether it
was forgotten.

Checks, by the name that each failure starts with:
  columns   the header is as above, each row has as many cells, and the table has a row
  kind      each row has a kind of the list above, and only a code value names a list
  iri       each node has an http or https IRI below --base, with something after the base and no character that an IRI
            may not hold. A list's IRI follows the same rule. A row that is left out has none
  repeated  no IRI stands in two rows, and no notation twice in one list, or twice outside the lists
  version   no part of an IRI is a version or a date, such as 1.2.0, v2 or 2026-01, and none ends in one, such as -v2. A
            last part that is the row's own notation passes, because a local ID may look like a version
  slug      each node says where its slug came from, and a minted one gives its day
  label     each row has a label, and a rename gives both the prior label and its record
  left-out  a row that is left out gives its reason
  glossary  with --glossary, a file for ontology-discovery's glossary.py: each entry has a row, and each id in from is an
            entry. One entry may have two rows, such as an activity and the class of its records, and one row two entries

It cannot tell whether a kind is the right one, whether two IRIs mean one thing, whether an IRI changed since the last
version of the table, or whether something else in the build finds a node by its label. A person looks at those. A name
that only looks like a version, such as a product called V2, fails too: mint an opaque slug for it (rule 2).

It reads the files it is given, writes nothing, and uses no network. Exit 0 when the table passes, 1 when a check fails
(one line for each failure), 2 when a file cannot be read or the arguments are wrong.
"""
import argparse
import collections
import csv
import datetime
import re
import sys
import tomllib

COLUMNS = ["iri", "kind", "list", "notation", "slug_source", "label", "prior_label", "rename_record", "from", "note"]
KINDS = ("concept", "class", "property", "metadata property", "code value", "reference individual", "left out")
# RFC 3987 bars these from an IRI, beside control characters and white space.
BARRED = re.compile(r'[\s\x00-\x20\x7f-\x9f<>"{}|\\^`]')
PERCENT = re.compile(r"%(?![0-9A-Fa-f]{2})")
VERSION = r"(?:v\d+(?:[._-]\d+)*|\d+(?:\.\d+)+|\d{4}-\d{2}(?:-\d{2})?)"
VERSIONED = re.compile(rf"(?:.*[-_.])?{VERSION}", re.IGNORECASE)
MINTED = re.compile(r"minted\b(?: (\d{4}-\d{2}-\d{2})\b)?", re.IGNORECASE)


class Unreadable(Exception):
    """A file that cannot be read, or arguments that make no sense."""


def read_table(path):
    try:
        with open(path, encoding="utf-8-sig", newline="") as f:
            reader = csv.reader(f, strict=True)
            return [(reader.line_num, cells) for cells in reader if any(c.strip() for c in cells)]
    except (OSError, UnicodeDecodeError, csv.Error) as exc:
        raise Unreadable(f"cannot read {path}: {exc}") from None


def read_glossary(path):
    try:
        with open(path, "rb") as f:
            entries = tomllib.load(f).get("entry")
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise Unreadable(f"cannot read {path}: {exc}") from None
    if not isinstance(entries, list) or not entries or not all(
            isinstance(e, dict) and isinstance(e.get("id"), str) and e["id"].strip() for e in entries):
        raise Unreadable(f"{path} holds no [[entry]] tables that each have an id")
    return [e["id"] for e in entries]


def iri_fault(iri, base):
    """What is wrong with an IRI of this build, or None."""
    if len(iri) > 2000:
        return "is longer than 2000 characters"
    if BARRED.search(iri) or PERCENT.search(iri):
        return "holds a character that an IRI may not hold"
    if not iri.startswith(base):
        return "is not below the base"
    if not iri[len(base):].strip("/#"):
        return "has nothing after the base"
    return None


def versioned(iri, notation=""):
    """Whether a part of the IRI after its host is a version or a date, or ends in one. A local ID is neither."""
    parts = re.split(r"[/#?]", iri.split("://", 1)[1])[1:]
    if notation and parts[-1] == notation:
        parts.pop()
    return any(map(VERSIONED.fullmatch, parts))


def minted_without_day(source):
    """Whether a slug source says that the slug was minted, and gives no real day."""
    found = MINTED.match(source)
    if not found:
        return False
    try:
        return found[1] is None or not datetime.date.fromisoformat(found[1])
    except ValueError:
        return True


def check(rows, base, entries=None):
    """The failures of a table, as (check, message), and the number of rows of each kind."""
    if not rows or rows[0][1] != COLUMNS:
        return [("columns", f"the first line must be: {','.join(COLUMNS)}")], {}
    fails, kinds, iris, notations, covered = [], collections.Counter(), {}, {}, set()
    if len(rows) == 1:
        fails.append(("columns", "the table has no row"))
    for line, cells in rows[1:]:
        def fail(name, message, line=line):
            fails.append((name, f"line {line}: {message}"))

        if len(cells) != len(COLUMNS):
            fail("columns", f"{len(cells)} cells, and the header has {len(COLUMNS)}")
            continue
        row = {name: cell.strip() for name, cell in zip(COLUMNS, cells)}
        kind, iri = row["kind"], row["iri"]
        kinds[kind] += 1
        covered.update(row["from"].split())
        if kind not in KINDS:
            fail("kind", f"'{kind}' is no kind; use one of: {', '.join(KINDS)}" if kind else "no kind")
        if not row["label"]:
            fail("label", "no label")
        if bool(row["prior_label"]) != bool(row["rename_record"]):
            fail("label", "a rename needs both the prior label and its record")
        for entry in row["from"].split() if entries is not None else ():
            if entry not in entries:
                fail("glossary", f"'{entry}' is no entry of the glossary")
        if kind == "left out":
            if iri:
                fail("iri", "a row that is left out has no IRI")
            if not row["note"]:
                fail("left-out", "no reason in note")
        else:
            if not iri:
                fail("iri", "no IRI")
            elif fault := iri_fault(iri, base):
                fail("iri", f"{iri[:200]} {fault}")
            elif versioned(iri, row["notation"]):
                fail("version", f"{iri} holds a version or a date")
            if iri and iris.setdefault(iri, line) != line:
                fail("repeated", f"{iri[:200]} stands in line {iris[iri]} too")
            if not row["slug_source"]:
                fail("slug", "does not say where the slug came from")
            elif minted_without_day(row["slug_source"]):
                fail("slug", "a minted slug needs its day, as in: minted 2026-01-31 from the label")
        if kind == "code value":
            if not row["list"]:
                fail("kind", "a code value needs the IRI of its list")
            elif fault := iri_fault(row["list"], base):
                fail("iri", f"the list {row['list'][:200]} {fault}")
            elif versioned(row["list"]):
                fail("version", f"the list {row['list']} holds a version or a date")
        elif row["list"] and kind in KINDS:
            fail("kind", f"a row of the kind {kind} names no list")
        if row["notation"]:
            key = (row["list"], row["notation"])
            if notations.setdefault(key, line) != line:
                fail("repeated", f"the notation {row['notation']} stands in line {notations[key]} too")
    for entry in dict.fromkeys(entries or ()):
        if entry not in covered:
            fails.append(("glossary", f"the entry '{entry}' has no row"))
    return fails, kinds


def main(argv=None):
    parser = argparse.ArgumentParser(description="Check an identity table.", allow_abbrev=False)
    parser.add_argument("table")
    parser.add_argument("--base", required=True)
    parser.add_argument("--glossary")
    args = parser.parse_args(argv)
    try:
        if not re.fullmatch(r"https?://[^/?#]+/.*[/#]|https?://[^/?#]+/", args.base) or iri_fault(args.base + "x", args.base):
            raise Unreadable("--base must be an http or https IRI that ends in / or #")
        if versioned(args.base):
            raise Unreadable("--base holds a version or a date, and every IRI below it would")
        entries = read_glossary(args.glossary) if args.glossary else None
        fails, kinds = check(read_table(args.table), args.base, entries)
    except Unreadable as exc:
        print(f"ERROR {exc}", file=sys.stderr)
        return 2
    for name, message in fails:
        print(f"FAIL {name}: {message}")
    if fails:
        print(f"{len(fails)} failure(s)", file=sys.stderr)
        return 1
    print("identity table passes: " + ", ".join(f"{kinds[k]} {k}" for k in KINDS if kinds[k]))
    return 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):   # the same bytes on every computer
        stream.reconfigure(encoding="utf-8", errors=stream.errors)
    sys.exit(main())
