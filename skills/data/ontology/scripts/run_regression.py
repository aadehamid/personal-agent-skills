#!/usr/bin/env python3
"""Step 11: run the competency-question queries against the released packages, and any example graph under new-module.md rule 9 (references/regression.md).

Run: uv run --no-project --with rdflib python run_regression.py --expected <expected.csv> --queries <dir> <file.ttl>...

<file.ttl>... are the released packages the questions run on (each module's Turtle; the closure, not a
working tree), plus the example graph of any module under new-module.md, rule 9; to try drafts, give the
candidate's Turtle instead. <expected.csv> has the columns question, status, queries, waits_for; one row per question.
queries is a ";"-separated list of file names in <dir>. Each status (regression.md, rules 10
and 11) is one of:
  answerable          every listed query must satisfy its presence or absence check; waits_for is empty
  partial             the graph part's queries must pass; waits_for names the rest
  waiting:<what>      no query yet; <what> names the step, module or decision it waits for
  parked:<decision>   parked by a recorded decision, which counts as passing; no query
  drafted             written but not yet locked. It may list queries: each one runs and its result is printed as a
                      DRAFT line with up to ten rows, so a question can be tried early. Its files must be in <dir>,
                      named as they are there. A draft neither passes nor fails, whatever its query does, and counts
                      for no coverage
The marker sits in the query file itself: a query whose first non-blank line is a comment containing
"(must be none)" must return no rows (rule 5); every other query must return at least one row. An ASK
query counts as one row when it answers true and none when it answers false. A row counts even when none of its
variables has a value.
The runner merges RDF graph inputs and evaluates them without a reasoner. It rejects files
with named-graph triples, a JSON-LD file that names a context by its address, and queries using
GRAPH, FROM or SERVICE, so neither a file nor a query reads anything but the files given. Every .rq file in the query directory must appear in the inventory. See regression.md,
rule 13, for selecting the harness.

Prints one line of coverage, then the drafts' results, then one FAIL line per failure. Exit 0 when nothing fails, 1 when anything
fails, 2 when the arguments are invalid or an input is unreadable, invalid, or contains named-graph triples.
"""
import argparse
import csv
import logging
import os
import sys
from collections import Counter
from pathlib import Path

from pyparsing import ParseResults
from rdflib import BNode, Graph
from rdflib.plugins.sparql.algebra import translateQuery
from rdflib.plugins.sparql.parser import parseQuery
from rdflib.plugins.sparql.parserutils import CompValue

from read_rdf import load

COLUMNS = ["question", "status", "queries", "waits_for"]
NO_QUERY = ("waiting", "parked")
SHOWN = 10     # the most rows of a draft query that are printed


def must_be_none(text):
    first = text.lstrip().splitlines()[0] if text.strip() else ""
    return first.startswith("#") and "(must be none)" in first


def contains(node, names):
    """Whether the parsed query has a part with one of these names, including those nested in expressions."""
    if isinstance(node, CompValue):
        return node.name in names or any(contains(part, names) for part in node.values())
    if isinstance(node, (ParseResults, list, tuple)):
        return any(contains(part, names) for part in node)
    return False


def uses_dataset(node):
    """Find dataset clauses and GRAPH patterns."""
    return contains(node, {"DatasetClause", "GraphGraphPattern"})


def uses_service(node):
    """Find SERVICE patterns. rdflib sends them to another server, and SERVICE SILENT hides that it failed."""
    return contains(node, {"ServiceGraphPattern"})


def ask(graph, path):
    """Run one query. Return (row count, must be none, the parsed query and its result, None), or None three times and
    why it was not run."""
    try:
        text = Path(path).read_text(encoding="utf-8")
        parsed = parseQuery(text)
        if uses_dataset(parsed):
            return None, None, None, "uses GRAPH or FROM. Use a project regression harness."
        if uses_service(parsed):
            return None, None, None, ("uses SERVICE, which calls another server. Save a copy of that data "
                                      "in the project and ask it as a named graph in a project regression harness.")
        result = graph.query(translateQuery(parsed, initNs=dict(graph.namespaces())))
        n = (1 if result.askAnswer else 0) if result.type == "ASK" else len(result)
        return n, must_be_none(text), (parsed[1], result), None
    except Exception as exc:  # a missing file or a SPARQL syntax error
        return None, None, None, f"cannot run: {exc}"


def one_line(text):
    """Text on one line that prints anywhere: a line end, a control character or a lone surrogate becomes its escape."""
    return "".join(c if c.isprintable() else c.encode("unicode_escape").decode("ascii") for c in text)


def shown(terms):
    """The terms of one row as text. A blank node's own name changes from run to run, so it gets its number in the row:
    the same number twice in a row is the same node, and between rows the numbers say nothing."""
    numbers, said = {}, []
    for term in terms:
        if isinstance(term, BNode):
            said.append(f"_:{numbers.setdefault(term, len(numbers) + 1)}")
            continue
        try:
            said.append(one_line(term.n3()))
        except Exception:  # an IRI that Turtle cannot write
            said.append(one_line(f"<{term}>"))
    return said


def rows_of(query, result):
    """The rows of a draft's result as text: a SELECT's in its order when it has one, everything else sorted, because a
    graph has no order."""
    if result.type == "ASK":
        return ["true"] if result.askAnswer else []
    if result.type != "SELECT":
        return sorted(" ".join(shown(triple)) for triple in result)
    names = result.vars if "projection" in query else sorted(result.vars)     # SELECT * promises no order
    rows = []
    for row in result.bindings:     # a loop over the result itself leaves out a row in which no variable has a value
        bound = [name for name in names if row.get(name) is not None]
        rows.append(" ".join(f"?{name}={value}" for name, value in zip(bound, shown(row[name] for name in bound)))
                    or "(a row with no values)")
    return rows if "orderby" in query else sorted(rows)


def draft_lines(graph, queries_dir, name, runnable):
    """Run a draft's query and say what it did, for a person to read. Nothing here is a pass or a failure, and nothing
    that goes wrong here may stop the run."""
    before = logging.root.manager.disable
    logging.disable()     # rdflib logs an odd IRI as it is, line ends included
    try:
        path = queries_dir / name
        if name not in runnable or not path.resolve().is_relative_to(queries_dir.resolve()):
            return ["cannot run: no such query file in the query folder"]
        n, none, answer, problem = ask(graph, path)
        if problem:
            return [one_line(problem)]
        rows = rows_of(*answer)
    except Exception as exc:
        return [f"cannot run: {one_line(str(exc))}"]
    finally:
        logging.disable(before)
    said = f"{n} row(s){', expected none' if none else ''}" if n else f"no rows{', as marked' if none else ''}"
    more = [f"  and {len(rows) - SHOWN} more"] if len(rows) > SHOWN else []
    return [f"{said}; a draft counts for nothing", *("  " + row for row in rows[:SHOWN]), *more]


def check(graph, rows, queries_dir):
    """Return (failures, status counts, the drafts' lines). A failure names the question, and the query where there
    is one."""
    failures, statuses, drafts = [], Counter(), []
    seen, registered = set(), set()
    queries_dir = Path(queries_dir)
    runnable = {path.relative_to(queries_dir).as_posix() for path in queries_dir.rglob("*.rq") if path.is_file()}
    for row in rows:
        q, status = row["question"].strip(), row["status"].strip()
        kind, _, detail = status.partition(":")
        statuses[kind] += 1
        names = [n.strip() for n in (row["queries"] or "").split(";") if n.strip()]
        waits = (row["waits_for"] or "").strip()
        if q in seen:
            failures.append(f"Q{q}: listed twice")
        seen.add(q)
        if kind not in ("answerable", "partial", "drafted") + NO_QUERY:
            failures.append(f"Q{q}: unknown status {status!r}")
            continue
        if kind in ("waiting", "parked") and not detail.strip():
            failures.append(f"Q{q}: {kind} must name what it {'waits for' if kind == 'waiting' else 'was parked by'}")
        if kind in NO_QUERY and names:
            failures.append(f"Q{q}: {kind} but lists queries")
        if kind in ("answerable", "partial") and not names:
            failures.append(f"Q{q}: {kind} with no query")
        if kind == "partial" and not waits:
            failures.append(f"Q{q}: partial must name what the rest waits for")
        if kind == "answerable" and waits:
            failures.append(f"Q{q}: answerable but names something it waits for")
        if kind == "drafted":
            registered.update(names)     # as written: only the exact name of a file in the folder runs
        if kind in ("answerable", "partial"):
            registered.update(Path(os.path.normpath(name)).as_posix() for name in names)
        for name in names:
            if kind == "drafted":
                first, *rest = draft_lines(graph, queries_dir, name, runnable)
                drafts += [one_line(f"DRAFT Q{q} {name}: ") + first, *rest]
                continue
            n, none, _, problem = ask(graph, queries_dir / name)
            if problem:
                failures.append(f"Q{q} {name}: {problem}")
            elif none and n:
                failures.append(f"Q{q} {name}: {n} row(s), expected none")
            elif not none and not n:
                failures.append(f"Q{q} {name}: no rows")
    for name in sorted(runnable - registered):
        failures.append(f"{name}: runnable query missing from the question inventory")
    return failures, statuses, drafts


def main(argv):
    p = argparse.ArgumentParser(prog="run_regression.py")
    p.add_argument("--expected", required=True)
    p.add_argument("--queries", required=True)
    p.add_argument("files", nargs="+")
    try:
        args = p.parse_args(argv)
    except SystemExit:
        return 2
    try:
        with open(args.expected, newline="", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            if reader.fieldnames != COLUMNS:
                print(f"ERROR {args.expected}: columns must be {','.join(COLUMNS)}, got {reader.fieldnames}",
                      file=sys.stderr)
                return 2
            rows = list(reader)
        graph = Graph()
        for path in args.files:
            load(graph, path)
            if any(context.identifier != graph.identifier and len(context)
                   for context in graph.store.contexts()):
                print(f"ERROR {path}: contains named-graph triples. Use a project regression harness.",
                      file=sys.stderr)
                return 2
    except Exception as exc:
        print(f"ERROR cannot read input: {exc}", file=sys.stderr)
        return 2
    if not rows:
        print(f"ERROR {args.expected}: no questions", file=sys.stderr)
        return 2
    failures, s, drafts = check(graph, rows, args.queries)
    print(f"competency coverage: {len(rows)} questions; answerable {s['answerable']}, partial {s['partial']}, "
          f"waiting {s['waiting']}, parked {s['parked']}, drafted {s['drafted']} ({len(graph)} triples)")
    for line in drafts:
        print(line)
    for line in failures:
        print("FAIL", line)
    return 1 if failures else 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):   # the same bytes on every computer
        stream.reconfigure(encoding="utf-8", errors=stream.errors)
    sys.exit(main(sys.argv[1:]))
