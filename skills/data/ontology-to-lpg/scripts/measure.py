#!/usr/bin/env python3
"""Calculate a derived measure again from its sources, and say whether a stored figure or an earlier calculation holds.

Run: uv run --no-project --with rdflib --with neo4j python measure.py <measure.toml> --cutoff <time>
         [--env <connection.env>] [--previous <record.json>] [--record <new.json>] [--query-timeout <seconds>]

A figure that was calculated once and stored, in a graph or in a table, does not change when its sources do. Every
check that compares the stored figure with itself still passes. This script starts from the source entries instead.

The measure file is TOML, and its paths are relative to it (templates/derived-measure.toml):
  measure      "derived-measure/1"
  id           the measure's IRI in the ontology
  owner        who answers for the formula
  definition   the ontology files (.ttl or .nt) that define the measure
  formula      property and text: the property that holds the approved formula, and its text as you implemented it
  unit         property and is: the property that holds the measure's unit, and the unit's IRI
               The ontology is the authority for both. It must hold exactly one of each, equal to what stands here
  computes     the formula as arithmetic on the inputs: + - * / and sum, count, min and max, such as
               "sum(cost) / sum(weight)". An input stands only inside one of those four
  sources      tables of file (.ttl or .nt) and revision, the name its owner gives this version of it
  versions     tables of two properties of an entry: of, the record that it is a version of, and recorded, when it
               was recorded. A correction is a new entry of the same record with a later time
  lines        a SPARQL query (.rq) with one row for each entry that counts: the variables of grain, entry, joined and
               inputs. It does the joins and the filters, and no arithmetic
  counted      a second query that returns only the entries that must count. Keep it free of the joins, because it
               finds the entries that a join drops
  grain        the variables that name what one figure is about, such as a bakery and a month
  entry        the variable that holds the entry of a line
  joined       optional: variables that hold entries joined to it, such as a price or a rate
  inputs       a table from a variable to its unit (an IRI) and, optionally, unit_from: the variable that holds the
               unit in the source. Without unit_from the unit is your statement, which nothing checks
  conversions  optional: tables of from, to, factor (a decimal or a fraction, as text) and source
  rounding     optional: places, mode ("half-even", "half-up" or "down") and reason. Without it a figure is exact
  approved     tables of cutoff, basis and rows: figures that the owner approved, each row the terms of the grain in
               N-Triples syntax and then the figure. At least one
  cypher       for --env: a Cypher query that returns the variables of grain, value, unit and, optionally, calculation

The calculation at a cutoff uses, of each record, the last entry recorded at or before it. The other entries are taken
out before a query runs, so a join or a filter sees what was known then. The arithmetic is exact, and a figure is
rounded once, at the end.

The run passes when the approved figures come out again, each at its own cutoff; when, with --env, the graph holds
exactly the figures of the chosen cutoff, with their unit; and when, with --previous, that calculation is current:
  stale       its formula, unit, query, conversions, rounding or source entries are no longer those it used
  superseded  it is right for its own cutoff, and entries recorded since then change it
  current     neither

--record writes the calculation: each figure, exact and rounded, with every entry, value and unit behind it, and an
identifier. A graph that stores the identifier beside the figure lets --env find a figure that is right by chance.
The record is readable by its owner only, replaces no file, and is refused inside a Git working tree. What is printed,
errors included, holds no figure and no term.

Not covered: whether computes says what the approved text says (the approved figures test it), whether the unit follows
from the units of the inputs, named graphs, and entries whose source was edited without a new entry, unless that
changes an approved figure or a previous calculation.

Exit 0 when the run passes, 1 when it does not or when the calculation cannot be trusted, 2 on bad input.
"""
import ast
from collections import defaultdict
from datetime import datetime
from fractions import Fraction
import hashlib
import json
import logging
from pathlib import Path
import re
import sys
import warnings

from rdflib import Graph, Literal, URIRef
from rdflib.namespace import XSD

import build
import load_verify as lv
import replay
from replay import BadInput, NoAnswer, table, texts
from shell import error_line, q

MEASURE, RECORD = "derived-measure/1", "derived-measure-record/1"
FIELDS = {"measure": str, "id": str, "owner": str, "definition": list, "formula": dict, "unit": dict, "computes": str,
          "sources": list, "versions": list, "lines": str, "counted": str, "grain": list, "entry": str,
          "inputs": dict, "approved": list}
OPTIONAL = {"joined": list, "conversions": list, "rounding": dict, "cypher": str}
MODES = ("half-even", "half-up", "down")
NUMBER = re.compile(r"[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d{1,3})?")
NUMERIC = {XSD.decimal, XSD.double, XSD.float, XSD.integer, XSD.int, XSD.long, XSD.short, XSD.byte,
           XSD.nonNegativeInteger, XSD.positiveInteger, XSD.nonPositiveInteger, XSD.negativeInteger,
           XSD.unsignedInt, XSD.unsignedLong, XSD.unsignedShort, XSD.unsignedByte}
FOLDS = {"sum": sum, "min": min, "max": max, "count": lambda values: Fraction(len(values))}
# What each part of a calculation's basis is called when it changed.
PARTS = {"measure": "the measure", "formula": "the approved formula", "unit": "the unit", "computes": "the arithmetic",
         "lines_sha256": "the query for the lines", "counted_sha256": "the query for the entries that count",
         "inputs": "the units of the inputs", "conversions": "a conversion", "rounding": "the rounding",
         "lines": "the source entries"}


class Untrusted(ValueError):
    """The files can be read, and what they hold gives no figure that can be trusted."""


# ---- numbers and times -------------------------------------------------------------------

def rounded(numerator, denominator, mode):
    """The whole number that a fraction rounds to. test_measure.rounding_rule states this rule for CrossHair."""
    whole, rest = divmod(abs(numerator), denominator)
    tie_goes_up = mode == "half-up" or whole % 2 == 1
    if mode != "down" and (2 * rest > denominator or (2 * rest == denominator and tie_goes_up)):
        whole += 1
    return -whole if numerator < 0 else whole


def standing(same_at_its_cutoff, same_now):
    """What became of an earlier calculation."""
    return "stale" if not same_at_its_cutoff else "current" if same_now else "superseded"


def shown(number):
    """An exact number as text: a decimal where one exists, and a fraction otherwise."""
    twos_and_fives, places = number.denominator, 0
    while twos_and_fives % 2 == 0 or twos_and_fives % 5 == 0:
        twos_and_fives //= 10 if twos_and_fives % 10 == 0 else 2 if twos_and_fives % 2 == 0 else 5
        places += 1
    return with_places(number, places) if twos_and_fives == 1 else f"{number.numerator}/{number.denominator}"


def with_places(number, places):
    digits = str(abs(number.numerator) * 10 ** places // number.denominator).rjust(places + 1, "0")
    text = digits[:-places] + "." + digits[-places:] if places else digits
    return "-" + text if number < 0 else text


def number_in(text, what):
    parts = [p.strip() for p in text.split("/")] if isinstance(text, str) else []
    if len(parts) not in (1, 2) or not all(NUMBER.fullmatch(p) for p in parts) or (
            len(parts) == 2 and Fraction(parts[1]) == 0):
        raise BadInput(f"{what} must be a number written as text, such as \"0.5\" or \"1/3\"")
    return Fraction(parts[0]) / Fraction(parts[-1]) if len(parts) == 2 else Fraction(parts[0])


def moment(text):
    """A cutoff or a recorded time as (kind, value), or None. Only two of one kind compare."""
    if re.fullmatch(r"\d{4}-\d\d-\d\d", text):
        form = "date"
    elif re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d{1,6})?(Z|[+-]\d\d:\d\d)", text):
        form = "time"
    else:
        return None
    try:
        return form, datetime.fromisoformat(text)
    except ValueError:
        return None


def cutoff_in(text, what):
    if not isinstance(text, str) or not (found := moment(text)):
        raise BadInput(f"{what} must be a date, or a time with its zone and at most six decimals")
    return found


# ---- the formula -------------------------------------------------------------------------

def arithmetic(text, inputs):
    """The formula as a function from the lines' inputs to one number. It knows four operators and four folds."""
    def refuse():
        raise BadInput("computes can use only + - * /, numbers, and sum, count, min and max of the inputs")
    try:
        tree = ast.parse(text.strip(), mode="eval").body
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        refuse()
    used = set()

    def build_node(node, inside):
        if isinstance(node, ast.BinOp) and type(node.op) in (ast.Add, ast.Sub, ast.Mult, ast.Div):
            left, right, op = build_node(node.left, inside), build_node(node.right, inside), type(node.op)
            return {ast.Add: lambda at: left(at) + right(at), ast.Sub: lambda at: left(at) - right(at),
                    ast.Mult: lambda at: left(at) * right(at), ast.Div: lambda at: left(at) / right(at)}[op]
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
            value = build_node(node.operand, inside)
            return lambda at: -value(at)
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            written = ast.get_source_segment(text.strip(), node)   # 0.1 as it is written, and not as a float
            if not NUMBER.fullmatch(written):
                refuse()
            constant = Fraction(written)
            return lambda at: constant
        if isinstance(node, ast.Name) and inside and node.id in inputs:
            used.add(node.id)
            return lambda line: line[node.id]
        if (isinstance(node, ast.Call) and not inside and isinstance(node.func, ast.Name) and node.func.id in FOLDS
                and len(node.args) == 1 and not node.keywords):
            each, fold = build_node(node.args[0], True), FOLDS[node.func.id]
            return lambda lines: fold([each(line) for line in lines])
        return refuse()
    function = build_node(tree, False)
    if used != set(inputs):
        raise BadInput("computes must use every input")
    return function


# ---- the measure file --------------------------------------------------------------------

class Measure(replay.Files):
    """The measure file with every file it names, checked as far as that needs no cutoff."""

    def __init__(self, path):
        super().__init__(path, "the measure file")
        raw = table(self.raw, FIELDS, OPTIONAL, "the measure file")
        if raw["measure"] != MEASURE:
            raise BadInput(f"measure must be {MEASURE!r}")
        self.ca = replay.checker()
        formula = table(raw["formula"], {"property": str, "text": str}, {}, "formula")
        unit = table(raw["unit"], {"property": str, "is": str}, {}, "unit")
        self.grain, self.entry = texts(raw["grain"], "grain"), raw["entry"]
        self.joined = texts(raw.get("joined", []), "joined")
        self.inputs = {name: table(v, {"unit": str}, {"unit_from": str}, "an input")
                       for name, v in raw["inputs"].items()}
        columns = [*self.grain, self.entry, *self.joined, *self.inputs]
        if len(set(columns)) != len(columns) or set(columns) & {"value", "unit", "calculation"}:
            raise BadInput("grain, entry, joined and inputs need different names, and none may be value, unit or "
                           "calculation")
        self.columns = [*columns, *sorted({v["unit_from"] for v in self.inputs.values() if "unit_from" in v})]
        self.compute = arithmetic(raw["computes"], self.inputs)
        self.conversions = {}
        for c in raw.get("conversions", []):
            c = table(c, {"from": str, "to": str, "factor": str, "source": str}, {}, "a conversion")
            if (c["from"], c["to"]) in self.conversions or c["from"] == c["to"]:
                raise BadInput("two conversions have the same units, or one converts a unit to itself")
            self.conversions[c["from"], c["to"]] = number_in(c["factor"], "a factor")
            if self.conversions[c["from"], c["to"]] <= 0:
                raise BadInput("a factor must be more than 0")
        self.rounding = raw.get("rounding")
        if self.rounding is not None:
            places = self.rounding.get("places")
            table({k: v for k, v in self.rounding.items() if k != "places"}, {"mode": str, "reason": str}, {},
                  "rounding")
            if type(places) is not int or not 0 <= places <= 30 or self.rounding["mode"] not in MODES:
                raise BadInput(f"rounding needs places from 0 to 30 and a mode: {', '.join(MODES)}")
        self.versions = [table(v, {"of": str, "recorded": str}, {}, "versions") for v in raw["versions"]]
        self.sources = [table(s, {"file": str, "revision": str}, {}, "a source") for s in raw["sources"]]
        self.lines, self.lines_sha = self.query(raw["lines"], self.columns)
        self.counted, self.counted_sha = self.query(raw["counted"], [self.entry])
        if "cypher" in raw:
            self.cypher = replay.without_comments(self.read(raw["cypher"]).decode("utf-8"))
        self.meaning = self.parse(texts(raw["definition"], "definition"))
        self.facts = self.parse([s["file"] for s in self.sources])
        self.approved = [self.read_approved(a) for a in raw["approved"]]
        if len({a["cutoff"] for a in self.approved}) != len(self.approved):
            raise BadInput("two approved sets of figures have one cutoff")
        self.formula, self.unit = formula, unit
        self.state = {"measure": raw["id"], "formula": formula["text"], "unit": unit["is"],
                      "computes": raw["computes"], "lines_sha256": self.lines_sha,
                      "counted_sha256": self.counted_sha, "inputs": self.inputs,
                      "conversions": sorted([*pair, shown(f)] for pair, f in self.conversions.items()),
                      "rounding": self.rounding}

    def query(self, name, columns):
        self.read(name)
        try:
            query, uses, digest = self.ca.read_query(self.here / name, columns)
        except self.ca.Invalid:   # its message can quote the query
            raise BadInput(f"{name} must be a SPARQL SELECT query that returns {', '.join(columns)}") from None
        if digest != self.digests[name]:
            raise BadInput(f"{name} changed while it was read; run this again when nothing writes to it")
        if uses["dataset"] or uses["from"] or uses["service"]:
            raise BadInput(f"{name} uses GRAPH, FROM or SERVICE; the sources are one graph, read from files")
        found = list(parts_of(query.algebra))
        if {"Slice", "AggregateJoin"} & {n.name for n in found}:
            raise BadInput(f"{name} groups or limits its rows; it must return one row for each entry")
        given = {str(n["var"]) for n in found if n.name == "Extend"}
        if given & set([self.entry, *self.joined, *self.columns[len(self.grain) + 1:]]):
            raise BadInput(f"{name} calculates an entry, an input or a unit; it must return them as the source has "
                           "them, and computes does the arithmetic")
        return query, digest

    def read_approved(self, raw):
        raw = table(raw, {"cutoff": str, "basis": str, "rows": list}, {}, "approved")
        cutoff_in(raw["cutoff"], "an approved cutoff")
        rows = {}
        for row in raw["rows"]:
            if not isinstance(row, list) or len(row) != len(self.grain) + 1 or not all(isinstance(v, str) for v in row):
                raise BadInput("an approved row holds a term for each variable of grain, and then the figure, as texts")
            try:
                key = tuple(name_of(self.ca.read_expected(v)) for v in row[:-1])
            except self.ca.Invalid:
                raise BadInput("an approved row has a term that is not in N-Triples syntax") from None
            if key in rows:
                raise BadInput("two approved rows are about the same thing")
            rows[key] = number_in(row[-1], "an approved figure")
        return {"cutoff": raw["cutoff"], "basis": raw["basis"], "rows": rows}

    def check_meaning(self):
        """The ontology holds one formula and one unit for the measure, and they are the ones implemented here."""
        for what, wanted, given in (("formula", self.formula["property"], self.formula["text"]),
                                    ("unit", self.unit["property"], self.unit["is"])):
            held = list(self.meaning.objects(URIRef(self.raw["id"]), URIRef(wanted)))
            if len(held) != 1:
                raise Untrusted(f"the ontology holds {len(held)} values for the measure's {what}, and not one")
            if str(held[0]) != given:
                raise Untrusted(f"the ontology's {what} is not the one that the measure file implements")


def parts_of(node):
    """Every named part of a translated query."""
    if isinstance(node, dict):
        if hasattr(node, "name"):
            yield node
        node = list(node.values())
    if isinstance(node, (list, tuple, set)):
        for item in node:
            yield from parts_of(item)


def name_of(term):
    """A term of the grain as text, alike for the source, the approved figures and the graph."""
    return replay.loose(term).n3()


# ---- the calculation ---------------------------------------------------------------------

def known_at(measure, cutoff):
    """The sources as they were known at the cutoff, and the entries that stand then: the last one of each record."""
    form, at = cutoff_in(cutoff, "the cutoff")
    facts, out, stand = measure.facts, set(), set()
    for version in measure.versions:
        of, recorded = URIRef(version["of"]), URIRef(version["recorded"])
        records = defaultdict(list)
        for entry in set(facts.subjects(of)) | set(facts.subjects(recorded)):
            record, times = list(facts.objects(entry, of)), list(facts.objects(entry, recorded))
            time = moment(str(times[0])) if len(times) == 1 else None
            if len(record) != 1 or not time:
                raise Untrusted("an entry does not have exactly one record and one recorded time that can be read")
            if time[0] != form:
                raise BadInput("the cutoff and the recorded times must both be dates, or both be times with a zone")
            records[record[0]].append((time[1], entry))
        if not records:
            raise Untrusted("the sources have no entry with the properties in versions")
        for entries in records.values():
            known = [(t, e) for t, e in entries if t <= at]
            last = [e for t, e in known if t == max(known)[0]]
            if len(last) > 1:
                raise Untrusted("two entries of one record have the same recorded time, so neither is the last")
            stand.update(last)
            out.update(e for _, e in entries if e not in last)
    graph = Graph()
    for statement in facts:
        if statement[0] not in out and statement[2] not in out:
            graph.add(statement)
    return graph, stand


def number_of(term):
    if not isinstance(term, Literal) or term.datatype not in NUMERIC or not NUMBER.fullmatch(str(term).strip()):
        raise Untrusted("an input is not a finite number")
    return Fraction(str(term).strip())


def read_lines(measure, cutoff):
    """One line for each entry that counts, with its inputs as the source has them and converted."""
    graph, stand = known_at(measure, cutoff)
    lines = {}
    for row in measure.ca.select_rows(graph, measure.lines, measure.columns):
        at = dict(zip(measure.columns, row))
        missing = [name for name, term in at.items() if term is None]
        if missing:
            raise Untrusted(f"a line has no {missing[0]}")
        if any(at[name] not in stand for name in (measure.entry, *measure.joined)):
            raise Untrusted("a line rests on something that is no entry with a record and a recorded time")
        entry = str(at[measure.entry])
        if entry in lines:
            raise Untrusted("an entry is on more than one line, so a join or a second value counts it twice")
        line = lines[entry] = {"grain": [name_of(at[g]) for g in measure.grain],
                               "joined": {j: str(at[j]) for j in measure.joined}, "inputs": {}, "converted": {}}
        for name, given in measure.inputs.items():
            unit = str(at[given["unit_from"]]) if "unit_from" in given else given["unit"]
            factor = Fraction(1) if unit == given["unit"] else measure.conversions.get((unit, given["unit"]))
            if factor is None:
                raise Untrusted(f"an entry gives {name} in a unit that no conversion covers")
            line["inputs"][name] = {"value": str(at[name]), "unit": unit}
            line["converted"][name] = number_of(at[name]) * factor
    must = measure.ca.select_rows(graph, measure.counted, [measure.entry])
    must = {str(row[0]) for row in must}
    if must != set(lines):
        raise Untrusted(f"{len(must - set(lines))} entries that must count have no line, and {len(set(lines) - must)} "
                        "lines are of entries that must not")
    return lines


def calculate(measure, cutoff):
    """The figures at a cutoff, each with its lines, and the basis that identifies the calculation."""
    lines, groups, figures = read_lines(measure, cutoff), defaultdict(list), {}
    for entry in sorted(lines):
        groups[tuple(lines[entry]["grain"])].append(entry)
    for key in sorted(groups):
        try:
            exact = Fraction(measure.compute([lines[e]["converted"] for e in groups[key]]))
        except ZeroDivisionError:
            raise Untrusted("the formula divides by zero for one of the figures") from None
        figures[key] = {"exact": exact, "figure": round_off(exact, measure.rounding), "entries": groups[key]}
    basis = {**measure.state, "lines": {e: {k: v for k, v in line.items() if k != "converted"}
                                        for e, line in sorted(lines.items())}}
    return {"cutoff": cutoff, "calculation": identifier(basis), "basis": basis, "figures": figures, "lines": lines}


def identifier(basis):
    return hashlib.sha256(json.dumps(basis, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def round_off(exact, rounding):
    if rounding is None:
        return exact
    scale = 10 ** rounding["places"]
    return Fraction(rounded(exact.numerator * scale, exact.denominator, rounding["mode"]), scale)


def text_of(figure, rounding):
    return with_places(figure, rounding["places"]) if rounding else shown(figure)


# ---- comparisons -------------------------------------------------------------------------

def differences(wanted, held, places):
    """Where two sets of figures differ, and how. wanted and held map a grain to a number."""
    found = {}
    for key in sorted(wanted.keys() | held.keys()):
        if key not in held:
            found[key] = "missing"
        elif key not in wanted:
            found[key] = "unexpected"
        elif held[key] != wanted[key]:
            near = places is not None and abs(held[key] - wanted[key]) <= Fraction(1, 10 ** places)
            found[key] = "rounded-differently" if near else "another-figure"
    return found


def in_graph(measure, session, result):
    """How the graph's figures differ from the calculation's."""
    try:
        answer = session.run(measure.cypher)
        columns = set(answer.keys())
        if columns - {"calculation"} != {*measure.grain, "value", "unit"}:
            raise NoAnswer("the Cypher must return the variables of grain, value, unit and, optionally, calculation")
        rows = [{name: record[name] for name in columns} for record in answer]
    except replay.server_error() as exc:
        raise NoAnswer(f"Neo4j refused or stopped the query: {exc.code}") from None
    held, found = {}, {}
    for row in rows:
        terms = {name: replay.native_term(value) for name, value in row.items()}
        if any(terms[g] is None for g in measure.grain):
            raise NoAnswer("the graph has a figure that is about nothing")
        key = tuple(name_of(terms[g]) for g in measure.grain)
        value = terms["value"]
        if key in held:
            found[key] = "more-than-one-figure"
        elif not isinstance(value, Literal) or value.datatype not in NUMERIC or not NUMBER.fullmatch(str(value)):
            found[key] = "no-number"
        elif str(terms["unit"]) != measure.unit["is"]:
            found[key] = "another-unit"
        elif "calculation" in columns and str(terms["calculation"]) != result["calculation"]:
            found[key] = "another-calculation"
        held[key] = Fraction(str(value)) if key not in found else None
    wanted = {key: f["figure"] for key, f in result["figures"].items()}
    places = measure.rounding["places"] if measure.rounding else None
    rest = differences({k: v for k, v in wanted.items() if k not in found},
                       {k: v for k, v in held.items() if k not in found}, places)
    return {**rest, **found}


def read_previous(path):
    try:
        old = json.loads(Path(path).read_text(encoding="utf-8"))
    except OSError as exc:
        raise BadInput(f"the previous record cannot be read: {exc.strerror}") from None
    except ValueError:
        raise BadInput("the previous record is not JSON") from None
    if not isinstance(old, dict) or old.get("record") != RECORD or not isinstance(old.get("basis"), dict) \
            or not isinstance(old.get("figures"), list) or not moment(str(old.get("cutoff"))):
        raise BadInput(f"the previous record is no {RECORD}")
    if identifier(old["basis"]) != old.get("calculation"):
        raise BadInput("the previous record was changed after it was written")
    return old


def judge_previous(measure, old, result):
    """Whether an earlier calculation is stale, superseded or current, and what changed."""
    if old["basis"].get("measure") != result["basis"]["measure"]:
        raise BadInput("the previous record is of another measure")
    then, now = moment(old["cutoff"]), moment(result["cutoff"])
    if then[0] != now[0] or then[1] > now[1]:
        raise BadInput("the cutoff must be of the same kind as the previous record's, and not before it")
    try:
        again = calculate(measure, old["cutoff"])
        changed = [name for part, name in PARTS.items() if old["basis"].get(part) != again["basis"][part]]
        if not changed and stated(measure, again) != old["figures"]:
            changed = ["the figures themselves"]
    except Untrusted as exc:
        changed = [f"it cannot be calculated again: {exc}"]
    was = {tuple(f["grain"]): f["figure"] for f in old["figures"]}
    now = {key: text_of(f["figure"], measure.rounding) for key, f in result["figures"].items()}
    return {"calculation": old["calculation"], "cutoff": old["cutoff"], "changed": changed,
            "standing": standing(not changed, old["calculation"] == result["calculation"]),
            "figures": [{"grain": list(k), "was": was.get(k), "is": now.get(k)}
                        for k in sorted(was.keys() | now.keys()) if was.get(k) != now.get(k)]}


def stated(measure, result):
    """The figures as the record holds them, with the rounding explained."""
    out = []
    for key, f in result["figures"].items():
        row = {"grain": list(key), "figure": text_of(f["figure"], measure.rounding), "exact": shown(f["exact"]),
               "entries": f["entries"]}
        if measure.rounding:
            row["rounded_by"] = shown(f["figure"] - f["exact"])
        out.append(row)
    return out


def run(measure, cutoff, previous=None, session=None):
    """The record of one run."""
    measure.check_meaning()
    result = calculate(measure, cutoff)
    approved = []
    for entry in measure.approved:
        figures = calculate(measure, entry["cutoff"])["figures"]
        found = differences(entry["rows"], {k: f["figure"] for k, f in figures.items()},
                            measure.rounding["places"] if measure.rounding else None)
        approved.append({"cutoff": entry["cutoff"], "basis": entry["basis"], "differences": listed(found)})
    record = {"record": RECORD, "calculation": result["calculation"], "cutoff": cutoff, "owner": measure.raw["owner"],
              "figures": stated(measure, result), "approved": approved, "basis": result["basis"],
              "converted": {e: {n: shown(v) for n, v in line["converted"].items()}
                            for e, line in result["lines"].items()},
              "inference": "none", "sources": [{**s, "sha256": measure.digests[s["file"]]} for s in measure.sources],
              "files_sha256": measure.digests}
    if previous is not None:
        record["previous"] = judge_previous(measure, previous, result)
    if session is not None:
        try:
            record["graph"] = {"differences": listed(in_graph(measure, session, result))}
        except NoAnswer as exc:
            record["graph"] = {"no_answer": str(exc)}
    for name in list(measure.digests):
        measure.read(name)
    record["passed"] = (not any(a["differences"] for a in approved)
                        and record.get("previous", {}).get("standing", "current") == "current"
                        and record.get("graph", {"differences": []}) == {"differences": []})
    return record


def listed(found):
    return [{"grain": list(key), "difference": how} for key, how in found.items()]


# ---- the command -------------------------------------------------------------------------

def tell(record):
    def line(name, differences):
        kinds = sorted({d["difference"] for d in differences})
        print(f"{q('FAIL' if differences else 'PASS')} {q(name)}" + (
            f" {q(len(differences))} {q('of the figures differ: ' + ', '.join(kinds))}" if differences else ""))
    print(f"calculation {q(record['calculation'])} at {q(record['cutoff'])}: {q(len(record['figures']))} figures from "
          f"{q(len(record['basis']['lines']))} entries")
    for entry in record["approved"]:
        line(f"approved figures at {entry['cutoff']}", entry["differences"])
    if "graph" in record:
        if "no_answer" in record["graph"]:
            print(f"FAIL {q('the graph')} {q(record['graph']['no_answer'])}")
        else:
            line("the graph", record["graph"]["differences"])
    if "previous" in record:
        old = record["previous"]
        print(f"{q('PASS' if old['standing'] == 'current' else 'FAIL')} {q('the previous calculation is')} "
              f"{q(old['standing'])}" + (f" {q('changed: ' + ', '.join(old['changed']))}" if old["changed"] else ""))
        if old["figures"]:
            print(f"  {q(len(old['figures']))} figures have another value now")


def main(argv):
    for name in ("rdflib", "neo4j"):   # their warnings quote values, names and queries
        logging.getLogger(name).setLevel(logging.CRITICAL)
    warnings.simplefilter("ignore")
    known = {"--cutoff", "--env", "--previous", "--record", "--query-timeout"}
    try:
        opts, positional = build.options(argv, multi=(), flags=())
        if len(positional) != 1 or "--cutoff" not in opts or opts.keys() - known:
            raise BadInput("usage: measure.py <measure.toml> --cutoff <time> [--env <file>] [--previous <record.json>] "
                           "[--record <new.json>] [--query-timeout <seconds>]")
        measure = Measure(positional[0])
        previous = read_previous(opts["--previous"]) if "--previous" in opts else None
        if "--record" in opts:
            replay.new_place(opts["--record"])
        if "--env" in opts:
            from copy_graph import read_env_file
            timeout, values = lv.query_timeout(opts), read_env_file(opts["--env"])
            if "cypher" not in measure.raw:
                raise BadInput("--env needs cypher in the measure file")
    except BadInput as exc:
        print(f"ERROR {q(exc)}", file=sys.stderr)
        return 2
    except (OSError, ValueError) as exc:
        print(f"ERROR {q(error_line('the arguments or a file could not be read', exc))}", file=sys.stderr)
        return 2
    try:
        if "--env" in opts:
            from neo4j import GraphDatabase
            with GraphDatabase.driver(values["NEO4J_URI"], auth=(values["NEO4J_USERNAME"], values["NEO4J_PASSWORD"]),
                                      notifications_min_severity="OFF") as d:
                with d.session(database=values.get("NEO4J_DATABASE"), default_access_mode="READ") as session:
                    record = run(measure, opts["--cutoff"], previous, lv.Timed(session, timeout))
        else:
            record = run(measure, opts["--cutoff"], previous)
        if "--record" in opts:
            replay.write_report(opts["--record"], record)
        tell(record)
    except Untrusted as exc:
        print(f"FAIL {q('no figure can be trusted:')} {q(exc)}")
        return 1
    except BadInput as exc:
        print(f"ERROR {q(exc)}", file=sys.stderr)
        return 2
    except Exception as exc:   # the driver's or the file system's; its text can hold an address or a value
        print(f"ERROR {q(error_line('the graph could not be read or the record could not be written', exc))}",
              file=sys.stderr)
        return 2
    return 0 if record["passed"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
