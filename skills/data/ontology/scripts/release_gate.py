#!/usr/bin/env python3
"""Step 10: show whether one release candidate may be issued, and issue it only as it was approved
(references/release.md, "The release gate").

Run (uv run --no-project --python=">=3.11" --with rdflib --with pyyaml --with pyshacl python release_gate.py ...):
  release_gate.py check <gate.toml> --releases <dir> [--as-of YYYY-MM-DD] [--report <new.json>]
      run the construction checks on the candidate, read the question results and the decisions, and say what is
      missing; the "binds" digest it prints is what each decision must name
  release_gate.py issue <gate.toml> --answers <release.yaml> --releases <dir> --report <new.json>
      do the same, then build the release, only when nothing is missing and the release answers give the approved
      candidate again, byte for byte, once its version, date and approval are set back
  release_gate.py read <module>/<version> --releases <dir>
      say what any package records about its approval, also one made before this gate; nothing is written

The gate file (templates/release-gate.toml is an example) is a TOML file; its paths are relative to it:
  gate            "release-gate/1"
  answers         the candidate's answers file, as build_package.py read it
  author          who made the candidate: a person, or an agent and its model
  uses            the intended uses this release is for, each one a use of the readiness report
  readiness       the report of the ontology-validation skill's check_readiness.py on the candidate's files
  identities      the ledger of identities.py, or no_identities = "why no records are matched"
  mappings        optional; the SSSOM files that belong to the candidate
  examples        optional; example graphs that the questions also read (references/new-module.md, rule 9). They hold
                  records, and neither declare nor describe a term
  [[decision]]    one table per decision; add new ones at the end and keep the old ones:
    authority       "technical", "domain" or "release"
    decided         "approve" or "refuse"
    who, by         the name, and "person" or "agent"; only a person decides on the domain and the release
    words           the exact words
    recorded_in     where they are recorded
    binds           the digest that check printed for what was decided on

What "binds" covers: the candidate's manifest (so every file in it), the version and manifest of each dependency it
loads, the uses, the author, the readiness report, the identity ledger, the mappings and the examples. A change to
any of them gives another digest, and every earlier decision is then stale. Only new decisions on the new digest count.

Blocked means: a construction check fails, the package differs from a fresh build of its answers, a dependency was
altered or is itself a candidate, a match of records waits for a person, a use has a required question that did not
pass, the questions read a file that is neither in a package nor a named example, or somebody refused. An exception
that has expired excuses nothing: check looks at today or at --as-of, and issue at today or at the release's date,
whichever is later.
The findings of check_taxonomy.py and check_cardinality.py are listed for the technical reviewer, because a recorded
decision may accept one. check_code_lists.py needs example data that no package holds, so run it by itself.

The tool cannot tell whether a name or a quotation is true, or whether that person holds the authority. It does not
run the questions again: it reads the readiness report, so produce that report yourself.

A report is never written inside the releases folder or a package it links to, because a package does not change.

Exit 0: the candidate may be issued, or was issued, or the package that was read is intact. Exit 1: it is blocked or
waits for a decision, or the package is not intact. Exit 2: an input is wrong or cannot be read.
"""
import argparse
from collections import Counter
from datetime import date, datetime, timezone
import hashlib
import json
import os
import re
import sys
import tomllib
import unicodedata

from rdflib import Graph
from rdflib.namespace import OWL, RDF, RDFS, SH, SKOS

import build_package
from build_package import Refusal
import check_cardinality
import check_changelogs
import check_packages
import check_sssom
import check_taxonomy
import identities

GATE, REPORT, READINESS = "release-gate/1", "release-gate-report/1", "readiness-report/1"
AUTHORITIES = ("technical", "domain", "release")
MAY, WAITS, BLOCKED = "may be issued", "waits for a decision", "blocked"
SHA256 = re.compile(r"[0-9a-f]{64}")
# A subject with a type from these vocabularies is a term, except for the types that a record may have. So is one with a
# statement that only a term has.
VOCABULARIES = tuple(str(v) for v in (RDF, RDFS, OWL, SKOS, SH))
RECORDS = {OWL.NamedIndividual, OWL.Thing, OWL.Ontology, RDFS.Resource, RDF.List, RDF.Seq, RDF.Bag, RDF.Alt,
           RDF.Statement}
LINKS = {OWL.sameAs, OWL.differentFrom, OWL.versionInfo, OWL.versionIRI}
TERM_ONLY = {RDFS.subClassOf, RDFS.subPropertyOf, RDFS.domain, RDFS.range, SKOS.inScheme, SKOS.topConceptOf,
             SKOS.hasTopConcept, SKOS.semanticRelation, SKOS.broader, SKOS.narrower, SKOS.related,
             SKOS.broaderTransitive, SKOS.narrowerTransitive, SKOS.mappingRelation, SKOS.exactMatch, SKOS.closeMatch,
             SKOS.broadMatch, SKOS.narrowMatch, SKOS.relatedMatch}
NOWHERE = "https://relative.invalid/"


def standing(decisions, now):
    """What an authority has decided on the candidate as it is now, from its (digest, approves) pairs in order.

    Only a decision on exactly this digest counts, and the last of them stands."""
    current = [approves for binds, approves in decisions if binds == now]
    if current:
        return "approved" if current[-1] else "refused"
    return "stale" if decisions else "missing"


def verdict(blocked, technical, domain, release):
    """Whether the candidate may be issued, from the checks and what each authority has decided."""
    each = (technical, domain, release)
    if blocked or "refused" in each:
        return BLOCKED
    return MAY if each == ("approved",) * 3 else WAITS


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def digest(value):
    return sha256(json.dumps(value, ensure_ascii=True, sort_keys=True).encode("ascii"))


class Inputs:
    """Every file and folder that was read, so that a change during the run is found before anything is issued."""

    def __init__(self):
        self.seen = {}

    def read(self, path, what):
        try:
            with open(path, "rb") as f:
                data = f.read()
        except (OSError, ValueError) as exc:
            raise Refusal(f"cannot read {what} ({type(exc).__name__})") from None
        if self.seen.setdefault(path, sha256(data)) != sha256(data):
            raise Refusal(f"{what} changed during the run; run it again")
        return data

    def folder(self, path, what):
        """The files of a package folder as {name: bytes}."""
        try:
            names = sorted(os.listdir(path))
        except (OSError, ValueError) as exc:
            raise Refusal(f"cannot read {what} ({type(exc).__name__})") from None
        if self.seen.setdefault(path, names) != names:
            raise Refusal(f"{what} changed during the run; run it again")
        return {name: self.read(os.path.join(path, name), f"{name} of {what}") for name in names}

    def unchanged(self):
        for path, before in list(self.seen.items()):
            if isinstance(before, list):
                self.folder(path, "a package")
            else:
                self.read(path, "an input")


def table(value, where, required, optional=()):
    if not isinstance(value, dict):
        raise Refusal(f"{where} is not a table")
    for key in required:
        if key not in value:
            raise Refusal(f"{where} has no {key}")
    unknown = sorted(set(value) - set(required) - set(optional))
    if unknown:
        raise Refusal(f"{where} has an unknown key: {unknown[0]}")


def text(value, where):
    if not isinstance(value, str) or not value.strip():
        raise Refusal(f"{where} must be text")
    return value


def names(value, where):
    if not isinstance(value, list) or not value:
        raise Refusal(f"{where} must be a list of text")
    for v in value:
        text(v, where)
    if len(set(value)) != len(value):
        raise Refusal(f"{where} names one thing twice")
    return value


def read_gate(path, inputs):
    try:
        gate = tomllib.loads(inputs.read(path, "the gate file").decode("utf-8"))
    except (ValueError, RecursionError):
        raise Refusal("the gate file is not TOML in UTF-8") from None
    table(gate, "the gate file", ("gate", "answers", "author", "uses", "readiness"),
          ("identities", "no_identities", "mappings", "examples", "decision"))
    if gate["gate"] != GATE:
        raise Refusal(f'gate must be "{GATE}"')
    for key in ("answers", "author", "readiness"):
        text(gate[key], key)
    names(gate["uses"], "uses")
    if ("identities" in gate) == ("no_identities" in gate):
        raise Refusal("give identities, the ledger of matched records, or no_identities, why there is none")
    text(gate.get("identities", gate.get("no_identities")), "identities or no_identities")
    for key in ("mappings", "examples"):
        if key in gate:
            names(gate[key], key)
    if not isinstance(gate.setdefault("decision", []), list):
        raise Refusal("write each decision as [[decision]]")
    for n, d in enumerate(gate["decision"], 1):
        where = f"decision {n}"
        table(d, where, ("authority", "decided", "who", "by", "words", "recorded_in", "binds"))
        for key in d:
            text(d[key], f"{where}: {key}")
        for key, allowed in (("authority", AUTHORITIES), ("decided", ("approve", "refuse")),
                             ("by", ("person", "agent"))):
            if d[key] not in allowed:
                raise Refusal(f"{where}: {key} must be one of {', '.join(allowed)}")
        if not SHA256.fullmatch(d["binds"]):
            raise Refusal(f"{where}: binds must be the digest that check printed")
    gate["_base"] = os.path.dirname(os.path.abspath(path))
    return gate


def one_each(pairs):
    if len({k for k, _ in pairs}) != len(pairs):
        raise ValueError("a repeated key")
    return dict(pairs)


def read_answers(path, inputs):
    """The answers, with every file they name recorded as an input."""
    inputs.read(path, "an answers file")
    answers = build_package.read_answers(path)
    for name in answers["sources"] + answers["shapes"]:
        inputs.read(os.path.join(answers["_base"], name), "a source file")
    return answers


def differing(built, package):
    """The names of the files that differ between a fresh build and a package as {name: bytes}."""
    return sorted(n for n in set(built) | set(package) if n not in built or n not in package
                  or built[n].encode("utf-8") != package[n])


def plain(name):
    return " ".join(unicodedata.normalize("NFKC", name).casefold().split())


def dependencies(releases, manifest, inputs):
    """{module: {version, manifest, graph}} of every package the candidate loads, what is wrong with them, and the
    terms they declare."""
    lock, wrong, declared = {}, [], set()
    try:
        selected = check_packages.closure(releases, manifest.get("depends_on") or {})
    except (OSError, ValueError, TypeError, AttributeError):
        return lock, ["a package that the candidate depends on is missing, or its manifest cannot be read"], declared
    for module, version in sorted(selected.items()):
        files = inputs.folder(os.path.join(releases, module, version), f"{module} {version}")
        wrong += check_packages.check_package(releases, module, version)
        if "-" in version:
            wrong.append(f"{module} {version} is itself a candidate, and a release cannot depend on one")
        if f"{module}.ttl" in files:
            declared |= terms(graph(files[f"{module}.ttl"], f"{module} {version}"))
            lock[module] = {"version": version, "manifest": sha256(files["manifest.json"]),
                            "graph": sha256(files[f"{module}.ttl"])}
    return lock, wrong, declared


def graph(data, what):
    """The graph of a Turtle file whose meaning does not depend on the folder it lies in."""
    try:
        g = Graph().parse(data=data, format="turtle", publicID=NOWHERE)
    except Exception as exc:   # rdflib raises several parser types
        raise Refusal(f"cannot read {what} as Turtle ({type(exc).__name__})") from None
    if f"<{NOWHERE}" in g.serialize(format="nt"):
        raise Refusal(f"{what} has a relative IRI, so it says something else in every folder; write the IRI in full")
    return g


def terms(g):
    """The subjects that a graph declares as terms, or states something of that only a term has."""
    return ({s for s, t in g.subject_objects(RDF.type) if str(t).startswith(VOCABULARIES) and t not in RECORDS}
            | {s for s, p in g.subject_predicates() if p in TERM_ONLY or p.startswith(str(OWL)) and p not in LINKS})


def findings(module, files):
    """What the checks find that a recorded decision may accept."""
    data = Graph().parse(data=files[f"{module}.ttl"], format="turtle")
    shapes = Graph().parse(data=files["shapes.ttl"], format="turtle")
    found = check_taxonomy.check(data) + check_cardinality.check(data, shapes)
    return [f"{name}: {message}" for name, message in found]


def waiting_matches(path, inputs):
    """The matches of records that wait for a person, and the digest of the ledger."""
    data = inputs.read(path, "the identity ledger")
    try:
        waiting = identities.build(identities.read_ledger(path))["to_review"]
    except identities.Invalid as exc:
        raise Refusal(f"the identity ledger: {exc}") from None
    return waiting, sha256(data)


def question_results(data, uses, graphs, examples, today):
    """What the readiness report says of each use, what blocks, and what to know, for the graphs {name: digest}."""
    try:
        report = json.loads(data.decode("utf-8"), object_pairs_hook=one_each)
        if report["report"] != READINESS or not isinstance(report["uses"], list):
            raise ValueError
        read = Counter(c["sha256"] for c in report["candidates"])
        if any(c["format"] != "turtle" for c in report["candidates"]):
            raise ValueError
        by_use = one_each([(u["id"], u) for u in report["uses"]])
        rows = {use: [(c["question"], c["role"], c["outcome"]) for c in u["checks"]] for use, u in by_use.items()}
        excused = {use: {e["question"] for e in u["exceptions"]
                         if e["state"] == "valid" and date.fromisoformat(e["expires"]) >= today}
                   for use, u in by_use.items()}
        ready = {use: u["status"] in ("ready-for-authorization", "authorized") for use, u in by_use.items()}
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        raise Refusal(f'readiness is not a "{READINESS}" report of check_readiness.py') from None
    blocks = [f"the questions were not asked of {name} as it is now" for name, d in graphs.items() if d not in read]
    outside = (read - Counter([*graphs.values(), *examples.values()])).total()
    if outside:
        blocks.append(f"the questions also read {outside} file(s) that are no part of the release and no named example")
    notes = [f"the questions also read the example {name}, which is no part of the release"
             for name, d in examples.items() if d in read]
    notes += [f'the readiness report has a use that this release does not name: "{u}"' for u in by_use if u not in uses]
    shown = {}
    for use in uses:
        if use not in by_use:
            blocks.append(f'the readiness report has no use "{use}"')
            continue
        shown[use] = [f"{question} ({role}): {outcome}" for question, role, outcome in rows[use]]
        failed = [f"{question} {outcome}" for question, role, outcome in rows[use]
                  if outcome != "pass" and not (role == "noncritical" and question in excused[use])]
        if failed or not ready[use] or not any(role == "held-out" for _, role, _ in rows[use]):
            blocks.append(f'the use "{use}" is not ready' + (": " + ", ".join(failed) if failed else ""))
    return shown, blocks, notes


def not_counted(decision, author):
    """Why an approval does not count, or None."""
    if decision["authority"] != "release" and plain(decision["who"]) == plain(author):
        return "the author cannot approve their own work"
    if decision["authority"] != "technical" and decision["by"] != "person":
        return "only a person decides on the domain and the release"
    return None


def assess(path, releases, today, inputs):
    """Everything the gate knows about the candidate as it is now."""
    gate = read_gate(path, inputs)
    here = lambda name: os.path.join(gate["_base"], name)
    answers = read_answers(here(gate["answers"]), inputs)
    module, version = answers["module"], answers["version"]
    if "-" not in version:
        raise Refusal("answers names a release; the gate reads a candidate such as 1.0.0-rc.1")
    where = f"{module} {version}"
    files = inputs.folder(os.path.join(releases, module, version), where)
    blocks = check_packages.check_package(releases, module, version)
    changelog = files.get("CHANGELOG.md", b"").decode("utf-8", "replace")
    blocks += [m for _, m in check_changelogs.check_text(changelog, where)]
    changed = differing(build_package.build(answers, releases), files)
    if changed:
        blocks.append(f"{where} differs from a fresh build of its answers: {', '.join(changed)}")
    try:
        manifest = check_packages.read_manifest(releases, module, version)
    except (OSError, ValueError):
        manifest = {}
    lock, wrong, declared = dependencies(releases, manifest, inputs)
    if not blocks:
        declared |= terms(graph(files[f"{module}.ttl"], where))
    blocks += wrong
    to_see = findings(module, files) if not blocks else []
    mappings = {}
    for name in gate.get("mappings", []):
        data = inputs.read(here(name), "a mapping file")
        mappings[name] = sha256(data)
        try:
            blocks += [f"{name}: {m}" for _, m in check_sssom.check_text(data.decode("utf-8"))]
        except UnicodeDecodeError:
            raise Refusal("a mapping file is not in UTF-8") from None
    examples = {}
    for name in gate.get("examples", []):
        data = inputs.read(here(name), "an example")
        examples[name] = sha256(data)
        example = graph(data, name)
        found = sorted(str(s) for s in terms(example) | declared & set(example.subjects()))
        if found:
            blocks.append(f"the example {name} declares or describes the term {found[0]}, which belongs in the release")
    matched = {"none": gate.get("no_identities")}
    if "identities" in gate:
        waiting, matched = waiting_matches(here(gate["identities"]), inputs)
        blocks += [f"records: {line}" for line in waiting]
    data = inputs.read(here(gate["readiness"]), "the readiness report")
    graphs = {where: sha256(files.get(f"{module}.ttl", b""))}
    graphs.update({f"{m} {d['version']}": d["graph"] for m, d in lock.items()})
    questions, unready, notes = question_results(data, gate["uses"], graphs, examples, today)
    blocks += unready
    parts = {"module": module, "version": version, "candidate": sha256(files.get("manifest.json", b"")),
             "dependencies": lock, "uses": sorted(gate["uses"]), "author": gate["author"],
             "readiness": sha256(data), "identities": matched, "mappings": mappings, "examples": examples}
    binds = digest(parts)
    decisions, counted = [], {a: [] for a in AUTHORITIES}
    for d in gate["decision"]:
        why = not_counted(d, gate["author"]) if d["decided"] == "approve" else None
        decisions.append({**d, "current": d["binds"] == binds, "not_counted": why})
        if not why:
            counted[d["authority"]].append((d["binds"], d["decided"] == "approve"))
    stands = {a: standing(counted[a], binds) for a in AUTHORITIES}
    inputs.unchanged()
    return {"gate": REPORT, "state": verdict(bool(blocks), *stands.values()), "binds": binds, **parts,
            "blocks": blocks, "to_see": to_see, "notes": notes, "questions": questions, "authorities": stands,
            "decisions": decisions}, files


def lines(report):
    yield f"{report['module']} {report['version']}: {report['state']}"
    yield f"candidate manifest: {report['candidate']}"
    for module, d in report["dependencies"].items():
        yield f"depends on {module} {d['version']}: {d['manifest']}"
    for use, rows in report["questions"].items():
        yield f'use "{use}": ' + "; ".join(rows)
    yield from (f"BLOCKS {b}" for b in report["blocks"])
    yield from (f"to see: {f}" for f in report["to_see"])
    yield from (f"note: {n}" for n in report["notes"])
    for n, d in enumerate(report["decisions"], 1):
        if d["not_counted"]:
            yield f"decision {n} does not count: {d['not_counted']}"
    said = {"approved": "approved", "refused": "REFUSED", "missing": "no decision yet",
            "stale": "decided on an earlier state, so it does not count now"}
    yield from (f"{a}: {said[s]}" for a, s in report["authorities"].items())
    yield f"binds: {report['binds']}"


def new_report(path, releases):
    """Create the report file before anything is issued, outside the packages, and never replace one."""
    try:
        top = [releases, *(e.path for e in os.scandir(releases) if e.is_dir())]
        roots = {os.path.realpath(p) for p in top + [e.path for m in top[1:] for e in os.scandir(m) if e.is_dir()]}
        real = os.path.realpath(path)
        if any(os.path.commonpath([root, real]) == root for root in roots):
            raise Refusal("write the report outside the releases folder and its packages; a package never changes")
        return os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644), "w", encoding="utf-8", newline="\n")
    except OSError as exc:
        raise Refusal(f"cannot create the report ({type(exc).__name__}); an existing one is never replaced") from None


def write_report(f, report):
    try:
        with f:
            json.dump(report, f, ensure_ascii=False, indent=2)
            f.write("\n")
    except OSError as exc:
        raise Refusal(f"cannot write the report ({type(exc).__name__})") from None


def released(report, candidate, answers, releases, inputs):
    """The files of the release, refused unless they are the approved candidate with the approval that stands."""
    want = report["version"].split("-", 1)[0]
    if (answers["module"], answers["version"]) != (report["module"], want):
        raise Refusal(f"the release answers must name {report['module']} {want}")
    last = [d for d in report["decisions"] if d["authority"] == "release" and d["current"] and not d["not_counted"]][-1]
    if any(answers["approval"][k] != last[k].strip() for k in ("who", "recorded_in", "words")):
        raise Refusal("the approval in the release answers is not the release decision that stands")
    files = build_package.build(answers, releases)
    twin = {**answers, "version": report["version"], "issued": None, "approval": None}
    changed = differing(build_package.build(twin, releases), candidate)
    if changed:
        raise Refusal(f"the release answers do not give the approved candidate again: {', '.join(changed)}")
    inputs.unchanged()
    return files


def issue(args, report, candidate, answers, inputs):
    files = released(report, candidate, answers, args.releases, inputs)
    f, done = new_report(args.report, args.releases), False

    def last_look():
        """With the release in place: stop if an input changed since the check, and otherwise write the report."""
        nonlocal done
        inputs.unchanged()
        report["issued"] = {"version": answers["version"], "manifest": sha256(files["manifest.json"].encode("utf-8"))}
        write_report(f, report)
        done = True
    try:
        return build_package.write(answers, args.releases, files, last_look)
    finally:
        if not done:
            f.close()
            os.unlink(args.report)


def read_package(name, releases):
    """What a package records about its approval, as lines, and whether it is intact."""
    module, _, version = name.partition("/")
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", module) or not check_packages.VERSION.match(version):
        raise Refusal("name the package as <module>/<version>, such as lending/1.0.0")
    try:
        manifest = check_packages.read_manifest(releases, module, version)
        with open(os.path.join(releases, module, version, "manifest.json"), "rb") as f:
            seal = sha256(f.read())
    except (OSError, ValueError) as exc:
        raise Refusal(f"cannot read the manifest of {module} {version} ({type(exc).__name__})") from None
    found = check_packages.check_package(releases, module, version)
    approval = manifest.get("approved_by")
    out = [f"{module} {version}, manifest {seal}"]
    if isinstance(approval, dict):
        out.append(f"release approval: {approval.get('who')}: \"{approval.get('words')}\" "
                   f"({approval.get('recorded_in')})")
    else:
        out.append("release approval: none recorded")
    out.append("technical and domain decisions: a package does not record them; see the gate's report, if there is one")
    return out + [f"FAIL {line}" for line in found], not found


def now():
    return datetime.now(timezone.utc)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="release_gate.py", description="Check and issue one release candidate.")
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("check", "issue"):
        s = sub.add_parser(name)
        s.add_argument("gate")
        s.add_argument("--releases", required=True)
        s.add_argument("--report", required=name == "issue")
        s.add_argument(*(["--as-of"] if name == "check" else ["--answers"]), required=name == "issue")
    s = sub.add_parser("read")
    s.add_argument("package")
    s.add_argument("--releases", required=True)
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return exc.code
    try:
        if args.command == "read":
            out, intact = read_package(args.package, args.releases)
            print("\n".join(identities.visible(line) for line in out))
            return 0 if intact else 1
        today, inputs = now().date(), Inputs()
        if args.command == "issue":
            answers = read_answers(args.answers, inputs)
            today = max(today, date.fromisoformat(answers["issued"] or "0001-01-01"))
        elif args.as_of:
            try:
                today = date.fromisoformat(args.as_of)
            except ValueError:
                raise Refusal("--as-of must be a day such as 2027-03-31") from None
        report, candidate = assess(args.gate, args.releases, today, inputs)
        print("\n".join(identities.visible(line) for line in lines(report)))
        if args.command == "check":
            if args.report:
                write_report(new_report(args.report, args.releases), report)
        elif report["state"] == MAY:
            found = issue(args, report, candidate, answers, inputs)
            if found:
                print("\n".join(identities.visible(f"FAIL {line}") for line in found))
                return 1
            print(f"issued {report['module']} {report['issued']['version']}: {report['issued']['manifest']}")
        return 0 if report["state"] == MAY else 1
    except Refusal as exc:
        print(f"ERROR {identities.visible(str(exc))}")
        return 2


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):   # the same bytes on every computer
        stream.reconfigure(encoding="utf-8", errors=stream.errors)
    sys.exit(main())
