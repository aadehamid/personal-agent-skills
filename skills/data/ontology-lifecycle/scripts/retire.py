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
    so does every later one. No successor is itself deprecated. For a release: a later release of the module
  - for terms: every release after the old one keeps every statement that the old one made about the term. It adds only
    the marks of the deprecation, rdfs:seeAlso, dcterms:modified, and change, history or editorial notes
  - the old release, unaltered, in the releases folder
  - the approval of this stage by the approver, given for exactly this plan
unsupported  maintenance ends. It needs all of the above, and
  - a notice to every consumer that runs the module, notice_days before end_support. A later one will do for a consumer
    that attested since then that it does not rely on the subject. An accepted risk replaces no notice
  - end_support has come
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

A consumer relies on a term when one of these holds, and nobody can say that it does not when one of them cannot be
looked at:
  - its record names the term, or another term whose definition rests on it, or no term of the module at all
  - a package that it runs, or that one of these leads to, uses the term. A term that is itself deprecated may go on
    naming it, but not in a shape that is still active
  - a question in its record fails without the term, on what it runs, or names the term
It relies on a release when a package that it runs leads to it. A package leads to every one that its manifest requires,
and so on. All of them have to pass the check of the ontology skill. A consumer has left when its record says that it is
retired since a day that has come, and was attested on that day or later.

Exit 0: the stage may be in force, and the last line says "may be". 1: something is missing; each NO line says what.
2: an input or argument is not valid.
"""
import argparse
import hashlib
import json
import os
import re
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
    from rdflib import OWL, RDFS, SH, SKOS, BNode, Literal, URIRef
    from rdflib.namespace import DCTERMS
except ImportError as exc:
    sys.exit(f"retire.py needs rdflib, pyshacl and the ontology-change skill beside this one, in {SKILLS}: {exc}")

PLAN, APPROVALS = "ontology-retirement/1", "retirement-approvals/1"
POINTERS = {DCTERMS.replaces, DCTERMS.isReplacedBy, RDFS.seeAlso}   # to name a term with these is not to use it
MARKS = {OWL.deprecated, DCTERMS.isReplacedBy, DCTERMS.modified, RDFS.seeAlso, SKOS.changeNote, SKOS.historyNote,
         SKOS.editorialNote}   # what a later release may add to a term without giving it another meaning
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
    named = {p: inputs.digest(home / p) for p in paths if p is not None}
    if "history" in fields:
        for entry in plan["history"]:
            entry = {"id": entry["question"], "contract": entry["contract"]}
            path, asked, _, _ = impact.contract(checker, entry, home, inputs)
            named |= {inputs.name(p): inputs.digest(p) for p in (path, path.parent / asked["query"])}
        found, _ = packages.reach((plan["module"], plan["before"]["version"]))
        named |= {f"{m} {v}": packages.pin(m, v) for m, v in found}
    said = json.dumps([{f: plan[f] for f in fields}, named], sort_keys=True, default=str)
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
        self.versions, self.graphs, self.problems = {}, {}, {}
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
        if (module, version) not in self.graphs:
            paths = [self.folder / module / version / name for name in (f"{module}.ttl", "shapes.ttl")]
            self.graphs[module, version] = {t[1:] for t in impact.load(paths).statements()}
        return self.graphs[module, version]


def about(statements, term):
    """What a set of statements says about a term, with the blank nodes that belong to it."""
    found, waiting = set(), [term]
    while waiting:
        node = waiting.pop()
        for t in statements:
            if t[0] == node and t not in found:
                found.add(t)
                if isinstance(t[2], BNode):
                    waiting.append(t[2])
    return found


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
        self.reasons, self.covers = {}, {}   # only for the consumers that run the module, or may
        for name, consumer in self.there.items():
            self.lean(name, consumer)

    def lean(self, name, consumer):
        """Why this consumer relies on the subject, or why nobody can say that it does not."""
        outside = set(self.register.get("independent", {})) - set(self.packages.versions)
        roots = {m: use["deployed"] for m, use in consumer["uses"].items() if m not in outside}
        found, problems = self.packages.reach(*roots.items())
        why = [f"what it runs cannot be looked at, {p}" for p in problems]
        named = {URIRef(t) for t in consumer["terms"]}
        if not (problems or named & self.gone or any(m == self.plan["module"] for m, _ in found)):
            return
        if not self.gone:
            why += [f"what it runs leads to {' '.join(self.target)}"] if self.target in found else []
        elif problems:
            why += [f"it lists {t}" for t in sorted(named & self.gone)]
        else:
            said = {here: self.packages.statements(*here) for here in found}
            resting = rests_on(set().union(*said.values()), self.gone)
            why += [f"it lists {t}" + ("" if t in self.gone else ", which rests on it")
                    for t in sorted(named & resting)]
            own = roots.get(self.plan["module"])
            if own and not named & {s for s, _, _ in said[self.plan["module"], own]}:
                why.append(f"it lists no term of {self.plan['module']}")
            why += [f"it runs {line}" for here in found for line in self.users(*here)]
            why += self.asking(consumer, self.packages.selected(roots))
        self.reasons[name] = why
        self.covers[name] = hashlib.sha256(json.dumps(
            [why, sorted([m, v, self.packages.pin(m, v)] for m, v in found)]).encode()).hexdigest()

    def users(self, module, version):
        """What in a package uses a term that is to be retired."""
        said = self.packages.statements(module, version)
        own = set().union(*(about(said, t) for t in self.gone)) if module == self.plan["module"] else set()
        for term in {s for s, p, o in said if p == OWL.deprecated and o == Literal(True)} - self.gone:
            block = about(said, term)
            active = any(str(x).startswith(str(SH)) for _, p, o in block for x in (p, o))
            own |= set() if active and (term, SH.deactivated, Literal(True)) not in block else block
        found = {str(s) if isinstance(s, URIRef) else "a shape or restriction" for s, p, o in said - own if (
            p in self.gone or s in self.gone and p not in MARKS or o in self.gone and p not in POINTERS
            or isinstance(o, Literal) and (o.datatype in self.gone or p in QUERIES and self.named_in(o)))}
        return [f"{module} {version}: {user} still uses a term that is to be retired" for user in sorted(found)]

    def named_in(self, text):
        """Whether the query of a shape may name a term, by its last part: the prefixes stand somewhere else."""
        return any(re.search(rf"(?<![\w-]){re.escape(re.split('[/#]', t)[-1])}(?![\w-])", text) for t in self.gone)

    def without(self, entry, home, paths):
        """How a question is answered on these files, and the terms that it names or that it fails without."""
        result, _, reads = impact.answer(self.checker, entry, home, impact.load(paths), self.inputs)
        if result["status"] != "pass":
            return result, set()
        return result, {t for t in self.gone if str(t) in map(str, reads) or impact.answer(
            self.checker, entry, home, impact.load(paths).without(t), self.inputs)[0]["status"] != "pass"}

    def asking(self, consumer, paths):
        for name in consumer["questions"]:
            entry = self.questions.get(name, {})
            if "contract" not in entry:
                yield f"it asks {name}, which has no contract in the catalogue, so nobody can say what that rests on"
                continue
            result, needs = self.without(entry, self.catalogue.parent, paths)
            if result["status"] != "pass":
                yield f"it asks {name}, which what it runs does not answer as agreed: {result['diagnostic']}"
            yield from (f"it asks {name}, which needs {t}" for t in sorted(needs))

    def attested_since(self, name):
        """Whether a consumer attested its record after its notice."""
        return name in self.told and self.told[name]["told_on"] < self.there[name]["attested_on"] <= self.as_of


def rests_on(statements, terms):
    """These terms, and everything whose definition names one of them, directly or through others."""
    back = {}
    for s, p, o in statements:
        if p not in POINTERS:
            for named in (p, o):
                back.setdefault(named, set()).add(s)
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
    for name in plan["terms"]:
        term, meant = URIRef(name), about(was, URIRef(name))
        if not meant:
            yield f"{module} {old['version']} says nothing about {name}"
        successor = plan["replacement"].get("terms", {}).get(name)
        if "guidance" in plan["replacement"] and successor is None:
            yield f"the replacement names no successor for {name}"
        for version in later:
            all_ = packages.statements(module, version)
            says = about(all_, term)
            if meant - says:
                yield (f"{module} {version} dropped or changed {len(meant - says)} statements about {name}: an "
                       "identifier keeps its meaning")
            added = {str(p) for s, p, _ in says - meant if s == term and p not in MARKS}
            if added:
                yield (f"{module} {version} adds {', '.join(sorted(added))} to {name}: only marks and notes may be "
                       "added, or old records come to mean something else")
            if versions.index(version) < versions.index(new["version"]):
                continue
            if {o for _, p, o in says if p == OWL.deprecated} != {Literal(True)}:
                yield f"{module} {version} does not mark {name} as deprecated"
            if successor and (URIRef(successor), OWL.deprecated, Literal(True)) in all_:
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
        if name not in facts.told:
            yield f"{name} was not told"
            continue
        day = facts.told[name]["told_on"]
        if day > facts.as_of:
            yield f"the notice to {name} is of a day to come"
        elif not told_in_time(day.toordinal(), plan["end_support"].toordinal(), plan["notice_days"], bool(why),
                              facts.attested_since(name)):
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
            lines |= dict.fromkeys(line for here in found for line in facts.users(*here))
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
        result, needs = facts.without(entry, facts.home, paths)
        proven |= needs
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
    """Every path in the two folders that are read as a whole: a file that is added has no digest that could change."""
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
        path = Path(args.plan).resolve()
        inputs = Inputs(path.parent)
        plan, as_of = read_plan(inputs, path), getattr(args, "as_of", None) or date.today()
        there, packages = listing(plan, path.parent), Packages(path.parent / plan["releases"], inputs)
        if args.command == "digest":
            print(digest_of(plan, args.stage, inputs, path.parent, sibling("ontology-validation", "check_answer"),
                            packages))
            return 0
        approvals = read_approvals(inputs, args.approvals) if args.approvals else {}
        found = list(missing(Facts(plan, as_of, inputs, path.parent, packages), approvals, args.stage))
        changed = [n for n, now in inputs.again().items() if now != inputs.found[n]]
        changed += [os.path.relpath(p, path.parent) for p in sorted({*there} ^ {*listing(plan, path.parent)})]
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
