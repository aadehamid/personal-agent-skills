#!/usr/bin/env python3
"""Calculate a derived measure again from its sources, and say whether a stored figure or an earlier calculation holds.

Run: uv run --no-project --python=">=3.11" --with rdflib --with neo4j python measure.py <measure.toml> --cutoff <time>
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
               inputs, and no other. It does the joins and the filters, and no arithmetic
  counted      a second query that returns only the entries that must count. Keep it free of the joins, because it
               finds the entries that a join drops
  grain        the variables that name what one figure is about, such as a bakery and a month
  entry        the variable that holds the entry of a line
  joined       optional: the variables that hold entries joined to it, such as a price or a rate. Name every entry
               that the query joins, so that the calculation knows what it rests on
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
errors included, names files, variables and cutoffs, and holds no figure and no term of the data.

Not covered: whether computes says what the approved text says (the approved figures test it), whether the unit follows
from the units of the inputs, named graphs, and entries whose source was edited without a new entry, unless that
changes an approved figure or a previous calculation.

Exit 0 when the run passes, 1 when it does not or when the calculation cannot be trusted, 2 on bad input.
"""
import ast
from collections import defaultdict
from datetime import datetime, timedelta
from fractions import Fraction
import hashlib
import json
import logging
from pathlib import Path
import re
import sys
import warnings

import rdflib
from rdflib import BNode, Graph, Literal, URIRef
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
NUMBER = re.compile(r"[+-]?(\d+(\.\d*)?|\.\d+)([eE][+-]?\d{1,3})?", re.ASCII)
SPACE = " \t\r\n"   # the white space that a datatype allows around a value
NUMERIC = {XSD.decimal, XSD.double, XSD.float, XSD.integer, XSD.int, XSD.long, XSD.short, XSD.byte,
           XSD.nonNegativeInteger, XSD.positiveInteger, XSD.nonPositiveInteger, XSD.negativeInteger,
           XSD.unsignedInt, XSD.unsignedLong, XSD.unsignedShort, XSD.unsignedByte}
LARGEST = {XSD.double: Fraction(sys.float_info.max), XSD.float: Fraction((2 - Fraction(1, 2 ** 23)) * 2 ** 127)}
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


DATE = re.compile(r"\d{4}-\d\d-\d\d", re.ASCII)
TIME = re.compile(r"(\d{4}-\d\d-\d\dT)(\d\d:\d\d:\d\d)(\.\d+)?"
                  r"(Z|[+-](?:0\d|1[0-3]):[0-5]\d|[+-]14:00)", re.ASCII)
DAY, ZONE = r"(?P<day>\d{4}-\d\d-\d\d)", r"(?P<zone>Z|[+-]\d\d:\d\d)"
CLOCK = r"(?P<clock>\d\d:\d\d:\d\d)(?P<part>\.\d+)?"
CLOCKS = {XSD.date: re.compile(f"{DAY}{ZONE}?", re.ASCII), XSD.time: re.compile(f"{CLOCK}{ZONE}?", re.ASCII),
          XSD.dateTime: re.compile(f"{DAY}T{CLOCK}{ZONE}?", re.ASCII),
          XSD.dateTimeStamp: re.compile(f"{DAY}T{CLOCK}{ZONE}", re.ASCII)}


def moment(text):
    """A cutoff or a recorded time as (kind, value), or None. Only two of one kind compare. No decimal is dropped."""
    found = TIME.fullmatch(text)
    try:
        if found:
            day, clock, part, zone = found[1], found[2], Fraction("0" + (found[3] or "")), found[4]
            if clock < "24":   # some versions of Python read the hour 24, and some do not
                return "time", (datetime.fromisoformat(day + clock + zone), part)
            if clock != "24:00:00" or part:
                return None
            # the end of a day is the start of the next one
            return "time", (datetime.fromisoformat(day + "00:00:00" + zone) + timedelta(days=1), part)
        return ("date", (datetime.fromisoformat(text), 0)) if DATE.fullmatch(text) else None
    except (ValueError, OverflowError):
        return None


def recorded_time(term):
    if not isinstance(term, Literal) or term.datatype not in (XSD.date, XSD.dateTime, XSD.dateTimeStamp):
        return None
    found = moment(str(term).strip(SPACE))
    return found if found and (found[0] == "date") == (term.datatype == XSD.date) else None


def cutoff_in(text, what):
    if not isinstance(text, str) or not (found := moment(text)):
        raise BadInput(f"{what} must be a date, or a time with its zone")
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
        self.meaning = self.parse(texts(raw["definition"], "definition"), blank_nodes=True)
        self.facts = self.parse([s["file"] for s in self.sources], blank_nodes=True)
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
        if {str(v) for v in query.algebra["PV"]} != set(columns):
            raise BadInput(f"{name} must return {', '.join(columns)} and nothing else; list an entry that it joins, "
                           "such as a price, in joined")
        found = list(parts_of(query.algebra))
        if {"Slice", "AggregateJoin"} & {n.name for n in found}:
            raise BadInput(f"{name} groups or limits its rows; it must return one row for each entry")
        given = {str(n["var"]) for n in found if n.name == "Extend"}
        if given & set([self.entry, *self.joined, *self.columns[len(self.grain) + 1:]]):
            raise BadInput(f"{name} calculates an entry, an input or a unit; it must return them as the source has "
                           "them, and computes does the arithmetic")
        return query, digest

    def read_approved(self, raw):
        rows = raw.get("rows") if isinstance(raw, dict) else None
        if rows == []:   # approved too: at this cutoff there is no figure
            raw = {k: v for k, v in raw.items() if k != "rows"}
        raw = table(raw, {"cutoff": str, "basis": str, **({} if rows == [] else {"rows": list})}, {}, "approved")
        cutoff_in(raw["cutoff"], "an approved cutoff")
        rows = {}
        for row in raw.get("rows", []):
            if not isinstance(row, list) or len(row) != len(self.grain) + 1 or not all(isinstance(v, str) for v in row):
                raise BadInput("an approved row holds a term for each variable of grain, and then the figure, as texts")
            key = tuple(name_of(term_in(v, self.ca.N_TRIPLES_TERM)) for v in row[:-1])
            if None in key:
                raise BadInput("an approved row has a term that is not in N-Triples syntax, that is a blank node, or "
                               "that is not valid for its datatype")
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
            text = isinstance(held[0], Literal) and held[0].datatype in (None, XSD.string)
            if not (text if what == "formula" else isinstance(held[0], URIRef)):
                raise Untrusted(f"the ontology's {what} must be {'a text' if what == 'formula' else 'an IRI'}")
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


def term_in(text, syntax):
    """One term in N-Triples syntax as it is written, as in the sources, or None."""
    if not syntax.fullmatch(text):
        return None
    graph, normal = Graph(), rdflib.NORMALIZE_LITERALS
    try:
        rdflib.NORMALIZE_LITERALS = False
        graph.parse(data=f"<urn:x:s> <urn:x:p> {text} .\n", format="nt")
    except Exception:
        return None
    finally:
        rdflib.NORMALIZE_LITERALS = normal
    return next(graph.objects(), None)


def name_of(term):
    """The one name of what a figure is about, in N-Triples syntax, or None for a term that cannot say it: a blank
    node, or a value that is not valid for its datatype. Two spellings of one value have one name, and two datatypes
    have two. rdflib judges no time here, because its answer depends on the version of Python."""
    if not isinstance(term, Literal):
        return term.n3() if isinstance(term, URIRef) else None
    if term.language:
        return Literal(str(term), lang=term.language.lower()).n3()
    text, kind = str(term).strip(SPACE), term.datatype
    if kind in (None, XSD.string):
        return Literal(str(term)).n3()
    if kind in CLOCKS:
        text = time_name(text, kind)
    elif kind == XSD.boolean:
        text = {"true": "true", "1": "true", "false": "false", "0": "false"}.get(text)
    elif term.ill_typed:
        return None
    elif kind in LARGEST and text in ("INF", "+INF", "-INF", "NaN"):
        text = text.lstrip("+")
    elif kind in NUMERIC:
        text = str(replay.loose(term)) if NUMBER.fullmatch(text) else None
    else:
        text = str(term)
    return None if text is None else Literal(text, datatype=kind, normalize=False).n3()


def time_name(text, kind):
    """A date, a time of day or both, with its own zone and every decimal. The hour 24 is the start of the next day."""
    found = CLOCKS[kind].fullmatch(text)
    if not found:
        return None
    part = found.groupdict()
    fraction, zone = (part.get("part") or "").rstrip("0").rstrip("."), part["zone"] or ""
    whole = f"{part.get('day') or '2000-01-01'}T{part.get('clock') or '00:00:00'}{part.get('part') or ''}{zone or 'Z'}"
    if not TIME.fullmatch(whole) or not (at := moment(whole)):
        return None
    day, clock = at[1][0].isoformat()[:19].split("T")
    zone = "Z" if zone in ("+00:00", "-00:00") else zone
    return {XSD.date: day, XSD.time: clock + fraction}.get(kind, f"{day}T{clock}{fraction}") + zone


def stored_name(term):
    """The name of a term of the grain in a graph, which has fewer datatypes: numbers, booleans, times and text."""
    name = name_of(term)
    if name is None or not isinstance(term, Literal) or term.language:
        return name
    if term.datatype in NUMERIC:
        text = str(term).strip(SPACE)
        return f"number {Fraction(text) if NUMBER.fullmatch(text) else text.lstrip('+')}"
    if term.datatype == XSD.dateTimeStamp:
        return name_of(Literal(str(term), datatype=XSD.dateTime, normalize=False))
    return name if term.datatype in replay.TIMES | {XSD.boolean} else Literal(str(term)).n3()


# ---- the calculation ---------------------------------------------------------------------

def known_at(measure, cutoff):
    """The sources as they were known at the cutoff, and the entries that stand then: the last one of each record."""
    form, at = cutoff_in(cutoff, "the cutoff")
    facts, records, out, stand = measure.facts, defaultdict(list), set(), {}
    entries = {e for v in measure.versions for name in v.values() for e in facts.subjects(URIRef(name))}
    if not entries:
        raise Untrusted("the sources have no entry with the properties in versions")
    for entry in entries:   # two versions can share a recorded property, so an entry is found by its record
        belongs = [(v, record) for v in measure.versions for record in facts.objects(entry, URIRef(v["of"]))]
        times = list(facts.objects(entry, URIRef(belongs[0][0]["recorded"]))) if len(belongs) == 1 else []
        time = recorded_time(times[0]) if len(times) == 1 else None
        if isinstance(entry, BNode) or any(isinstance(record, BNode) for _, record in belongs):
            raise Untrusted("an entry or its record is a blank node, which a later run cannot recognize")
        if not time:
            raise Untrusted("an entry does not have exactly one record and one recorded time that is valid")
        if time[0] != form:
            raise BadInput("the cutoff and the recorded times must both be dates, or both be times with a zone")
        version, record = belongs[0]
        records[version["of"], record].append((time[1], entry, times[0].n3()))
    for (_, record), found in records.items():
        known = [time for time, _, _ in found if time <= at]
        last = [(entry, text) for time, entry, text in found if known and time == max(known)]
        if len(last) > 1:
            raise Untrusted("the last two entries of one record have the same recorded time, so neither is the last")
        stand.update({entry: {"entry": str(entry), "record": record.n3(), "recorded": text} for entry, text in last})
        out.update(entry for _, entry, _ in found if entry not in stand)
    graph = Graph()
    for statement in facts:
        if statement[0] not in out and statement[2] not in out:
            graph.add(statement)
    return graph, stand


def number_of(term):
    text, wide = str(term).strip(SPACE), isinstance(term, Literal) and term.datatype in LARGEST
    if (not isinstance(term, Literal) or term.datatype not in NUMERIC or term.ill_typed or not NUMBER.fullmatch(text)
            or (abs(Fraction(text)) > LARGEST[term.datatype] if wide else "e" in text.lower())):
        raise Untrusted("an input is not a finite number that is valid for its datatype")
    return Fraction(text)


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
        names = [name_of(at[g]) for g in measure.grain]
        if None in names:
            raise Untrusted("a figure is about a blank node, which a later run cannot recognize, or about a value that "
                            "is not valid for its datatype")
        entry = str(at[measure.entry])
        if entry in lines:
            raise Untrusted("an entry is on more than one line, so a join or a second value counts it twice")
        line = lines[entry] = {"grain": names, **stand[at[measure.entry]],
                               "joined": {j: stand[at[j]] for j in measure.joined}, "inputs": {}, "converted": {},
                               "terms": [at[g] for g in measure.grain]}
        for name, given in measure.inputs.items():
            unit_term = at[given["unit_from"]] if "unit_from" in given else URIRef(given["unit"])
            unit = str(unit_term)
            factor = Fraction(1) if unit == given["unit"] else measure.conversions.get((unit, given["unit"]))
            if factor is None:
                raise Untrusted(f"an entry gives {name} in a unit that no conversion covers")
            line["inputs"][name] = {"value": at[name].n3(), "unit": unit_term.n3()}
            line["converted"][name] = number_of(at[name]) * factor
    must = measure.ca.select_rows(graph, measure.counted, [measure.entry])
    must = {str(row[0]) for row in must}
    if must != set(lines):
        raise Untrusted(f"{len(must - set(lines))} entries that must count have no line, and {len(set(lines) - must)} "
                        "lines are of entries that must not")
    return lines


def calculate(measure, cutoff):
    """The figures at a cutoff, each with its lines, and the basis that identifies the calculation."""
    lines, groups, names, figures = read_lines(measure, cutoff), defaultdict(list), {}, {}
    for entry in sorted(lines):
        groups[tuple(lines[entry]["grain"])].append(entry)
        names[tuple(lines[entry]["grain"])] = lines[entry]["terms"]
    for key in sorted(groups):
        try:
            exact = Fraction(measure.compute([lines[e]["converted"] for e in groups[key]]))
        except ZeroDivisionError:
            raise Untrusted("the formula divides by zero for one of the figures") from None
        figures[key] = {"exact": exact, "figure": round_off(exact, measure.rounding), "entries": groups[key],
                        "stored": tuple(stored_name(t) for t in names[key])}
    basis = {**measure.state, "lines": {e: {k: v for k, v in line.items() if k not in ("converted", "terms")}
                                        for e, line in sorted(lines.items())}}
    return {"cutoff": cutoff, "calculation": identifier(basis), "basis": basis, "figures": figures, "lines": lines}


def seal(record):
    """The digest of a record without its own digest, which shows an edit made by accident."""
    return identifier({k: v for k, v in record.items() if k != "sha256"})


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

def difference(wanted, held, places):
    """How a figure differs from the one that is wanted: a list with one word, or none."""
    if held == wanted:
        return []
    near = places is not None and abs(held - wanted) <= Fraction(1, 10 ** places)
    return ["rounded-differently" if near else "another-figure"]


def differences(wanted, held, places):
    """Where two sets of figures differ, and how. Each maps a grain to a number."""
    return {**{key: ["missing"] for key in wanted.keys() - held.keys()},
            **{key: ["unexpected"] for key in held.keys() - wanted.keys()},
            **{key: difference(wanted[key], held[key], places) for key in wanted.keys() & held.keys()}}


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
    wanted, found = {f["stored"]: (key, f["figure"]) for key, f in result["figures"].items()}, defaultdict(list)
    if len(wanted) != len(result["figures"]):
        raise NoAnswer("the graph cannot tell two of the figures apart, because it has fewer datatypes")
    seen, places = set(), measure.rounding["places"] if measure.rounding else None
    for row in rows:
        terms = {name: replay.native_term(value) for name, value in row.items()}
        if any(terms[g] is None for g in measure.grain):
            raise NoAnswer("the graph has a figure that is about nothing")
        stored, value = tuple(stored_name(terms[g]) for g in measure.grain), terms["value"]
        key, figure = wanted.get(stored, (tuple(name_of(terms[g]) for g in measure.grain), None))
        if key in seen:
            found[key].append("more-than-one-figure")
        seen.add(key)
        if figure is None:
            found[key].append("unexpected")
        if not isinstance(value, Literal) or value.datatype not in NUMERIC or not NUMBER.fullmatch(str(value)):
            found[key].append("no-number")
        elif figure is not None:
            found[key] += difference(figure, Fraction(str(value)), places)
        if terms["unit"] is None or str(terms["unit"]) != measure.unit["is"]:
            found[key].append("another-unit")
        if "calculation" in columns and str(terms["calculation"]) != result["calculation"]:
            found[key].append("another-calculation")
    for key in result["figures"].keys() - seen:
        found[key].append("missing")
    return found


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
    if seal(old) != old.get("sha256") or identifier(old["basis"]) != old.get("calculation"):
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
            "entries": changed_lines(old["basis"].get("lines") or {}, result["basis"]["lines"]),
            "standing": standing(not changed, old["calculation"] == result["calculation"]),
            "figures": [{"grain": list(k), "was": was.get(k), "is": now.get(k)}
                        for k in sorted(was.keys() | now.keys()) if was.get(k) != now.get(k)]}


def changed_lines(was, now):
    """The entries behind the figures that came, went or changed, whether or not a figure shows it."""
    return {"no_longer_used": sorted(was.keys() - now.keys()), "new": sorted(now.keys() - was.keys()),
            "changed": sorted(e for e in was.keys() & now.keys() if was[e] != now[e])}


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
    record["sha256"] = seal(record)
    return record


def listed(found):
    return [{"grain": list(key), "how": sorted(set(how))} for key, how in sorted(found.items()) if how]


# ---- the command -------------------------------------------------------------------------

def tell(record):
    def line(name, differences):
        print(f"{q('FAIL' if differences else 'PASS')} {q(name)}")
        if differences:
            kinds = ", ".join(sorted({how for d in differences for how in d["how"]}))
            print(f"  {q(len(differences))} of the figures differ: {q(kinds)}")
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
              f"{q(old['standing'])}")
        if old["changed"]:
            print(f"  changed: {q(', '.join(old['changed']))}")
        if old["standing"] != "current":
            entries = old["entries"]
            print(f"  {q(len(old['figures']))} figures have another value now. Of the entries used, "
                  f"{q(len(entries['new']))} are new, {q(len(entries['changed']))} changed and "
                  f"{q(len(entries['no_longer_used']))} are no longer used")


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
    for stream in (sys.stdout, sys.stderr):   # the same bytes on every computer
        stream.reconfigure(encoding="utf-8", errors=stream.errors)
    sys.exit(main(sys.argv[1:]))
