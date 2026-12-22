#!/usr/bin/env python3
"""Ask a use's questions of the approved RDF and of its property graph, and say what the graph lost.

Run: uv run --no-project --with rdflib --with neo4j python replay.py <uses.toml> --env <connection.env>
         [--report <new.json>] [--query-timeout <seconds>]

load_verify.py proves that the graph holds the files it was given. This script compares the graph with the approved
release itself, and only for what each use needs, so a role date that was lost while those files were prepared is
found. It reads the graph with plain Cypher in a read-only session and needs no n10s, so a copy on Aura works too.

The uses file is TOML, and its paths are relative to it (templates/projection-uses.toml):
  replay             "projection-answers/1"
  release            the approved release's data files (.ttl or .nt), the authority for every comparison
  inferred           optional: the inferred.nt that was loaded beside them
  projection_config  the projection's configuration
  projection_report  the report load_verify.py wrote. It pins the graph: the graph must have the hash in it
  reviewer           who may read the loss report, and
  permitted_by       who permitted that; both are needed for --report and for nothing else
  uses               one table for each use:
    name             what the use is
    questions        tables of contract (an answer contract of the ontology-validation skill, check_answer.py)
                     and cypher (the same question in Cypher). The Cypher returns the contract's variables by name;
                     for an IRI it returns the node itself, not its uri property
    needs            optional: terms the use depends on beyond those its SPARQL queries name
    accepts          optional: a table from a term to the reason why its changed values, its inferred statements or
                     its absence from the Cypher are acceptable. It never excuses a lost or an added statement

For each term of the release (a property, or a class as a type) the script counts the statements that are
  kept      in the graph with the same value, datatype and language
  changed   in the graph with an equal value of another datatype or spelling, such as a decimal stored as a float.
           One value in the graph accounts for one statement only
  lost      not in the graph
  added     in the graph, and neither in the release nor in inferred
  inferred  in the graph from inferred only; the graph does not tell them from asserted ones

A use passes when, for each of its questions, the release gives the expected answer, the graph gives the same one, and
the Cypher names each term that the SPARQL names; and when no term that the use reads or needs was lost, added to,
or, without a reason in accepts, changed. A use with nothing wrong is BLOCKED while the graph is not the pinned one.
One use's failure says nothing about another use.

What is printed, errors included, names uses, questions and files, and never a term, a value or an answer. Those are in
the loss report. It is written only for a named reviewer, is readable by its owner only, replaces no file, and is
refused inside a Git working tree. The script cannot check who opens the file later.

Not covered: relationships that carry properties (Rule 4b), named graphs, and whether a Cypher query uses a term
correctly. A question tests the values it asks about. The graph is hashed before and after it is read: a change that
is made and undone between the two is not seen.

Exit 0 when every use passes, 1 when one fails, 3 when none fails and one is blocked, 2 on bad input.
"""
from collections import Counter, defaultdict
import dataclasses
from datetime import datetime, timezone
from decimal import Decimal
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import sys
import tomllib
import warnings

from rdflib import BNode, Graph, Literal, URIRef, Variable
from rdflib.namespace import OWL, RDF, RDFS, XSD
from rdflib.paths import NegatedPath, Path as PropertyPath

import build
import load_verify as lv
from shell import error_line, q

REPLAY, REPORT = "projection-answers/1", "projection-loss-report/1"
TOP = {"replay": str, "release": list, "projection_config": str, "projection_report": str, "uses": list}
OPTIONAL = {"inferred": str, "reviewer": str, "permitted_by": str}
USE, USE_OPTIONAL = {"name": str, "questions": list}, {"needs": list, "accepts": dict}
EXAMPLES = 20   # how many lost, added and changed statements the report shows for each term
STRINGS = {XSD.token, XSD.normalizedString, XSD.anyURI}
TIMES = {XSD.dateTime, XSD.dateTimeStamp, XSD.time, XSD.date, XSD.duration}
# What these say is kept as statements. A property graph draws no conclusion from them.
REASONING = {RDFS.subClassOf, RDFS.subPropertyOf, RDFS.domain, RDFS.range, OWL.inverseOf, OWL.equivalentClass,
             OWL.equivalentProperty, OWL.sameAs, OWL.disjointWith, OWL.TransitiveProperty, OWL.SymmetricProperty,
             OWL.FunctionalProperty, OWL.InverseFunctionalProperty}


DECLARED = {OWL.ObjectProperty, OWL.DatatypeProperty, OWL.AnnotationProperty, OWL.Class, RDF.Property, RDFS.Class}


class BadInput(ValueError):
    """The arguments, a file or the graph's configuration cannot be used."""


class NoAnswer(ValueError):
    """One Cypher query gives no answer that can be judged. Its question fails, and the others still count."""


def server_error():
    """The driver's class for an error that the server reports, or nothing where the driver is not installed."""
    try:
        from neo4j.exceptions import Neo4jError
    except ImportError:
        return ()
    return Neo4jError


def checker():
    """The ontology-validation skill's answer checker, which reads and judges the questions."""
    scripts = Path(__file__).resolve().parents[2] / "ontology-validation" / "scripts"
    if str(scripts) not in sys.path:
        sys.path.append(str(scripts))
    try:
        import check_answer
    except ImportError:
        raise BadInput("this needs the ontology-validation skill beside this one") from None
    return check_answer


def verdict(pinned, answered, broken, unaccepted, unnamed):
    """A use's result. test_replay.verdict_rule states this rule for CrossHair."""
    if not answered or broken or unaccepted or unnamed:
        return "fail"
    return "pass" if pinned else "blocked"


# ---- values ------------------------------------------------------------------------------

def native_term(value):
    """The RDF term that a value from the graph stands for. A node stands for its IRI."""
    if value is None:
        return None
    if isinstance(value, bool):
        return Literal(value)
    if isinstance(value, int):
        return Literal(str(value), datatype=XSD.integer)
    if isinstance(value, float):
        return Literal({"inf": "INF", "-inf": "-INF", "nan": "NaN"}.get(repr(value), repr(value)), datatype=XSD.double)
    if isinstance(value, str):
        tagged = lv.TAGGED_TEXT.match(value)
        return Literal(tagged[1], lang=tagged[2]) if tagged else Literal(value, datatype=XSD.string)
    if hasattr(value, "iso_format"):   # the driver's Date, Time, DateTime and Duration
        kind = {"Date": XSD.date, "Time": XSD.time, "DateTime": XSD.dateTime, "Duration": XSD.duration}
        text = re.sub(r"(\.\d*?)0+(?=$|[Z+-])", r"\1", value.iso_format()).replace("+00:00", "Z")
        return Literal(re.sub(r"\.(?=$|[Z+-])", "", text), datatype=kind[type(value).__name__])
    if hasattr(value, "labels") and "uri" in value:
        return URIRef(value["uri"])
    raise NoAnswer(f"the Cypher returned a {type(value).__name__}, which is no RDF term; return "
                   "a node or one value")


def loose(term):
    """One term for all spellings and datatypes of a value that the graph stores alike. A decimal that a
    float does not print back keeps its own value, so it does not match the float."""
    if not isinstance(term, Literal) or term.ill_typed:
        return term
    if term.language:
        return Literal(str(term), lang=term.language.lower())
    if term.datatype in STRINGS:
        return Literal(str(term))
    if term.datatype in TIMES:
        # rdflib reads no xsd:dateTimeStamp, which is a dateTime that names its time zone.
        stamp = term.datatype == XSD.dateTimeStamp
        value = Literal(str(term), datatype=XSD.dateTime).value if stamp else term.value
        if value is None:
            return term
        return Literal(value.isoformat() if hasattr(value, "isoformat") else str(value))
    if term.datatype == XSD.boolean:
        return Literal(bool(term.value))
    if term.datatype in (XSD.decimal, XSD.double, XSD.float):
        number = Decimal(str(term) if term.datatype == XSD.decimal else repr(float(term)))
        if not number.is_finite():
            return Literal(str(number), datatype=XSD.double)
        text = f"{number:f}"
        text = text.rstrip("0").rstrip(".") if "." in text else text
        return Literal("0" if text == "-0" else text, datatype=XSD.decimal)
    return lv.canonical(term)


# ---- the release against the graph -------------------------------------------------------

def read_graph(session, cfg, sep):
    """Every statement the graph holds, with how often, and the names in it that no prefix explains."""
    statements, unknown = Counter(), Counter()
    expand = {p + sep: ns for p, ns in cfg.prefixes.items()}

    def iri(name):
        prefix = name.partition(sep)[0] + sep
        if prefix in expand and name.startswith(prefix):
            return URIRef(expand[prefix] + name[len(prefix):])
        if name != "Resource" and not name.startswith("n4sch" + sep):
            unknown[name] += 1
        return None
    for row in session.run("MATCH (n:Resource) RETURN n.uri AS uri, labels(n) AS labels, properties(n) AS props"):
        node = URIRef(row["uri"])
        statements.update((node, RDF.type, c) for c in map(iri, row["labels"]) if c is not None)
        for key, value in row["props"].items():
            if key in ("uri", lv.MODULE_TAG) or (p := iri(key)) is None:
                continue
            statements.update((node, p, native_term(v)) for v in (value if isinstance(value, list) else [value]))
    for row in session.run("MATCH (a:Resource)-[r]->(b:Resource) RETURN DISTINCT a.uri AS s, type(r) AS t, b.uri AS o"):
        p = iri(row["t"])
        if p is not None and p != RDF.type:   # a type is a label here, because that is how Cypher asks for it
            statements[URIRef(row["s"]), p, URIRef(row["o"])] += 1
    return statements, dict(unknown)


def kind(term):
    """A literal's datatype, for saying which datatype became which."""
    if not isinstance(term, Literal):
        return "iri"
    return str(term.datatype or (RDF.langString if term.language else XSD.string))


def compare(asserted, inferred, held, key):
    """For each term, how many statements were kept, changed, lost, added and only inferred, with examples.

    key gives a term's exact identity: value, datatype and language. One value in the graph accounts for one statement
    of the release at most. A term that the release declares and never uses has no counts."""
    def table():
        return {"counts": Counter(), "examples": defaultdict(list), "changed_datatypes": set(), "is_class": False}

    def note(what, s, p, o):
        found = terms[str(o if p == RDF.type else p)]
        found["counts"][what] += 1
        found["is_class"] |= p == RDF.type
        if what not in ("kept", "inferred") and len(found["examples"][what]) < EXAMPLES:
            found["examples"][what].append(" ".join(t.n3() for t in (s, p, o)))
        return found
    terms, left, matched, rest = defaultdict(table), Counter(), set(), []
    for s, p, o in asserted:
        if p == RDF.type and o in DECLARED:
            terms[str(s)]
    for s, p, o in held:
        left[s, p, key(o)] += held[s, p, o]
    for s, p, o in sorted(asserted | inferred, key=lambda t: [x.n3() for x in t]):
        if left[s, p, key(o)]:
            left[s, p, key(o)] -= 1
            matched.add((s, p, key(o)))
            note("kept" if (s, p, o) in asserted else "inferred", s, p, o)
        else:
            rest.append((s, p, o))
    near = defaultdict(list)
    for s, p, o in sorted(held, key=lambda t: [x.n3() for x in t]):
        near[s, p, key(loose(o))] += [o] * left[s, p, key(o)]
    for s, p, o in rest:
        if near[s, p, key(loose(o))]:
            stored = near[s, p, key(loose(o))].pop()
            matched.add((s, p, key(stored)))
            note("changed", s, p, o)["changed_datatypes"].add((kind(o), kind(stored)))
        else:
            note("lost", s, p, o)
    for s, p, o in sorted(held, key=lambda t: [x.n3() for x in t]):
        if (s, p, key(o)) not in matched:
            note("added", s, p, o)
    return {t: {"counts": dict(v["counts"]), "examples": dict(v["examples"]),
                "changed_datatypes": sorted(v["changed_datatypes"]), "is_class": v["is_class"]}
            for t, v in terms.items()}


EVERY_TERM, EVERY_CLASS = "every term", "every class"


def parts(value):
    """A query's parse tree without its nesting: rdflib keeps some triple patterns as tuples, and some in flat lists."""
    if isinstance(value, (list, tuple)) or type(value).__name__ == "ParseResults":
        for item in value:
            yield from parts(item)
    else:
        yield value


def terms_read(node):
    """The IRIs that a SPARQL query names, with EVERY_TERM or EVERY_CLASS when it can read ones it does not name."""
    if isinstance(node, URIRef):
        return {str(node)}
    if isinstance(node, PropertyPath):
        inner = set().union(*map(terms_read, parts(list(vars(node).values()))))
        return inner | ({EVERY_TERM} if isinstance(node, NegatedPath) else set()) | (
            {EVERY_CLASS} if str(RDF.type) in inner else set())
    found = set()
    if isinstance(node, dict):
        for key, value in node.items():
            flat = list(parts(value))
            found = found.union(*map(terms_read, flat))
            for p, o in zip(flat[1::3], flat[2::3]) if key == "triples" else ():
                if isinstance(p, Variable):
                    found.add(EVERY_TERM)
                elif p == RDF.type and not isinstance(o, URIRef):
                    found.add(EVERY_CLASS)
    return found


def without_comments(cypher):
    return re.sub(r"""('(?:\\.|[^'\\])*'|"(?:\\.|[^"\\])*"|`[^`]*`)|//[^\n]*|/\*.*?\*/""",
                  lambda m: m[1] or " ", cypher, flags=re.S)


# ---- the uses file -----------------------------------------------------------------------

def table(raw, required, optional, where):
    if not isinstance(raw, dict):
        raise BadInput(f"{where} must be a table")
    for name in raw:
        if name not in required and name not in optional:
            raise BadInput(f"{where} has an unknown field {name}")
    for name, kind in {**required, **optional}.items():
        if name in required and name not in raw:
            raise BadInput(f"{where} lacks {name}")
        if name in raw and (not isinstance(raw[name], kind) or not raw[name]
                            or (kind is str and not raw[name].strip())):
            raise BadInput(f"{where}: {name} must be a {'text' if kind is str else 'filled ' + kind.__name__}")
    return raw


def texts(values, where):
    if not all(isinstance(v, str) and v.strip() for v in values):
        raise BadInput(f"{where} must hold texts")
    return values


class Uses:
    """The uses file with every file it names, read once and hashed."""

    def __init__(self, path):
        path = Path(path).resolve()
        self.here, self.digests, ca = path.parent, {}, checker()
        try:
            raw = tomllib.loads(self.read(path.name).decode("utf-8"))
        except ValueError as exc:
            place = re.search(r"at (line \d+, column \d+|end of document)", str(exc))
            raise BadInput(f"the uses file is not TOML {place[0] if place else ''}".rstrip()) from None
        self.data = table(raw, TOP, OPTIONAL, "the uses file")
        if raw["replay"] != REPLAY:
            raise BadInput(f"replay must be {REPLAY!r}")
        if ("reviewer" in raw) != ("permitted_by" in raw):
            raise BadInput("reviewer and permitted_by belong together")
        try:
            self.cfg = build.cpr.Config(json.loads(self.read(raw["projection_config"])))
            self.pin = json.loads(self.read(raw["projection_report"]))
        except ValueError:
            raise BadInput("the projection's configuration or report cannot be read; check_projection_rules.py and "
                           "build.py check-report say why") from None
        if self.cfg.rule4 == "4b":
            raise BadInput("this projection uses Rule 4b, whose relationships carry properties; this script reads 4a")
        failed = build.report_earned(self.pin) if isinstance(self.pin, dict) else ["it is no report"]
        if failed:
            raise BadInput(f"the projection report did not earn its pass ({len(failed)} checks failed); run build.py "
                           "check-report on it")
        self.sep = self.pin.get("separator", "__")
        self.asserted = set(self.parse(texts(raw["release"], "release")))
        self.inferred = set(self.parse([raw["inferred"]] if "inferred" in raw else [])) - self.asserted
        self.uses = [self.read_use(ca, u) for u in raw["uses"]]
        if len({u["name"] for u in self.uses}) != len(self.uses):
            raise BadInput("two uses have one name")

    def read(self, name):
        try:
            data = (self.here / name).read_bytes()
        except OSError as exc:
            raise BadInput(f"cannot read {name}: {exc.strerror}") from None
        digest = hashlib.sha256(data).hexdigest()
        if self.digests.setdefault(name, digest) != digest:
            raise BadInput(f"{name} changed while it was read; run this again when nothing writes to it")
        return data

    def parse(self, names):
        graph = Graph()
        for name in names:
            if not name.endswith((".ttl", ".nt")):
                raise BadInput(f"{name} must be a .ttl or .nt file")
            data = self.read(name)
            try:
                graph.parse(data=data, format="turtle" if name.endswith(".ttl") else "nt",
                            publicID=(self.here / name).as_uri())
            except Exception as exc:
                raise BadInput(f"cannot parse {name}: {type(exc).__name__}") from None
        if any(isinstance(t, BNode) for s in graph for t in s):
            raise BadInput("the release has a blank node, which a projection cannot name (design-rules.md, rule 3)")
        return graph

    def read_use(self, ca, raw):
        use = table(raw, USE, USE_OPTIONAL, "a use")
        where, questions = f"use {use['name']}", []
        for entry in use["questions"]:
            entry = table(entry, {"contract": str, "cypher": str}, {}, f"{where}: a question")
            path = self.here / entry["contract"]
            self.read(entry["contract"])
            try:
                fields, expected, sha = ca.read_contract(path)
                names = fields.get("variables") or [fields["variable"]]
                query_file = os.path.relpath(path.parent / fields["query"], self.here)
                self.read(query_file)
                query, _, _ = ca.read_query(self.here / query_file, names)
            except ca.Invalid:   # its message can quote the contract
                raise BadInput(f"{entry['contract']} or its query cannot be used; run check_answer.py on it to see "
                               "why") from None
            cypher = without_comments(self.read(entry["cypher"]).decode("utf-8"))
            if fields.get("order") == "as-listed" and not re.search(r"\border\s+by\b", cypher, re.I):
                raise BadInput(f"{where}: {entry['cypher']} needs ORDER BY, because the contract lists an order")
            questions.append({"path": path, "fields": fields, "expected": expected, "sha": sha, "names": names,
                              "cypher": cypher, "file": entry["cypher"], "reads": terms_read(query.algebra),
                              "query_sha": self.digests[query_file]})
        try:
            needs = {str(self.cfg.expand(t)) for t in texts(use.get("needs", []), f"{where}: needs")}
            accepts = {str(self.cfg.expand(t)): r for t, r in use.get("accepts", {}).items()}
        except build.cpr.ConfigError:
            raise BadInput(f"{where}: needs or accepts has a term whose prefix is not in the configuration") from None
        texts(accepts.values(), f"{where}: accepts")
        return {"name": use["name"], "questions": questions, "needs": needs, "accepts": accepts}


# ---- questions ---------------------------------------------------------------------------

def rewrite(ca, fields, expected, kinds):
    """The contract's expectation, with each value of a datatype in kinds as the graph stores it."""
    def changed(text):
        term = ca.read_expected(text)
        return ca.term_key(loose(term) if kind(term) in kinds else term)
    if isinstance(fields["expected"], str):
        return changed(fields["expected"])
    return dataclasses.replace(expected, expected=[[changed(t) for t in row] for row in fields["expected"]])


def graph_rows(question, session):
    """The Cypher's rows as RDF terms, in the order of the contract's variables."""
    try:
        answer = session.run(question["cypher"])
        if set(answer.keys()) != set(question["names"]):
            raise NoAnswer("the Cypher returns other columns than the contract's variables")
        return [[native_term(record[n]) for n in question["names"]] for record in answer]
    except server_error() as exc:   # the server refused or stopped this query; the other questions still count
        raise NoAnswer(f"Neo4j refused or stopped the query: {exc.code}") from None


def ask(ca, question, release, session, accepted, every):
    """The question's result on the release and on the graph, and whether the graph's values were compared loosely.

    accepted and every are pairs of datatypes, in the release and in the graph: those a reason covers, and all."""
    path, fields, expected, sha = (question[k] for k in ("path", "fields", "expected", "sha"))

    def judged(expectation, source=None):
        try:
            r = ca.evaluate(path, fields, expectation, sha, release, False, source)
            if r["query_sha256"] != question["query_sha"]:
                raise BadInput("a question changed while it was asked; run this again when nothing writes to it")
            return {k: r.get(k) for k in ("status", "diagnostic", "observed", "mismatch")}
        except ca.Invalid as exc:
            return no_answer(str(exc).replace(f"{path.parent}/", ""))

    def no_answer(why, diagnostic="no-answer"):
        return {"status": "fail", "diagnostic": diagnostic, "observed": None, "mismatch": why}
    if fields["graph_scope"] == "named":
        nothing = no_answer("the graph does not keep named graphs", "named-graphs-not-kept")
        return nothing, nothing, False
    by_release = judged(expected)
    try:
        rows = graph_rows(question, session)
    except NoAnswer as exc:
        return by_release, no_answer(str(exc)), False
    by_graph = judged(expected, lambda *_: rows)
    if by_graph["status"] == "pass":
        return by_release, by_graph, False

    def as_stored(pairs):
        before, after = {a for a, _ in pairs}, {b for _, b in pairs}
        return judged(rewrite(ca, fields, expected, before),
                      lambda *_: [[loose(t) if kind(t) in after else t for t in row] for row in rows])
    again = as_stored(accepted)
    if again["status"] == "pass":
        return by_release, again, True
    if as_stored(every)["status"] == "pass":
        by_graph = {**by_graph, "diagnostic": "changed-value"}
    return by_release, by_graph, False


def judge_use(ca, use, uses, release, terms, session, pinned):
    results, reads = [], set(use["needs"])
    for wanted in use["needs"] | set(use["accepts"]):
        if wanted not in terms:
            raise BadInput(f"use {use['name']}: needs or accepts has a term that is in neither the release nor the "
                           "graph")
    unnamed = set()
    classes = {t for t, v in terms.items() if v["is_class"]}
    for question in use["questions"]:
        named = question["reads"] & set(terms)
        read = set(terms) if EVERY_TERM in question["reads"] else named | (
            classes if EVERY_CLASS in question["reads"] else set())
        reads |= read
        unnamed |= {t for t in named if t not in use["accepts"] and not re.search(
            rf"(?<!\w){re.escape(graph_name(t, uses))}(?!\w)", question["cypher"])}
        accepted, every = ({pair for t in some for pair in terms[t]["changed_datatypes"]}
                           for some in (read & set(use["accepts"]), read))
        by_release, by_graph, changed = ask(ca, question, release, session, accepted, every)
        results.append({"question": question["fields"]["question"], "cypher": question["file"],
                        "inference": question["fields"]["inference"], "basis": question["fields"]["basis"],
                        "expected": question["fields"]["expected"], "release": by_release, "graph": by_graph,
                        "compared_as_changed": changed, "reads": sorted(map(uses.cfg.curies, read))})
    broken = sorted(t for t in reads if terms[t]["counts"].keys() & {"lost", "added"})
    unaccepted = sorted(t for t in reads - set(use["accepts"]) if terms[t]["counts"].keys() & {"changed", "inferred"})
    answered = all(r[side]["status"] == "pass" for r in results for side in ("release", "graph"))
    return {"use": use["name"], "result": verdict(pinned, answered, bool(broken), bool(unaccepted), bool(unnamed)),
            "questions": results, **{k: list(map(uses.cfg.curies, v)) for k, v in (
                ("lost_or_added", broken), ("changed_without_a_reason", unaccepted),
                ("not_named_in_cypher", sorted(unnamed)))},
            "accepts": {uses.cfg.curies(t): r for t, r in sorted(use["accepts"].items())}}


def graph_name(iri, uses):
    try:
        return build.shorten(URIRef(iri), uses.cfg, uses.sep)
    except ValueError:
        return f"<{iri}>"


def not_expressed(uses, terms):
    """What the release says and this kind of graph cannot say, whatever was loaded."""
    out = []
    if len(uses.data["release"]) > 1:
        out.append("Which release file a statement came from. Module tags (add-on F) can record it.")
    if uses.inferred:
        out.append("Which statements were asserted and which were inferred.")
    changed = sorted(uses.cfg.curies(t) for t, v in terms.items() if v["counts"].get("changed"))
    if changed:
        out.append(f"The exact datatype or spelling of values of {', '.join(changed)}.")
    logic = sorted(uses.cfg.curies(str(t)) for t in REASONING if str(t) in terms)
    if logic:
        out.append(f"The conclusions that follow from {', '.join(logic)}. The graph draws none, even from the "
                   "statements that it kept.")
    return out


# ---- the report and the command ----------------------------------------------------------

def report_place(path, uses):
    """Refuse a place where the loss report could replace a file or be published with a repository."""
    if "reviewer" not in uses.data:
        raise BadInput("a loss report needs reviewer and permitted_by in the uses file")
    full = Path(path).resolve()
    if os.path.lexists(path):
        raise BadInput("the report's path exists; a report is never replaced")
    if not full.parent.is_dir():
        raise BadInput("the report's folder does not exist")
    if any((folder / ".git").exists() for folder in full.parents):
        raise BadInput("the report's path is inside a Git working tree, where it could be published")


def write_report(path, report):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(json.dumps(report, indent=2, ensure_ascii=False) + "\n")


def replay(uses, session):
    """The loss report: the pin, each use's result, each term's counts, and what the graph cannot say."""
    ca, release = checker(), Graph()
    for statement in uses.asserted:
        release.add(statement)
    before = lv.hash_graph(session, uses.sep)[0]
    held, unknown = read_graph(session, uses.cfg, uses.sep)
    terms = compare(uses.asserted, uses.inferred, held, ca.term_key)
    pinned = before == uses.pin["determinism_hash_sorted"]
    results = [judge_use(ca, u, uses, release, terms, session, pinned) for u in uses.uses]
    for name in uses.digests:   # a contract's query is read again for each answer
        uses.read(name)
    if lv.hash_graph(session, uses.sep)[0] != before:
        raise BadInput("the graph changed while it was read; run this again when nothing writes to it")
    return {"report": REPORT, "read_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "reviewer": uses.data.get("reviewer"), "permitted_by": uses.data.get("permitted_by"),
            "graph": {"hash": before, "pinned_hash": uses.pin["determinism_hash_sorted"], "is_the_pinned_one": pinned},
            "inputs_sha256": uses.digests, "uses": results, "not_expressed": not_expressed(uses, terms),
            "names_no_prefix_explains": unknown,
            "terms": {uses.cfg.curies(t): {"in_graph": graph_name(t, uses), **v} for t, v in sorted(terms.items())}}


def tell(report):
    print(f"graph: {q('the pinned one' if report['graph']['is_the_pinned_one'] else 'NOT the pinned one')}")
    for use in report["uses"]:
        print(f"{q(use['result'].upper())} {q(use['use'])}")
        for r in use["questions"]:
            for side in ("release", "graph"):
                print(f"  {q(r[side]['status'])} {q(r['question'])} on the {q(side)} "
                      f"{q(r[side]['diagnostic'] or 'as-expected')}")
        for field, text in (("lost_or_added", "terms it reads lost or gained statements"),
                            ("changed_without_a_reason",
                             "terms it reads have changed or inferred values, with no reason given"),
                            ("not_named_in_cypher", "terms of the SPARQL are not named in the Cypher")):
            if use[field]:
                print(f"  {q(len(use[field]))} {q(text)}")


def main(argv):
    for name in ("rdflib", "neo4j"):   # their warnings quote values, names and queries, which are for the report
        logging.getLogger(name).setLevel(logging.CRITICAL)
    warnings.simplefilter("ignore")
    try:
        opts, positional = build.options(argv, multi=(), flags=())
        if len(positional) != 1 or "--env" not in opts or opts.keys() - {"--env", "--report", "--query-timeout"}:
            raise BadInput("usage: replay.py <uses.toml> --env <file> [--report <new.json>] "
                           "[--query-timeout <seconds>]")
        from copy_graph import read_env_file
        timeout, values, uses = lv.query_timeout(opts), read_env_file(opts["--env"]), Uses(positional[0])
        if "--report" in opts:
            report_place(opts["--report"], uses)
    except BadInput as exc:
        print(f"ERROR {q(exc)}", file=sys.stderr)
        return 2
    except (OSError, ValueError) as exc:
        print(f"ERROR {q(error_line('the arguments or the env file could not be read', exc))}", file=sys.stderr)
        return 2
    try:
        from neo4j import GraphDatabase
        # Neo4j warns about a name that the graph lacks, and the driver would print it: that is for the report.
        with GraphDatabase.driver(values["NEO4J_URI"], auth=(values["NEO4J_USERNAME"], values["NEO4J_PASSWORD"]),
                                  notifications_min_severity="OFF") as d:
            with d.session(database=values.get("NEO4J_DATABASE"), default_access_mode="READ") as session:
                report = replay(uses, lv.Timed(session, timeout))
        tell(report)
        if "--report" in opts:
            write_report(opts["--report"], report)
            print("the loss report is written, for the named reviewer only")
    except BadInput as exc:
        print(f"ERROR {q(exc)}", file=sys.stderr)
        return 2
    except Exception as exc:   # the driver's or the file system's; its text can hold an address or a value
        print(f"ERROR {q(error_line('the graph could not be read or the report could not be written', exc))}",
              file=sys.stderr)
        return 2
    results = {u["result"] for u in report["uses"]}
    return 1 if "fail" in results else 3 if "blocked" in results else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
