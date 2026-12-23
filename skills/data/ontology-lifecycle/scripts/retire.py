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
    so does every later one. No successor is itself deprecated, and a newest release says something about it. For a
    release: a later release of the module
  - for terms: every release after the old one keeps every statement that the old one made about the term. It adds only
    the marks of the deprecation, rdfs:seeAlso, dcterms:modified, sh:deactivated, and change, history or editorial
    notes. A statement that holds both ways, such as owl:equivalentProperty, is about both terms, and an axiom of OWL
    without a name is about every term that it names. What a reasoner concludes from other terms is not compared
  - the old release, unaltered, in the releases folder
  - the approval of this stage by the approver, given for exactly this plan
unsupported  maintenance ends. It needs all of the above, and
  - a notice to every consumer that runs the module or relies on the subject, notice_days before end_support. A later
    one will do for a consumer that attested since then that it does not rely on the subject. An accepted risk replaces
    no notice, and only a consumer that had left by end_support needs none
  - end_support has come
  - its own approval
retired      active use ends. It needs all of the above, and
  - retire_on has come, and it is not before end_support
  - no consumer that runs the module relies on the subject, and each one attested its record after its notice. Or the
    owner of a consumer accepted exactly the reliance that the check lists, until a day that has not passed. Nobody can
    accept what a consumer runs and nobody can look at
  - a register whose statement that all users are listed is not out of date, and no user record that is
  - no newest release of a module relies on the subject, itself or through a package that it leads to
  - the history questions, answered as agreed by the old release with the packages that it selects. For each term, one
    that fails without the term
  - its own approval

A consumer relies on a term when one of these holds, whether it runs the module or not:
  - its record names the term, or another term whose definition rests on it, or no term of what it runs of the module
  - a package that it runs, or that one of these leads to, uses the term
  - a question in its record fails without the term, on what it runs, or names the term, or has no contract
A package uses a term when any of its statements names it: as subject, predicate, object or datatype, or in the query of
a shape. Three things are no use: the term's own definition in its own module, a pointer such as dcterms:replaces, and
the definition of another deprecated term, unless that is a shape that is not switched off. What names that other term
uses both, also when its manifest does not name the module of that term. A query that puts an IRI together while it runs
is not seen through.
It relies on a release when a package that it runs leads to it. A package leads to every one that its manifest requires,
and so on. All of them have to pass the check of the ontology skill. A consumer has left when its record says that it is
retired since a day that has come, and was attested on that day or later. That is a fact of the past, so it needs no
newer attestation.

Exit 0: the stage may be in force, and the last line says "may be". 1: something is missing; each NO line says what.
2: an input or argument is not valid.
"""
import argparse
import hashlib
import json
import os
import sys
from datetime import date
from pathlib import Path

sys.dont_write_bytecode = True   # before the first import from another skill: this script leaves no file behind
SKILLS = Path(__file__).resolve().parents[2]
sys.path.append(str(SKILLS / "ontology-change" / "scripts"))
try:
    import impact
    from reading import (A_DAY, A_LIST, A_NAME, A_TABLE, A_TEXT, SHA256, BadInput, Inputs, one_of, sibling, table,
                         tables)
    from rdflib import OWL, RDF, RDFS, SH, SKOS, BNode, Literal, URIRef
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
STAGES = ("deprecated", "unsupported", "retired")
COVERS = {   # the fields of the plan that each stage adds to what its approval is about
    "deprecated": ("id", "asked_by", "approver", "releases", "module", "before", "now", "terms", "ground",
                   "replacement"),
    "unsupported": ("register", "questions", "end_support", "notice_days", "notice"),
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
        "history": (tables, "a list of tables")}, ("notice", "accepted_risk", "history"))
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
    if set(instead.get("terms", {})) - set(plan["terms"]):
        raise BadInput(f"{where}, replacement: terms names something that is not being retired")
    if set(instead.get("terms", {}).values()) & set(plan["terms"]):
        raise BadInput(f"{where}, replacement: a successor is itself being retired")
    for name, fields in (("notice", {"consumer": A_NAME, "told_on": A_DAY, "by": A_TEXT, "evidence": A_TEXT}),
                         ("accepted_risk", {"consumer": A_NAME, "by": A_TEXT, "on": A_DAY, "until": A_DAY,
                                            "covers": A_VERSION["manifest"], "words": A_TEXT}),
                         ("history", {"question": A_TEXT, "contract": A_TEXT})):
        key = "question" if name == "history" else "consumer"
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
        if not self.folder.is_dir():
            raise BadInput(f"{folder} is not a folder")
        for path in self.folder.rglob("*"):
            if path.is_symlink() and path.is_dir():
                raise BadInput(f"{path} is a link to a folder; put the folder itself there, or nobody sees it change")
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
            for path in sorted((self.folder / module / version).rglob("*")):
                if path.is_file():
                    self.inputs.read(path)
            self.problems[module, version] = [f.replace(str(self.folder), "releases") for f in
                                              self.checker.check_package(str(self.folder), module, version)]
        return self.problems[module, version]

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
        """The files that are loaded together for these packages, {module: version}: of each module that they require
        only the highest release counts, as the ontology skill selects it."""
        asked = {}
        for module, version in roots.items():
            for name, wanted in self.asks(module, version).items():
                asked[name] = max(asked.get(name, wanted), wanted, key=self.checker.version_key)
        chosen = {*roots.items(), *self.checker.closure(str(self.folder), asked).items()}
        return [self.folder / m / v / name for m, v in sorted(chosen) for name in (f"{m}.ttl", "shapes.ttl")]

    def newest(self):
        """The newest release of each module, and a newer candidate when there is one."""
        for module, found in sorted(self.versions.items()):
            issued = [v for v in found if "-" not in v]
            yield from ((module, v) for v in dict.fromkeys([*issued[-1:], found[-1]]))

    def statements(self, module, version):
        """What a package says. A statement that holds both ways is there both ways, whichever way it was written."""
        if (module, version) not in self.graphs:
            paths = [self.folder / module / version / name for name in (f"{module}.ttl", "shapes.ttl")]
            said = {t[1:] for t in impact.load(paths).statements()}
            self.graphs[module, version] = said | {
                (o, p, s) for s, p, o in said if p in BOTH_WAYS and not isinstance(o, Literal)}
        return self.graphs[module, version]

    def read(self, found):
        """Every statement of these packages as (package, statement, what it names). A query names what it names after
        its prefixes are applied, and None when it cannot be read."""
        key = tuple(sorted(found))
        if key not in self.named:
            said = [(here, t) for here in key for t in self.statements(*here)]
            links = {}
            for _, (s, p, o) in said:
                links.setdefault((s, p), set()).add(o)
            self.named[key] = [(here, t, names(t, links)) for here, t in said]
        return self.named[key]


def names(statement, links):
    s, p, o = statement
    if p in POINTERS:
        return set()
    if not isinstance(o, Literal):
        return {p, o}
    return {p, o.datatype} - {None} | (query_names(str(o), prefixes(s, links)) if p in QUERIES else set())


def prefixes(node, links):
    """The prefixes that a query of a shape may use: what its sh:prefixes declares, there or in what that imports."""
    out, seen, waiting = {}, set(), list(links.get((node, SH.prefixes), ()))
    while waiting:
        here = waiting.pop()
        if here not in seen:
            seen.add(here)
            waiting += links.get((here, OWL.imports), ())
            for d in links.get((here, SH.declare), ()):
                for prefix in links.get((d, SH.prefix), ()):
                    out |= {str(prefix): str(ns) for ns in links.get((d, SH.namespace), ())}
    return out


def query_names(text, bound):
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


def is_axiom(statements, term):
    """Whether statements without a name say something about a term in the words of OWL, such as which properties
    exclude each other. A shape uses the term, and so does a record that holds a value of it or is one of its kind."""
    return any(str(x).startswith(str(OWL)) for _, p, o in statements for x in (p, o)) and not is_shape(
        statements) and not any(p == term or (p, o) == (RDF.type, term) for _, p, o in statements)


def about(said, term):
    """All that defines a term: what is said of it, and each axiom without a name that names it."""
    found, inner = block(said, term), {o for _, _, o in said}
    for root in {s for s, _, _ in said if isinstance(s, BNode)} - inner:
        axiom = block(said, root)
        if any(term in t for t in axiom) and is_axiom(axiom, term):
            found |= axiom
    return found


def meaning(said, term, marks=()):
    """What about() finds, as {(subject, predicate, object)} in words. Whatever has no name is written out in full,
    because the name that it gets in one file says nothing in another. marks are left out."""
    said = about({t for t in said if t[0] != term or t[1] not in marks}, term)

    def words(node, inside=()):
        if not isinstance(node, BNode):
            return node.n3()
        return "[...]" if node in inside else "[ " + " ; ".join(sorted(
            f"{p.n3()} {words(o, (*inside, node))}" for s, p, o in said if s == node)) + " ]"

    inner = {o for _, _, o in said}
    return {(words(s), str(p), words(o)) for s, p, o in said if s not in inner or not isinstance(s, BNode)}


def off(said, node):
    """Whether what is said of a node checks nothing: it is no shape, or one that is switched off."""
    return not is_shape(block(said, node)) or (node, SH.deactivated, Literal(True)) in said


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
        self.there = {name: c for name, c in sorted(self.consumers.items()) if not has_left(
            c["status"] == "retired", c.get("retired_on", as_of).toordinal(), c["attested_on"].toordinal(),
            as_of.toordinal())}
        # Only for the consumers that run the module, rely on the subject, or may: why they rely on it, what an accepted
        # risk has to cover, and what cannot be looked at.
        self.reasons, self.covers, self.unseen = {}, {}, {}
        for name, consumer in sorted(self.consumers.items()):
            self.lean(name, consumer)

    def lean(self, name, consumer):
        """Why this consumer relies on the subject, or why nobody can say that it does not."""
        outside = set(self.register.get("independent", {})) - set(self.packages.versions)
        roots = {m: use["deployed"] for m, use in consumer["uses"].items() if m not in outside}
        found, unseen = self.packages.reach(*roots.items())
        runs, why, asked = any(m == self.plan["module"] for m, _ in found), [], {}
        if not self.gone:
            why += [f"what it runs leads to {' '.join(self.target)}"] if self.target in found else []
        elif unseen:
            why += [f"it lists {t}" for t in sorted({URIRef(t) for t in consumer["terms"]} & self.gone)]
        else:
            said = self.packages.read(found)
            uses, unread = self.users(found)
            why += self.listing(consumer, roots, found) + [f"it runs {line}" for line in uses]
            unseen = unread   # it is empty until here
            touched = runs or any(named & {None, *self.gone} for _, _, named in said)
            why += self.asking(consumer, self.packages.selected(roots), touched, asked)
        if why or unseen or runs:
            self.reasons[name], self.unseen[name] = why, unseen
            self.covers[name] = hashlib.sha256(json.dumps(
                [self.plan["terms"], why, sorted([m, v, self.packages.pin(m, v)] for m, v in found),
                 asked], sort_keys=True).encode()
            ).hexdigest()

    def listing(self, consumer, roots, found):
        """What the terms in its record say, or leave open."""
        said = self.packages.read(self.around(found))
        listed = {URIRef(t) for t in consumer["terms"]}
        out = [f"it lists {t}" + ("" if t in self.gone else ", which rests on it")
               for t in sorted(listed & rests_on(said, self.gone))]
        for root in roots.items():
            below, _ = self.packages.reach(root)
            if any(m == self.plan["module"] for m, _ in below):
                own = [root] if root[0] == self.plan["module"] else below
                if not listed & {s for here in own for s, _, _ in self.packages.statements(*here)}:
                    out.append(f"it lists no term of {root[0]}, so nobody can say what of it it uses")
        return out

    def around(self, found):
        """These packages and every newest release: a manifest can fail to say what a package takes a term from."""
        return {*found, *(here for here in self.packages.newest() if not self.packages.wrong(*here))}

    def users(self, found):
        """(what in these packages uses a term that is to be retired, what in them nobody can read). The term's own
        definition stays, and so does another deprecated term that names it. What names that one still rests on both."""
        wide = self.around(found)
        said = self.packages.read(wide)
        lost, kept, idle, out, unread = {None, *self.gone}, set(), {}, set(), set()
        for here in wide:
            all_ = self.packages.statements(*here)
            for term in self.gone if here[0] == self.plan["module"] else ():
                kept |= {(here, t) for t in about(all_, term)} | {
                    (here, (o, p, s)) for s, p, o in block(all_, term) if p in BOTH_WAYS}
                if not off(all_, term):
                    out.add((here, f"{term} is itself a shape that still checks"))
            for term in {s for s, p, o in all_ if p == OWL.deprecated and o == Literal(True)} - self.gone:
                if off(all_, term):
                    idle |= {(here, t): term for t in block(all_, term)}
        size = 0
        while size != len(lost):
            size = len(lost)
            lost |= {idle[here, t] for here, t, named in said if (here, t) in idle and (here, t) not in kept
                     and named & lost}
        for here, t, named in said:
            if (here, t) in kept or (here, t) in idle:
                continue
            if None in named:
                unread.add((here, "the query of a shape cannot be read, so nobody can say what it uses"))
            elif named & lost or t[0] in self.gone and t[1] not in MARKS:
                user = t[0] if isinstance(t[0], URIRef) else "a shape or restriction"
                out.add((here, f"{user} still uses a term that is to be retired"))
        return tuple([f"{' '.join(here)}: {says}" for here, says in sorted(x) if here in found] for x in (out, unread))

    def ask(self, entry, home, paths):
        """How a question is answered on these files, the terms that its query names, and those it fails without."""
        result, _, reads = impact.answer(self.checker, entry, home, impact.load(paths), self.inputs)
        named = {t for t in self.gone if str(t) in map(str, reads)}
        if result["status"] != "pass":
            return result, named, set()
        return result, named, {t for t in self.gone if impact.answer(
            self.checker, entry, home, impact.load(paths).without(t), self.inputs)[0]["status"] != "pass"}

    def asking(self, consumer, paths, touched, asked):
        """What the questions in its record need. asked gets the digests of their contracts and queries."""
        for name in consumer["questions"]:
            entry = self.questions.get(name, {})
            if "contract" not in entry:
                yield f"it asks {name}, which has no contract in the catalogue, so nobody can say what that rests on"
                continue
            asked[name] = [self.inputs.digest(p) for p in contract_files(self, entry, self.catalogue.parent)]
            result, named, fails = self.ask(entry, self.catalogue.parent, paths)
            if result["status"] != "pass" and (touched or named):
                yield f"it asks {name}, which what it runs does not answer as agreed: {result['diagnostic']}"
            yield from (f"it asks {name}, which needs {t}" for t in sorted(named | fails))

    def attested_since(self, name):
        """Whether a consumer attested its record after its notice."""
        return name in self.told and self.told[name]["told_on"] < self.consumers[name]["attested_on"] <= self.as_of


def contract_files(facts, entry, home):
    path, asked, _, _ = impact.contract(facts.checker, entry, home, facts.inputs)
    return path, path.parent / asked["query"]


def rests_on(said, terms):
    """These terms, and everything whose definition names one of them, directly or through others."""
    back = {}
    for _, (s, _, _), named in said:
        for n in named:
            back.setdefault(n, set()).add(s)
    found, waiting = set(terms), list(terms)
    while waiting:
        new = back.get(waiting.pop(), set()) - found
        found |= new
        waiting += new
    return found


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
    if versions.index(new["version"]) <= versions.index(old["version"]):
        yield f"{new['version']} is not later than {old['version']}"
        return
    later = versions[versions.index(old["version"]) + 1:]
    wrong = [p for v in [old["version"], *later] for p in packages.wrong(module, v)]
    if wrong:
        yield from wrong
        return
    was = packages.statements(module, old["version"])
    newest = {s for here in packages.newest() if not packages.wrong(*here) for s, _, _ in packages.statements(*here)}
    for name in plan["terms"]:
        term, had = URIRef(name), meaning(was, URIRef(name))
        if not had:
            yield f"{module} {old['version']} says nothing about {name}"
        successor = plan["replacement"].get("terms", {}).get(name)
        if "guidance" in plan["replacement"] and successor is None:
            yield f"the replacement names no successor for {name}"
        if successor and URIRef(successor) not in newest:
            yield f"no newest release of a module says anything about the successor {successor}"
        for version in later:
            all_ = packages.statements(module, version)
            says = about(all_, term)
            lost = had - meaning(all_, term)
            if lost:
                yield (f"{module} {version} dropped or changed {len(lost)} statements about {name}: an "
                       "identifier keeps its meaning")
            added = {p for _, p, _ in meaning(all_, term, MARKS) - meaning(was, term, MARKS)}
            if added:
                yield (f"{module} {version} adds {', '.join(sorted(added))} to {name}: only marks and notes may be "
                       "added, or old records come to mean something else")
            if versions.index(version) < versions.index(new["version"]):
                continue
            if {o for s, p, o in says if (s, p) == (term, OWL.deprecated)} != {Literal(True)}:
                yield f"{module} {version} does not mark {name} as deprecated"
            if successor and (URIRef(successor), OWL.deprecated, Literal(True)) in all_:
                yield f"{module} {version} marks the successor {successor} as deprecated too"
            named = {o for s, p, o in says if (s, p) == (term, DCTERMS.isReplacedBy)}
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
        yield from (f"what {name} runs cannot be looked at: {problem}" for problem in facts.unseen[name])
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
    lines = {}
    for root in facts.packages.newest():
        found, problems = facts.packages.reach(root)
        lines |= dict.fromkeys(problems)
        if facts.gone and not problems:
            uses, unread = facts.users(found)
            lines |= dict.fromkeys(uses + unread)
        if not facts.gone and facts.target in found:
            lines[f"{' '.join(root)} leads to {' '.join(facts.target)}"] = None
    return list(lines)


def history(facts):
    """Ask the old release the agreed questions, on the packages that it selects."""
    if not facts.plan["history"]:
        return ["no question shows that the old release still answers"]
    _, wrong = facts.packages.reach(facts.target)
    if wrong:
        return wrong
    paths, proven = facts.packages.selected(dict([facts.target])), set()
    for entry in facts.plan["history"]:
        entry = {"id": entry["question"], "contract": entry["contract"]}
        result, _, fails = facts.ask(entry, facts.home, paths)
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
    return sorted(str(p) for name in ("releases", "register") for p in (home / plan[name]).rglob("*"))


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
        changed += [os.path.relpath(p, home) for p in sorted({*there} ^ {*listing(plan, home)})]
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
    sys.exit(main())
