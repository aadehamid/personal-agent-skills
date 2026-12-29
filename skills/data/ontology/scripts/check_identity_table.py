#!/usr/bin/env python3
"""Step 2: check an identity table: one row for each node, with its IRI, its kind and where its slug came from.

    uv run --no-project --python=">=3.11" python check_identity_table.py identity-table.csv --base IRI [--glossary glossary.toml]

The rules are in references/identity-taxonomy.md, "Step 2", and references/domain-model.md, rule 1. The table is a CSV
file (UTF-8, commas) with exactly these columns, as in templates/identity-table.csv:
  iri            the whole IRI, no prefix
  kind           concept, class, property, metadata property, code value, reference individual, or left out
  scheme         the whole IRI of the concept scheme: for a code value always (its list), for a concept when the build has
                 more than one scheme of concepts, and empty for every other kind
  notation       the source's local ID or a minted notation; may be empty
  slug_source    "source ID" and the local ID that the slug came from, or "minted YYYY-MM-DD from" and what it came from
  label          the present label
  prior_label    the label before a rename, with rename_record, the record that decided it; both empty when never renamed
  rename_record
  from           the ids of the glossary entries that the row stands for, with a space between two; may be empty
  note           free text on one line. A row that is left out says here why
A term that does not become a node has a row of the kind "left out", with no iri, so that nobody has to guess whether it
was forgotten.

Checks, by the name that each failure starts with:
  columns   the header is as above, the table has a row, and each row has as many cells. No row is empty, and no cell
            starts or ends with a space or holds a line break or another control character. The other checks pass over a
            row that fails here
  kind      each row has a kind of the list above, and a scheme where the kind asks for one
  iri       each node has an http or https IRI, well formed by RFC 3987, that starts with --base and goes on after it. A
            scheme's IRI follows the same rule. A row that is left out has none
  repeated  no IRI stands in two rows, and no notation twice in one scheme. Rows that name no scheme count as one scheme
  version   no part of an IRI is a version or a date (1.2.0, 1.0.0-rc.1, v2, 2026-01), or ends in -v2 or in a date. A last
            part that repeats the row's notation passes. So does a row whose note has "not a version:" and a reason: a
            person looked, and a permanent IRI is not changed for its looks
  slug      each node's slug_source has one of the two forms, and the day is a real one
  label     each row has a label, and a rename gives both the prior label and its record
  left-out  a row that is left out gives its reason, and no entry in from is both left out and a node
  glossary  with --glossary, a file for ontology-discovery's glossary.py: each entry has a row, and each id in from is an
            entry. One entry may have two rows, such as an activity and the class of its records, and one row two entries.
            Only the ids are read. Run glossary.py for the rest

It compares the table with nothing but the glossary's ids. So it cannot tell whether a node of the Turtle has no row,
whether the Turtle gives another label, notation or scheme, whether an IRI changed since the last version of the table,
whether a batch kept to its reserved IDs, or whether a predecessor's ID was carried over. Nor can it tell whether a kind
is the right one, whether two IRIs mean one thing, or whether something in the build finds a node by its label.

It reads regular files of up to 16 MiB, writes nothing, and uses no network. A cell holds at most 131,072 characters. Exit
0 when the table passes, 1 when a check fails (one line for each failure), 2 when a file cannot be read or the arguments
are wrong.
"""
import argparse
import collections
import csv
import datetime
import io
import os
import re
import stat
import sys
import tomllib

COLUMNS = ["iri", "kind", "scheme", "notation", "slug_source", "label", "prior_label", "rename_record", "from", "note"]
KINDS = ("concept", "class", "property", "metadata property", "code value", "reference individual", "left out")
LIMIT = 16 * 1024 * 1024
CONTROL = re.compile("[\x00-\x1f\x7f-\x9f\u2028\u2029]")

# RFC 3987, section 2.2: ucschar, and the private characters that only a query may hold.
WIDE = "\u00a0-\ud7ff\uf900-\ufdcf\ufdf0-\uffef" + "".join(
    f"{chr(plane * 0x10000 + (0x1000 if plane == 14 else 0))}-{chr(plane * 0x10000 + 0xfffd)}" for plane in range(1, 15))
PRIVATE = "\ue000-\uf8ff\U000f0000-\U000ffffd\U00100000-\U0010fffd"
CHAR = rf"[A-Za-z0-9._~!$&'()*+,;=:@{WIDE}-]|%[0-9A-Fa-f]{{2}}"
HOST = rf"(?:[A-Za-z0-9._~{WIDE}-]|%[0-9A-Fa-f]{{2}})+"
IRI = re.compile(rf"https?://{HOST}(?::[0-9]+)?(?:/(?:{CHAR}|/)*)?(?:\?(?:{CHAR}|[/?{PRIVATE}])*)?(?:#(?:{CHAR}|[/?])*)?")

VERSION = re.compile(r"v\d+(?:[._-]\d+)*|v?\d+(?:\.\d+)+(?:[-+][0-9a-z.+-]*)?|\d{4}-\d{2}(?:-\d{2})?", re.IGNORECASE)
VERSION_END = re.compile(r"[-_.](?:v\d{1,9}(?:\.\d{1,9}){0,3}|\d{4}-\d{2}(?:-\d{2})?)$", re.IGNORECASE)
NOT_A_VERSION = re.compile(r"not a version: *\S", re.IGNORECASE)
MINTED = re.compile(r"minted (\d{4}-\d{2}-\d{2}) from \S.*")
SOURCE_ID = re.compile(r"source ID \S.*")


class Unreadable(Exception):
    """A file that cannot be read, or arguments that make no sense."""


def read_text(path):
    try:
        found = os.stat(path)
        if not stat.S_ISREG(found.st_mode) or found.st_size > LIMIT:
            raise Unreadable(f"cannot read {path!r}: it is no regular file of up to 16 MiB")
        with open(path, encoding="utf-8-sig", newline="") as f:
            return f.read()
    except (OSError, ValueError) as exc:   # a path or bytes that are not text raise a ValueError
        raise Unreadable(f"cannot read {path!r}: {type(exc).__name__}") from None


def read_table(path):
    """The rows of the table that hold a cell, each with the line that it ends on."""
    reader = csv.reader(io.StringIO(read_text(path), newline=""), strict=True)
    try:
        return [(reader.line_num, cells) for cells in reader if cells]
    except csv.Error as exc:
        raise Unreadable(f"cannot read {path!r}: line {reader.line_num}: {exc}") from None


def read_glossary(path):
    """The ids of a glossary's entries."""
    try:
        data = tomllib.loads(read_text(path).replace("\r\n", "\n"))
    except (ValueError, RecursionError) as exc:   # tomllib gives more than its own error for a damaged file
        raise Unreadable(f"cannot read {path!r}: {type(exc).__name__}") from None
    entries = data.get("entry")
    if data.get("glossary") != "ontology-glossary/1" or not isinstance(entries, list) or not entries or not all(
            isinstance(e, dict) and isinstance(e.get("id"), str) and re.fullmatch(r"\S+", e["id"]) for e in entries):
        raise Unreadable(f"{path!r} is no glossary of ontology-glossary/1 with an id in each entry")
    ids = [e["id"] for e in entries]
    if len(set(ids)) < len(ids):
        raise Unreadable(f"{path!r} gives one id to two entries; run glossary.py on it first")
    return ids


def iri_fault(iri, base):
    """What is wrong with an IRI of this build, or None."""
    if not IRI.fullmatch(iri):
        return "is no well-formed http or https IRI"
    if not iri.startswith(base):
        return "does not start with the base"
    if not iri[len(base):].strip("/#?"):
        return "has nothing after the base"
    return None


def plain(text):
    return re.sub(r"[\W_]+", "-", text.casefold())


def versioned(iri, notation=""):
    """Whether a part of the IRI after its host is a version or a date, or ends in one. A local ID is neither."""
    parts = re.split(r"[/#?&;=]", iri.split("://", 1)[1])[1:]
    if notation and plain(parts[-1]) == plain(notation):
        parts.pop()
    return any(VERSION.fullmatch(part) or VERSION_END.search(part) for part in parts)


def slug_fault(source):
    """What is wrong with the account of where a slug came from, or None."""
    if SOURCE_ID.fullmatch(source):
        return None
    if found := MINTED.fullmatch(source):
        try:
            datetime.date.fromisoformat(found[1])
            return None
        except ValueError:
            return f"{found[1]} is no day"
    return "slug_source must be 'source ID ...' or 'minted YYYY-MM-DD from ...'"


def row_fault(cells):
    """What makes a row impossible to read, or None."""
    if len(cells) != len(COLUMNS):
        return f"{len(cells)} cells, and the header has {len(COLUMNS)}"
    if not any(cells):
        return "an empty row"
    for name, cell in zip(COLUMNS, cells):
        if cell != cell.strip() or CONTROL.search(cell):
            return f"the cell {name} starts or ends with a space, or holds a line break or another control character"
    return None


def check(rows, base, entries=None):
    """The failures of a table, as (check, message), and the number of rows of each kind."""
    if not rows or rows[0][1] != COLUMNS:
        return [("columns", f"the first line must be: {','.join(COLUMNS)}")], {}
    fails, kinds, iris, notations, nodes, left = [], collections.Counter(), {}, {}, {}, {}
    if len(rows) == 1:
        fails.append(("columns", "the table has no row"))
    for line, cells in rows[1:]:
        def fail(name, message, line=line):
            fails.append((name, f"line {line}: {message}"))

        if fault := row_fault(cells):
            fail("columns", fault)
            continue
        row = dict(zip(COLUMNS, cells))
        kind, iri, looked = row["kind"], row["iri"], NOT_A_VERSION.search(row["note"])
        kinds[kind] += 1
        for entry in row["from"].split():
            (left if kind == "left out" else nodes).setdefault(entry, line)
            if entries is not None and entry not in entries:
                fail("glossary", f"'{entry}' is no entry of the glossary")
        if kind not in KINDS:
            fail("kind", f"'{kind}' is no kind; use one of: {', '.join(KINDS)}" if kind else "no kind")
        if not row["label"]:
            fail("label", "no label")
        if bool(row["prior_label"]) != bool(row["rename_record"]):
            fail("label", "a rename needs both the prior label and its record")
        if kind == "left out":
            if iri:
                fail("iri", "a row that is left out has no IRI")
            if not row["note"]:
                fail("left-out", "no reason in note")
        else:
            if not iri:
                fail("iri", "no IRI")
            elif fault := iri_fault(iri, base):
                fail("iri", f"{iri} {fault}")
            elif versioned(iri, row["notation"]) and not looked:
                fail("version", f"{iri} seems to hold a version or a date")
            if iri and iris.setdefault(iri, line) != line:
                fail("repeated", f"{iri} stands in line {iris[iri]} too")
            if fault := slug_fault(row["slug_source"]):
                fail("slug", fault)
        if row["scheme"]:
            if kind in KINDS and kind not in ("code value", "concept"):
                fail("kind", f"a row of the kind {kind} names no scheme")
            elif fault := iri_fault(row["scheme"], base):
                fail("iri", f"the scheme {row['scheme']} {fault}")
            elif versioned(row["scheme"]) and not looked:
                fail("version", f"the scheme {row['scheme']} seems to hold a version or a date")
        elif kind == "code value":
            fail("kind", "a code value needs the IRI of its scheme")
        if row["notation"] and kind != "left out":
            first = notations.setdefault((row["scheme"], row["notation"]), line)
            if first != line:
                fail("repeated", f"the notation {row['notation']} stands in line {first} too")
    for entry in left:
        if entry in nodes:
            fails.append(("left-out", f"'{entry}' is left out in line {left[entry]} and a node in line {nodes[entry]}"))
    for entry in entries or ():
        if entry not in nodes and entry not in left:
            fails.append(("glossary", f"the entry '{entry}' has no row"))
    return fails, kinds


def main(argv=None):
    parser = argparse.ArgumentParser(description="Check an identity table.", allow_abbrev=False)
    parser.add_argument("table")
    parser.add_argument("--base", required=True)
    parser.add_argument("--glossary")
    args = parser.parse_args(argv)
    try:
        if not IRI.fullmatch(args.base) or args.base[-1] not in "/#" or args.base.endswith("://"):
            raise Unreadable("--base must be a well-formed http or https IRI that ends in / or #")
        entries = read_glossary(args.glossary) if args.glossary is not None else None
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
        stream.reconfigure(encoding="utf-8", errors="backslashreplace", newline="\n")
    sys.exit(main())
