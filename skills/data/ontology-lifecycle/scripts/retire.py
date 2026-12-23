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
  - for terms: the present release marks each one owl:deprecated, names its successor with dcterms:isReplacedBy, and
    keeps every statement that the old release made about it, so the identifier keeps its meaning. A later release in
    the folder has to do the same, and no successor is itself deprecated. For a release: a later release of the module
  - the old release, unaltered, in the releases folder
  - the approval of this stage by the approver, given for exactly this plan
unsupported  maintenance ends. It needs all of the above, and
  - a notice to every registered user, notice_days before end_support, and end_support has come
  - its own approval
retired      active use ends. It needs all of the above, and
  - retire_on has come, and it is not before end_support
  - every registered user is gone: its record is retired, or was attested after its notice and no longer names the
    subject. Or its owner accepted the risk until a day that has not passed
  - a register whose statement that all users are listed is not out of date, and no user record that is
  - no package that depends on it: for each module, the newest release and every one that an active consumer runs,
    unless its owner accepted the risk. Each of these has to be in the releases folder
  - the history questions, answered as agreed by the old release. For each term, one that fails without the term
  - its own approval
A user is an active consumer whose record names a subject term, or a history question that fails without one, or runs
the retired release or something that requires it. A consumer that uses the module and lists no terms at all counts as a
user of every term.

Exit 0: the stage may be in force, and the last line says "may be". 1: something is missing; each NO line says what.
2: an input or argument is not valid.
"""
import argparse
import hashlib
import json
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
    from rdflib import OWL, RDFS, BNode, Literal, URIRef
    from rdflib.namespace import DCTERMS
except ImportError as exc:
    sys.exit(f"retire.py needs rdflib, pyshacl and the ontology-change skill beside this one, in {SKILLS}: {exc}")

PLAN, APPROVALS = "ontology-retirement/1", "retirement-approvals/1"
POINTERS = {DCTERMS.replaces, RDFS.seeAlso}   # to name a retired term with these is not to use it
STAGES = ("deprecated", "unsupported", "retired")
COVERS = {   # the fields of the plan that each stage adds to what its approval is about
    "deprecated": ("id", "asked_by", "approver", "releases", "module", "before", "now", "terms", "ground",
                   "replacement"),
    "unsupported": ("register", "end_support", "notice_days", "notice"),
    "retired": ("retire_on", "accepted_risk", "history", "retention")}
KINDS = ("replaced", "wrong", "duplicate", "scope-ended", "inactive")
A_VERSION = {"version": A_TEXT, "manifest": (lambda v: isinstance(v, str) and bool(SHA256.fullmatch(v)),
                                             "the SHA-256 of its manifest.json")}


# ---- the rules ---------------------------------------------------------------------------

def grounded(kinds: list[str]) -> bool:
    """A quiet usage log is no ground on its own, however often it is given."""
    return any(kind != "inactive" for kind in kinds)


def settled(uses_it: bool, attested_after_notice: bool, risk_accepted: bool) -> bool:
    """Whether one registered consumer stands in the way no longer."""
    return risk_accepted or (not uses_it and attested_after_notice)


def notice_long_enough(told: int, end: int, needed: int) -> bool:
    """All in days: when a user was told, when support ends, and how long the notice has to be."""
    return end - told >= needed


# ---- reading -----------------------------------------------------------------------------

def read_plan(inputs, path):
    where = inputs.name(path)
    plan = table(inputs.read(path), where, "retirement", PLAN, {
        "id": A_NAME, "asked_by": A_TEXT, "approver": A_TEXT, "releases": A_TEXT, "register": A_TEXT, "module": A_NAME,
        "before": A_TABLE, "now": A_TABLE, "terms": A_LIST, "end_support": A_DAY, "retire_on": A_DAY,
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
                                            "words": A_TEXT}),
                         ("history", {"question": A_TEXT, "contract": A_TEXT})):
        key = "question" if name == "history" else "consumer"
        for entry in plan.setdefault(name, []):
            table(entry, f"{where}, {name}", None, None, fields)
        if len({e[key] for e in plan[name]}) != len(plan[name]):
            raise BadInput(f"{where}: two {name} tables name the same {key}")
    if plan["retire_on"] < plan["end_support"]:
        raise BadInput(f"{where}: retire_on is before end_support")
    return plan


def digest_of(plan, stage, inputs, home, checker):
    """What an approval of this stage is about: the plan so far, and every file that this part of it names."""
    fields = [f for s in STAGES[:STAGES.index(stage) + 1] for f in COVERS[s]]
    paths = [g["evidence"] for g in plan["ground"]] + [plan["replacement"].get("guidance")]
    paths += [n["evidence"] for n in plan["notice"]] if "notice" in fields else []
    named = {p: inputs.digest(home / p) for p in paths if p is not None}
    if "history" in fields:
        for entry in plan["history"]:
            entry = {"id": entry["question"], "contract": entry["contract"]}
            path, asked, _, _ = impact.contract(checker, entry, home, inputs)
            named |= {inputs.name(p): inputs.digest(p) for p in (path, path.parent / asked["query"])}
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
    """Every package in the releases folder, read once."""

    def __init__(self, folder, inputs):
        self.folder, self.inputs, self.checker = Path(folder), inputs, sibling("ontology", "check_packages")
        if not self.folder.is_dir():
            raise BadInput(f"{folder} is not a folder")
        self.versions, self.graphs = {}, {}
        for path in sorted(self.folder.glob("*/*/manifest.json")):
            if self.checker.VERSION.fullmatch(path.parent.name):
                self.versions.setdefault(path.parent.parent.name, []).append(path.parent.name)
        for found in self.versions.values():
            found.sort(key=self.checker.version_key)

    def manifest(self, module, version):
        return self.inputs.digest(self.folder / module / version / "manifest.json")

    def wrong(self, module, version):
        return [f.replace(str(self.folder), "releases") for f in
                self.checker.check_package(str(self.folder), module, version)]

    def asks(self, module, version):
        try:
            return self.checker.read_manifest(str(self.folder), module, version).get("depends_on") or {}
        except ValueError as exc:
            raise BadInput(str(exc)) from None

    def files(self, module, version):
        folder = self.folder / module / version
        return [p for p in (folder / f"{module}.ttl", folder / "shapes.ttl") if p.is_file()]

    def statements(self, module, version):
        if (module, version) not in self.graphs:
            paths = self.files(module, version)
            for path in paths:
                self.inputs.read(path)
            self.graphs[module, version] = {t[1:] for t in impact.load(paths).statements()}
        return self.graphs[module, version]

    def needs(self, module, version, target, seen=()):
        """Whether a package requires the target release, directly or through others."""
        if version not in self.versions.get(module, ()) or (module, version) in seen:
            return False
        return any(pair == target or self.needs(*pair, target, (*seen, (module, version)))
                   for pair in self.asks(module, version).items())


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

def why_and_what_instead(plan, inputs, home):
    if not grounded([g["kind"] for g in plan["ground"]]):
        yield "the only ground is inactivity: a quiet log does not show that nobody relies on it"
    for path in [g["evidence"] for g in plan["ground"]] + [plan["replacement"].get("guidance")]:
        if path is not None and not inputs.read(home / path).strip():
            yield f"{path} is empty"


def kept_and_marked(plan, packages):
    """The old release is whole, and every later one keeps what the terms meant and says that they are deprecated."""
    module, old, new = plan["module"], plan["before"], plan["now"]
    versions = packages.versions.get(module, [])
    for side in (old, new):
        if side["version"] not in versions:
            yield f"there is no package {module} {side['version']}"
            return
        if packages.manifest(module, side["version"]) != side["manifest"]:
            yield f"{module} {side['version']} is not the package that the plan names"
        yield from packages.wrong(module, side["version"])
    if versions.index(new["version"]) <= versions.index(old["version"]):
        yield f"{new['version']} is not later than {old['version']}"
        return
    was = packages.statements(module, old["version"])
    for name in plan["terms"]:
        term, meant = URIRef(name), about(was, URIRef(name))
        if not meant:
            yield f"{module} {old['version']} says nothing about {name}"
        successor = plan["replacement"].get("terms", {}).get(name)
        if "guidance" in plan["replacement"] and successor is None:
            yield f"the replacement names no successor for {name}"
        for version in versions[versions.index(new["version"]):]:
            says = about(packages.statements(module, version), term)
            if meant - says:
                yield (f"{module} {version} dropped or changed {len(meant - says)} statements about {name}: an "
                       "identifier keeps its meaning")
            if (term, OWL.deprecated, Literal(True)) not in says:
                yield f"{module} {version} does not mark {name} as deprecated"
            going = (URIRef(successor or name), OWL.deprecated, Literal(True))
            if successor and going in packages.statements(module, version):
                yield f"{module} {version} marks the successor {successor} as deprecated too"
            named = {str(o) for _, p, o in says if p == DCTERMS.isReplacedBy}
            if named != ({successor} if successor else set()):
                yield f"{module} {version} names {', '.join(sorted(named)) or 'no successor'} for {name}"


def uses(consumer, plan, packages, tests):
    """Whether a consumer's record says, or leaves open, that it relies on the subject. tests holds the history
    questions that fail without one of the terms."""
    if consumer["status"] != "active":
        return False
    if plan["terms"]:
        return bool(set(plan["terms"]) & set(consumer["terms"]) or tests & set(consumer["questions"])) or (
            not consumer["terms"] and plan["module"] in consumer["uses"])
    target = (plan["module"], plan["before"]["version"])
    return any((module, use["deployed"]) == target or packages.needs(module, use["deployed"], target)
               for module, use in consumer["uses"].items())


def risk_accepted(plan, consumer, as_of):
    """Whether the owner of this consumer accepted the risk for this day."""
    return any(r["consumer"] == consumer["id"] and r["by"] == consumer["owner_role"] and r["on"] <= as_of <= r["until"]
               for r in plan["accepted_risk"])


def told_in_time(plan, consumers, packages, tests, inputs, home, as_of):
    """A notice that is long enough before the end is also not of a day to come, once the end has come."""
    told = {n["consumer"]: n for n in plan["notice"]}
    for name in sorted(set(told) - set(consumers)):
        yield f"{name} was told and is not in the register; keep the record of a retired consumer"
    for name, consumer in sorted(consumers.items()):
        if name not in told:
            if uses(consumer, plan, packages, tests):
                yield f"{name} was not told"
            continue
        notice = told[name]
        if not inputs.read(home / notice["evidence"]).strip():
            yield f"{notice['evidence']} is empty"
        if not notice_long_enough(notice["told_on"].toordinal(), plan["end_support"].toordinal(), plan["notice_days"]):
            yield f"{name} was told on {notice['told_on']}, and it has to be {plan['notice_days']} days before the end"
    if as_of < plan["end_support"]:
        yield f"support ends on {plan['end_support']}"


def nobody_left(plan, register, consumers, packages, tests, as_of):
    if as_of < plan["retire_on"]:
        yield f"the day of retirement is {plan['retire_on']}"
    module, told = plan["module"], {n["consumer"]: n["told_on"] for n in plan["notice"]}
    found, = impact.coverage(register, [c for c in consumers.values() if c["status"] == "active"], {module}, as_of)
    if found["list"] in ("unknown", "stale"):
        yield f"nobody states now that every consumer of {module} is registered: the list is {found['list']}"
    risks = {r["consumer"] for r in plan["accepted_risk"]}
    for name in sorted(risks - set(consumers)):
        yield f"a risk was accepted for {name}, which is not in the register"
    for name, consumer in sorted(consumers.items()):
        if consumer["status"] != "active":
            continue
        old = impact.out_of_date(consumer["attested_on"], as_of, register["attest_days"])
        if old:
            yield f"the record of {name} is out of date: attested on {consumer['attested_on']}, {old}"
        after = name not in told or consumer["attested_on"] > told[name]
        if not settled(uses(consumer, plan, packages, tests), after, risk_accepted(plan, consumer, as_of)):
            yield (f"{name} still relies on it, or has not said since the notice that it does not"
                   + (": the accepted risk is not its owner's, or not for today" if name in risks else ""))


def nothing_depends(plan, consumers, packages, as_of):
    """The newest release of each module, and each that an active consumer runs, does not rest on the subject. What a
    consumer runs is its owner's risk once they accepted it."""
    live = {(m, found[-1]) for m, found in packages.versions.items()}
    for name, consumer in sorted(consumers.items()):
        if consumer["status"] != "active" or risk_accepted(plan, consumer, as_of):
            continue
        for module, use in consumer["uses"].items():
            if use["deployed"] in packages.versions.get(module, ()):
                live.add((module, use["deployed"]))
            else:
                yield (f"{name} runs {module} {use['deployed']}, which is not in the releases folder, so nobody can "
                       "see whether it rests on this")
    if not plan["terms"]:
        target = (plan["module"], plan["before"]["version"])
        for module, version in sorted(live - {target}):
            if packages.needs(module, version, target):
                yield f"{module} {version} requires {target[0]} {target[1]}"
        return
    gone = {URIRef(t) for t in plan["terms"]}
    after = packages.versions.get(plan["module"], [])
    after = after[after.index(plan["now"]["version"]):] if plan["now"]["version"] in after else []
    for module, version in sorted(live):
        if module == plan["module"] and version not in after:
            continue   # an older release of the module itself, which its consumer's own record answers for
        said = packages.statements(module, version)
        old = {s for s, p, o in said if p == OWL.deprecated and o == Literal(True)}
        own = set().union(*(about(said, t) for t in gone | old))
        users = {str(s) if isinstance(s, URIRef) else "a shape or restriction" for s, p, o in said - own
                 if p in gone or o in gone and p not in POINTERS}
        for user in sorted(users):
            yield f"{module} {version}: {user} still uses a term that is to be retired"


def history(plan, packages, inputs, home, checker):
    """Ask the old release the agreed questions. Gives what is wrong, and the questions that fail without a term."""
    if not plan["history"]:
        return ["no question shows that the old release still answers"], set()
    module, version = plan["module"], plan["before"]["version"]
    if version not in packages.versions.get(module, ()):
        return [], set()   # kept_and_marked says so
    paths, waiting, seen = [], [(module, version)], set()
    while waiting:
        here = waiting.pop()
        if here not in seen and here[1] in packages.versions.get(here[0], ()):
            seen.add(here)
            paths += packages.files(*here)
            waiting += packages.asks(*here).items()
    wrong, proven, tests = [], set(), set()
    for entry in plan["history"]:
        entry = {"id": entry["question"], "contract": entry["contract"]}
        result = impact.answer(checker, entry, home, impact.load(paths), inputs)[0]
        if result["status"] != "pass":
            wrong.append(f"the old release no longer answers {entry['id']} as agreed: {result['diagnostic']}")
            continue
        needs = {t for t in plan["terms"] if impact.answer(
            checker, entry, home, impact.load(paths).without(URIRef(t)), inputs)[0]["status"] == "fail"}
        proven |= needs
        tests |= {entry["id"]} if needs else set()
    return wrong + [f"no history question depends on {term}, so nothing shows that its past can be read"
                    for term in sorted(set(plan["terms"]) - proven)], tests


def approved(plan, digest, approvals, stage, as_of):
    entry = approvals.get(stage)
    if entry is None:
        yield f"{stage} was not approved"
    elif entry["by"] != plan["approver"]:
        yield f"{stage} was approved by {entry['by']}, and only {plan['approver']} may"
    elif entry["digest"] != digest:
        yield f"the approval of {stage} is for another plan, or a file that the plan names has changed"
    elif entry["on"] > as_of:
        yield f"the approval of {stage} is of a day to come"


def missing(plan, approvals, stage, as_of, inputs, home):
    """Everything that stands in the way of a stage, in the order of the stages."""
    packages, checker = Packages(home / plan["releases"], inputs), sibling("ontology-validation", "check_answer")
    register, consumers = impact.read_register(inputs, home / plan["register"])

    def approval(name):
        return approved(plan, digest_of(plan, name, inputs, home, checker), approvals, name, as_of)

    yield from why_and_what_instead(plan, inputs, home)
    yield from kept_and_marked(plan, packages)
    yield from approval("deprecated")
    if stage == "deprecated":
        return
    unanswered, tests = history(plan, packages, inputs, home, checker)
    yield from told_in_time(plan, consumers, packages, tests, inputs, home, as_of)
    yield from approval("unsupported")
    if stage == "unsupported":
        return
    yield from nobody_left(plan, register, consumers, packages, tests, as_of)
    yield from nothing_depends(plan, consumers, packages, as_of)
    yield from unanswered
    yield from approval("retired")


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
        if args.command == "digest":
            print(digest_of(plan, args.stage, inputs, path.parent, sibling("ontology-validation", "check_answer")))
            return 0
        approvals = read_approvals(inputs, args.approvals) if args.approvals else {}
        found = list(missing(plan, approvals, args.stage, as_of, inputs, path.parent))
        changed = [n for n, now in inputs.again().items() if now != inputs.found[n]]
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
