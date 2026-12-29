#!/usr/bin/env python3
"""Step 2: check an identity table: one row for each node, with its IRI, its kind and where its slug came from.

    uv run --no-project --python=">=3.11" python check_identity_table.py identity-table.csv --base IRI [--glossary glossary.toml]

The rules are in references/identity-taxonomy.md, "Step 2", and references/domain-model.md, rule 1. The table is a CSV
file (UTF-8, commas) with exactly these columns, as in templates/identity-table.csv:
  iri            the whole IRI, no prefix
  kind           concept, class, property, metadata property, code value, reference individual, or left out
  scheme         the whole IRI of the concept scheme: for a code value always (its list), for each concept as soon as one
                 concept names one, and empty for every other kind
  notation       the source's local ID or a minted notation; may be empty
  slug_source    "source ID" and the notation, when the slug came from the source's local ID, or "minted YYYY-MM-DD from" and
                 what it came from
  label          the present label
  prior_label    the label before a rename, with rename_record, the record that decided it; both empty when never renamed
  rename_record
  from           the ids of the glossary entries that the row stands for, with a space between two; may be empty
  note           free text on one line. A row that is left out says here why
A term that does not become a node has a row of the kind "left out", with no iri, so that nobody has to guess whether it
was forgotten.

Checks, by the name that each failure starts with:
  columns   the first line is the header above, the table has a row, and each row has as many cells. No line is empty, and
            no cell starts or ends with a space or holds a line break or another control character. The other checks pass
            over a row that fails here
  kind      each row has a kind of the list above, and a scheme where the kind asks for one
  iri       each node has an http or https IRI, well formed by RFC 3987 and without a user name, that starts with --base
            and goes on after it. A scheme's IRI follows the same rule. A row that is left out has none
  repeated  no IRI stands in two rows, and no notation twice in one scheme. Rows that name no scheme count as one scheme
  version   nothing after the base looks like a version or a date: "v" and a digit, two numbers with a point between, or a
            year and a month, each at the start of a part or after "-", "_" or "." (v2, loan-1.2.0, 2026-01). A look proves
            nothing, and a permanent IRI is never changed for its looks. So two things pass: a part that is the row's
            whole notation, ignoring case and punctuation, when slug_source is a source ID, and a row whose note says "not a
            version:" and why. For the row's scheme the note says "scheme not a version:" and why
  slug      each node's slug_source has one of the two forms, a source ID is the row's notation, and the day is a real one
  label     each row has a label, and a rename gives both the prior label and its record
  left-out  a row that is left out gives its reason, and no entry in from is both left out and a node
  glossary  with --glossary, a file for ontology-discovery's glossary.py: each entry has a row, and each id in from is an
            entry. One entry may have two rows, such as an activity and the class of its records, and one row two entries.
            Only the ids are read. Run glossary.py for the rest

It compares the table with nothing but the glossary's ids. So it cannot tell whether a node of the Turtle has no row,
whether the Turtle gives another label, notation or scheme, whether an IRI changed since the last version of the table,
whether a batch kept to its reserved IDs, or whether a predecessor's ID was carried over. Nor can it tell whether a kind
is the right one, whether two IRIs mean one thing, whether what slug_source or a note says is true, or whether something in
the build finds a node by its label. When the base itself looks like a version it says so in a NOTE and goes on: the owner
decided the base (policy 4).

It reads a table of up to 16 MiB and 200,000 lines, with at most 131,072 characters in a cell, and a glossary of up to 1 MiB,
as glossary.py does. It writes nothing, uses no network, and prints at most 1,000 failures. Exit 0 when the table passes, 1 when a check fails (one line for each failure),
2 when a file cannot be read or the arguments are wrong.
"""
import argparse
import collections
import csv
import datetime
import io
import ipaddress
import os
import re
import stat
import sys
import tomllib

COLUMNS = ["iri", "kind", "scheme", "notation", "slug_source", "label", "prior_label", "rename_record", "from", "note"]
KINDS = ("concept", "class", "property", "metadata property", "code value", "reference individual", "left out")
TABLE_LIMIT, GLOSSARY_LIMIT, LINES, FAILURES = 16 << 20, 1 << 20, 200_000, 1000
CONTROL = re.compile("[\x00-\x1f\x7f-\x9f\u2028\u2029]")

# RFC 3987, section 2.2: ucschar, and the private characters that only a query may hold.
WIDE = "\u00a0-\ud7ff\uf900-\ufdcf\ufdf0-\uffef" + "".join(
    f"{chr(plane * 0x10000 + (0x1000 if plane == 14 else 0))}-{chr(plane * 0x10000 + 0xfffd)}" for plane in range(1, 15))
PRIVATE = "\ue000-\uf8ff\U000f0000-\U000ffffd\U00100000-\U0010fffd"
CHAR = rf"[A-Za-z0-9._~!$&'()*+,;=:@{WIDE}-]|%[0-9A-Fa-f]{{2}}"
HOST = rf"(?:(?:[A-Za-z0-9._~!$&'()*+,;={WIDE}-]|%[0-9A-Fa-f]{{2}})+|\[(?P<six>[0-9A-Fa-f:.]+)\])"
START = rf"[Hh][Tt][Tt][Pp][Ss]?://{HOST}(?::[0-9]+)?"
IRI = re.compile(rf"{START}(?:/(?:{CHAR}|/)*)?(?:\?(?:{CHAR}|[/?{PRIVATE}])*)?(?:#(?:{CHAR}|[/?])*)?")
BASE = re.compile(rf"{START}[/?#].*")

VERSION = re.compile(r"(?:^|[-_.])(?:v[-_.]?\d|\d+\.\d|\d{4}-\d{2}(?!\d))", re.IGNORECASE)
NOT_A_VERSION = re.compile(r"(?<!scheme )not a version: *\S", re.IGNORECASE)
SCHEME_NOT_A_VERSION = re.compile(r"scheme not a version: *\S", re.IGNORECASE)
MINTED = re.compile(r"minted (\d{4}-\d{2}-\d{2}) from \S.*")
ENTRY_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}")   # as trace_claim.py reads an id


class Unreadable(Exception):
    """A file that cannot be read, or arguments that make no sense."""


def read_text(path, limit):
    # One message for every cause, because the systems name the causes differently.
    fault = Unreadable(f"cannot read {path!r}: it must be a regular file of UTF-8 text of at most {limit} bytes")
    try:
        # Without O_NONBLOCK, opening a named pipe that nobody writes to would wait for ever.
        with open(os.open(path, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_BINARY", 0)), "rb") as f:
            if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
                raise fault
            data = f.read(limit + 1)
        if len(data) > limit:
            raise fault
        return data.decode("utf-8")
    except (OSError, ValueError):   # a path or bytes that are not text raise a ValueError
        raise fault from None


def read_table(path):
    """Each row of the table with the line that it ends on. An empty line is a row without cells."""
    text = read_text(path, TABLE_LIMIT).removeprefix("\ufeff")   # Excel starts a CSV file with this mark
    if max(text.count("\n"), text.count("\r")) > LINES:
        raise Unreadable(f"{path!r} has more than {LINES} lines")
    reader = csv.reader(io.StringIO(text, newline=""), strict=True)
    try:
        return [(reader.line_num, cells) for cells in reader]
    except csv.Error as exc:
        raise Unreadable(f"cannot read {path!r}: line {reader.line_num}: {exc}") from None


def read_glossary(path):
    """The ids of a glossary's entries, in order, as the keys of a dict."""
    try:
        data = tomllib.loads(read_text(path, GLOSSARY_LIMIT))
    except (ValueError, RecursionError) as exc:   # tomllib gives more than its own error for a damaged file
        raise Unreadable(f"cannot read {path!r}: {type(exc).__name__}") from None
    entries = data.get("entry")
    if data.get("glossary") != "ontology-glossary/1" or not isinstance(entries, list) or not entries or not all(
            isinstance(e, dict) and isinstance(e.get("id"), str) and ENTRY_ID.fullmatch(e["id"]) for e in entries):
        raise Unreadable(f"{path!r} is no glossary of ontology-glossary/1 with a valid id in each entry; run glossary.py on it")
    if len({e["id"].casefold() for e in entries}) < len(entries):
        raise Unreadable(f"{path!r} gives one id to two entries, ignoring case; run glossary.py on it")
    return dict.fromkeys(e["id"] for e in entries)


def well_formed(iri):
    found = IRI.fullmatch(iri)
    try:
        return bool(found) and (found["six"] is None or bool(ipaddress.IPv6Address(found["six"])))
    except ValueError:
        return False


def iri_fault(iri, base):
    """What is wrong with an IRI of this build, or None."""
    if not well_formed(iri):
        return "is no well-formed http or https IRI"
    if not iri.startswith(base):
        return "does not start with the base"
    if not iri[len(base):].strip("/#?"):
        return "has nothing after the base"
    return None


def plain(text):
    return re.sub(r"[\W_]+", "-", text.casefold())


def from_source(row):
    """Whether the row says that its slug came from the source's local ID, which is its notation."""
    return bool(row["notation"]) and (row["slug_source"] + " ").startswith(f"source ID {row['notation']} ")


def versioned(rest, local_id=""):
    """Whether a part of what stands after the base looks like a version or a date and is not the local ID."""
    return any(VERSION.search(part) and not (local_id and plain(part) == plain(local_id)) for part in re.split(r"[/#?&;=]", rest))


def slug_fault(row):
    """What is wrong with the account of where a slug came from, or None."""
    if from_source(row):
        return None
    if row["slug_source"].startswith("source ID"):
        return "a source ID must be the row's notation"
    if found := MINTED.fullmatch(row["slug_source"]):
        try:
            datetime.date.fromisoformat(found[1])
            return None
        except ValueError:
            return f"{found[1]} is no day"
    return "slug_source must be 'source ID ...' or 'minted YYYY-MM-DD from ...'"


def row_fault(cells):
    """What makes a row impossible to read, or None."""
    if not any(cells):
        return "an empty row"
    if len(cells) != len(COLUMNS):
        return f"{len(cells)} cells, and the header has {len(COLUMNS)}"
    for name, cell in zip(COLUMNS, cells):
        if cell != cell.strip() or CONTROL.search(cell):
            return f"the cell {name} starts or ends with a space, or holds a line break or another control character"
    return None


def check(rows, base, entries=None):
    """The failures of a table, as (check, message), and the number of rows of each kind."""
    if not rows or rows[0][1] != COLUMNS:
        return [("columns", f"the first line must be: {','.join(COLUMNS)}")], {}
    fails, kinds, iris, notations, nodes, left = [], collections.Counter(), {}, {}, {}, {}
    schemes = next((line for line, cells in rows[1:] if cells[1:2] == ["concept"] and cells[2:3] != [""]), None)
    if len(rows) == 1:
        fails.append(("columns", "the table has no row"))
    for line, cells in rows[1:]:
        def fail(name, message, line=line):
            fails.append((name, f"line {line}: {message}"))

        if len(fails) >= FAILURES:
            return fails[:FAILURES] + [("columns", f"stopped after {FAILURES} failures")], kinds
        if fault := row_fault(cells):
            fail("columns", fault)
            continue
        row = dict(zip(COLUMNS, cells))
        kind, iri = row["kind"], row["iri"]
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
            elif versioned(iri[len(base):], row["notation"] if from_source(row) else "") and not NOT_A_VERSION.search(row["note"]):
                fail("version", f"{iri} looks like it holds a version or a date")
            if iri and iris.setdefault(iri, line) != line:
                fail("repeated", f"{iri} stands in line {iris[iri]} too")
            if fault := slug_fault(row):
                fail("slug", fault)
        if row["scheme"]:
            if kind in KINDS and kind not in ("code value", "concept"):
                fail("kind", f"a row of the kind {kind} names no scheme")
            elif fault := iri_fault(row["scheme"], base):
                fail("iri", f"the scheme {row['scheme']} {fault}")
            elif versioned(row["scheme"][len(base):]) and not SCHEME_NOT_A_VERSION.search(row["note"]):
                fail("version", f"the scheme {row['scheme']} looks like it holds a version or a date")
        elif kind == "code value":
            fail("kind", "a code value needs the IRI of its scheme")
        elif kind == "concept" and schemes:
            fail("kind", f"a concept without a scheme, and the one in line {schemes} names one")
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
    if len(fails) > FAILURES:
        fails[FAILURES:] = [("columns", f"stopped after {FAILURES} failures")]
    return fails, kinds


def main(argv=None):
    parser = argparse.ArgumentParser(description="Check an identity table.", allow_abbrev=False)
    parser.add_argument("table")
    parser.add_argument("--base", required=True)
    parser.add_argument("--glossary")
    args = parser.parse_args(argv)
    try:
        if not well_formed(args.base) or not BASE.fullmatch(args.base):
            raise Unreadable("--base must be a well-formed http or https IRI that goes on after its host")
        entries = read_glossary(args.glossary) if args.glossary is not None else None
        fails, kinds = check(read_table(args.table), args.base, entries)
    except Unreadable as exc:
        print(f"ERROR {exc}", file=sys.stderr)
        return 2
    if versioned(re.sub("^[^:]+://[^/?#]+", "", args.base)):
        print("NOTE the base looks like it holds a version or a date; the owner decides on the base")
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
