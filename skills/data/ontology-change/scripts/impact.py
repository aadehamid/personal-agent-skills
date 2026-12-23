#!/usr/bin/env python3
"""Show what a proposed change to an ontology would do to the questions and the consumers that rely on it.

Run (uv run --no-project --python=">=3.11" --with rdflib --with pyshacl python impact.py ...):
  impact.py pin <file or package folder>...           print the digest that an assessment names each one by
  impact.py assess <assessment.toml> [--as-of YYYY-MM-DD] [--report <new.json>]
                                                      compare the baseline with a trial candidate, and say who breaks
  impact.py check <assessment.toml> --report <old.json>
                                                      build the same report again, and say whether the old one holds

Nothing is applied: the script reads the baseline and the candidate and writes only a new report file. It needs the
ontology and ontology-validation skills beside this one, whose checkers it runs.

It reads three kinds of TOML files (examples in templates/). Paths are relative to the file that names them.
  the assessment      "change-assessment/1", one per request (assessment.toml): who asks, the go-ahead, the proposed
                      class, and the exact baseline, candidate and data. The baseline and the candidate are each either
                      packages under a releases folder, or the files of an ontology that somebody else publishes.
  the register        "consumer-register/1" (register.toml) in a folder with one "ontology-consumer/1" file per
                      consumer (consumer.toml): the only list of who uses what. Every .toml file in it is read.
  the catalogue       "question-catalogue/1" (questions.toml): every competency question, each with its answer
                      contract of the ontology-validation skill, or what it waits for.
  and optionally      a map of formally checked properties, read as assurance.py reads it.

What it does:
  1. Resolves the exact packages of both sides from their manifests, with every package that asks for each one. A
     package that is missing, altered or not the pinned one, a cycle, an import that nothing here declares, and two
     paths that ask for two versions are all left open; it never picks a version. The packages that a consumer uses
     outside the two sides are looked up in the baseline's releases folder and get the same checks.
  2. Lists the terms that differ, and runs every question of the catalogue on both sides with the same data. A question
     tests a term when it fails on the baseline without that term; to name the term is not enough.
  3. Checks each consumer's records against the shapes of both sides. A record that no shape with a constraint looks at
     tests nothing.
  4. Gives each consumer a state: "breaks" (an answer it relies on changed, or its records no longer fit), "unknown"
     (something about it is not settled, for example its record is out of date, a question has no contract, or it uses a
     changed term that none of its questions tests), "kept" (everything it relies on was tested and held), or "apart"
     (it uses no module that changed or requires a changed one, and names no changed term or answer). What nothing
     tests about a consumer that is apart is listed as "untested". An added field that breaks a consumer is a breaking
     change like any other.
  5. Says for each changed module whether the register's list of consumers is complete. An empty list proves nothing
     until somebody states that there are none.

The verdict is "breaks" when an answer changed or a consumer breaks, "unsettled" when something is open, and "keeps"
otherwise. The class (patch, minor, major) is the proposed one, raised where the evidence asks for it and never
lowered: a broken answer, anything unsettled, a removed or deprecated term, or a meaning that is not surely kept makes
it major, whatever the requester says.

The report holds the resolved packages, the results on both sides, the paths from each change to each consumer, what is
open, the step to go on with, and the digest of every file before and after the run. It has no time in it except
--as-of, so the same inputs give the same report; "check" uses that.

Exit 0: the change keeps every answer and consumer, or the old report still holds. 1: it breaks something, or the old
report no longer holds. 3: nothing is seen to break but something is unsettled. 2: an input or argument is not valid.
"""
import argparse
import hashlib
import json
import os
import platform
import re
import sys
import tomllib
import warnings
from datetime import date, datetime
from pathlib import Path

import rdflib
from rdflib import BNode, Graph, Literal, URIRef
from rdflib.compare import to_canonical_graph
from rdflib.graph import DATASET_DEFAULT_GRAPH_ID
from rdflib.namespace import DCTERMS, OWL, RDF, RDFS, SH, SKOS
from rdflib.paths import Path as PropertyPath
from pyshacl.constraints import ALL_CONSTRAINT_PARAMETERS
from pyshacl.shapes_graph import ShapesGraph

import assurance
from assurance import BadInput, is_text

ASSESSMENT, REGISTER = "change-assessment/1", "consumer-register/1"
CONSUMER, CATALOGUE, REPORT = "ontology-consumer/1", "question-catalogue/1", "change-impact/1"
CLASSES = ("patch", "minor", "major")
SHA256 = re.compile(r"[0-9a-f]{64}")
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")
BLANK = re.compile(r"\b[nN][0-9a-f]{32}(b\d+)?\b")   # the name that rdflib gives a blank node, new in each run
# What every release changes in its header, whatever else it changes.
VERSION_FIELDS = {OWL.versionIRI, OWL.versionInfo, OWL.priorVersion, DCTERMS.requires, DCTERMS.issued, DCTERMS.modified}
CONSTRAINTS = set(ALL_CONSTRAINT_PARAMETERS) - {SH.ignoredProperties, SH.qualifiedValueShape,
                                                SH.qualifiedValueShapesDisjoint}
ZERO_ASKS_NOTHING = {SH.minCount, SH.qualifiedMinCount, SH.minLength, SH.closed, SH.uniqueLang}   # or false
WORDING = {RDFS.label, RDFS.comment, SKOS.prefLabel, SKOS.altLabel, SKOS.definition, SKOS.example, SKOS.note,
           SKOS.scopeNote, SKOS.editorialNote, SKOS.changeNote, SKOS.historyNote, DCTERMS.description}


def sibling(skill, module):
    """A checker of another skill, which must stand beside this one."""
    scripts = Path(__file__).resolve().parents[2] / skill / "scripts"
    if str(scripts) not in sys.path:
        sys.path.append(str(scripts))
    try:
        return __import__(module)
    except ImportError as exc:
        raise BadInput(f"needs the {skill} skill beside this one, at {scripts}: {exc}") from None


# ---- the rules ---------------------------------------------------------------------------

def consumer_state(reached: bool, broken: bool, gaps: bool) -> str:
    """test_impact.consumer_rule states this rule for CrossHair."""
    return "breaks" if broken else "unknown" if gaps else "kept" if reached else "apart"


def verdict(broken: bool, unsettled: bool) -> str:
    return "breaks" if broken else "unsettled" if unsettled else "keeps"


def needed_class(proposed: int, structure: int, meaning_kept: bool, result: str) -> int:
    """The class a change needs, as a place in CLASSES. test_impact.class_rule states this rule for CrossHair."""
    if result != "keeps" or not meaning_kept:
        return 2
    return max(proposed, structure)


# ---- reading -----------------------------------------------------------------------------

class Inputs:
    """Every file this run reads, by its path from the assessment's folder, with the digest of what was read."""

    def __init__(self, home):
        self.home, self.found = Path(home).resolve(), {}

    def name(self, path):
        return Path(os.path.relpath(Path(path).resolve(), self.home)).as_posix()

    def read(self, path):
        try:
            data = Path(path).read_bytes()
        except (OSError, ValueError) as exc:
            raise BadInput(f"cannot read {path}: {getattr(exc, 'strerror', None) or exc}") from None
        digest = hashlib.sha256(data).hexdigest()
        if self.found.setdefault(self.name(path), digest) != digest:
            raise BadInput(f"{path} changed while it was being read; run again when nothing writes to it")
        return data

    def digest(self, path):
        self.read(path)
        return self.found[self.name(path)]

    def again(self):
        """The digest of every file now."""
        out = {}
        for name in sorted(self.found):
            try:
                out[name] = hashlib.sha256((self.home / name).read_bytes()).hexdigest()
            except OSError:
                out[name] = "missing"
        return out


def table(data, where, version_key, version, fields, optional=()):
    """A TOML table with exactly these fields; fields maps each name to its test and what it must be."""
    found = data
    if isinstance(data, bytes):
        try:
            found = tomllib.loads(data.decode("utf-8"))
        except (UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
            raise BadInput(f"{where}: {exc}") from None
    if not isinstance(found, dict):
        raise BadInput(f"{where}: must be a table")
    if version_key and found.get(version_key) != version:
        raise BadInput(f'{where}: must say {version_key} = "{version}"')
    known = set(fields) | ({version_key} if version_key else set())
    for key in sorted(set(found) - known):
        raise BadInput(f"{where}: unknown field {key}")
    for key, (test, wanted) in fields.items():
        if key not in found:
            if key in optional:
                continue
            raise BadInput(f"{where}: missing {key}")
        if not test(found[key]):
            raise BadInput(f"{where}: {key} must be {wanted}")
    return found


def is_day(value):
    return type(value) is date   # a datetime is a date too, and has no place here


def texts(value):
    return isinstance(value, list) and all(map(is_text, value)) and len(set(value)) == len(value)


def pins(value):
    return isinstance(value, dict) and all(isinstance(v, str) and SHA256.fullmatch(v) for v in value.values())


def tables(value):
    return isinstance(value, list) and all(isinstance(v, dict) for v in value)


def one_of(*values):
    return (lambda v: v in values, "one of " + ", ".join(f'"{v}"' for v in values))


A_TEXT, A_DAY = (is_text, "a text"), (is_day, "a date without quotes, such as 2026-12-01")
A_LIST = (texts, "a list of different texts")
SOME_PINS = (lambda v: pins(v) and bool(v), "a table from each file to its SHA-256, with at least one file")
ANY_PINS = (pins, "a table from each file to its SHA-256; {} says there are none")
A_TABLE = (lambda v: isinstance(v, dict), "a table")
A_NAME = (lambda v: isinstance(v, str) and bool(NAME.fullmatch(v)), "a name of letters, digits, dots, - and _")

ASSESSMENT_FIELDS = {
    "request": A_NAME, "came_from": one_of("direct", "maintenance"), "asked_by": A_TEXT, "go_ahead": A_TABLE,
    "class": one_of(*CLASSES), "meaning_kept": one_of("yes", "no", "not-sure"), "answers_to_change": A_LIST,
    "register": A_TEXT, "questions": A_TEXT, "baseline": A_TABLE, "candidate": A_TABLE, "data": ANY_PINS,
    "verified": A_TEXT, "repository": A_TEXT}
CONSUMER_FIELDS = {
    "id": A_NAME, "owner_role": A_TEXT, "contact": A_TEXT, "scope": A_TEXT, "environment": A_TEXT,
    "criticality": one_of("low", "medium", "high", "critical"), "status": one_of("active", "retired"),
    "retired_on": A_DAY, "attested_by": A_TEXT, "attested_on": A_DAY,
    "uses": (lambda v: isinstance(v, dict) and bool(v), "a table with at least one module"),
    "terms": A_LIST, "assumptions": (tables, "a list of tables"), "questions": A_LIST, "records": ANY_PINS,
    "properties": A_LIST, "last_test": A_TABLE}


def read_assessment(inputs, path):
    where = inputs.name(path)
    package_version = sibling("ontology", "check_packages").VERSION
    found = table(inputs.read(path), where, "assessment", ASSESSMENT, ASSESSMENT_FIELDS, ("verified", "repository"))
    table(found["go_ahead"], f"{where}, go_ahead", None, None,
          {"role": A_TEXT, "words": A_TEXT, "on": A_DAY, "recorded_in": A_TEXT})
    if ("verified" in found) != ("repository" in found):
        raise BadInput(f"{where}: verified and repository go together")
    for name in ("baseline", "candidate"):
        side, here = found[name], f"{where}, {name}"
        if "releases" in side:
            table(side, here, None, None, {"releases": A_TEXT, "packages": (
                lambda v: isinstance(v, dict) and bool(v), "a table with at least one module")})
            for module, pin in side["packages"].items():
                spot = f"{here}, {module}"
                table(pin, spot, None, None, {
                    "version": (lambda v: isinstance(v, str) and bool(package_version.fullmatch(v)),
                                "a version such as 1.2.0 or 1.2.0-rc.1"),
                    "manifest": (lambda v: isinstance(v, str) and bool(SHA256.fullmatch(v)),
                                 "the SHA-256 of its manifest.json")})
                if not NAME.fullmatch(module):
                    raise BadInput(f"{spot}: is not a module name")
        else:
            table(side, here, None, None, {"outside": A_NAME, "version": A_TEXT, "files": SOME_PINS,
                                           "shapes": ANY_PINS}, ("shapes",))
    return found


def read_register(inputs, folder):
    folder = Path(folder)
    if not (folder / "register.toml").is_file():
        raise BadInput(f"{folder} holds no register.toml")
    top, consumers = None, {}
    for path in sorted(folder.rglob("*.toml")):
        where = inputs.name(path)
        if path == folder / "register.toml":
            top = table(inputs.read(path), where, "register", REGISTER, {
                "attest_days": (lambda v: type(v) is int and v > 0, "a whole number of days above 0"),
                "coverage": (tables, "a list of tables"), "independent": A_TABLE}, ("coverage", "independent"))
            for entry in top.get("coverage", []):
                table(entry, f"{where}, coverage", None, None,
                      {"module": A_NAME, "stated_by": A_TEXT, "on": A_DAY, "words": A_TEXT})
            modules = [e["module"] for e in top.get("coverage", [])]
            if len(set(modules)) != len(modules):
                raise BadInput(f"{where}: two coverage tables name the same module; keep the latest")
            if not all(map(is_text, top.get("independent", {}).values())):
                raise BadInput(f"{where}: independent gives each module the reason why it uses none of the others")
            continue
        found = table(inputs.read(path), where, "consumer", CONSUMER, CONSUMER_FIELDS, ("retired_on", "last_test"))
        if ("retired_on" in found) != (found["status"] == "retired"):
            raise BadInput(f"{where}: retired_on goes with status retired, and only with it")
        for module, use in found["uses"].items():
            table(use, f"{where}, uses {module}", None, None, {"deployed": A_TEXT, "supported": A_LIST})
        for assumption in found["assumptions"]:
            table(assumption, f"{where}, assumptions", None, None, {"says": A_TEXT, "question": A_TEXT}, ("question",))
            if assumption.get("question") not in (None, *found["questions"]):
                raise BadInput(f"{where}: the assumption's question {assumption['question']} is not in its questions")
        if "last_test" in found:
            table(found["last_test"], f"{where}, last_test", None, None, {"on": A_DAY, "evidence": A_TEXT})
        if found["id"] in consumers:
            raise BadInput(f"{where}: another file already registers {found['id']}")
        consumers[found["id"]] = {**found, "file": path}
    return top, consumers


def read_catalogue(inputs, path):
    where = inputs.name(path)
    found = table(inputs.read(path), where, "catalogue", CATALOGUE, {"question": (tables, "a list of tables")})
    questions = {}
    for entry in found["question"]:
        table(entry, f"{where}, question", None, None,
              {"id": A_TEXT, "text": A_TEXT, "contract": A_TEXT, "waits_for": A_TEXT}, ("contract", "waits_for"))
        if ("contract" in entry) == ("waits_for" in entry):
            raise BadInput(f"{where}: {entry['id']} needs a contract, or what it waits_for, and not both")
        if entry["id"] in questions:
            raise BadInput(f"{where}: {entry['id']} is there twice")
        questions[entry["id"]] = entry
    return questions


# ---- the two sides -----------------------------------------------------------------------

class Side:
    """The baseline or the candidate: its exact files, what asks for each package, and what is open about it."""

    def __init__(self, name, fields, home, inputs):
        self.name, self.inputs, self.open = name, inputs, []
        self.packages, self.asked, self.files, self.shapes = {}, {}, {}, {}   # by module
        self.requires = {}    # what each package requires: {(module, version): {module: version}}
        self.unresolved, self.outside = set(), {}
        self.managed = "releases" in fields
        self.pinned = {}
        if self.managed:
            self.releases = home / fields["releases"]
            self.resolve(fields["packages"])
        else:
            self.take(fields, home)

    def take(self, fields, home):
        """Somebody else's ontology: given files, which must declare everything they import."""
        module = fields["outside"]
        self.packages, self.asked = {module: fields["version"]}, {module: [(fields["version"], ["the request"])]}
        for key, target in (("files", self.files), ("shapes", self.shapes)):
            target[module] = []
            for name, pin in fields.get(key, {}).items():
                path = home / name
                if self.inputs.digest(path) != pin:
                    self.open.append(f"{self.name}: {name} is not the file that the request names")
                target[module].append(path)
        graph = load(self.files[module])
        declared = set(graph.subjects(RDF.type, OWL.Ontology)) | set(graph.objects(None, OWL.versionIRI))
        for wanted in sorted(needs(graph) - declared, key=str):
            self.open.append(f"{self.name}: unknown dependency <{wanted}>: no given file declares it")

    def folder(self, module, version):
        return self.releases / module / version

    def manifest(self, module, version):
        """What a package requires, or None when there is no such package. Every file of it counts as read."""
        path = self.folder(module, version) / "manifest.json"
        if not path.is_file():
            return None
        for file in sorted(p for p in path.parent.rglob("*") if p.is_file()):
            self.inputs.read(file)
        self.pinned[module, version] = self.inputs.digest(path)
        checker = sibling("ontology", "check_packages")
        try:
            found = checker.read_manifest(str(self.releases), module, version)
        except ValueError as exc:
            raise BadInput(f"{path}: {exc}") from None
        asks = found.get("depends_on") or {}
        if not all(NAME.fullmatch(m) and isinstance(v, str) and checker.VERSION.fullmatch(v) for m, v in asks.items()):
            raise BadInput(f"{path}: depends_on must give each module one version")
        return asks

    def resolve(self, roots):
        """Follow the manifests from the named packages, through every version that is asked for. Each package that asks
        for another one is kept, with one path from the request to it."""
        path = {(module, pin["version"]): ["the request"] for module, pin in sorted(roots.items())}
        pinned = {(module, pin["version"]): pin["manifest"] for module, pin in roots.items()}
        waiting = list(path)
        for module, version in waiting:
            self.packages[module], self.asked[module] = version, [(version, ["the request"])]
        while waiting:
            module, version = here = waiting.pop(0)
            asks = self.manifest(module, version)
            self.requires[here] = asks or {}
            if asks is None:
                self.open.append(f"{self.name}: unknown dependency {module} {version}, asked for by "
                                 f"{' > '.join(path[here])}: there is no such package")
            elif pinned.get(here, self.pinned[here]) != self.pinned[here]:
                self.open.append(f"{self.name}: {module} {version} is not the package that the request names; "
                                 "its manifest has another digest")
            for wanted in sorted(self.requires[here].items()):
                way = [*path[here], f"{module} {version}"]
                self.asked.setdefault(wanted[0], []).append((wanted[1], way))
                self.packages.setdefault(*wanted)
                if wanted not in path:
                    path[wanted] = way
                    waiting.append(wanted)
        self.unresolved = {m for m, asked in self.asked.items() if len({version for version, _ in asked}) > 1}
        for module in sorted(self.unresolved):
            ways = "; ".join(f"{version} by {' > '.join(path)}" for version, path in self.asked[module])
            self.open.append(f"{self.name}: two versions of {module} are asked for: {ways}. Release the packages that "
                             "ask for the older one again, or keep the deployments apart")
        if not self.open:
            self.open.extend(f"{self.name}: {problem}" for problem in self.vet(self.requires))
        if not self.open:
            for module, version in self.packages.items():
                folder = self.folder(module, version)
                self.files[module], self.shapes[module] = [folder / f"{module}.ttl"], [folder / "shapes.ttl"]

    def beyond(self, module):
        """Every package that this module requires, directly or through others."""
        return required((module, self.packages[module]), self.requires)

    def lookup(self, module, version):
        """A package outside the selection with all that it requires, as {(module, version): {module: version}}, and
        what is wrong with them. The first is None when one of them is not there."""
        if (module, version) not in self.outside:
            found, waiting = {}, [(module, version)]
            while waiting and found is not None:
                here = waiting.pop()
                known = self.managed and all(map(NAME.fullmatch, here))
                asks = self.manifest(*here) if known else None
                if asks is None:
                    found = None
                elif here not in found:
                    found[here] = asks
                    waiting.extend(asks.items())
            self.outside[module, version] = found, self.vet(found) if found else []
        return self.outside[module, version]

    def lock_of(self, module):
        """What identifies one module's content on this side."""
        if module not in self.packages:
            return None
        if self.managed:
            return self.pinned.get((module, self.packages[module]))
        return sorted(self.inputs.digest(p) for p in [*self.files[module], *self.shapes[module]])

    def vet(self, packages):
        """What is wrong with a set of packages and what each requires: a circle, a package that is altered or fails its
        own check, a header that differs from its manifest, or an import that none of them declares."""
        circles = [(m, required((m, v), packages)) for m, v in sorted(packages) if (m, v) in required((m, v), packages)]
        if circles:
            return [f"{module} requires itself, through {', '.join(sorted({m for m, _ in through}))}"
                    for module, through in circles]
        checker, problems, about, declared = sibling("ontology", "check_packages"), [], {}, set()
        for module, version in sorted(packages):
            failures = checker.check_package(str(self.releases), module, version)
            problems.extend(sorted(BLANK.sub("a blank node", f.replace(str(self.releases), "releases"))
                                   for f in failures))
            if failures:
                continue
            folder = self.folder(module, version)
            graph, both = load([folder / f"{module}.ttl"]), load([folder / f"{module}.ttl", folder / "shapes.ttl"])
            about[module, version] = (graph.objects(None, OWL.versionIRI), graph.objects(None, DCTERMS.requires),
                                      both.objects(None, OWL.imports))
            declared |= both.objects(None, OWL.versionIRI) | both.subjects(RDF.type, OWL.Ontology)
        for (module, version), (_, asked, imports) in about.items():
            direct = packages[module, version].items()
            if all(d in about for d in direct) and asked != set().union(*(about[d][0] for d in direct)):
                problems.append(f"{module} {version} requires other versions in its header than in its manifest")
            problems.extend(f"unknown dependency <{wanted}>: {module} {version} imports it, and no package here "
                            "declares it" for wanted in sorted(imports - declared, key=str))
        return problems

    def lock(self):
        """Each package with every package that asks for it. A module that two versions are asked for has none."""
        return [{"module": m, "version": None if m in self.unresolved else v,
                 "asked_for": [{"version": version, "by": " > ".join(path)} for version, path in self.asked[m]],
                 **({"manifest": None if m in self.unresolved else self.pinned.get((m, v))} if self.managed else
                    {"files": {self.inputs.name(p): self.inputs.digest(p) for p in [*self.files[m], *self.shapes[m]]}})}
                for m, v in sorted(self.packages.items())]


def required(start, packages):
    """Every package that one package requires, directly or through others."""
    seen, waiting = set(), list(packages.get(start, {}).items())
    while waiting:
        found = waiting.pop()
        if found not in seen:
            seen.add(found)
            waiting.extend(packages.get(found, {}).items())
    return seen


def needs(graph):
    return {o for p in (OWL.imports, DCTERMS.requires) for o in graph.objects(None, p) if isinstance(o, URIRef)}


def load(paths):
    """The files as one dataset, read as the answer checker reads them."""
    checker = sibling("ontology-validation", "check_answer")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            graph, named, _ = checker.load(paths)
            graph = Joined(graph, named)
    except checker.Invalid as exc:
        raise BadInput(str(exc)) from None
    return graph


class Joined:
    """A dataset with the few questions that this script asks of all its graphs together."""

    def __init__(self, dataset, named):
        self.dataset, self.named = dataset, named
        self.graphs = {"" if g.identifier == DATASET_DEFAULT_GRAPH_ID else str(g.identifier): g
                       for g in dataset.graphs() if len(g)}

    def subjects(self, p, o):
        return {s for g in self.graphs.values() for s in g.subjects(p, o)}

    def without(self, term):
        """The same dataset after every statement with this term in it is taken out."""
        for g in self.graphs.values():
            for place in ((term, None, None), (None, term, None), (None, None, term)):
                g.remove(place)
        return self

    def objects(self, s, p):
        return {o for g in self.graphs.values() for o in g.objects(s, p)}

    def merged(self):
        """All statements in one graph, with blank nodes named by what they say, so that messages about them are the
        same in every run."""
        joined, out = Graph(), Graph()
        for g in self.graphs.values():
            joined += g
        for statement in to_canonical_graph(joined):
            out.add(statement)
        return out

    def statements(self):
        """Every statement as (graph, subject, predicate, object). A blank node is named by what it says."""
        return {(name, *t) for name, g in self.graphs.items() for t in to_canonical_graph(g)}


# ---- what differs ------------------------------------------------------------------------

def owners(statement, by_object):
    """The named subjects that a statement is about: its own subject, or whatever leads to its blank node."""
    found, seen, waiting = set(), set(), [statement[1]]
    while waiting:
        node = waiting.pop()
        if node in seen:
            continue
        seen.add(node)
        if isinstance(node, BNode):
            waiting.extend(by_object.get(node, ()))
        else:
            found.add(node)
    return found


def differences(old, new):
    """What differs between two sets of statements, by term. Version fields of an ontology's header are left out."""
    headers = {s for side in (old, new) for _, s, p, o in side if p == RDF.type and o == OWL.Ontology}
    old, new = ({t for t in side if not (t[1] in headers and t[2] in VERSION_FIELDS)} for side in (old, new))
    gone, came = old - new, new - old
    terms, touched = set(), set()
    for side, changed in ((old, gone), (new, came)):
        by_object = {}
        for _, s, _, o in side:
            if isinstance(o, BNode):
                by_object.setdefault(o, []).append(s)
        for statement in changed:
            named = owners(statement, by_object)
            terms |= named
            touched |= named | {t for t in statement[1:] if isinstance(t, URIRef)}
    before, after = ({t[1] for t in side if isinstance(t[1], URIRef)} for side in (old, new))
    retired = {s for _, s, p, o in came if p == OWL.deprecated and o == Literal(True)}
    reworded = {t[1] for t in gone if t[2] in (SKOS.definition, RDFS.comment, SKOS.scopeNote)}
    added = after - before - headers
    structure = 2 if (before - after - headers) or retired else 1 if any(t[2] not in WORDING for t in came) else 0
    return {"terms": names(terms), "added": names(added), "removed": names(before - after - headers),
            "deprecated": names(retired), "reworded": names(reworded), "statements_added": len(came),
            "statements_removed": len(gone)}, {str(t) for t in touched}, structure, bool(gone or came)


def names(terms):
    return sorted(str(t) for t in terms if isinstance(t, URIRef))


def mentioned(node, found):
    """Every IRI in a translated query, including those inside property paths and filters."""
    if isinstance(node, URIRef):
        found.add(str(node))
    elif isinstance(node, Literal) or isinstance(node, str):
        pass
    elif isinstance(node, dict):
        for value in node.values():
            mentioned(value, found)
    elif isinstance(node, (list, tuple, set, frozenset)):
        for value in node:
            mentioned(value, found)
    elif isinstance(node, PropertyPath):
        mentioned(vars(node), found)
    return found


def steady(cell):
    """A blank node has another name in each run, so a report shows only that it is one."""
    return cell if cell is None or cell[0] in '<"' else "a blank node"


def contract(checker, entry, home, inputs):
    """A question's contract, with the contract and its query among the files that were read."""
    path = home / entry["contract"]
    inputs.read(path)
    try:
        fields, expected, digest = checker.read_contract(path)
    except checker.Invalid as exc:
        raise BadInput(str(exc)) from None
    if fields["question"] != entry["id"]:
        raise BadInput(f"{inputs.name(path)}: is the contract of {fields['question']}, not of {entry['id']}")
    inputs.read(path.parent / fields["query"])
    return path, fields, expected, digest


def in_one_order(checker, fields):
    """The rows of a query, sorted when the contract says that their order means nothing, so that no later step can
    depend on it."""
    def select(graph, query, variables):
        rows = checker.select_rows(graph, query, variables)
        if fields.get("order") != "as-listed":
            rows.sort(key=lambda row: ["" if t is None else "_:" if isinstance(t, BNode) else t.n3() for t in row])
        return rows
    return select


def answer(checker, entry, home, graph, inputs):
    """One question's result on one side, without the paths of this computer."""
    path, fields, expected, digest = contract(checker, entry, home, inputs)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            result = checker.evaluate(path, fields, expected, digest, graph.dataset, graph.named,
                                      in_one_order(checker, fields))
            variables = fields.get("variables") or [fields["variable"]]
            reads = mentioned(checker.read_query(path.parent / fields["query"], variables)[0].algebra, set())
    except checker.Invalid as exc:
        raise BadInput(str(exc)) from None
    observed = result["observed"]
    if observed is not None:
        observed = [[steady(c) for c in row] if isinstance(row, list) else steady(row) for row in observed]
    return ({"status": result["status"], "diagnostic": result["diagnostic"], "observed": observed},
            result["expected"], reads)


def ask_all(catalogue, home, sides, data, inputs, intended, terms):
    """Every question on both sides. A question is kept only when both sides give the agreed answer. It tests a term
    when it fails on the baseline without the statements that hold the term; a term that it only names is not tested."""
    checker = sibling("ontology-validation", "check_answer")
    files = {name: [p for paths in side.files.values() for p in paths] + data for name, side in sides.items()}
    graphs = {name: load(paths) for name, paths in files.items()}
    lacking = {term: load(files["baseline"]).without(URIRef(term)) for term in sorted(terms)}
    found = []
    for key, entry in catalogue.items():
        row = {"id": key, "text": entry["text"], "meant_to_change": key in intended}
        if "waits_for" in entry:
            found.append({**row, "result": "untested", "waits_for": entry["waits_for"], "reads": [], "tests": []})
            continue
        for name, graph in graphs.items():
            row[name], row["agreed"], reads = answer(checker, entry, home, graph, inputs)
        before, after = row["baseline"]["status"], row["candidate"]["status"]
        row["result"] = ("blocked" if "blocked" in (before, after) else "not-established" if before != "pass"
                         else "kept" if after == "pass" else "changed")
        tests = [term for term, graph in lacking.items() if row["result"] == "kept"
                 and answer(checker, entry, home, graph, inputs)[0]["status"] == "fail"]
        found.append({**row, "reads": sorted(reads), "tests": tests})
    return found


def can_fail(shape, rules, above=()):
    """Whether a shape holds a constraint that some data could break, in itself or in a shape that it points to."""
    if shape in above or (shape, SH.deactivated, Literal(True)) in rules:
        return False
    return any(can_fail(o, rules, (*above, shape)) if p in (SH.property, SH.node)
               else p in CONSTRAINTS and not (p in ZERO_ASKS_NOTHING and not o.toPython())
               for p, o in rules.predicate_objects(shape))


def looked_at(record, data, rules):
    """Whether a shape that can fail looks at a record: at one of its subjects, or at the object of one of its
    statements through sh:targetObjectsOf."""
    subjects = set(record.subjects())
    return any(subjects & set(shape.focus_nodes(data))
               or any((None, p, None) in record for p in rules.objects(shape.node, SH.targetObjectsOf))
               for shape in ShapesGraph(rules).shapes if can_fail(shape.node, rules)) if len(rules) else False


def records_fit(consumer, sides, inputs):
    """What each side's shapes say about a consumer's records, where an empty list means that they fit, and the
    records that no shape looks at."""
    paths = []
    for name, pin in consumer["records"].items():
        path = consumer["file"].parent / name
        if inputs.digest(path) != pin:
            return None
        paths.append(path)
    checker, out = sibling("ontology", "check_shapes"), {"unseen": []}
    for name, side in sides.items():
        data = load([*(p for f in side.files.values() for p in f), *paths]).merged()
        shapes = [p for f in side.shapes.values() for p in f]
        rules = load(shapes).merged() if shapes else Graph()
        try:
            out[name] = [checker.describe(r) for r in checker.results(data, rules)] if len(rules) else []
            seen = {path: looked_at(load([path]).merged(), data, rules) for path in paths}
        except Exception as exc:   # pySHACL rejects a malformed shape in several ways
            raise BadInput(f"{name}: its shapes cannot be applied: {exc}") from None
        out["unseen"] += [f"no shape of the {name} that could fail looks at its records in {path.name}"
                          for path in paths if not seen[path]]
    return out


# ---- the consumers -----------------------------------------------------------------------

def out_of_date(day, as_of, days):
    """Why a statement of that day does not count, in words that stay the same from day to day."""
    age = (as_of - day).days
    return "a day still to come" if age < 0 else f"more than the allowed {days} days ago" if age > days else None


def reach(consumer, side, changed, independent):
    """The ways from a consumer to a changed module, and why a way may be missing."""
    ways, gaps, asked = [], [], {}   # asked: every version of each module that what it uses asks for
    for module, use in sorted(consumer["uses"].items()):
        version = use["deployed"]
        if module in side.packages:
            beyond = {(module, side.packages[module])} | side.beyond(module)
            for name, needed in beyond:
                asked.setdefault(name, set()).add(needed)
            ways.extend([consumer["id"], module, *([target] if target != module else [])]
                        for target in sorted(changed & {name for name, _ in beyond}))
            if version != side.packages[module]:
                gaps.append(f"it runs {module} {version}, and the baseline here is {side.packages[module]}")
            elif version not in use["supported"]:
                gaps.append(f"its record does not list {module} {version}, which it runs, as supported")
            continue
        if module in independent:
            continue
        found, problems = side.lookup(module, version)
        if found is None:
            gaps.append(f"unknown dependency {module} {version}: no package here, and the register does not say that "
                        "it is independent")
            continue
        if version not in use["supported"]:
            gaps.append(f"its record does not list {module} {version}, which it runs, as supported")
        gaps.extend(f"of what it uses, {problem}" for problem in problems)
        for name, needed in found:
            asked.setdefault(name, set()).add(needed)
        through = sorted(changed & {name for name, _ in found})
        if through:
            ways.append([consumer["id"], module, *through])
            gaps.append(f"it uses {module} {version}, which requires {', '.join(through)} and is not part of this "
                        "assessment")
    gaps.extend(f"two versions of {module} are asked for by what it uses: {' and '.join(sorted(versions))}"
                for module, versions in sorted(asked.items()) if len(versions) > 1)
    return ways, gaps


def elsewhere(consumer, side):
    """The terms of the packages that a consumer uses outside the selection."""
    found = set()
    for module, use in consumer["uses"].items():
        if module not in side.packages:
            packages, problems = side.lookup(module, use["deployed"])
            if packages and not problems:
                found |= described(load([side.folder(m, v) / f"{m}.ttl" for m, v in sorted(packages)]).statements())
    return found


def described(statements):
    """The terms that the statements say something about. A term that is only pointed at is not among them."""
    return {str(s) for _, s, _, _ in statements if isinstance(s, URIRef)}


def judge(consumer, register, as_of, side, changed, touched, questions, fit, known, properties):
    """One consumer's state, what broke, what is not settled, and the ways a change reaches it. What nothing tests is
    unsettled when a change reaches the consumer, and is only listed when none does."""
    ways, gaps = reach(consumer, side, changed, register.get("independent", {}))
    ways.extend([consumer["id"], term] for term in consumer["terms"] if term in touched)
    old = out_of_date(consumer["attested_on"], as_of, register["attest_days"])
    if old:
        gaps.append(f"its record is out of date: attested on {consumer['attested_on']}, {old}")
    broken, untested, tested = [], [], set()
    for key in consumer["questions"]:
        result = questions.get(key)
        if result is None:
            gaps.append(f"unknown dependency: question {key} is not in the catalogue")
            continue
        tested |= set(result["tests"])
        if result["result"] == "changed":
            broken.append(f"the answer to {key} changes ({result['candidate']['diagnostic']})")
            ways.append([consumer["id"], key, *sorted(touched & set(result["reads"]))])
        elif result["result"] != "kept":
            untested.append(f"question {key} is {result['result']}")
    for key in consumer["properties"]:
        found = properties.get(key)
        if found is None:
            gaps.append(f"unknown dependency: property {key} is not in a map of checked properties")
        elif found["state"] != "current":
            gaps.append(f"property {key} is {found['state']}: check it again before this use relies on it")
    if fit is None and consumer["records"]:
        gaps.append("its records are not the ones that its record names" if known is not None else
                    "its records were not checked")
    elif fit and fit["baseline"]:
        gaps.append(f"its records already fail on the baseline: {fit['baseline'][0]}")
    elif fit and fit["candidate"]:
        broken.append(f"its records no longer fit: {fit['candidate'][0]}")
    elif fit:
        untested.extend(fit["unseen"])
    if not consumer["questions"] and not consumer["records"]:
        untested.append("it names no question and no records, so nothing tests it")
    untested.extend(f"nothing tests its assumption: {a['says']}"
                    for a in consumer["assumptions"] if "question" not in a)
    if known is None:
        gaps.append("the two sides were not compared")
    else:
        missing = {t for t in consumer["terms"] if t not in known}
        missing -= elsewhere(consumer, side) if missing else set()
        gaps.extend(f"unknown dependency: no package here describes the term {t}" for t in sorted(missing))
        untested.extend(f"{t} changes, and none of its questions tests it"
                        for t in consumer["terms"] if t in touched and t not in tested | missing)
    reached = bool(ways)
    if reached:
        gaps, untested = gaps + untested, []
    return {"id": consumer["id"], "owner_role": consumer["owner_role"], "environment": consumer["environment"],
            "criticality": consumer["criticality"], "state": consumer_state(reached, bool(broken), bool(gaps)),
            "breaks": broken, "unsettled": gaps, "untested": untested, "reached_through": ways,
            **({"last_test": {**consumer["last_test"], "on": str(consumer["last_test"]["on"])}}
               if "last_test" in consumer else {})}


def coverage(register, consumers, modules, as_of):
    """Whether the register's list of consumers of each affected module is complete."""
    stated = {e["module"]: e for e in register.get("coverage", [])}
    out = []
    for module in sorted(modules):
        users = sorted(c["id"] for c in consumers if module in c["uses"])
        entry = stated.get(module)
        old = entry and out_of_date(entry["on"], as_of, register["attest_days"])
        found = ("unknown" if entry is None else "stale" if old else "listed" if users else "confirmed-none")
        out.append({"module": module, "list": found, "consumers": users,
                    **({"stated_by": entry["stated_by"], "on": str(entry["on"])} if entry else {})})
    return out


# ---- the assessment ----------------------------------------------------------------------

def step(old, new, checker):
    """The size of a version step as a place in CLASSES, or None when the new version is not above the old one."""
    if checker.version_key(new) <= checker.version_key(old):
        return None
    a, b = (checker.version_key(v)[0] for v in (old, new))
    return 2 if a[0] != b[0] else 1 if a[1] != b[1] else 0


def assess(path, as_of):
    path = Path(path)
    inputs = Inputs(path.parent)
    home = inputs.home
    request = read_assessment(inputs, path)
    register, consumers = read_register(inputs, home / request["register"])
    catalogue_path = home / request["questions"]
    catalogue = read_catalogue(inputs, catalogue_path)
    for key in request["answers_to_change"]:
        if key not in catalogue:
            raise BadInput(f"answers_to_change names {key}, which is not in the catalogue")
    active = [c for c in consumers.values() if c["status"] == "active" or c["retired_on"] > as_of]
    # Read what a later step may never reach, so that a change of it is seen when this report is checked.
    for entry in catalogue.values():
        if "contract" in entry:
            contract(sibling("ontology-validation", "check_answer"), entry, catalogue_path.parent, inputs)
    for consumer in active:
        for name in consumer["records"]:
            inputs.read(consumer["file"].parent / name)
    if request["go_ahead"]["on"] > as_of:
        raise BadInput(f"the go-ahead is dated {request['go_ahead']['on']}, after {as_of}")
    sides = {name: Side(name, request[name], home, inputs) for name in ("baseline", "candidate")}
    open_items = [item for side in sides.values() for item in side.open]
    data = []
    for name, pin in request["data"].items():
        data.append(home / name)
        if inputs.digest(home / name) != pin:
            open_items.append(f"the data file {name} is not the one that the request names")
    properties, code = {}, {}
    if "verified" in request:
        where = home / request["verified"]
        found, code = assurance.assess(inputs.read(where), inputs.name(where), home / request["repository"],
                                       where.parent)
        properties = {p["id"]: p for p in found}

    base, trial = sides["baseline"], sides["candidate"]
    moved = {m for m in base.packages.keys() | trial.packages.keys()
             if base.packages.get(m) != trial.packages.get(m)
             or base.lock_of(m) != trial.lock_of(m)}
    compared = not open_items
    changes, touched, structure, known, results, own = None, set(), 0, None, [], {}
    if compared:
        statements = {}
        for name, side in sides.items():
            everything = load([p for f in side.files.values() for p in f])
            if any(str(t).startswith("file:") for g in everything.graphs.values() for s in g for t in s):
                raise BadInput(f"the {name} has relative IRIs, which mean another thing in another folder")
            shapes = [p for f in side.shapes.values() for p in f]
            statements[name] = everything.statements()
            statements[name] |= {("shapes " + n, *t) for n, *t in (load(shapes).statements() if shapes else ())}
        changes, touched, structure, differ = differences(statements["baseline"], statements["candidate"])
        known = described(statements["baseline"])
        for module in sorted(moved):
            both = [load([*s.files.get(module, ()), *s.shapes.get(module, ())]).statements() for s in (base, trial)]
            own[module] = "changed" if differences(*both)[3] else "same content"
        if not differ:
            open_items.append("the candidate says the same as the baseline, so it does not hold the change")
        results = ask_all(catalogue, catalogue_path.parent, sides, data, inputs, set(request["answers_to_change"]),
                          {t for c in active for t in c["terms"]} & touched)
    questions = {r["id"]: r for r in results} if compared else {
        key: {"result": "untested", "tests": []} for key in catalogue}

    judged = []
    for consumer in active:
        fit = records_fit(consumer, sides, inputs) if compared and consumer["records"] else None
        judged.append(judge(consumer, register, as_of, base, moved, touched, questions, fit, known, properties))
    affected = moved | {m for m in base.packages if moved & {name for name, _ in base.beyond(m)}}
    listed = coverage(register, active, affected & base.packages.keys(), as_of)
    for row in listed:
        if row["list"] in ("unknown", "stale"):
            open_items.append(f"who uses {row['module']} is {row['list']}: "
                              + ("nobody has stated that the register lists every consumer" if row["list"] == "unknown"
                                 else "the statement that the list is complete is out of date"))
    for row in results:
        if row["result"] in ("blocked", "not-established"):
            side = "baseline" if row["baseline"]["status"] != "pass" else "candidate"
            open_items.append(f"question {row['id']} is {row['result']}: {row[side]['diagnostic']} on the {side}")
        elif row["meant_to_change"] and row["result"] != "changed":
            open_items.append(f"question {row['id']} was meant to change and is {row['result']}")
    open_items.extend(f"{c['id']}: {gap}" for c in judged for gap in c["unsettled"])
    broken = ([f"question {r['id']} gives another answer" + ("" if r["meant_to_change"] else ", which nobody asked for")
               for r in results if r["result"] == "changed"]
              + [f"{c['id']}: {b}" for c in judged for b in c["breaks"]])

    outcome = verdict(bool(broken), bool(open_items))
    proposed = CLASSES.index(request["class"])
    needed = CLASSES[needed_class(proposed, structure, request["meaning_kept"] == "yes", outcome)]
    because = [reason for reason, holds in (
        ("an answer or a consumer breaks", bool(broken)), ("something is unsettled", bool(open_items)),
        (f"the meaning-change test was answered {request['meaning_kept']}", request["meaning_kept"] != "yes"),
        ("a term is removed or deprecated", structure == 2),
        ("more than wording is added", structure == 1 and request["class"] == "patch")) if holds]
    # An unsettled point may still be settled, so only a break or a known reason asks for a higher version.
    asked = needed if outcome != "unsettled" else CLASSES[max(proposed, structure)]
    low, settled = [], not open_items
    if base.managed and trial.managed:
        checker = sibling("ontology", "check_packages")
        for module in sorted(m for m in moved & base.packages.keys() & trial.packages.keys()
                             if own.get(m, "changed") == "changed"):
            taken = step(base.packages[module], trial.packages[module], checker)
            if taken is None or taken < CLASSES.index(asked):
                low.append(f"{module} {trial.packages[module]} is not a {asked} step from {base.packages[module]}")
    open_items += low
    outcome = verdict(bool(broken), bool(open_items))
    after = inputs.again()
    if after != dict(sorted(inputs.found.items())):
        raise BadInput("a file changed during the run: " + ", ".join(
            n for n in after if after[n] != inputs.found[n]) + ". Run again when nothing writes to them")
    return {
        "report": REPORT, "request": request["request"], "came_from": request["came_from"],
        "asked_by": request["asked_by"], "go_ahead": {**request["go_ahead"], "on": str(request["go_ahead"]["on"])},
        "as_of": str(as_of), "verdict": outcome,
        "class": {"proposed": request["class"], "needed": needed,
                  "because": because if needed != request["class"] else []},
        "breaks": broken, "open": open_items,
        "go_on_with": go_on(outcome, needed, compared, settled, bool(low) or needed != request["class"]),
        "packages": {name: side.lock() for name, side in sides.items()}, "modules": own, "changes": changes,
        "questions": results, "consumers": judged, "register": listed, "properties": list(properties.values()),
        "inputs": {"before": dict(sorted(inputs.found.items())), "after": after, "code": code}, "applied": False,
        "tools": {"python": platform.python_version(), "rdflib": rdflib.__version__}}


def go_on(outcome, needed, compared, settled, reclassify):
    """Where the ontology-change skill goes on after this report."""
    if not compared:
        return {"step": 4, "do": "Settle the open points about the packages and files, then assess again."}
    if not settled:
        return {"step": 4, "do": "Settle each open point with the role that owns it, then assess again. What cannot be "
                                 "settled is planned as a major change."}
    if reclassify:
        return {"step": 3, "do": f"Classify the change as {needed}, give the candidate that version, and assess again "
                                 "before you show the plan."}
    if outcome == "breaks":
        return {"step": 5, "do": "Show the plan with every broken answer and consumer, and how each one moves over. "
                                 "Wait for the yes."}
    return {"step": 5, "do": "Show the plan with this report, and wait for the yes. This report approves nothing."}


# ---- the commands ------------------------------------------------------------------------

def lines(report):
    out = [f"{report['verdict'].upper()}: request {report['request']}, as of {report['as_of']}. Nothing was applied."]
    kind = report["class"]
    out.append(f"class: {kind['needed']}" + (f", raised from {kind['proposed']}: {'; '.join(kind['because'])}"
                                             if kind["needed"] != kind["proposed"] else ", as proposed"))
    for name, packages in report["packages"].items():
        out.append(f"{name}: " + ", ".join(f"{p['module']} {p['version'] or 'in no version'}" for p in packages))
    if report["changes"]:
        c = report["changes"]
        out.append(f"differs: {c['statements_added']} statements added, {c['statements_removed']} removed; "
                   f"{len(c['added'])} terms added, {len(c['removed'])} removed, {len(c['deprecated'])} deprecated")
        out.extend(f"  read the old and the new text: {term} is worded differently" for term in c["reworded"])
    out.extend(f"question {q['id']}: {q['result']}" for q in report["questions"])
    for c in report["consumers"]:
        out.append(f"consumer {c['id']} ({c['owner_role']}, {c['criticality']}): {c['state']}")
        out.extend(f"  the change does not reach it; still untested: {item}" for item in c["untested"])
    out.extend(f"consumers of {r['module']}: {r['list']}" for r in report["register"])
    out.extend(f"property {p['id']}: {p['state']}" for p in report["properties"])
    out.extend(f"BREAKS {item}" for item in report["breaks"])
    out.extend(f"OPEN {item}" for item in report["open"])
    out.append(f"unchanged by this run: {len(report['inputs']['before'])} files, same digests before and after")
    out.append(f"go on with step {report['go_on_with']['step']}: {report['go_on_with']['do']}")
    return out


def text_of(report):
    return json.dumps(report, indent=2, ensure_ascii=False) + "\n"


def write_new(path, text, assessment):
    """Write the report as a new file, outside the folders that it is about."""
    path, home = Path(path), Path(assessment).resolve().parent
    fields = tomllib.loads(Path(assessment).read_text(encoding="utf-8"))
    kept = [home / fields["register"], *(home / fields[s]["releases"] for s in ("baseline", "candidate")
                                         if "releases" in fields[s])]
    if any(path.resolve().is_relative_to(folder.resolve()) for folder in kept):
        raise BadInput(f"{path}: write the report outside the releases and the register")
    try:
        with open(path, "x", encoding="utf-8") as f:
            f.write(text)
    except FileExistsError:
        raise BadInput(f"{path} is there already; a report is never overwritten") from None
    except OSError as exc:
        raise BadInput(f"cannot write {path}: {exc.strerror}") from None


def still_holds(path, old_path, today):
    """Why an earlier report no longer holds; an empty list means that it does."""
    try:
        old = json.loads(Path(old_path).read_bytes())
        as_of = date.fromisoformat(old["as_of"])
        before = {**old["inputs"]["before"], **old["inputs"]["code"]}
        if old["report"] != REPORT or as_of > today:
            raise ValueError("not a report of this script, or dated after today")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise BadInput(f"cannot read the report {old_path}: {exc}") from None
    try:
        new = assess(path, as_of)
    except BadInput as exc:
        return [f"it cannot be made again: {exc}"]
    now = {**new["inputs"]["before"], **new["inputs"]["code"]}
    reasons = [f"{name} " + ("is new" if name not in before else "is no longer read" if name not in now else "changed")
               for name in sorted(before.keys() | now.keys()) if before.get(name) != now.get(name)]
    same = {k: v for k, v in new.items() if k != "tools"} == {k: v for k, v in old.items() if k != "tools"}
    if not same and not reasons:
        reasons.append("the same files give another report: it was edited, or made with other tool versions"
                       f" ({old.get('tools')} then, {new['tools']} now)")
    if not reasons and as_of != today:
        late = assess(path, today)
        other = [key for key in new if key not in ("as_of", "inputs") and late[key] != new[key]]
        if other:
            reasons.append("; ".join([f"on {today} the verdict is {late['verdict']}, with other {', '.join(other)}",
                                      *(i for i in late["open"] if i not in new["open"])]))
    return reasons


def pin(paths):
    for path in map(Path, paths):
        target = path / "manifest.json" if path.is_dir() else path
        try:
            digest = hashlib.sha256(target.read_bytes()).hexdigest()
        except OSError as exc:
            raise BadInput(f"cannot read {target}: {exc.strerror}") from None
        if path.is_dir():
            full = path.resolve()
            print(f'{full.parent.name} = {{ version = "{full.name}", manifest = "{digest}" }}')
        else:
            print(f'"{path}" = "{digest}"')


def a_day(value):
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError:
        raise argparse.ArgumentTypeError(f"{value} is not a date such as 2026-12-01") from None


def main(argv):
    parser = argparse.ArgumentParser(prog="impact.py", description=__doc__.split("\n")[0], allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    one = commands.add_parser("pin", allow_abbrev=False)
    one.add_argument("paths", nargs="+")
    one = commands.add_parser("assess", allow_abbrev=False)
    one.add_argument("assessment")
    one.add_argument("--as-of", type=a_day, default=None)
    one.add_argument("--report")
    one = commands.add_parser("check", allow_abbrev=False)
    one.add_argument("assessment")
    one.add_argument("--report", required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == "pin":
            pin(args.paths)
            return 0
        if args.command == "check":
            reasons = still_holds(args.assessment, args.report, date.today())
            print("\n".join([f"NO LONGER HOLDS: {args.report}", *(f"  - {r}" for r in reasons),
                             "Assess again before anyone decides on it."] if reasons else [f"HOLDS: {args.report}"]))
            return 1 if reasons else 0
        report = assess(args.assessment, args.as_of or date.today())
        if args.report:
            write_new(args.report, text_of(report), args.assessment)
    except BadInput as exc:
        print(f"impact.py: {exc}", file=sys.stderr)
        return 2
    print("\n".join(lines(report)))
    return {"keeps": 0, "breaks": 1, "unsettled": 3}[report["verdict"]]


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
