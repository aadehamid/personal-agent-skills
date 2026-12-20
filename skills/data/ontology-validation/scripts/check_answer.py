#!/usr/bin/env python3
"""Check that a SPARQL SELECT returns exactly the expected RDF term, under a frozen answer contract.

Run: uv run --no-project --with rdflib python check_answer.py --contract <contract.toml> [--contract ...]
     [--report <report.json>] <candidate.ttl>...

The ontology skill's run_regression.py asks whether a query returns a row (presence) or none (absence). This
script asks a different question of the same candidate: is the sole binding of one variable exactly the expected
term? Keep running run_regression.py for presence and absence. Neither script replaces the other.

A contract is a TOML file with exactly these fields, all strings:
  contract      "exact-answer/1"
  question      the question's ID, as written in the question inventory
  query         the .rq file, relative to the contract file; a SELECT that projects the variable
  variable      the projected variable to compare, without "?"
  expected      one RDF term in N-Triples syntax, such as "10"^^<http://www.w3.org/2001/XMLSchema#integer>
  multiplicity  "exactly-one": the query must return one row
  comparison    "rdf-term": same lexical form, datatype and language, as rdflib reads them
  graph_scope   "default": the candidates merged into one default graph, with no named graphs
  inference     "none": the query runs on the asserted triples only
  basis         where the expected answer comes from, written before the candidate was checked

rdflib reads every term on both sides and may rewrite a lexical form as it reads it: "010"^^xsd:integer reads as
"10" and "1.0E1"^^xsd:double as "10.0", but "10.00"^^xsd:decimal keeps its trailing zeros and differs from "10.0".
A literal with no datatype is an xsd:string, and a language tag is compared in lower case.
A candidate value that rdflib marks ill-typed, such as "yes"^^xsd:boolean (which rdflib reads as false), fails as
invalid-value whatever it reads as. Every solution counts as a row, including one in which no projected variable is
bound.

Any other multiplicity, comparison, graph scope or inference mode is not evaluated: the contract is BLOCKED, never
passed. A candidate with named-graph triples, a query with GRAPH, FROM or FROM NAMED, and a query that calls a
remote endpoint with SERVICE are BLOCKED for the same reason. The check reads the candidates and writes nothing but
the report, and the report may not be, or be another name for, an input.
It parses each candidate from the bytes it hashed, hashes the file again after the queries, and fails if a candidate
changed while it ran.

Prints one line per contract (PASS, FAIL or BLOCKED, the diagnostic and the typed terms), then one line per
candidate with its SHA-256. --report writes the same results as JSON, with the remedy for each diagnostic.
Exit 0 when every contract passes, 1 when any fails, 3 when none fails but any is blocked, 2 when the arguments
are invalid, a contract, query or candidate cannot be read (a JSON-LD candidate is refused, because rdflib would
fetch its remote @context), a query cannot run, or the report cannot be written.
The report is written before anything is printed, so a report that cannot be written prints no verdict.
"""
import argparse
import hashlib
import json
import os
import platform
import re
import tempfile
import sys
import tomllib
from pathlib import Path
from typing import Optional

import rdflib
from rdflib import BNode, Graph, Literal, URIRef, Variable
from rdflib.plugins.sparql.algebra import translateQuery
from rdflib.plugins.sparql.parser import parseQuery
from rdflib.plugins.sparql.parserutils import CompValue
from rdflib.util import guess_format

CONTRACT_VERSION = "exact-answer/1"
REPORT_VERSION = "exact-answer-report/1"
FIELDS = ("contract", "question", "query", "variable", "expected", "multiplicity", "comparison", "graph_scope",
          "inference", "basis")
SUPPORTED = {"multiplicity": "exactly-one", "comparison": "rdf-term", "graph_scope": "default", "inference": "none"}
XSD_STRING = "<http://www.w3.org/2001/XMLSchema#string>"

REMEDIES = {
    "wrong-value": "The candidate returns another value. Correct the data or the model that produces it. If the "
                   "expectation is wrong, revise the contract from its basis; never copy the observed value into it.",
    "wrong-datatype": "The lexical form matches but the datatype or language differs. Type the value as the "
                      "contract requires; rdf-term comparison does not convert between datatypes.",
    "missing": "The query returned no rows. Check that the candidate holds the fact and that the query asks for it.",
    "duplicate": "The query returned the expected count of distinct values but more than one row. Find the second "
                 "path to the value; exactly-one requires one row.",
    "multiple-values": "The query returned more than one row with different values. Narrow the query to the one "
                       "answer the question asks for, or correct the extra statements in the candidate.",
    "invalid-value": "The candidate's value is not a valid value of its datatype, so rdflib reads it as something "
                     "else. Correct the value in the candidate.",
    "unbound": "The query returned at least one row with the variable unbound. Supply the value, or correct the "
               "OPTIONAL pattern that leaves it empty.",
    "candidate-changed": "A candidate file changed while the check ran. Re-run on a copy that nothing else writes.",
    "unsupported-multiplicity": "This version checks exactly one row only. The contract was not evaluated.",
    "unsupported-comparison": "This version compares RDF terms only. The contract was not evaluated.",
    "unsupported-graph-scope": "This version checks the default graph only. The contract was not evaluated.",
    "unsupported-inference": "This version runs without inference only. The contract was not evaluated.",
    "named-graph-input": "A candidate holds named-graph triples, which the default graph scope cannot account for. "
                         "The contract was not evaluated.",
    "dataset-query": "The query names a dataset (GRAPH, FROM or FROM NAMED), which the default graph scope cannot "
                     "evaluate. The contract was not evaluated.",
    "service-query": "The query calls a remote endpoint (SERVICE), which is outside the pinned candidates. The "
                     "contract was not evaluated.",
}

Term = tuple[str, str]   # (lexical form, kind): the datatype IRI, "@" and the language, or "iri"


class Invalid(Exception):
    """An argument, contract, query or candidate that cannot be read. Exit 2."""


def presence_runner():
    """The ontology skill's presence runner, which this skill keeps running beside the exact check."""
    scripts = Path(__file__).resolve().parents[2] / "ontology" / "scripts"
    if str(scripts) not in sys.path:
        sys.path.insert(0, str(scripts))
    try:
        import run_regression
    except ImportError as exc:
        raise Invalid(f"needs the ontology skill beside this one, at {scripts}: {exc}") from exc
    return run_regression


def judge(expected: Term, observed: list[Optional[Term]]) -> tuple[str, Optional[str]]:
    """The verdict for one exactly-one, rdf-term contract: ("pass", None) or ("fail", diagnostic).

    observed holds one entry per row, None where the variable is unbound. test_check_answer.judge_up_to_three
    states this function's contract for CrossHair, and JudgeProperties checks every short list.
    """
    if not observed:
        return "fail", "missing"
    if None in observed:
        return "fail", "unbound"
    if len(observed) > 1:
        return "fail", "duplicate" if all(o == observed[0] for o in observed) else "multiple-values"
    [term] = observed
    if term == expected:
        return "pass", None
    return "fail", "wrong-datatype" if term[0] == expected[0] else "wrong-value"


def term_key(term) -> Term:
    if isinstance(term, URIRef):
        return str(term), "iri"
    if isinstance(term, Literal):
        if term.language:
            return str(term), "@" + term.language.lower()
        return str(term), f"<{term.datatype}>" if term.datatype else XSD_STRING
    raise Invalid(f"cannot compare the term {term.n3()}")


def show(key: Optional[Term]) -> Optional[str]:
    """The N-Triples form of a compared term, with the datatype or language that was compared."""
    if key is None:
        return None
    lexical, kind = key
    if kind == "iri":
        return f"<{lexical}>"
    if kind == "bnode":
        return lexical
    body = lexical.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\r", "\\r")
    return f'"{body}"' + (kind if kind.startswith("@") else "^^" + kind)


def observed_key(term) -> Optional[Term]:
    if term is None:
        return None
    if isinstance(term, BNode):
        # The expected term is never a blank node, so a blank node can only fail; keep its label for the report.
        return f"_:{term}", "bnode"
    return term_key(term)


# One N-Triples term and nothing else, from the W3C N-Triples grammar: an IRI, a blank node label, or a literal
# with an optional language tag or datatype. Matching the whole text first keeps a comment or a second statement
# out of the synthetic triple that rdflib then parses.
_UCHAR = r"\\u[0-9A-Fa-f]{4}|\\U[0-9A-Fa-f]{8}"
_IRI = rf'<(?:[^\x00-\x20<>"{{}}|^`\\]|{_UCHAR})*>'
N_TRIPLES_TERM = re.compile(rf'{_IRI}|_:\S+|"(?:[^"\\\n\r]|\\[tbnrf"\'\\]|{_UCHAR})*"'
                            rf'(?:@[a-zA-Z]+(?:-[a-zA-Z0-9]+)*|\^\^{_IRI})?')


def read_expected(text):
    if "\n" in text or "\r" in text:
        raise Invalid(f"expected must be one N-Triples term on one line, got {text!r}")
    if not N_TRIPLES_TERM.fullmatch(text):
        raise Invalid(f"expected must be one N-Triples term, got {text!r}")
    graph = Graph()
    try:
        graph.parse(data=f"<urn:x-check:s> <urn:x-check:p> {text} .\n", format="nt")
    except Exception:
        raise Invalid(f"expected must be one N-Triples term, got {text!r}") from None
    terms = list(graph.objects())
    if len(terms) != 1 or len(graph) != 1:
        raise Invalid(f"expected must be one N-Triples term, got {text!r}")
    if isinstance(terms[0], BNode):
        raise Invalid("expected must not be a blank node")
    if isinstance(terms[0], Literal) and terms[0].ill_typed:
        raise Invalid(f"expected is not a valid value of its datatype: {text}")
    return terms[0]


def read_contract(path):
    """The contract's fields, its expected term and the SHA-256 of the bytes that were parsed."""
    try:
        data = Path(path).read_bytes()
        fields = tomllib.loads(data.decode("utf-8"))
    except Exception as exc:
        raise Invalid(f"cannot read contract {path}: {exc}") from None
    for key in fields:
        if key not in FIELDS:
            raise Invalid(f"{path}: unknown {key}")
    for key in FIELDS:
        if key not in fields:
            raise Invalid(f"{path}: missing {key}")
        if not isinstance(fields[key], str):
            raise Invalid(f"{path}: {key} must be a string")
    if fields["contract"] != CONTRACT_VERSION:
        raise Invalid(f"{path}: contract must be {CONTRACT_VERSION!r}, got {fields['contract']!r}")
    if not fields["basis"].strip():
        raise Invalid(f"{path}: basis must not be empty")
    try:
        expected = read_expected(fields["expected"])
    except Invalid as exc:
        raise Invalid(f"{path}: {exc}") from None
    return fields, term_key(expected), hashlib.sha256(data).hexdigest()


def uses_dataset(parsed):
    """GRAPH, FROM or FROM NAMED anywhere in the query, by the presence runner's own test."""
    return presence_runner().uses_dataset(parsed)


def uses_service(node):
    """A SERVICE call to a remote endpoint anywhere in the query, including inside expressions."""
    if isinstance(node, CompValue):
        return node.name == "ServiceGraphPattern" or any(uses_service(part) for part in node.values())
    if isinstance(node, (list, tuple)) or type(node).__name__ == "ParseResults":
        return any(uses_service(part) for part in node)
    return False


def read_query(path, variable):
    """The translated query, the reason its scope blocks it (or None), and the SHA-256 of the bytes parsed."""
    try:
        data = Path(path).read_bytes()
        parsed = parseQuery(data.decode("utf-8"))
        # Both tests read the parse tree, so they run before translateQuery, which rewrites the tree it is given.
        scope = "dataset-query" if uses_dataset(parsed) else "service-query" if uses_service(parsed) else None
        query = translateQuery(parsed)
    except Invalid:
        raise
    except Exception as exc:
        raise Invalid(f"cannot read query {path}: {exc}") from None
    if query.algebra.name != "SelectQuery":
        raise Invalid(f"{path} must be a SELECT query")
    if variable not in {str(v) for v in query.algebra.get("PV", [])}:
        raise Invalid(f"{path} does not project ?{variable}")
    return query, scope, hashlib.sha256(data).hexdigest()


def select_bindings(graph, query, variable):
    """The variable's binding in each solution, None where it is unbound.

    Iterating an rdflib result skips a solution in which no projected variable is bound, so a query that projects
    only the compared variable would hide an unbound row beside a bound one. Result.bindings keeps every solution.
    """
    return [solution.get(Variable(variable)) for solution in graph.query(query).bindings]


def sha256(path):
    try:
        with open(path, "rb") as f:
            return hashlib.file_digest(f, "sha256").hexdigest()
    except OSError as exc:
        raise Invalid(f"cannot read candidate {path}: {exc}") from None


def load(paths):
    """The merged default graph, whether any file held named-graph triples, and each file's SHA-256.

    Each file is read once, and the graph is parsed from the bytes that were hashed, so the verdict comes from
    exactly the content the hash names. The format and base IRI are the ones rdflib picks when given the path.
    """
    graph, hashes = Graph(), {}
    for path in paths:
        try:
            data = Path(path).read_bytes()
        except OSError as exc:
            raise Invalid(f"cannot read candidate {path}: {exc}") from None
        hashes[path] = hashlib.sha256(data).hexdigest()
        rdf_format = guess_format(str(path)) or "turtle"
        if rdf_format == "json-ld":   # rdflib fetches a remote @context while parsing: content outside the hash
            raise Invalid(f"cannot read candidate {path}: JSON-LD is not accepted; convert it to Turtle or N-Triples")
        try:
            graph.parse(data=data, format=rdf_format, publicID=Path(path).absolute().as_uri())
        except Exception as exc:
            raise Invalid(f"cannot read candidate {path}: {exc}") from None
    return graph, any(c.identifier != graph.identifier and len(c) for c in graph.store.contexts()), hashes


def evaluate(contract_path, fields, expected, contract_sha256, graph, named):
    query_path = Path(contract_path).parent / fields["query"]
    query, scope, query_sha256 = read_query(query_path, fields["variable"])
    result = {key: fields[key] for key in FIELDS}
    result.update(contract_file=str(contract_path), contract_sha256=contract_sha256, query=str(query_path),
                  query_sha256=query_sha256, expected=show(expected), observed=None)
    blocked = next((f"unsupported-{key.replace('_', '-')}" for key, value in SUPPORTED.items()
                    if fields[key] != value), None)
    blocked = blocked or ("named-graph-input" if named else None) or scope
    if blocked:
        result.update(status="blocked", diagnostic=blocked)
        return result
    try:
        bindings = select_bindings(graph, query, fields["variable"])
    except Exception as exc:
        raise Invalid(f"cannot run query {query_path}: {exc}") from None
    observed = [observed_key(t) for t in bindings]
    if any(isinstance(t, Literal) and t.ill_typed for t in bindings):
        status, diagnostic = "fail", "invalid-value"   # rdflib has already rewritten the value it could not read
    else:
        status, diagnostic = judge(expected, observed)
    result.update(status=status, diagnostic=diagnostic, observed=[show(o) for o in observed])
    return result


def line(result):
    q, var = result["question"], result["variable"]
    if result["status"] == "pass":
        return f"PASS {q} ?{var}: exactly {result['expected']}"
    if result["status"] == "blocked":
        return f"BLOCKED {q} {result['diagnostic']}: not evaluated; no verdict. {REMEDIES[result['diagnostic']]}"
    if result["observed"] is None:
        observed = "not evaluated"
    else:
        observed = ", ".join(o or "unbound" for o in result["observed"]) or "no rows"
    return f"FAIL {q} ?{var} {result['diagnostic']}: expected {result['expected']}, observed {observed}"


def check_report_path(report, inputs):
    """Refuse a report that is, or is another name for, an input, or that cannot be written where it is named."""
    if not report:
        raise Invalid("report path is empty")
    try:
        refuse_report_path(Path(report), inputs)
    except (OSError, ValueError) as exc:
        raise Invalid(f"cannot use report path {report}: {exc}") from None


def refuse_report_path(path, inputs):
    report = str(path)
    if path.resolve() in inputs:
        raise Invalid(f"report would overwrite an input: {report}")
    if path.exists():
        for name in inputs:
            try:
                same = path.samefile(name)   # a hard link or a case or Unicode variant of an input's name
            except OSError:
                same = False
            if same:
                raise Invalid(f"report would overwrite an input: {report}")
        if path.is_dir():
            raise Invalid(f"report is a folder: {report}")
    elif not path.parent.is_dir():
        raise Invalid(f"report folder does not exist: {path.parent}")


def refuse_repeated_candidates(files):
    """Each candidate once: a file read twice could change between the reads while one hash hides it."""
    for i, first in enumerate(files):
        for second in files[i + 1:]:
            try:
                same = Path(first).resolve() == Path(second).resolve() or os.path.samefile(first, second)
            except (OSError, ValueError):
                same = False
            if same:
                raise Invalid(f"candidate named twice: {first} and {second}")


def write_report(report, inputs, text):
    """Check the report path again, then write a temporary file beside it and rename it into place.

    The rename replaces the report's own directory entry, so a link to an input that appeared at the report path
    while the check ran is replaced, not written through.
    """
    check_report_path(report, inputs)
    path = Path(report)
    handle = tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, prefix=f".{path.name}.",
                                         delete=False)
    try:
        with handle:
            handle.write(text)
        os.replace(handle.name, path)
    except BaseException:
        Path(handle.name).unlink(missing_ok=True)
        raise


def main(argv):
    p = argparse.ArgumentParser(prog="check_answer.py", exit_on_error=False)
    p.add_argument("--contract", action="append", required=True)
    p.add_argument("--report")
    p.add_argument("files", nargs="+")
    try:
        try:
            args = p.parse_args(argv)
        except (argparse.ArgumentError, SystemExit) as exc:
            raise Invalid(f"usage: {p.format_usage().strip()}") from exc
        refuse_repeated_candidates(args.files)
        contracts = [(path, *read_contract(path)) for path in args.contract]
        inputs = {Path(f).resolve() for f in args.files} | {Path(c).resolve() for c in args.contract}
        inputs |= {(Path(c).parent / fields["query"]).resolve() for c, fields, *_ in contracts}
        if args.report is not None:
            check_report_path(args.report, inputs)
        graph, named, before = load(args.files)
        results = [evaluate(*contract, graph, named) for contract in contracts]
        after = {f: sha256(f) for f in args.files}
    except Invalid as exc:
        return error(exc)
    candidates = [{"path": f, "sha256_before": before[f], "sha256_after": after[f]} for f in args.files]
    changed = before != after
    tools = {"check_answer": CONTRACT_VERSION, "python": platform.python_version(), "rdflib": rdflib.__version__}
    for result in results:
        if changed:
            result.update(status="fail", diagnostic="candidate-changed")
        result.update(remedy=REMEDIES.get(result["diagnostic"]), candidates=candidates, tools=tools)
    statuses = {r["status"] for r in results}
    code = 1 if "fail" in statuses else 3 if "blocked" in statuses else 0
    if args.report is not None:
        try:
            write_report(args.report, inputs, json.dumps({"report": REPORT_VERSION, "exit": code, "results": results},
                                                         indent=2) + "\n")
        except Invalid as exc:
            return error(exc)
        except OSError as exc:
            return error(f"cannot write report {args.report}: {exc}")
    for result in results:
        print(line(result))
    for c in candidates:
        state = "unchanged" if c["sha256_before"] == c["sha256_after"] else f"CHANGED to {c['sha256_after']}"
        print(f"candidate {c['path']} sha256 {c['sha256_before']} {state}")
    return code


def error(message):
    print(f"ERROR {message}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
