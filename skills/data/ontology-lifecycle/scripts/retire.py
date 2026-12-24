#!/usr/bin/env python3
"""Say whether terms, or a whole release, may be deprecated, lose support, or be retired now, and what is missing.

Run (uv run --no-project --python=">=3.11" --with rdflib --with pyshacl python retire.py ...):
  retire.py digest <plan.toml> --stage STAGE              print the digest that an approval of this stage names
  retire.py check <plan.toml> --stage STAGE [--approvals <approvals.toml>] [--as-of YYYY-MM-DD]
                                                          STAGE is deprecated, unsupported or retired

It reads files and changes none. It keeps no state, so the same question can be asked again after the retirement. A
consumer that comes back, or an acceptance that runs out, then makes the answer "no". A checker item of watch.py can
ask it on every scan. It needs the ontology, ontology-change and ontology-validation skills beside this one.

The plan ("ontology-retirement/1", example in templates/) names the module, the last release with the subject in use
(before) and the present one (now), both pinned by the digest of their manifests. The subject is the listed terms, or
the whole release "before" when terms is []. The approvals ("retirement-approvals/1") hold one [[approval]] per stage,
with stage, digest, by, on and words. The digest covers every field of the plan that the stage rests on, those of the
stages before it, and the files that they name. So notices can be added after the deprecation was approved, and a
changed ground makes every approval stale.

deprecated   new use is discouraged. It needs
  - a ground with evidence, and one that is not "inactive": a quiet log shows that nobody was seen, not that nobody is
    there
  - guidance to a replacement, or the reason why there is none
  - for terms: the present release marks each one owl:deprecated and names its successor with dcterms:isReplacedBy, and
    so does every later one. A newest release says something about each successor, and none of them, in any module,
    marks it as deprecated. For a release: a later release of the module
  - for terms: every release after the old one keeps every statement that the old one made about the term. It adds only
    the marks of the deprecation, rdfs:seeAlso, dcterms:modified, sh:deactivated, and change, history or editorial
    notes. Values are compared as they are written, and things without a name by how they hang together. A statement
    that holds both ways, such as owl:equivalentProperty, is about both terms, and an axiom of OWL without a name is
    about every term that it names. What a reasoner concludes from other terms is not compared
  - the old release, unaltered, in the releases folder. It and the present one were issued: a candidate is no release
  - the approval of this stage by the approver, given for exactly this plan
unsupported  maintenance ends. It needs all of the above, and
  - a notice to every consumer that runs the module or relies on the subject, notice_days before end_support. One that
    was told stays in the check, whatever its record says now. A later
    one will do for a consumer that attested since then that it does not rely on the subject. An accepted risk replaces
    no notice, and only a consumer that had left by end_support needs none
  - end_support has come
  - all that a consumer runs and asks can be looked at. Nobody can accept what cannot
  - its own approval
retired      active use ends. It needs all of the above, and
  - retire_on has come, and it is not before end_support
  - no consumer that runs the module relies on the subject, and each one attested its record after its notice. Or the
    owner of a consumer accepted exactly the reliance that the check lists, until a day that has not passed
  - a register whose statement that all users are listed is not out of date, and no user record that is
  - no newest release of a module relies on the subject, itself or through a package that it leads to
  - the history questions, answered as agreed by the old release with the packages that it selects. For each term, one
    that fails without the term
  - its own approval

A consumer relies on a term when one of these holds, whether it runs the module or not:
  - its record names the term, or one that passes a use of it on, or no term of what it runs of the module
  - a package that it runs, or that one of these leads to, uses the term
  - a question in its record names the term or one that passes a use of it on, or fails without one of them or without
    all of them, on what it runs
A package uses a term when any of its statements names it: as subject, predicate, object or datatype, or in the query
of a shape. Only marks, pointers such as dcterms:replaces, and what the term's own module says of the term itself are
no use; a term that is itself a shape is a use until it is switched off. The script does not judge whether another
statement does harm. It lists each thing that names the term, with a digest, and the approver may let it stay with a
[[still_named]] entry: covers is that digest, and passes_on says whether to use that thing is to use the term. A
property that is defined by the term passes a use on; a list of old terms does not. What passes a use on then counts as
the term does. The digest is of all that the package says of the thing, with the prefixes that its queries have there,
and not of the version. Two things without a name have two digests, also when they say the same. So it holds for a
later release that says the same, and for a consumer that runs one. A shape is read with the packages that its own
package selects, and with those that a consumer or a newest release selects together. A query that puts an IRI together
while it runs is not seen through. It relies on a release when a package that it runs leads to it; its questions are
not read for that. Answers are judged by check_answer.py of the ontology-validation skill, which takes "001" and "1"
for the same number. All RDF files of a package are read, by their suffix, and for the questions only its Turtle and
its shapes. <module>.jsonld is taken for the copy that the package builder makes; any other JSON-LD stops the check. A
package leads to every one that its manifest requires, and so on. All of them have to pass the check of the ontology
skill, to have one header in their Turtle, with one version IRI and their own version as owl:versionInfo, and to
require the same in its header as in the manifest. A consumer has left when its record says that it is retired since a
day that has come, and was attested on that day or later. That is a fact of the past, so it needs no newer attestation.

Exit 0: the stage may be in force, and the last line says "may be". 1: something is missing; each NO line says what.
2: an input or argument is not valid.
"""
import argparse
import hashlib
import json
import os
import sys
from collections import Counter
from datetime import date
from pathlib import Path

sys.dont_write_bytecode = True   # before the first import from another skill: this script leaves no file behind
SKILLS = Path(__file__).resolve().parents[2]
sys.path.append(str(SKILLS / "ontology-change" / "scripts"))
try:
    import impact
    import rdflib
    from reading import (A_DAY, A_LIST, A_NAME, A_TABLE, A_TEXT, SHA256, BadInput, Inputs, one_of, sibling,
                         table, tables, tree)
    from rdflib import OWL, RDF, RDFS, SH, SKOS, BNode, Graph, Literal, URIRef
    from rdflib.compare import to_canonical_graph
    from rdflib.namespace import DCTERMS
    from rdflib.plugins.sparql.algebra import translateQuery
    from rdflib.plugins.sparql.parser import parseQuery
except ImportError as exc:
    sys.exit(f"retire.py needs rdflib, pyshacl and the ontology-change skill beside this one, in {SKILLS}: {exc}")

PLAN, APPROVALS = "ontology-retirement/1", "retirement-approvals/1"
POINTERS = {DCTERMS.replaces, DCTERMS.isReplacedBy, RDFS.seeAlso}   # to name a term with these is not to use it
MARKS = {OWL.deprecated, DCTERMS.isReplacedBy, DCTERMS.modified, RDFS.seeAlso, SKOS.changeNote, SKOS.historyNote,
         SKOS.editorialNote, SH.deactivated}   # what a later release may add to a term and leave its meaning
BOTH_WAYS = {OWL.sameAs, OWL.differentFrom, OWL.equivalentProperty, OWL.equivalentClass, OWL.inverseOf,
             OWL.disjointWith, OWL.propertyDisjointWith, OWL.complementOf, SKOS.exactMatch, SKOS.closeMatch,
             SKOS.relatedMatch, SKOS.related}   # says as much about its object as about its subject
QUERIES = {SH.select, SH.ask, SH.construct}
# The axioms of OWL 2 that have no name of their own: by their kind, or by what their first statement says
NAMELESS = {OWL.AllDisjointClasses, OWL.AllDisjointProperties, OWL.AllDifferent, OWL.NegativePropertyAssertion,
            OWL.Axiom}
AXIOMS = {RDFS.subClassOf, RDFS.subPropertyOf, OWL.equivalentClass, OWL.equivalentProperty, OWL.disjointWith,
          OWL.propertyDisjointWith, OWL.hasKey}
RDF_FILES = {".ttl", ".turtle", ".nt", ".n3", ".nq", ".nquads", ".trig", ".trix", ".rdf", ".owl"}
WITH_PREFIXES = URIRef("urn:retire:with-prefixes")   # joins a query to its prefixes where a mention is digested
STAGES = ("deprecated", "unsupported", "retired")
COVERS = {   # the fields of the plan that each stage adds to what its approval is about
    "deprecated": ("id", "asked_by", "approver", "releases", "module", "before", "now", "terms", "ground",
                   "replacement"),
    "unsupported": ("register", "questions", "end_support", "notice_days", "notice", "still_named"),
    "retired": ("retire_on", "accepted_risk", "history", "retention")}
KINDS = ("replaced", "wrong", "duplicate", "scope-ended", "inactive")
A_VERSION = {"version": A_TEXT, "manifest": (lambda v: isinstance(v, str) and bool(SHA256.fullmatch(v)),
                                             "the SHA-256 of its manifest.json")}


# ---- the rules ---------------------------------------------------------------------------

def grounded(kinds: list[str]) -> bool:
    """A quiet usage log is no ground on its own, however often it is given."""
    return any(kind != "inactive" for kind in kinds)


def settled(relies: bool, attested_after_notice: bool, risk_accepted: bool) -> bool:
    """Whether one consumer that runs the module stands in the way no longer."""
    return risk_accepted or (not relies and attested_after_notice)


def told_in_time(told_on: int, end: int, needed: int, relies: bool, attested_after_notice: bool) -> bool:
    """When a consumer was told, when support ends and how long the notice has to be, all in days. A late notice harms
    nobody who has since said that it does not rely on the subject."""
    return end - told_on >= needed or (not relies and attested_after_notice)


def has_left(retired: bool, retired_on: int, attested_on: int, as_of: int) -> bool:
    """Whether a record shows that its consumer is gone: somebody said so on that day or later."""
    return retired and retired_on <= attested_on <= as_of


# ---- reading -----------------------------------------------------------------------------

def read_plan(inputs, path):
    where = inputs.name(path)
    plan = table(inputs.read(path), where, "retirement", PLAN, {
        "id": A_NAME, "asked_by": A_TEXT, "approver": A_TEXT, "releases": A_TEXT, "register": A_TEXT,
        "questions": A_TEXT, "module": A_NAME, "before": A_TABLE, "now": A_TABLE, "terms": A_LIST,
        "end_support": A_DAY, "retire_on": A_DAY,
        "notice_days": (lambda v: type(v) is int and v >= 0, "a whole number of days"), "retention": A_TABLE,
        "ground": (lambda v: tables(v) and bool(v), "at least one table"), "replacement": A_TABLE,
        "notice": (tables, "a list of tables"), "accepted_risk": (tables, "a list of tables"),
        "still_named": (tables, "a list of tables"), "history": (tables, "a list of tables")},
        ("notice", "accepted_risk", "still_named", "history"))
    for side in ("before", "now"):
        table(plan[side], f"{where}, {side}", None, None, A_VERSION)
    table(plan["retention"], f"{where}, retention", None, None, {"words": A_TEXT, "allowed_by": A_TEXT, "on": A_DAY})
    for ground in plan["ground"]:
        table(ground, f"{where}, ground", None, None, {"kind": one_of(*KINDS), "words": A_TEXT, "evidence": A_TEXT})
    instead = plan["replacement"]
    table(instead, f"{where}, replacement", None, None,
          {"guidance": A_TEXT, "terms": A_TABLE, "none_because": A_TEXT}, ("guidance", "terms", "none_because"))
    if ("guidance" in instead) == ("none_because" in instead) or "terms" in instead and "guidance" not in instead:
        raise BadInput(f"{where}, replacement: give guidance, or none_because, and not both")
    table(instead.get("terms", {}), f"{where}, replacement, terms", None, None,
          {name: A_TEXT for name in instead.get("terms", {})})
    if set(instead.get("terms", {})) - set(plan["terms"]):
        raise BadInput(f"{where}, replacement: terms names something that is not being retired")
    if set(instead.get("terms", {}).values()) & set(plan["terms"]):
        raise BadInput(f"{where}, replacement: a successor is itself being retired")
    for name, fields in (("notice", {"consumer": A_NAME, "told_on": A_DAY, "by": A_TEXT, "evidence": A_TEXT}),
                         ("accepted_risk", {"consumer": A_NAME, "by": A_TEXT, "on": A_DAY, "until": A_DAY,
                                            "covers": A_VERSION["manifest"], "words": A_TEXT}),
                         ("still_named", {"covers": A_VERSION["manifest"], "words": A_TEXT, "passes_on": (
                             lambda v: isinstance(v, bool), "true or false")}),
                         ("history", {"question": A_TEXT, "contract": A_TEXT})):
        key = {"history": "question", "still_named": "covers"}.get(name, "consumer")
        for entry in plan.setdefault(name, []):
            table(entry, f"{where}, {name}", None, None, fields)
        if len({e[key] for e in plan[name]}) != len(plan[name]):
            raise BadInput(f"{where}: two {name} tables name the same {key}")
    if plan["retire_on"] < plan["end_support"]:
        raise BadInput(f"{where}: retire_on is before end_support")
    return plan


def digest_of(plan, stage, inputs, home, checker, packages):
    """What an approval of this stage is about: the plan so far, every file that this part of it names, and for the
    history every package that the old release leads to."""
    fields = [f for s in STAGES[:STAGES.index(stage) + 1] for f in COVERS[s]]
    paths = [g["evidence"] for g in plan["ground"]] + [plan["replacement"].get("guidance")]
    paths += [n["evidence"] for n in plan["notice"]] if "notice" in fields else []
    named, pinned = {p: inputs.digest(home / p) for p in paths if p is not None}, {}
    if "history" in fields:
        for entry in plan["history"]:
            entry = {"id": entry["question"], "contract": entry["contract"]}
            path, asked, _, _ = impact.contract(checker, entry, home, inputs)
            named |= {inputs.name(p): inputs.digest(p) for p in (path, path.parent / asked["query"])}
        found, _ = packages.reach((plan["module"], plan["before"]["version"]))
        pinned = {f"{m} {v}": packages.pin(m, v) for m, v in found}
    said = json.dumps([{f: plan[f] for f in fields}, named, pinned], sort_keys=True, default=str)
    return hashlib.sha256(said.encode()).hexdigest()


def read_approvals(inputs, path):
    where = inputs.name(path)
    found = table(inputs.read(path), where, "approvals", APPROVALS, {"approval": (tables, "a list of tables")})
    out = {}
    for entry in found["approval"]:
        table(entry, f"{where}, approval", None, None, {
            "stage": one_of(*STAGES), "digest": A_VERSION["manifest"], "by": A_TEXT, "on": A_DAY, "words": A_TEXT})
        if entry["stage"] in out:
            raise BadInput(f"{where}: two approvals of {entry['stage']}")
        out[entry["stage"]] = entry
    return out


# ---- the packages ------------------------------------------------------------------------

class Packages:
    """Every package in the releases folder. A folder without a manifest counts as one too, and as a wrong one."""

    def __init__(self, folder, inputs):
        self.folder, self.inputs, self.checker = Path(folder), inputs, sibling("ontology", "check_packages")
        self.versions, self.graphs, self.problems, self.named = {}, {}, {}, {}
        for module, version in self.checker.on_disk(str(self.folder)):
            self.versions.setdefault(module, []).append(version)
        for found in self.versions.values():
            found.sort(key=self.checker.version_key)

    def pin(self, module, version):
        """What identifies a package, or None when it has no manifest."""
        path = self.folder / module / version / "manifest.json"
        return self.inputs.digest(path) if path.is_file() else None

    def wrong(self, module, version):
        """What the ontology skill says against a package. Every file of it counts as read."""
        if version not in self.versions.get(module, ()):
            return [f"there is no package {module} {version}"]
        if (module, version) not in self.problems:
            for path in tree(self.folder / module / version):
                if path.is_file():
                    self.inputs.read(path)
            self.problems[module, version] = [f.replace(str(self.folder), "releases") for f in
                                              self.checker.check_package(str(self.folder), module, version)]
            if not self.problems[module, version]:
                self.problems[module, version] = [f"{module} {version} {why}" for why in self.odd(module, version)]
        return self.problems[module, version]

    def odd(self, module, version):
        """What keeps this script from reading a package that is whole."""
        for path in tree(self.folder / module / version):
            if path.suffix.lower() in (".jsonld", ".json-ld") and path.name != f"{module}.jsonld":
                yield f"holds {path.name}, and JSON-LD cannot be looked at here: ship it as Turtle"

        def header(m, v):
            return impact.header(impact.load([self.folder / m / v / f"{m}.ttl"]), m, v)

        _, requires, wrong = header(module, version)
        if wrong:
            yield wrong
            return
        needed = {package: header(*package) for package in self.asks(module, version).items()}
        bad = [" ".join(package) for package, (_, _, wrong) in sorted(needed.items()) if wrong]
        if bad:
            yield f"requires {', '.join(bad)}, without a proper header"
        elif requires != {own for own, _, _ in needed.values()}:
            yield "requires other versions in its header than in its manifest"

    def asks(self, module, version):
        """What a package requires, or nothing when its manifest cannot be read: wrong() says so."""
        try:
            return self.checker.read_manifest(str(self.folder), module, version).get("depends_on") or {}
        except (OSError, ValueError):
            return {}

    def reach(self, *roots):
        """These packages and every one that their manifests lead to, and all that is wrong with any of them."""
        found, waiting = {}, list(roots)
        while waiting:
            here = waiting.pop(0)
            if here not in found:
                found[here] = self.wrong(*here)
                waiting += self.asks(*here).items()
        return list(found), [p for wrong in found.values() for p in wrong]

    def selected(self, roots):
        """The packages that are loaded together for these ones, {module: version}: of each module only the highest
        release counts, as the ontology skill selects it."""
        return sorted(self.checker.closure(str(self.folder), roots).items())

    def files(self, roots):
        return [self.folder / m / v / name for m, v in self.selected(roots) for name in (f"{m}.ttl", "shapes.ttl")]

    def loads(self, roots):
        """Every package that these lead to, each with the packages that may be loaded with it: those that it selects
        itself, and those that all of these select together. A shape takes its prefixes from there."""
        found, together = self.reach(*roots.items())[0], tuple(self.selected(roots))
        return {(here, tuple(self.selected(dict([here])))) for here in found} | {
            (here, together) for here in together}

    def newest(self):
        """The newest release of each module, and a newer candidate when there is one."""
        for module, found in sorted(self.versions.items()):
            issued = [v for v in found if "-" not in v]
            yield from ((module, v) for v in dict.fromkeys([*issued[-1:], found[-1]]))

    def statements(self, module, version):
        """What a package says, in all its RDF files. A statement that holds both ways is there both ways, whichever way
        it was written. What has no name gets one that no other package uses."""
        if (module, version) not in self.graphs:
            paths = [p for p in tree(self.folder / module / version) if p.suffix.lower() in RDF_FILES]
            # As it is written: "001" and "1" are one number and two different answers to a query
            kept, rdflib.NORMALIZE_LITERALS = rdflib.NORMALIZE_LITERALS, False
            try:
                said = {tuple(BNode(f"{module} {version} {x}") if isinstance(x, BNode) else x for x in t[1:])
                        for t in impact.load(paths).statements()}
            finally:
                rdflib.NORMALIZE_LITERALS = kept
            self.graphs[module, version] = said | {
                (o, p, s) for s, p, o in said if p in BOTH_WAYS and not isinstance(o, Literal)}
        return self.graphs[module, version]

    def read(self, here, beside):
        """What a package says when it is loaded with these ones, as {owner: (what its statements name, its queries as
        (subject, text and prefixes))}. A query names what it names after its prefixes are applied, and None when it
        cannot be read. A mark or a pointer names nothing."""
        said = self.statements(*here)
        key = here, beside if any(p in QUERIES for _, p, _ in said) else None
        if key not in self.named:
            links, above, out = {}, {}, {}
            for package in {here, *(key[1] or ())}:
                for s, p, o in self.statements(*package):
                    links.setdefault((s, p), set()).add(o)
            for s, _, o in said:
                if isinstance(o, BNode):
                    above.setdefault(o, set()).add(s)
            for s, p, o in said:
                bound = prefixes(s, links) if p in QUERIES and isinstance(o, Literal) else {}
                for owner in owners(s, above):
                    named, queries = out.setdefault(owner, (set(), set()))
                    if p not in MARKS | POINTERS:
                        named |= names(p, o, bound)
                    if p in QUERIES:
                        queries.add((s, json.dumps([str(o), sorted(bound.items())])))
            self.named[key] = out
        return self.named[key]


def owners(node, above):
    """Whom a statement is about: its subject, or everything that leads to a subject without a name. When nothing with a
    name does, it is about the first thing without one."""
    found, seen, waiting = set(), set(), [node]
    while waiting:
        node = waiting.pop()
        if node not in seen:
            seen.add(node)
            waiting += above.get(node, ()) if isinstance(node, BNode) else ()
            if not isinstance(node, BNode) or not above.get(node):
                found.add(node)
    return found or {min(seen)}


def names(p, o, bound):
    if not isinstance(o, Literal):
        return {p, o}
    return {p, o.datatype} - {None} | (query_names(str(o), bound) if p in QUERIES else set())


def prefixes(node, links):
    """The prefixes that a query of a shape may use: what its sh:prefixes declares, there or in what that imports. One
    that is declared in two ways stands for None: nobody can say what it means."""
    out, seen, waiting = {}, set(), list(links.get((node, SH.prefixes), ()))
    while waiting:
        here = waiting.pop()
        if here not in seen:
            seen.add(here)
            waiting += links.get((here, OWL.imports), ())
            for d in links.get((here, SH.declare), ()):
                for prefix in map(str, links.get((d, SH.prefix), ())):
                    for ns in map(str, links.get((d, SH.namespace), ())):
                        out[prefix] = ns if out.get(prefix, ns) == ns else None
    return out


def query_names(text, bound):
    if None in bound.values():
        return {None}
    try:
        return set(map(URIRef, impact.mentioned(translateQuery(parseQuery(text), initNs=bound).algebra, set())))
    except Exception:   # the parser raises many kinds; whatever it is, nobody can say what the query names
        return {None}


def block(said, node):
    """What a set of statements says about a node, with the blank nodes that belong to it."""
    found, waiting = set(), [node]
    while waiting:
        node = waiting.pop()
        for t in said:
            if t[0] == node and t not in found:
                found.add(t)
                if isinstance(t[2], BNode):
                    waiting.append(t[2])
    return found


def is_shape(statements):
    return any(str(x).startswith(str(SH)) for _, p, o in statements for x in (p, o))


def meaning(said, term):
    """All that gives a term its meaning: what is said of it apart from marks and notes, and each axiom without a name
    that names it."""
    found = block({t for t in said if t[0] != term or t[1] not in MARKS}, term)
    for root in {s for s, p, o in said if isinstance(s, BNode) and (
            p in AXIOMS or p == RDF.type and o in NAMELESS)}:
        axiom = block(said, root)
        if any(term in (*t, getattr(t[2], "datatype", None)) for t in axiom):
            found |= axiom
    return found


def parts(said):
    """Statements as {part: how often it is there}, in words. A part is one statement, or all that hang together by
    things without a name."""
    of, out = {}, Counter()
    for t in said:
        nodes = [x for x in (t[0], t[2]) if isinstance(x, BNode)]
        part = {t}.union(*(of.get(x, ()) for x in nodes))
        of |= {x: part for s, _, o in part for x in (s, o) if isinstance(x, BNode)}
        if not nodes:
            out[in_words(part)] += 1
    return out + Counter(map(in_words, {id(part): part for part in of.values()}.values()))


def in_words(said):
    """Statements in words that are the same for everything that says the same."""
    return frozenset((s.n3(), str(p), o.n3()) for s, p, o in to_canonical_graph(graph_of(said)))


def graph_of(said):
    graph = Graph()
    for t in said:
        graph.add(t)
    return graph


def says_yes(said, node, p):
    """Whether a statement answers yes, as true or as 1."""
    return any(isinstance(o, Literal) and o.value is True for s, q, o in said if (s, q) == (node, p))


def off(said, node):
    """Whether what is said of a node checks nothing: it is no shape, or one that is switched off."""
    return not is_shape(block(said, node)) or says_yes(said, node, SH.deactivated)


# ---- the conditions ----------------------------------------------------------------------

class Facts:
    """All that a check looks at, with what each consumer relies on."""

    def __init__(self, plan, as_of, inputs, home, packages):
        self.plan, self.as_of, self.inputs, self.home, self.packages = plan, as_of, inputs, home, packages
        self.checker = sibling("ontology-validation", "check_answer")
        self.gone = {URIRef(t) for t in plan["terms"]}
        self.target = (plan["module"], plan["before"]["version"])
        self.register, self.consumers = impact.read_register(inputs, home / plan["register"])
        self.catalogue = home / plan["questions"]
        self.questions = impact.read_catalogue(inputs, self.catalogue)
        self.told = {n["consumer"]: n for n in plan["notice"]}
        self.problems, self.fresh = {}, set()   # what is wrong with the newest releases, and all that they load
        for root in packages.newest():
            _, wrong = packages.reach(root)
            self.problems |= dict.fromkeys(wrong)
            self.fresh |= set() if wrong else packages.loads(dict([root]))
        in_use = {load for roots in map(self.runs, self.consumers.values())
                  if not packages.reach(*roots.items())[1] for load in packages.loads(roots)}
        # The terms, and what the approver says passes a use of them on, each with the module that describes it
        self.standing_in = {t: plan["module"] for t in self.gone}
        self.staying = {}   # the mentions, there or in what a consumer runs, that the approver let stay
        let = {e["covers"]: e["passes_on"] for e in plan["still_named"]}
        while True:
            self.staying = {k: (owner, here[0]) for k, here, owner, _ in self.mentions(in_use | self.fresh)
                            if k in let}
            more = {o: module for k, (o, module) in self.staying.items()
                    if let[k] and isinstance(o, URIRef) and o not in self.standing_in}
            if not more:
                break
            self.standing_in |= more
        self.there = {name: c for name, c in sorted(self.consumers.items()) if not has_left(
            c["status"] == "retired", c.get("retired_on", as_of).toordinal(), c["attested_on"].toordinal(),
            as_of.toordinal())}
        # Only for the consumers that were told, run the module, rely on the subject, or may: why they rely on it, what
        # an accepted risk has to cover, and what cannot be looked at.
        self.reasons, self.covers, self.unseen = {}, {}, {}
        for name, consumer in sorted(self.consumers.items()):
            self.lean(name, consumer)

    def runs(self, consumer):
        """The packages that its record names, {module: version}, without the modules that are no packages here."""
        outside = set(self.register.get("independent", {})) - set(self.packages.versions)
        return {m: use["deployed"] for m, use in consumer["uses"].items() if m not in outside}

    def lean(self, name, consumer):
        """Why this consumer relies on the subject, or why nobody can say that it does not."""
        roots = self.runs(consumer)
        found, unseen = self.packages.reach(*roots.items())
        runs, why, asked = any(m == self.plan["module"] for m, _ in found), [], {}
        if not self.gone:
            why += [f"what it runs leads to {' '.join(self.target)}"] if self.target in found else []
        elif unseen:
            why += [f"it lists {t}" for t in sorted({URIRef(t) for t in consumer["terms"]} & self.gone)]
        else:
            loads = self.packages.loads(roots)
            uses = [f"it runs {line}" for key, _, _, line in self.mentions(loads) if key not in self.staying]
            why += self.listing(consumer, roots) + uses
            unseen = self.unread(loads)   # it is empty until here
            touched = runs or bool(uses)
            unseen += [f"it asks {q}, which has no contract in the catalogue" for q in consumer["questions"]
                       if "contract" not in self.questions.get(q, {})]
            why += self.asking(consumer, self.packages.files(roots), touched, asked, unseen)
        if why or unseen or runs or name in self.told:
            self.reasons[name], self.unseen[name] = why, unseen
            self.covers[name] = hashlib.sha256(json.dumps(
                [self.plan["terms"], why, sorted([m, v, self.packages.pin(m, v)] for m, v in found),
                 asked], sort_keys=True).encode()
            ).hexdigest()

    def listing(self, consumer, roots):
        """What the terms in its record say, or leave open."""
        listed = {URIRef(t) for t in consumer["terms"]}
        out = [f"it lists {t}" + ("" if t in self.gone else ", which rests on it")
               for t in sorted(listed & {*self.standing_in})]
        for root in roots.items():
            below, _ = self.packages.reach(root)
            if any(m == self.plan["module"] for m, _ in below):
                own = [root] if root[0] == self.plan["module"] else below
                if not listed & {s for here in own for s, _, _ in self.packages.statements(*here)}:
                    out.append(f"it lists no term of {root[0]}, so nobody can say what of it it uses")
        return out

    def mentions(self, loads):
        """Whatever in these packages names a term that is to be retired, or one that passes a use of it on, as (what
        letting it stay covers, package, owner, words). Only the module's own description of the term is none, unless it
        is a shape that still checks. What is covered is all that the package says of the owner, with the prefixes that
        each of its queries has there, and not the version. Of things without a name that say the same, the second is
        another one than the first."""
        found = {}
        for here, beside in loads:
            alike, said = Counter(), self.packages.statements(*here)
            for owner, (named, queries) in self.packages.read(here, beside).items():
                home, hit = self.standing_in.get(owner) == here[0], sorted(named & {*self.standing_in} - {None})
                own = home and owner in self.gone
                more = named and owner in self.standing_in and not home   # another module says more of it than a mark
                if own and off(said, owner) or not (own or hit or more):
                    continue
                content = block(said, owner) | {(s, WITH_PREFIXES, Literal(query)) for s, query in queries}
                words = json.dumps([here[0], sorted(in_words(content))])
                alike[words] += 1
                key = hashlib.sha256(f"{alike[words]} {words}".encode()).hexdigest()
                name = owner if isinstance(owner, URIRef) else "something without a name"
                says = ("is itself a shape that still checks" if own else f"still names {', '.join(hit)}" if hit else
                        "gets more said about it here than a mark")
                found[key, here] = key, here, owner, f"{' '.join(here)}: {name} {says}"
        return sorted(found.values(), key=lambda m: (m[3], m[0]))

    def unread(self, loads):
        return [f"{' '.join(here)}: the query of a shape cannot be read, so nobody can say what it uses" for here in
                sorted({load[0] for load in loads if any(None in n for n, _ in self.packages.read(*load).values())})]

    def ask(self, entry, home, paths):
        """How a question is answered on these files, the terms that its query names, those that it fails without, and
        whether it fails without all of them together: each of two may do for the other."""
        def answer(*without):
            graph = impact.load(paths)
            for term in without:
                graph.without(term)
            return impact.answer(self.checker, entry, home, graph, self.inputs)

        result, _, reads = answer()
        named = {t for t in self.standing_in if str(t) in reads}
        if result["status"] != "pass":
            return result, named, set(), False
        fails = {t for t in self.standing_in if answer(t)[0]["status"] != "pass"}
        return result, named, fails, bool(fails) or answer(*self.standing_in)[0]["status"] != "pass"

    def asking(self, consumer, paths, touched, asked, unseen):
        """What the questions in its record need. asked gets the digests of their contracts and queries, and unseen the
        questions that the answer checker does not run."""
        for name in consumer["questions"]:
            entry = self.questions.get(name, {})
            if "contract" not in entry:
                continue
            asked[name] = [self.inputs.digest(p) for p in contract_files(self, entry, self.catalogue.parent)]
            result, named, fails, together = self.ask(entry, self.catalogue.parent, paths)
            if result["status"] == "blocked" and (touched or named):
                unseen.append(f"it asks {name}, which cannot be checked: {result['diagnostic']}")
            elif result["status"] != "pass" and (touched or named):
                yield f"it asks {name}, which what it runs does not answer as agreed: {result['diagnostic']}"
            yield from (f"it asks {name}, which needs {t}" for t in sorted(named | fails))
            if together and not fails:
                yield f"it asks {name}, which needs one of {', '.join(sorted(self.standing_in))}"

    def attested_since(self, name):
        """Whether a consumer attested its record after its notice."""
        return name in self.told and self.told[name]["told_on"] < self.consumers[name]["attested_on"] <= self.as_of


def contract_files(facts, entry, home):
    path, asked, _, _ = impact.contract(facts.checker, entry, home, facts.inputs)
    return path, path.parent / asked["query"]


def why_and_what_instead(facts):
    plan = facts.plan
    if not grounded([g["kind"] for g in plan["ground"]]):
        yield "the only ground is inactivity: a quiet log does not show that nobody relies on it"
    for path in [g["evidence"] for g in plan["ground"]] + [plan["replacement"].get("guidance")]:
        if path is not None and not facts.inputs.read(facts.home / path).strip():
            yield f"{path} is empty"


def kept_and_marked(facts):
    """The old release is whole. Every later one keeps what the terms meant, and from the present one on each says that
    they are deprecated."""
    plan, packages = facts.plan, facts.packages
    module, old, new = plan["module"], plan["before"], plan["now"]
    versions = packages.versions.get(module, [])
    for side in (old, new):
        if side["version"] not in versions:
            yield f"there is no package {module} {side['version']}"
            return
        if packages.pin(module, side["version"]) != side["manifest"]:
            yield f"{module} {side['version']} is not the package that the plan names"
        if "-" in side["version"]:
            yield f"{module} {side['version']} is a candidate, and only a release that was issued counts"
    if versions.index(new["version"]) <= versions.index(old["version"]):
        yield f"{new['version']} is not later than {old['version']}"
        return
    later = versions[versions.index(old["version"]) + 1:]
    wrong = [p for v in [old["version"], *later] for p in packages.wrong(module, v)]
    if wrong:
        yield from wrong
        return
    was = packages.statements(module, old["version"])
    newest = {here: packages.statements(*here) for here in packages.newest() if not packages.wrong(*here)}
    for name in plan["terms"]:
        term, had = URIRef(name), meaning(was, URIRef(name))
        notes = block({t for t in was if t[0] != term or t[1] in MARKS - {OWL.deprecated, DCTERMS.modified}}, term)
        if not had | notes:
            yield f"{module} {old['version']} says nothing about {name}"
        successor = plan["replacement"].get("terms", {}).get(name)
        if "guidance" in plan["replacement"] and successor is None:
            yield f"the replacement names no successor for {name}"
        if successor and not any(URIRef(successor) == s for here, said in newest.items() if "-" not in here[1]
                                 for s, _, _ in said):
            yield f"no newest release of a module says anything about the successor {successor}"
        for here, said in newest.items():
            if successor and here[0] != module and says_yes(said, URIRef(successor), OWL.deprecated):
                yield f"{' '.join(here)} marks the successor {successor} as deprecated too"
        for version in later:
            all_ = packages.statements(module, version)
            says, has = {t for t in all_ if t[0] == term}, meaning(all_, term)
            lost, added = parts(had | notes) - parts(has | block(all_, term)), parts(has) - parts(had)
            if lost:
                yield (f"{module} {version} dropped or changed {lost.total()} statements about {name}: an "
                       "identifier keeps its meaning")
            if added:
                what = {p for part in added for s, p, _ in part if s == term.n3()}
                yield (f"{module} {version} adds {', '.join(sorted(what)) or 'an axiom'} to {name}: only marks and "
                       "notes may be added, or old records come to mean something else")
            if versions.index(version) < versions.index(new["version"]):
                continue
            marks = [getattr(o, "value", None) for _, p, o in says if p == OWL.deprecated]
            if not marks or any(mark is not True for mark in marks):
                yield f"{module} {version} does not mark {name} as deprecated"
            if successor and says_yes(all_, URIRef(successor), OWL.deprecated):
                yield f"{module} {version} marks the successor {successor} as deprecated too"
            named = {o for _, p, o in says if p == DCTERMS.isReplacedBy}
            if named != ({URIRef(successor)} if successor else set()):
                yield (f"{module} {version} names {', '.join(sorted(o.n3() for o in named)) or 'no successor'} "
                       f"for {name}")


def told(facts):
    plan = facts.plan
    for name in sorted(set(facts.told) - set(facts.consumers)):
        yield f"{name} was told and is not in the register; keep the record of a retired consumer"
    for name, notice in sorted(facts.told.items()):
        if not facts.inputs.read(facts.home / notice["evidence"]).strip():
            yield f"{notice['evidence']} is empty"
    for name, why in facts.reasons.items():
        left = name not in facts.there
        if not left:
            yield from (f"what {name} uses cannot be looked at: {problem}" for problem in facts.unseen[name])
        if left and facts.consumers[name]["retired_on"] <= plan["end_support"]:
            continue   # it was gone before support ended
        if name not in facts.told:
            yield f"{name} was not told"
            continue
        day = facts.told[name]["told_on"]
        if day > facts.as_of:
            yield f"the notice to {name} is of a day to come"
        elif not told_in_time(day.toordinal(), plan["end_support"].toordinal(), plan["notice_days"],
                              bool(why or facts.unseen[name]) and not left, facts.attested_since(name)):
            yield f"{name} was told on {day}, and it has to be {plan['notice_days']} days before the end"
    if facts.as_of < plan["end_support"]:
        yield f"support ends on {plan['end_support']}"


def nobody_left(facts):
    plan, as_of = facts.plan, facts.as_of
    if as_of < plan["retire_on"]:
        yield f"the day of retirement is {plan['retire_on']}"
    found, = impact.coverage(facts.register, list(facts.there.values()), {plan["module"]}, as_of)
    if found["list"] in ("unknown", "stale"):
        yield f"nobody states now that every consumer of {plan['module']} is registered: the list is {found['list']}"
    risks = {r["consumer"]: r for r in plan["accepted_risk"]}
    for name in sorted(set(risks) - set(facts.consumers)):
        yield f"a risk was accepted for {name}, which is not in the register"
    for name, consumer in facts.there.items():
        old = impact.out_of_date(consumer["attested_on"], as_of, facts.register["attest_days"])
        if old:
            yield f"the record of {name} is out of date: attested on {consumer['attested_on']}, {old}"
    for name, why in facts.reasons.items():
        if name not in facts.there:
            continue
        risk, owner = risks.get(name), facts.there[name]["owner_role"]
        against = [] if risk is None else [says for bad, says in (
            (risk["by"] != owner, f"only {owner} may accept it"),
            (not risk["on"] <= as_of <= risk["until"], "it is not for today"),
            (risk["covers"] != facts.covers[name], "it covers something else")) if bad]
        if not settled(bool(why), facts.attested_since(name), risk is not None and not against):
            yield ((f"{name} still relies on it, as far as anybody can see: {'; '.join(why)}. "
                    f"Its owner could accept this, as {facts.covers[name]}"
                    if why else f"{name} has not said since its notice that it does not rely on it")
                   + "".join(f". The accepted risk does not count: {says}" for says in against))


def nothing_new_uses_it(facts):
    """No newest release relies on the subject, itself or through a package that it leads to."""
    yield from facts.problems
    if not facts.gone:
        yield from (f"{' '.join(root)} leads to {' '.join(facts.target)}" for root in facts.packages.newest()
                    if facts.target in facts.packages.reach(root)[0])
        return
    yield from facts.unread(facts.fresh)
    yield from (f"{line}. If it may stay, the plan can say so in still_named, as {key}"
                for key, _, _, line in facts.mentions(facts.fresh) if key not in facts.staying)


def history(facts):
    """Ask the old release the agreed questions, on the packages that it selects."""
    if not facts.plan["history"]:
        return ["no question shows that the old release still answers"]
    _, wrong = facts.packages.reach(facts.target)
    if wrong:
        return wrong
    paths, proven = facts.packages.files(dict([facts.target])), set()
    for entry in facts.plan["history"]:
        entry = {"id": entry["question"], "contract": entry["contract"]}
        result, _, fails, _ = facts.ask(entry, facts.home, paths)
        proven |= fails
        if result["status"] != "pass":
            wrong.append(f"the old release no longer answers {entry['id']} as agreed: {result['diagnostic']}")
    return wrong + [f"no history question depends on {term}, so nothing shows that its past can be read"
                    for term in sorted(facts.gone - proven)]


def approved(plan, digest, approvals, stage, as_of):
    entry = approvals.get(stage)
    if entry is None:
        yield f"{stage} was not approved"
    elif entry["by"] != plan["approver"]:
        yield f"{stage} was approved by {entry['by']}, and only {plan['approver']} may"
    elif entry["digest"] != digest:
        yield f"the approval of {stage} is for another plan, or a file or package that it rests on has changed"
    elif entry["on"] > as_of:
        yield f"the approval of {stage} is of a day to come"


def missing(facts, approvals, stage):
    """Everything that stands in the way of a stage, in the order of the stages."""
    conditions = {"deprecated": (why_and_what_instead, kept_and_marked), "unsupported": (told,),
                  "retired": (nobody_left, nothing_new_uses_it, history)}
    for name in STAGES[:STAGES.index(stage) + 1]:
        for condition in conditions[name]:
            yield from condition(facts)
        digest = digest_of(facts.plan, name, facts.inputs, facts.home, facts.checker, facts.packages)
        yield from approved(facts.plan, digest, approvals, name, facts.as_of)


def listing(plan, home):
    """Every path in the two folders that are read as a whole: a file that is added has no digest to change."""
    return [str(p) for name in ("releases", "register") for p in tree(home / plan[name])]


# ---- commands ----------------------------------------------------------------------------

def main(argv=None):
    p = argparse.ArgumentParser(prog="retire.py", description=__doc__.split("\n")[0])
    sub = p.add_subparsers(dest="command", required=True)
    asked, check = sub.add_parser("digest"), sub.add_parser("check")
    for command in (asked, check):
        command.add_argument("plan")
        command.add_argument("--stage", required=True, choices=STAGES)
    check.add_argument("--approvals")
    check.add_argument("--as-of", type=date.fromisoformat, default=None)
    try:
        args = p.parse_args(argv)
    except SystemExit as exc:
        return 2 if exc.code else 0
    try:
        home = Path(args.plan).resolve().parent
        inputs = Inputs(home)   # it reads the plan by the path as given, and so notices when that leads elsewhere
        plan, as_of = read_plan(inputs, args.plan), getattr(args, "as_of", None) or date.today()
        there, packages = listing(plan, home), Packages(home / plan["releases"], inputs)
        if args.command == "digest":
            print(digest_of(plan, args.stage, inputs, home, sibling("ontology-validation", "check_answer"),
                            packages))
            return 0
        approvals = read_approvals(inputs, args.approvals) if args.approvals else {}
        found = list(missing(Facts(plan, as_of, inputs, home, packages), approvals, args.stage))
        changed = [n for n, now in inputs.again().items() if now != inputs.found[n]]
        changed += [Path(os.path.relpath(p, home)).as_posix() for p in sorted({*there} ^ {*listing(plan, home)})]
        if changed:
            raise BadInput(f"{', '.join(changed)} changed while it was being read; run again")
    except (BadInput, OSError) as exc:
        print(f"ERROR {exc}", file=sys.stderr)
        return 2
    subject = ", ".join(plan["terms"]) or f"{plan['module']} {plan['before']['version']}"
    print("".join(f"NO {line}\n" for line in found)
          + f"{plan['id']}: {subject} {'may not be' if found else 'may be'} {args.stage} on {as_of}")
    return 1 if found else 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):   # the same bytes on every computer
        stream.reconfigure(encoding="utf-8", errors=stream.errors)
    sys.exit(main())
