#!/usr/bin/env python3
"""Step 11: run the competency-question queries against the released packages, and any example graph under new-module.md rule 9 (references/regression.md).

Run: uv run --no-project --with rdflib python run_regression.py --expected <expected.csv> --queries <dir> <file.ttl>...

<file.ttl>... are the released packages the questions run on (each module's Turtle; the closure, not a
working tree), plus the example graph of any module under new-module.md, rule 9. <expected.csv> has the columns question, status, queries, waits_for; one row per locked
question. queries is a ";"-separated list of file names in <dir>. Each status (regression.md, rules 10
and 11) is one of:
  answerable          every listed query must satisfy its presence or absence check; waits_for is empty
  partial             the graph part's queries must pass; waits_for names the rest
  waiting:<what>      no query yet; <what> names the step, module or decision it waits for
  parked:<decision>   parked by a recorded decision, which counts as passing; no query
  drafted             written but not yet locked. It may list queries: each one runs and its result is printed as a
                      DRAFT line with up to ten rows, so a question can be tried early. A draft neither passes nor
                      fails, whatever its query does, and counts for no coverage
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
import os
import sys
from collections import Counter
from pathlib import Path

from pyparsing import ParseResults
from rdflib import Graph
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
    """Run one query. Return (rows, must be none, None), or (None, None, why it was not run)."""
    try:
        text = Path(path).read_text(encoding="utf-8")
        parsed = parseQuery(text)
        if uses_dataset(parsed):
            return None, None, "uses GRAPH or FROM. Use a project regression harness."
        if uses_service(parsed):
            return None, None, ("uses SERVICE, which calls another server. Save a copy of that data "
                                "in the project and ask it as a named graph in a project regression harness.")
        result = graph.query(translateQuery(parsed, initNs=dict(graph.namespaces())))
        if result.type == "ASK":
            rows = ["true"] if result.askAnswer else []
        elif result.type == "SELECT":
            # bindings, because a loop over the result leaves out a row in which no variable has a value
            rows = [" ".join(f"?{name}={row[name].n3()}" for name in result.vars if row.get(name) is not None)
                    for row in result.bindings]
        else:
            rows = [" ".join(term.n3() for term in triple) for triple in result]
        if not contains(parsed, {"OrderClause"}):
            rows.sort()
        return rows, must_be_none(text), None
    except Exception as exc:  # a missing file or a SPARQL syntax error
        return None, None, f"cannot run: {exc}"


def draft_lines(name, rows, none, problem):
    """What a draft's query did, for a person to read. Nothing here is a pass or a failure."""
    if problem:
        said = problem
    elif none:
        said = f"{len(rows)} row(s), expected none" if rows else "no rows, as marked"
    else:
        said = f"{len(rows)} row(s)" if rows else "no rows"
    yield f"DRAFT {name}: {' '.join(said.split())}{'' if problem else '; a draft counts for nothing'}"
    for row in (rows or [])[:SHOWN]:
        yield "  " + (row.replace("\r", "\\r").replace("\n", "\\n") or "(a row with no values)")
    if rows and len(rows) > SHOWN:
        yield f"  and {len(rows) - SHOWN} more"


def check(graph, rows, queries_dir):
    """Return (failures, status counts, the drafts' lines). A failure names the question, and the query where there
    is one."""
    failures, statuses, drafts = [], Counter(), []
    seen, registered = set(), set()
    queries_dir = Path(queries_dir)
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
        if kind not in NO_QUERY:
            registered.update(Path(os.path.normpath(name)).as_posix() for name in names)
        for name in names:
            found, none, problem = ask(graph, queries_dir / name)
            if kind == "drafted":
                drafts += draft_lines(f"Q{q} {name}", found, none, problem)
            elif problem:
                failures.append(f"Q{q} {name}: {problem}")
            elif none and found:
                failures.append(f"Q{q} {name}: {len(found)} row(s), expected none")
            elif not none and not found:
                failures.append(f"Q{q} {name}: no rows")
    runnable = {path.relative_to(queries_dir).as_posix() for path in queries_dir.rglob("*.rq") if path.is_file()}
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
