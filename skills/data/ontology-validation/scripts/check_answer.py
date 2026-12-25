#!/usr/bin/env python3
"""Check that a SPARQL SELECT returns exactly the expected answer, under a frozen answer contract.

Run: uv run --no-project --python=">=3.11" --with rdflib python check_answer.py --contract <contract.toml> [--contract ...]
     [--report <report.json>] <candidate.ttl>...

The ontology skill's run_regression.py asks whether a query returns a row (presence) or none (absence). This
script asks a different question of the same candidate: are the bindings exactly the expected terms? Keep running
run_regression.py for presence and absence. Neither script replaces the other.

There are two kinds of contract, told apart by their contract field. An exact-answer contract checks one term in one
row; an answer-set contract checks every row of a typed answer set. Both kinds can run together in one call.

An exact-answer contract is a TOML file with exactly these fields, all strings:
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
remote endpoint with SERVICE are BLOCKED for the same reason.

An answer-set contract has these fields; tolerance, units and graphs are optional:
  contract      "answer-set/1"
  question, query, basis  as above
  variables     the projected variables to compare, in column order: an array of names without "?"
  expected      the expected rows: an array of arrays, one N-Triples term per variable; [] expects no rows
  multiplicity  "multiset": each expected row pairs with exactly one observed row, and no observed row is left over
  order         "any": rows may come in any order; "as-listed": row n must pair with expected row n, and the query
                must have ORDER BY, because SPARQL gives no order without one. The ORDER BY must give every row its
                own place: rows that tie come in an order the check cannot rely on, and it cannot detect the tie.
  comparison    "rdf-term", as above, except for a variable with a tolerance
  tolerance     a table from a variable to an absolute tolerance, written as a decimal such as "0.005". That
                variable's terms must have the same datatype, and their values differ by at most the tolerance,
                computed exactly from the lexical forms as rdflib reads them. Its expected terms must be numeric.
                A value that is not finite matches only the same value (NaN, or an infinity of the same sign).
  units         a table from a value variable to the variable holding its unit; two values may share one unit, and
                a unit has no unit of its own. Units compare as RDF terms, and each is checked just before the value
                it qualifies, so a wrong unit is reported as wrong-unit instead of as a wrong value.
  graph_scope   "default", as above, or "named": the candidates are read as a dataset (TriG or N-Quads), each IRI in
                graphs must name a named graph that holds at least one triple, and the query reads a dataset of those
                graphs only, with an empty default graph, so it must reach them with GRAPH
  graphs        the named graphs the answer depends on, as absolute N-Triples IRIs; only with "named"
  inference     "none", as above
The first difference is reported with its expected and observed rows, the variable and the policy that failed.
Rows pair by a maximum matching, so a tolerance cannot make the verdict depend on the order rows arrive in. An
unknown multiplicity, order, comparison, graph scope or inference mode is BLOCKED, and so are FROM, FROM NAMED and
SERVICE in any scope, and GRAPH or named-graph triples in the default scope. A candidate that names a graph
urn:x-rdflib:default, in any spelling, is refused, because rdflib would merge that graph into the default graph.

The check reads the candidates and writes nothing but the report, and the report may not be, or be another name
for, an input.
It parses each candidate from the bytes it hashed, hashes the file again after the queries, and fails if a candidate
changed while it ran.

Prints one line per contract (PASS, FAIL or BLOCKED, the diagnostic and the typed terms), then one line per
candidate with its SHA-256. --report writes the same results as JSON, with the remedy for each diagnostic and each
candidate's path, format, base IRI and digests before and after the run; an answer-set result also holds every
observed row and, when it fails, the mismatch. parse_report reads such a report back and refuses anything else.
Exit 0 when every contract passes, 1 when any fails, 3 when none fails but any is blocked, 2 when the arguments
are invalid, a contract, query or candidate cannot be read (a JSON-LD candidate is refused, because rdflib would
fetch its remote @context), a query cannot run, or the report cannot be written.
The report is written before anything is printed, so a report that cannot be written prints no verdict.
"""
import argparse
import hashlib
import json
import logging
import os
import platform
import re
import tempfile
import sys
import tomllib
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path
from typing import Optional

import rdflib
from rdflib import BNode, ConjunctiveGraph, Dataset, Graph, Literal, URIRef, Variable
from rdflib.graph import DATASET_DEFAULT_GRAPH_ID
from rdflib.plugins.sparql.algebra import translateQuery
from rdflib.plugins.sparql.parser import parseQuery
from rdflib.plugins.sparql.parserutils import CompValue
from rdflib.util import guess_format

from answer_set import cell_diagnostic, judge_set

CONTRACT_VERSION = "exact-answer/1"
SET_VERSION = "answer-set/1"
REPORT_VERSION = "exact-answer-report/1"
FIELDS = ("contract", "question", "query", "variable", "expected", "multiplicity", "comparison", "graph_scope",
          "inference", "basis")
SUPPORTED = {"multiplicity": "exactly-one", "comparison": "rdf-term", "graph_scope": "default", "inference": "none"}
SET_FIELDS = ("contract", "question", "query", "variables", "expected", "multiplicity", "order", "comparison",
              "graph_scope", "inference", "basis")
SET_OPTIONAL = ("tolerance", "units", "graphs")
SET_SUPPORTED = {"multiplicity": ("multiset",), "order": ("any", "as-listed"), "comparison": ("rdf-term",),
                 "graph_scope": ("default", "named"), "inference": ("none",)}
XSD = "http://www.w3.org/2001/XMLSchema#"
XSD_STRING = f"<{XSD}string>"
NUMERIC = {f"<{XSD}{name}>" for name in (
    "integer", "decimal", "double", "float", "long", "int", "short", "byte", "nonNegativeInteger",
    "positiveInteger", "nonPositiveInteger", "negativeInteger", "unsignedLong", "unsignedInt", "unsignedShort",
    "unsignedByte")}
ABSOLUTE_IRI = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*:")   # a scheme: a relative name would resolve per file
VARIABLE_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
DECIMAL_LEXICAL = re.compile(r"\+?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)")   # xsd:decimal, not negative, no exponent
MULTISET_POLICY = "multiset: each expected row pairs with one observed row"

REMEDIES = {
    "wrong-value": "The candidate returns another value. Correct the data or the model that produces it. If the "
                   "expectation is wrong, revise the contract from its basis; never copy the observed value into it.",
    "wrong-datatype": "The lexical form matches but the datatype or language differs. Type the value as the "
                      "contract requires; rdf-term comparison does not convert between datatypes.",
    "missing": "The query returned no rows. Check that the candidate holds the fact and that the query asks for it.",
    "duplicate": "The query returned an answer in more rows than the contract expects it. Find the extra path to it, "
                 "or correct the extra statements in the candidate.",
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
    "wrong-unit": "A value carries another unit than the contract expects. Correct the unit in the candidate, or "
                  "convert the value; this check never converts between units.",
    "outside-tolerance": "A value has the expected datatype but differs by more than the declared tolerance. Correct "
                         "the value; revise the tolerance only from the contract's basis.",
    "missing-row": "An expected row has no observed row. Check that the candidate holds that answer and that the "
                   "query reaches it.",
    "unexpected-row": "The query returned a row the contract does not expect. Narrow the query or correct the extra "
                      "statements in the candidate.",
    "wrong-order": "Every row pairs, but not in the listed order. Correct the query's ORDER BY, or set order to "
                   "'any' if the basis does not fix an order.",
    "missing-graph": "A named graph the answer depends on is missing or empty, even if the rows still match. Restore "
                     "the graph in the candidate.",
    "unsupported-order": "This version checks the orders 'any' and 'as-listed' only. The contract was not "
                         "evaluated.",
}
SET_REMEDIES = {   # diagnostics both kinds of contract use, whose remedy differs for an answer set
    "wrong-datatype": "The datatype or language differs from the expected term's. A tolerance compares values only "
                      "within one datatype. Type the value as the contract requires; the check never converts.",
    "dataset-query": "The query uses FROM or FROM NAMED, which rdflib would load from outside the candidates, or GRAPH "
                     "in the default graph scope, which reads only the default graph. The contract was not evaluated.",
    "unsupported-multiplicity": "This version checks a multiset of rows only. The contract was not evaluated.",
    "unsupported-graph-scope": "This version checks the default graph or listed named graphs only. The contract "
                               "was not evaluated.",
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
    """The contract's fields, its expectation and the SHA-256 of the bytes that were parsed.

    The expectation is the expected term for an exact-answer contract and a SetSpec for an answer-set contract.
    """
    try:
        data = Path(path).read_bytes()
        fields = tomllib.loads(data.decode("utf-8"))
    except Exception as exc:
        raise Invalid(f"cannot read contract {path}: {exc}") from None
    if fields.get("contract") == SET_VERSION:
        return fields, read_set_spec(path, fields), hashlib.sha256(data).hexdigest()
    for key in fields:
        if key not in FIELDS:
            raise Invalid(f"{path}: unknown {key}")
    for key in FIELDS:
        if key not in fields:
            raise Invalid(f"{path}: missing {key}")
        if not isinstance(fields[key], str):
            raise Invalid(f"{path}: {key} must be a string")
    if fields["contract"] != CONTRACT_VERSION:
        raise Invalid(f"{path}: contract must be {CONTRACT_VERSION!r} or {SET_VERSION!r}, got {fields['contract']!r}")
    if not fields["basis"].strip():
        raise Invalid(f"{path}: basis must not be empty")
    try:
        expected = read_expected(fields["expected"])
    except Invalid as exc:
        raise Invalid(f"{path}: {exc}") from None
    return fields, term_key(expected), hashlib.sha256(data).hexdigest()


@dataclass
class SetSpec:
    """An answer-set contract's expectation, read and checked."""
    expected: list           # rows of compared terms, one per variable
    tolerances: dict         # variable -> the tolerance, exactly
    tolerance_text: dict     # variable -> the tolerance as the contract writes it
    units: dict              # value variable -> unit variable
    graphs: list             # required named graphs, as IRIs


def string_table(path, fields, key):
    table = fields.get(key, {})
    if not isinstance(table, dict) or not all(isinstance(v, str) for v in table.values()):
        raise Invalid(f"{path}: {key} must be a table of strings")
    return table


def read_set_spec(path, fields):
    for key in fields:
        if key not in SET_FIELDS + SET_OPTIONAL:
            raise Invalid(f"{path}: unknown {key}")
    for key in SET_FIELDS:
        if key not in fields:
            raise Invalid(f"{path}: missing {key}")
        if key not in ("variables", "expected") and not isinstance(fields[key], str):
            raise Invalid(f"{path}: {key} must be a string")
    if not fields["basis"].strip():
        raise Invalid(f"{path}: basis must not be empty")
    variables = fields["variables"]
    if (not isinstance(variables, list) or not variables   # every name a string before they are put in a set
            or not all(isinstance(v, str) and VARIABLE_NAME.fullmatch(v) for v in variables)
            or len(set(variables)) != len(variables)):
        raise Invalid(f"{path}: variables must be a non-empty array of distinct variable names, without '?'")
    rows = fields["expected"]
    if not isinstance(rows, list) or not all(isinstance(row, list) for row in rows):
        raise Invalid(f"{path}: expected must be an array of rows, each an array of N-Triples terms")
    expected = []
    for n, row in enumerate(rows, 1):
        if len(row) != len(variables):
            raise Invalid(f"{path}: expected row {n} has {len(row)} terms, variables has {len(variables)}")
        if not all(isinstance(t, str) for t in row):
            raise Invalid(f"{path}: expected row {n}: every term must be a string in N-Triples form")
        try:
            expected.append([term_key(read_expected(t)) for t in row])
        except Invalid as exc:
            raise Invalid(f"{path}: expected row {n}: {exc}") from None
    units = string_table(path, fields, "units")
    for value, unit in units.items():
        for name in (value, unit):
            if name not in variables:
                raise Invalid(f"{path}: units names {name}, which is not in variables")
        if value == unit:
            raise Invalid(f"{path}: units maps {value} to itself")
        if unit in units:
            raise Invalid(f"{path}: units maps {value} to {unit}, which has a unit of its own")
    tolerances, tolerance_text = {}, {}
    for name, text in string_table(path, fields, "tolerance").items():
        if name not in variables:
            raise Invalid(f"{path}: tolerance names {name}, which is not in variables")
        if name in units.values():
            raise Invalid(f"{path}: tolerance for {name}: {name} holds a unit, and units compare as RDF terms")
        if not DECIMAL_LEXICAL.fullmatch(text):
            raise Invalid(f"{path}: tolerance for {name} must be a non-negative decimal such as '0.005', got {text!r}")
        column = variables.index(name)
        for n, row in enumerate(expected, 1):
            if row[column][1] not in NUMERIC:
                raise Invalid(f"{path}: tolerance for {name} needs numeric expected terms; row {n} has "
                              f"{show(row[column])}")
        tolerances[name], tolerance_text[name] = Fraction(text), text
    graphs = fields.get("graphs", [])
    if not isinstance(graphs, list) or not all(isinstance(g, str) for g in graphs):
        raise Invalid(f"{path}: graphs must be an array of N-Triples IRIs")
    if fields["graph_scope"] == "named" and not graphs:
        raise Invalid(f"{path}: graph_scope 'named' needs graphs: the named graphs the answer depends on")
    if fields["graph_scope"] == "default" and graphs:
        raise Invalid(f"{path}: graphs is for graph_scope 'named' only")
    try:
        iris = [read_expected(g) for g in graphs]
    except Invalid:
        iris = None
    if iris is None or not all(isinstance(g, URIRef) and ABSOLUTE_IRI.match(g) for g in iris):
        raise Invalid(f"{path}: graphs must be absolute IRIs in N-Triples form, such as '<https://id.example.org/graph>'")
    if str(DATASET_DEFAULT_GRAPH_ID) in {str(g) for g in iris}:   # a URIRef never equals a plain string
        raise Invalid(f"{path}: graphs may not name {DATASET_DEFAULT_GRAPH_ID}, rdflib's own name for the default graph")
    return SetSpec(expected, tolerances, tolerance_text, units, [str(g) for g in iris])


def uses_dataset(parsed):
    """GRAPH, FROM or FROM NAMED anywhere in the query, by the presence runner's own test."""
    return presence_runner().uses_dataset(parsed)


def contains(node, names):
    """A parse-tree part with one of these names anywhere in the query, including inside expressions."""
    if isinstance(node, CompValue):
        return node.name in names or any(contains(part, names) for part in node.values())
    if isinstance(node, (list, tuple)) or type(node).__name__ == "ParseResults":
        return any(contains(part, names) for part in node)
    return False


def uses_service(node):
    """A SERVICE call to a remote endpoint anywhere in the query."""
    return contains(node, {"ServiceGraphPattern"})


def read_query(path, variables):
    """The translated query, what its parse tree uses, and the SHA-256 of the bytes parsed.

    The uses are dataset (GRAPH, FROM or FROM NAMED, by the presence runner's test), from (FROM or FROM NAMED),
    service (SERVICE), ordered (a top-level ORDER BY) and star (SELECT *, whose variables have no order).
    """
    try:
        data = Path(path).read_bytes()
        parsed = parseQuery(data.decode("utf-8"))
        # The tests read the parse tree, so they run before translateQuery, which rewrites the tree it is given.
        uses = {"dataset": uses_dataset(parsed), "from": contains(parsed, {"DatasetClause"}),
                # CompValue.get returns the key's own name for a missing key, so test membership instead.
                "service": uses_service(parsed), "ordered": "orderby" in parsed[1],
                "star": "projection" not in parsed[1]}
        query = translateQuery(parsed)
    except Invalid:
        raise
    except Exception as exc:
        raise Invalid(f"cannot read query {path}: {exc}") from None
    if query.algebra.name != "SelectQuery":
        raise Invalid(f"{path} must be a SELECT query")
    projected = {str(v) for v in query.algebra.get("PV", [])}
    for variable in variables:
        if variable not in projected:
            raise Invalid(f"{path} does not project ?{variable}")
    query.text = data.decode("utf-8")   # what a caller of evaluate sends when it asks a store instead of rdflib
    return query, uses, hashlib.sha256(data).hexdigest()


def select_rows(graph, query, variables):
    """Each solution's bindings of the variables, None where one is unbound.

    Iterating an rdflib result skips a solution in which no projected variable is bound, so a query that projects
    only the compared variables would hide an unbound row beside a bound one. Result.bindings keeps every solution.
    """
    return [[solution.get(Variable(v)) for v in variables] for solution in graph.query(query).bindings]


def select_bindings(graph, query, variable):
    """The one variable's binding in each solution, None where it is unbound: an exact-answer contract's rows."""
    return [row[0] for row in select_rows(graph, query, [variable])]


def sha256(path):
    try:
        with open(path, "rb") as f:
            return hashlib.file_digest(f, "sha256").hexdigest()
    except (OSError, ValueError) as exc:
        raise Invalid(f"cannot read candidate {path}: {exc}") from None


def parse_context(path):
    """How a candidate is read: the RDF format its name selects and the base IRI its absolute path gives, which
    resolves its relative IRIs. The same bytes read in another context can hold other triples."""
    return guess_format(str(path)) or "turtle", Path(path).absolute().as_uri()


def load(paths):
    """The candidates as one dataset, whether any file held named-graph triples, and each file's SHA-256.

    Triples outside any named graph go to the dataset's default graph, which a query reads unless it uses GRAPH.
    Each file is read once, and the dataset is parsed from the bytes that were hashed, so the verdict comes from
    exactly the content the hash names. The format and base IRI are the ones rdflib picks when given the path.
    """
    graph, hashes = Dataset(), {}
    for path in paths:
        try:
            data = Path(path).read_bytes()
        except (OSError, ValueError) as exc:
            raise Invalid(f"cannot read candidate {path}: {exc}") from None
        hashes[path] = hashlib.sha256(data).hexdigest()
        rdf_format, base = parse_context(path)
        if rdf_format == "json-ld":   # rdflib fetches a remote @context while parsing: content outside the hash
            raise Invalid(f"cannot read candidate {path}: JSON-LD is not accepted; convert it to Turtle or N-Triples")
        try:
            graph.parse(data=data, format=rdf_format, publicID=base)
            reserved = names_reserved_graph(data, rdf_format, base)
        except Exception as exc:
            raise Invalid(f"cannot read candidate {path}: {exc}") from None
        if reserved:
            raise Invalid(f"cannot read candidate {path}: it names a graph {DATASET_DEFAULT_GRAPH_ID}, rdflib's own "
                          "name for the default graph, which rdflib would merge into the default graph")
    named = any(g.identifier != DATASET_DEFAULT_GRAPH_ID and len(g) for g in graph.graphs())
    return graph, named, hashes


def names_reserved_graph(data, rdf_format, base):
    """Whether the parsed candidate names a graph urn:x-rdflib:default, in any spelling: a prefix, an escape.

    A Dataset merges such a graph into its default graph, where nothing can tell it apart, so the bytes are parsed
    again into a graph whose default context is a blank node, where the name stays a named graph.
    """
    probe = ConjunctiveGraph(identifier=BNode())
    probe.parse(data=data, format=rdf_format, publicID=base)
    return any(c.identifier == DATASET_DEFAULT_GRAPH_ID and len(c) for c in probe.contexts())


def named_graphs(dataset):
    """The dataset's named graphs that hold at least one triple, by IRI. A blank-node graph name is never listed."""
    return {str(g.identifier): g for g in dataset.graphs()
            if isinstance(g.identifier, URIRef) and g.identifier != DATASET_DEFAULT_GRAPH_ID and len(g)}


def listed_graphs(present, iris):
    """A dataset holding only the listed named graphs and an empty default graph: what a named-scope query reads."""
    scoped = Dataset()
    for iri in iris:
        target = scoped.graph(URIRef(iri))
        for triple in present[iri]:
            target.add(triple)
    return scoped


def written_fields(fields, expectation):
    """The fields every result copies from its contract, as this script writes them: the contract's own fields
    with the expected answer in the form the report shows. evaluate and evaluate_set start each result from
    these, then name the query by its path; recorded_problem reads a report back against them."""
    if fields["contract"] == SET_VERSION:
        return {**fields, "expected": [[show(t) for t in row] for row in expectation.expected]}
    return {**{key: fields[key] for key in FIELDS}, "expected": show(expectation)}


def evaluate(contract_path, fields, expected, contract_sha256, graph, named, ask=None):
    """The result of one contract. ask(graph, query, variables) gives the rows in place of rdflib, as select_rows does;
    the rdf-store skill's deliver.py passes one that sends query.text to a store."""
    if fields["contract"] == SET_VERSION:
        return evaluate_set(contract_path, fields, expected, contract_sha256, graph, named, ask)
    query_path = Path(contract_path).parent / fields["query"]
    query, uses, query_sha256 = read_query(query_path, [fields["variable"]])
    scope = "dataset-query" if uses["dataset"] else "service-query" if uses["service"] else None
    result = written_fields(fields, expected)
    result.update(contract_file=Path(contract_path).as_posix(), contract_sha256=contract_sha256, query=query_path.as_posix(),
                  query_sha256=query_sha256, observed=None)
    blocked = next((f"unsupported-{key.replace('_', '-')}" for key, value in SUPPORTED.items()
                    if fields[key] != value), None)
    blocked = blocked or ("named-graph-input" if named else None) or scope
    if blocked:
        result.update(status="blocked", diagnostic=blocked)
        return result
    try:
        bindings = (select_bindings(graph, query, fields["variable"]) if ask is None
                    else [row[0] for row in ask(graph, query, [fields["variable"]])])
    except Exception as exc:
        raise Invalid(f"cannot run query {query_path}: {exc}") from None
    observed = [observed_key(t) for t in bindings]
    if any(isinstance(t, Literal) and t.ill_typed for t in bindings):
        status, diagnostic = "fail", "invalid-value"   # rdflib has already rewritten the value it could not read
    else:
        status, diagnostic = judge(expected, observed)
    result.update(status=status, diagnostic=diagnostic, observed=[show(o) for o in observed])
    return result


def evaluate_set(contract_path, fields, spec, contract_sha256, dataset, named, ask=None):
    variables = fields["variables"]
    query_path = Path(contract_path).parent / fields["query"]
    query, uses, query_sha256 = read_query(query_path, variables)
    if fields["order"] == "as-listed" and not uses["ordered"]:
        raise Invalid(f"{query_path}: order 'as-listed' needs a query with ORDER BY; without one SPARQL gives no order")
    result = written_fields(fields, spec)
    result.update(contract_file=Path(contract_path).as_posix(), contract_sha256=contract_sha256, query=query_path.as_posix(),
                  query_sha256=query_sha256, observed=None, mismatch=None)
    blocked = set_blocked_reason(fields, uses, named)
    if blocked:
        result.update(status="blocked", diagnostic=blocked)
        return result
    present = named_graphs(dataset) if spec.graphs else {}
    lost_graph = next((g for g in spec.graphs if g not in present), None)
    if fields["graph_scope"] == "named":
        dataset = listed_graphs(present, [g for g in spec.graphs if g in present])
    try:
        rows = (ask or select_rows)(dataset, query, variables)
    except Exception as exc:
        raise Invalid(f"cannot run query {query_path}: {exc}") from None
    observed = [[observed_key(t) for t in row] for row in rows]
    result["observed"] = [[show(cell) for cell in row] for row in observed]
    if lost_graph is not None:
        result.update(status="fail", diagnostic="missing-graph",
                      mismatch={"graph": f"<{lost_graph}>", "policy": "each listed named graph holds triples"})
        return result
    ill_typed = next(((j, c) for j, row in enumerate(rows) for c, t in enumerate(row)
                      if isinstance(t, Literal) and t.ill_typed), None)
    if ill_typed is not None:
        status, diagnostic, detail = "fail", "invalid-value", {"observed_row": ill_typed[0], "column": ill_typed[1]}
    else:
        status, diagnostic, detail = judge_set(spec.expected, observed, set_cells(spec, variables),
                                               fields["order"] == "as-listed")
    result.update(status=status, diagnostic=diagnostic)
    if status == "fail":
        result["mismatch"] = mismatch(detail, spec.expected, observed, variables,
                                      set_policy(diagnostic, detail.get("column"), spec, variables))
    return result


def set_blocked_reason(fields, uses, named):
    """Why an answer-set contract cannot be evaluated, or None."""
    for key, allowed in SET_SUPPORTED.items():
        if fields[key] not in allowed:
            return f"unsupported-{key.replace('_', '-')}"
    if fields["graph_scope"] == "default" and named:
        return "named-graph-input"
    if uses["from"] or (fields["graph_scope"] == "default" and uses["dataset"]):
        return "dataset-query"
    if uses["service"]:
        return "service-query"
    return None


def values_of(spec):
    """Each unit variable and the value variables it qualifies, in contract order."""
    values = {}
    for value, unit in spec.units.items():
        values.setdefault(unit, []).append(value)
    return values


def set_cells(spec, variables):
    """The cells function judge_set calls: each column's diagnostic, in column order, except that a value's unit is
    checked just before the value, so a wrong unit is reported instead of the value it makes meaningless."""
    unit_of = values_of(spec)
    checked = []
    for c, name in enumerate(variables):
        unit = spec.units.get(name)
        for column in ([variables.index(unit)] if unit else []) + [c]:
            if column not in checked:
                checked.append(column)

    def cells(expected_row, observed_row):
        return [(c, cell_diagnostic(expected_row[c], observed_row[c], spec.tolerances.get(variables[c]),
                                    variables[c] in unit_of)) for c in checked]
    return cells


def set_policy(diagnostic, column, spec, variables):
    """The rule a failing answer-set verdict broke, as the report and the printed line state it."""
    if diagnostic == "invalid-value":
        return "values valid for their datatype"
    if diagnostic == "unbound":
        return "every compared variable bound"
    if diagnostic == "wrong-order":
        return "order as-listed: observed row n pairs with expected row n"
    if column is None:
        return MULTISET_POLICY
    name = variables[column]
    unit_of = values_of(spec)
    if name in unit_of:
        return "unit of " + ", ".join(f"?{value}" for value in unit_of[name]) + ", rdf-term"
    if name in spec.tolerances:
        return f"same datatype, within {spec.tolerance_text[name]}"
    return "rdf-term"


def mismatch(detail, expected, observed, variables, policy):
    """The rows (counted from 1), the variable and the terms a failing answer-set verdict is about."""
    i, j, column = detail.get("expected_row"), detail.get("observed_row"), detail.get("column")

    def pick(rows, index):
        if index is None:
            return None
        return show(rows[index][column]) if column is not None else [show(cell) for cell in rows[index]]
    return {"expected_row": None if i is None else i + 1, "observed_row": None if j is None else j + 1,
            "variable": None if column is None else variables[column], "expected": pick(expected, i),
            "observed": pick(observed, j), "policy": policy}


def set_line(result):
    q, m = result["question"], result["mismatch"]
    if result["status"] == "pass":
        return f"PASS {q}: {len(result['expected'])} rows match ({result['order']} order, multiset)"
    if result["diagnostic"] == "candidate-changed":
        return f"FAIL {q} candidate-changed: a candidate changed while the check ran; no verdict on its content"
    if "graph" in m:
        return f"FAIL {q} missing-graph: named graph {m['graph']} is missing or empty (policy: {m['policy']})"
    variable = f" ?{m['variable']}" if m["variable"] else ""

    def side(name, row, term):
        if row is None:
            return f"no {name} row"
        if isinstance(term, list):
            term = "(" + ", ".join(t or "unbound" for t in term) + ")"
        return f"{name} row {row}{variable} {term or 'unbound'}"
    return (f"FAIL {q} {result['diagnostic']}: {side('expected', m['expected_row'], m['expected'])}; "
            f"{side('observed', m['observed_row'], m['observed'])} (policy: {m['policy']})")


def remedy(result):
    diagnostic = result["diagnostic"]
    if result["contract"] == SET_VERSION and diagnostic in SET_REMEDIES:
        return SET_REMEDIES[diagnostic]
    return REMEDIES.get(diagnostic)


def line(result):
    if result["contract"] == SET_VERSION and result["status"] != "blocked":
        return set_line(result)
    if result["status"] == "blocked":
        return f"BLOCKED {result['question']} {result['diagnostic']}: not evaluated; no verdict. {remedy(result)}"
    q, var = result["question"], result["variable"]
    if result["status"] == "pass":
        return f"PASS {q} ?{var}: exactly {result['expected']}"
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
    except (OSError, ValueError, RuntimeError) as exc:   # RuntimeError: a symbolic link loop
        raise Invalid(f"cannot use report path {report}: {exc}") from None


def refuse_report_path(path, inputs):
    report = str(path)
    if path.is_symlink() and not path.exists():
        # A loop or a link to nothing. Python 3.13 and later resolve a loop without raising, so test it directly.
        raise Invalid(f"report is a symbolic link that leads nowhere (a loop or a missing target): {report}")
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
            except (OSError, ValueError, RuntimeError):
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
    handle = tempfile.NamedTemporaryFile("w", encoding="utf-8", newline="\n", dir=path.parent,
                                         prefix=f".{path.name}.", delete=False)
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
        try:
            inputs = {Path(f).resolve() for f in args.files} | {Path(c).resolve() for c in args.contract}
            inputs |= {(Path(c).parent / fields["query"]).resolve() for c, fields, *_ in contracts}
        except (OSError, ValueError, RuntimeError) as exc:
            raise Invalid(f"cannot resolve an input path: {exc}") from None
        if args.report is not None:
            check_report_path(args.report, inputs)
        graph, named, before = load(args.files)
        results = [evaluate(*contract, graph, named) for contract in contracts]
        after = {f: sha256(f) for f in args.files}
    except Invalid as exc:
        return error(exc)
    candidates = [{"path": f.replace(os.sep, "/"), "format": rdf_format, "base_iri": base, "sha256_before": before[f],
                   "sha256_after": after[f]} for f in args.files for rdf_format, base in [parse_context(f)]]
    changed = before != after
    tools = {"check_answer": CONTRACT_VERSION, "python": platform.python_version(), "rdflib": rdflib.__version__}
    for result in results:
        if changed:
            result.update(status="fail", diagnostic="candidate-changed")
            if result["contract"] == SET_VERSION:
                result["mismatch"] = None   # a verdict on content that changed is no verdict
        result.update(remedy=remedy(result), candidates=candidates, tools={**tools, "check_answer": result["contract"]})
    code = exit_code(results)
    if not valid_unicode(results):
        return error("a term, value or path holds text that is not valid Unicode (a lone surrogate, such as one a "
                     "\\uDCFF escape decodes to); no report could be read back or printed")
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


def exit_code(results):
    statuses = {r["status"] for r in results}
    return 1 if "fail" in statuses else 3 if "blocked" in statuses else 0


SHA256 = re.compile(r"[0-9a-f]{64}")
RESULT_KEYS = ("contract_file", "contract_sha256", "query_sha256", "observed", "status", "diagnostic", "remedy",
               "candidates", "tools")
CANDIDATE_KEYS = ("path", "format", "base_iri", "sha256_before", "sha256_after")


def parse_report(raw):
    """An answer-check report from its bytes, refused (Invalid) unless it has the shape this script writes.

    The JSON must decode to one value: a key given twice in one object, which json.loads would settle silently by
    keeping the last, or a NaN or Infinity, is refused. So is nesting deeper than MAX_DEPTH, before it is parsed:
    Python 3.12 stops deep nesting at its recursion limit, while 3.14 parses it and later fails to print it, so the
    limit makes every version refuse the same reports. Then report_problem checks the shape.
    """
    try:
        text = raw.decode("utf-8")
    except ValueError as exc:
        raise Invalid(f"is not JSON ({exc})") from None
    if nesting_depth(text) > MAX_DEPTH:
        raise Invalid(f"is not a report: it nests deeper than {MAX_DEPTH} levels")
    try:
        data = json.loads(text, object_pairs_hook=one_value_per_key, parse_constant=no_constant)
    except (ValueError, RecursionError) as exc:
        raise Invalid(f"is not JSON ({exc})") from None
    if not valid_unicode(data):
        raise Invalid("is not a report: it holds text that is not valid Unicode")
    problem = report_problem(data)
    if problem:
        raise Invalid(problem)
    return data


def valid_unicode(value):
    """Whether every string in a JSON-ready value is valid Unicode. A \\ud800 escape decodes to a lone surrogate,
    text no path, URI or UTF-8 file can hold; main refuses to write it and parse_report refuses to read it."""
    try:
        json.dumps(value, ensure_ascii=False).encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


MAX_DEPTH = 64   # a report this script writes nests about six levels deep


def nesting_depth(text, limit=MAX_DEPTH):
    """How deep arrays and objects nest in JSON text, counted outside strings without parsing it; it stops once
    past limit. A string's brackets and escaped quotes do not count."""
    depth = deepest = 0
    in_string = escaped = False
    for ch in text:
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
        elif ch == '"':
            in_string = True
        elif ch in "[{":
            depth += 1
            deepest = max(deepest, depth)
            if deepest > limit:
                break
        elif ch in "]}":
            depth -= 1
    return deepest


def one_value_per_key(pairs):
    found = {}
    for key, value in pairs:
        if key in found:
            raise ValueError(f"key {key!r} appears twice in one object")
        found[key] = value
    return found


def no_constant(name):
    raise ValueError(f"{name} is not a JSON number")


def report_problem(data):
    """What makes data other than a report this script writes, or None. It checks the exact keys of the report,
    of each result for its contract version and of each candidate; the types of every field a reader of the
    verdict relies on; and that the exit agrees with the results."""
    if not isinstance(data, dict) or data.get("report") != REPORT_VERSION:
        return f"is not an answer-check report ({REPORT_VERSION})"
    if set(data) != {"report", "exit", "results"}:
        return f"has report fields {sorted(set(data) ^ {'report', 'exit', 'results'})} this script does not write"
    results = data["results"]
    if not isinstance(results, list) or not results:
        return "has no results"
    for result in results:
        if not isinstance(result, dict) or not isinstance(result.get("question"), str):
            return "has a result with no question"   # a contract may name the empty question, so the report may
        problem = result_problem(result)
        if problem:
            return f"the result for {result['question']} {problem}"
    if any(result["candidates"] != results[0]["candidates"] for result in results):
        return "gives its results different candidates, but one run reads one list of candidates"
    if type(data["exit"]) is not int or data["exit"] != exit_code(results):
        return f"gives exit {data['exit']!r}, but its results give {exit_code(results)}"
    return None


def _strings(value):
    return isinstance(value, list) and all(isinstance(v, str) for v in value)


def _table(value):
    return isinstance(value, dict) and all(isinstance(v, str) for v in value.values())


# The type of each field a result copies from its contract (written_fields), as this script writes it.
COPIED_TYPES = {**{name: (lambda v: isinstance(v, str)) for name in {*FIELDS, *SET_FIELDS}},
                "variables": _strings, "graphs": _strings, "tolerance": _table, "units": _table,
                "expected": lambda v: isinstance(v, str) or (isinstance(v, list) and all(_strings(row) for row in v))}


def result_problem(result):
    version, status, diagnostic = result.get("contract"), result.get("status"), result.get("diagnostic")
    if version not in (CONTRACT_VERSION, SET_VERSION):
        return f"names a contract version this script does not write ({version!r})"
    if status not in ("pass", "fail", "blocked"):
        return "has no status pass, fail or blocked"
    if status == "pass" and diagnostic is not None or status != "pass" and not (
            isinstance(diagnostic, str) and diagnostic.strip()):
        return "pairs its status with the wrong diagnostic"
    if not all(isinstance(result.get(k), str) and SHA256.fullmatch(result[k]) for k in ("contract_sha256", "query_sha256")):
        return "has no contract or query digest"
    candidates = result.get("candidates")
    if not isinstance(candidates, list) or not candidates or not all(
            isinstance(c, dict) and set(c) == set(CANDIDATE_KEYS) and all(isinstance(c[k], str) for k in CANDIDATE_KEYS)
            and SHA256.fullmatch(c["sha256_before"]) and SHA256.fullmatch(c["sha256_after"]) for c in candidates):
        return "has no candidate digests and parse contexts"
    if any(c["format"] != parse_context(c["path"])[0] or c["format"] == "json-ld" for c in candidates):
        return "records a candidate format its path does not select, or one this script refuses"
    if version == CONTRACT_VERSION:
        keys = {*FIELDS, *RESULT_KEYS}
        rows_ok = result.get("observed") is None or (
            isinstance(result["observed"], list) and all(o is None or isinstance(o, str) for o in result["observed"]))
    else:
        keys = {*SET_FIELDS, *RESULT_KEYS, "mismatch", *(set(result) & set(SET_OPTIONAL))}
        rows_ok = result.get("observed") is None or (isinstance(result["observed"], list) and all(
            isinstance(row, list) and all(o is None or isinstance(o, str) for o in row) for row in result["observed"]))
    if set(result) != keys:
        return f"has fields {sorted(set(result) ^ keys)} this script does not write for {version}"
    wrong = next((name for name in keys & set(COPIED_TYPES) if not COPIED_TYPES[name](result[name])), None)
    if wrong is not None:
        return f"has a {wrong} of the wrong shape"
    if version == SET_VERSION and not (result["mismatch"] is None or isinstance(result["mismatch"], dict)):
        return "has a mismatch of the wrong shape"
    if not rows_ok or status == "pass" and result["observed"] is None:
        return "has observed values of the wrong shape"
    if version == SET_VERSION and status == "pass" and result["mismatch"] is not None:
        return "pairs its status with the wrong mismatch"
    if not (result["remedy"] is None or isinstance(result["remedy"], str)):
        return "has a remedy that is not text"
    if not (isinstance(result["contract_file"], str) and isinstance(result["query"], str)):
        return "names its contract or query by something other than a path"
    tools = result["tools"]
    if not isinstance(tools, dict) or set(tools) != {"check_answer", "python", "rdflib"} or tools["check_answer"] != version \
            or not all(isinstance(v, str) for v in tools.values()):
        return "has tools this script does not write"
    return None


ABSENT = object()   # no JSON value equals it, so a field given in a report never matches a missing one
SHOWN_LITERAL = re.compile(r'"((?:[^"\\]|\\.)*)"(@.+|\^\^<.*>)', re.S)


def recorded_term(text):
    """A term as a report records it, read back as the exact inverse of show, and whether it is a literal that is
    not a valid value of its datatype. Invalid when show could not have written the text: every text accepted is
    show of the term returned. test_readiness checks the inverse over every short string of awkward characters."""
    if text is None:
        return None, False
    found = SHOWN_LITERAL.fullmatch(text) if isinstance(text, str) else None
    if found:
        body = re.sub(r"\\(.)", lambda e: {"n": "\n", "r": "\r"}.get(e[1], e[1]), found[1], flags=re.S)
        key = body, found[2] if found[2].startswith("@") else found[2][2:]
    elif isinstance(text, str) and text.startswith("_:"):
        key = text, "bnode"
    elif isinstance(text, str) and text.startswith("<") and text.endswith(">"):
        key = text[1:-1], "iri"   # show writes an IRI as rdflib holds it, whatever characters it decoded
    else:
        key = None
    if key is None or show(key) != text:
        raise Invalid(f"records a term this script could not have written: {text!r}")
    if not key[1].startswith("<"):
        return key, False
    quiet = logging.getLogger("rdflib.term")   # rdflib logs a traceback for each ill-typed literal it builds
    was, quiet.disabled = quiet.disabled, True
    try:
        return key, bool(Literal(key[0], datatype=key[1][1:-1]).ill_typed)
    finally:
        quiet.disabled = was


def recorded_problem(fields, expectation, query_path, result):
    """Why a report result, from the contract and query as they now read, is not one this script could have
    written for them, or None.

    The fields copied from the contract (written_fields) and the remedy must be what this script writes for that
    contract and diagnostic. A pass must be the verdict this script's own judgement gives for the observations the
    result records: the functions evaluate and evaluate_set call, on the terms read back from the report, so a
    contract or query this script would block never passes, nor does an ill-typed value. report_problem checks
    the shape, one candidate list per report and each candidate's format against its path. A report edited so
    that the fields the readiness check relies on agree with each other cannot be detected; fields it never reads
    (the paths as named, the tool versions) are checked for type only. Whether a candidate held named graphs is not recorded, so a pass is taken as given
    on that; a fail or a blocked result can only hold a use back, so its verdict is not judged again.
    """
    is_set = fields["contract"] == SET_VERSION
    written = written_fields(fields, expectation)
    for name in (SET_FIELDS + SET_OPTIONAL if is_set else FIELDS):
        if name != "query" and result.get(name, ABSENT) != written.get(name, ABSENT):   # query: named by its path
            shown = [repr(d[name]) if name in d else "nothing" for d in (result, written)]
            return f"records {name} {shown[0]}, but the contract gives {shown[1]}"
    if result["remedy"] != remedy(result):
        return f"records a remedy this script does not give for {result['diagnostic']!r}"
    if result["status"] != "pass":
        return None
    variables = fields["variables"] if is_set else [fields["variable"]]
    _, uses, _ = read_query(query_path, variables)
    if is_set:
        blocked = set_blocked_reason(fields, uses, False) or (
            fields["order"] == "as-listed" and not uses["ordered"])
        rows = [[recorded_term(cell) for cell in row] for row in result["observed"]]
    else:
        blocked = any(fields[k] != v for k, v in SUPPORTED.items()) or uses["dataset"] or uses["service"]
        rows = [[recorded_term(cell)] for cell in result["observed"]]
    if blocked:
        return "claims a pass this script would block for the contract and query"
    if any(ill for row in rows for _, ill in row) or any(len(row) != len(variables) for row in rows):
        return "claims a pass for observations that are not valid values of their datatype"
    keys = [[key for key, _ in row] for row in rows]
    if is_set:
        status, diagnostic, _ = judge_set(expectation.expected, keys, set_cells(expectation, variables),
                                          fields["order"] == "as-listed")
    else:
        status, diagnostic = judge(expectation, [row[0] for row in keys])
    if status != "pass":
        return f"claims a pass, but its recorded observations give {status} ({diagnostic})"
    return None


def error(message):
    print(f"ERROR {message}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):   # the same bytes on every computer
        stream.reconfigure(encoding="utf-8", errors=stream.errors)
    sys.exit(main(sys.argv[1:]))
