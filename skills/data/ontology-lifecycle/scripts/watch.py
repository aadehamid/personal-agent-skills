#!/usr/bin/env python3
"""Find a change that nobody was told about, open one case for it, and say which uses may go on.

Run (uv run --no-project --python=">=3.11" python watch.py ...):
  watch.py scan <watch.toml>                     look at every watched item, record what was found, print the status
  watch.py status <watch.toml> [--use ID] [--report <new.json>]
                                                 the uses, the open cases and who has to act, by the last looks
  watch.py report <watch.toml> --item ID --by WHO --words TEXT --on DATE
                                                 record a notification or a person's report; "unwatched" names no item
  watch.py dismiss <watch.toml> --case ID --review DIGEST --by ROLE --words TEXT --evidence FILE [FILE ...]
                                                 end a case as a false alarm, after a fresh look at the item
  watch.py baseline <watch.toml> --item ID --out <new.json>
                                                 write what a terms item holds now, for a person to approve and pin

Every scan compares each item with its pin, so a lost notification delays a finding until the next scan and no longer.
The script writes to its own ledger beside the watch file, <watch>.cases.jsonl, and to the new files named by --report
and --out. It never edits an ontology, a source, a vocabulary, a pin or the watch file.

watch.toml ("ontology-watch/1", example in templates/) holds, with paths relative to its folder:
  [coverage]    stated_by, on, review_by, words, and not_watched: the authoritative sources that nothing here looks at
  [[person]]    role and contact, and optionally away_from with away_until, both days included
  [[use]]       id, what, owner; optionally concepts (IRIs, for terms items) and restriction, the rule approved in
                advance: level ("restricted" or "suspended"), means, approved_by and on, the day from which it applies
  [[item]]      id, kind, what, owner, deputy ("" when there is none), escalation, expected (how it usually changes),
                every_days (how long a look stays good), respond_days, uses (IDs, or "unknown") and look:
    source      path, sha256, version: a file, compared whole
    property    map, id and repository as assurance.py reads them; check and witness, two commands (a list of words, run
                in the repository without a shell); check_fails and witness_fails, the exit codes that mean "it does not
                hold"; seconds, the longest that each may take. The witness tries the property on the code itself.
                Its witness_fails may not hold 0, 1 or 2, because a program that crashes often exits with 1 or 2.
                Both commands are the project's own and must write nothing in the repository
    exception   until (the last day), approved_by
    checker     program (a command), says (text its output must hold), seconds
    terms       sources, source, profile, matcher and report as the ontology-discovery skill's terms.py uses them;
                baseline and sha256, a file written by "baseline" and approved

A look gives one outcome:
  same        it was compared and matches its pin, or differs exactly as in a dismissed case
  differs     it was compared and does not match
  expired     an exception is past its last day
  broken      a property does not hold on the present code
  unverified  the comparison could not be made: a missing file, checker or run, a timeout, or results that are not about
              the present files. That is never "same". It moves the day of the last attempt, and neither the day of the
              last comparison nor that of the last verification
A property also gets a disposition: "in sync"; "updated" (in sync against a pin that was renewed after its case opened);
"bug" (the witness fails); "blocked" (anything else, with the reason: a check that fails while the witness holds means
that the model is out of date, not that the code is wrong).

A case opens on any outcome but "same" and on any report. An item has at most one open case; later findings and reports
join it. It reaches the uses of the item, also one that is added while the case is open. For terms it reaches those that
rely on a concept that changed, or that do not list their concepts. When the scope is unknown it reaches every use. Each
use gets one state:
  suspended, restricted   an open case holds a difference, a lapsed exception or a broken property: the rule approved in
                          advance applies. Without such a rule the use is under review and its owner is told
  unknown                 something it rests on was not compared in time, or could not be, or was compared under
                          another pin or for other uses or concepts than the watch file names now, or nothing watches it
  under review            an open case that shows none of these
  supported               none of the above
The case goes to the owner, to the deputy while the owner is away, and otherwise to the escalation contact, who also
hears of an unknown scope and a missed deadline.

Only a false alarm can be dismissed here: by the item's owner, deputy or escalation contact, with evidence, against the
review digest that status printed, and only while a fresh look gives the same digest. The digest covers the uses and
their concepts. A report about something that no item looks at has nothing to look at: whoever states the coverage ends
it on the evidence alone. A case that ever held a broken property or a lapsed exception, one that cannot be verified
now, and one whose pin was ever changed while it was open are not false alarms. They stay open, and so does the
restriction, until the repair is verified through a governed change.

Exit 0: every use shown is supported. 1: at least one is suspended, restricted or under review. 3: none of these, but
one is unknown. 2: an input or argument is not valid, or the dismissal is refused. report, dismiss and baseline exit 0
when they wrote what was asked.
"""
import argparse
import contextlib
import fcntl
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from datetime import date, datetime, timedelta, timezone
from difflib import SequenceMatcher
from pathlib import Path

sys.dont_write_bytecode = True   # before the first import from another skill: this script leaves no file behind
SKILLS = Path(__file__).resolve().parents[2]
sys.path.append(str(SKILLS / "ontology-change" / "scripts"))
try:
    import assurance
    from assurance import BadInput, is_text
    from reading import A_DAY, A_LIST, A_NAME, A_TABLE, A_TEXT, SHA256, one_of, sibling, table, tables, texts
except ImportError as exc:
    sys.exit(f"watch.py needs the ontology-change skill beside this one, in {SKILLS}: {exc}")

WATCH, LEDGER = "ontology-watch/1", "ontology-cases/1"
BASELINE, STATUS = "terms-baseline/1", "ontology-watch-status/1"
CONFLICT = ("differs", "expired", "broken")
UNWATCHED = "unwatched"   # the item of a report about something that no item looks at


class Unverified(Exception):
    """A look could not be made. The text says why."""


# ---- the rules ---------------------------------------------------------------------------

def use_state(conflict: bool, unverified: bool, questioned: bool, level: str) -> str:
    """The state of one use. level is its rule approved in advance, or "" when there is none."""
    if conflict:
        return level or "under review"
    return "unknown" if unverified else "under review" if questioned else "supported"


def disposition(covered: bool, check: str, witness: str, renewed: bool) -> str:
    """What a property's look shows. check and witness are "pass", "fail" or "none" (no usable result);
    renewed says that the pin was changed after the case opened."""
    if witness == "fail":
        return "bug"
    if not covered or check != "pass" or witness != "pass":
        return "blocked"
    return "updated" if renewed else "in sync"


def may_dismiss(outcome: str, was_serious: bool, same_pin: bool, same_review: bool, accountable: bool) -> bool:
    return outcome in ("same", "differs") and not was_serious and same_pin and same_review and accountable


def assignee(owner_here: bool, deputy_here: bool) -> str:
    return "owner" if owner_here else "deputy" if deputy_here else "escalation"


# ---- small helpers -----------------------------------------------------------------------

def now():
    return datetime.now(timezone.utc)


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str).encode()).hexdigest()


def content(path):
    try:
        return Path(path).read_bytes()
    except (OSError, ValueError) as exc:
        raise Unverified(f"cannot read {path}: {getattr(exc, 'strerror', None) or exc}") from None


def file_digest(path):
    return hashlib.sha256(content(path)).hexdigest()


def write_new(path, value):
    try:
        with open(path, "x", encoding="utf-8") as f:
            f.write(json.dumps(value, indent=2, ensure_ascii=False) + "\n")
    except OSError as exc:
        raise BadInput(f"cannot write {path}: {exc.strerror}") from None


# ---- the watch file ----------------------------------------------------------------------

def whole(value):
    return type(value) is int and value > 0


def codes(value):
    return isinstance(value, list) and bool(value) and all(type(v) is int and 0 < v < 256 for v in value)


COUNT, CODES = (whole, "a whole number above 0"), (codes, "a list of exit codes from 1 to 255")
COMMAND = (lambda v: isinstance(v, list) and bool(v) and all(map(is_text, v)), "a command as a list of words")
SHA = (lambda v: isinstance(v, str) and bool(SHA256.fullmatch(v)), "64 lowercase hex digits")
MAYBE = (lambda v: isinstance(v, str), 'a role, or "" when there is none')
LOOKS = {
    "source": {"path": A_TEXT, "sha256": SHA, "version": A_TEXT},
    "property": {"map": A_TEXT, "id": A_TEXT, "repository": A_TEXT, "check": COMMAND, "check_fails": CODES,
                 "witness": COMMAND, "witness_fails": CODES, "seconds": COUNT},
    "exception": {"until": A_DAY, "approved_by": A_TEXT},
    "checker": {"program": COMMAND, "says": A_TEXT, "seconds": COUNT},
    "terms": {"sources": A_TEXT, "source": A_TEXT, "profile": A_TEXT, "matcher": A_TEXT, "report": A_TEXT,
              "baseline": A_TEXT, "sha256": SHA},
}
COVERAGE = {"stated_by": A_TEXT, "on": A_DAY, "review_by": A_DAY, "words": A_TEXT, "not_watched": A_LIST}
PERSON = {"role": A_TEXT, "contact": A_TEXT, "away_from": A_DAY, "away_until": A_DAY}
USE = {"id": A_NAME, "what": A_TEXT, "owner": A_TEXT, "concepts": A_LIST, "restriction": A_TABLE}
RESTRICTION = {"level": one_of("restricted", "suspended"), "means": A_TEXT, "approved_by": A_TEXT, "on": A_DAY}
ITEM = {"id": A_NAME, "kind": one_of(*LOOKS), "what": A_TEXT, "owner": MAYBE, "deputy": MAYBE, "escalation": A_TEXT,
        "expected": A_TEXT, "every_days": COUNT, "respond_days": COUNT,
        "uses": (lambda v: v == "unknown" or (texts(v) and bool(v)), 'a list of use IDs, or "unknown"'),
        "look": A_TABLE}


class Watch:
    """The watch file, checked, and where its ledger is."""

    def __init__(self, path):
        self.path = Path(path)
        self.home = self.path.resolve().parent
        self.ledger = self.path.with_name(self.path.name + ".cases.jsonl")
        try:
            data = self.path.read_bytes()
        except OSError as exc:
            raise BadInput(f"cannot read {path}: {exc.strerror}") from None
        top = table(data, path, "watch", WATCH, {
            "coverage": A_TABLE, **{k: (tables, f"[[{k}]] tables") for k in ("person", "use", "item")}})
        self.coverage = table(top["coverage"], "coverage", None, None, COVERAGE)
        self.people = self.named(top["person"], "person", "role", PERSON, ("away_from", "away_until"))
        self.uses = self.named(top["use"], "use", "id", USE, ("concepts", "restriction"))
        self.items = self.named(top["item"], "item", "id", ITEM)
        roles = {self.coverage["stated_by"]: "coverage"}
        for role, person in self.people.items():
            if ("away_from" in person) != ("away_until" in person) or (
                    "away_from" in person and person["away_from"] > person["away_until"]):
                raise BadInput(f"person {role}: away_from and away_until go together, in that order")
        for name, use in self.uses.items():
            roles[use["owner"]] = f"use {name}"
            if "restriction" in use:
                table(use["restriction"], f"use {name}, restriction", None, None, RESTRICTION)
        for name, item in self.items.items():
            table(item["look"], f"item {name}, look", None, None, LOOKS[item["kind"]])
            if name == UNWATCHED:
                raise BadInput(f'no item may be called "{UNWATCHED}"')
            if item["kind"] == "property" and {1, 2} & set(item["look"]["witness_fails"]):
                raise BadInput(f"item {name}: witness_fails may not hold 1 or 2, which a crash gives too")
            if item["uses"] != "unknown" and not set(item["uses"]) <= set(self.uses):
                raise BadInput(f"item {name}: uses names one that is not in this file")
            roles |= {item[k]: f"item {name}" for k in ("owner", "deputy", "escalation") if item[k]}
        for role, by in roles.items():
            if role not in self.people:
                raise BadInput(f"{by} names {role}, who is not a [[person]] of this file")

    @staticmethod
    def named(found, what, key, fields, optional=()):
        out = {}
        for number, entry in enumerate(found, 1):
            table(entry, f"{what} {number}", None, None, fields, optional)
            if entry[key] in out:
                raise BadInput(f"two {what} tables have the {key} {entry[key]}")
            out[entry[key]] = entry
        return out

    def at(self, name):
        return self.home / name

    def here(self, role, today):
        person = self.people.get(role)
        return person is not None and not (
            "away_from" in person and person["away_from"] <= today <= person["away_until"])


# ---- looking at one item -----------------------------------------------------------------

def result(outcome, says, key, uses, **more):
    """uses is a list, or None when the scope is unknown."""
    return {"outcome": outcome, "says": says, "key": digest(key), "uses": uses, **more}


def run(command, folder, seconds):
    """A command's exit code and output, or Unverified."""
    try:
        done = subprocess.run(command, cwd=folder, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
                              stderr=subprocess.STDOUT, timeout=seconds)
    except subprocess.TimeoutExpired:
        raise Unverified(f"{command[0]} did not finish in {seconds} seconds") from None
    except (OSError, ValueError) as exc:
        raise Unverified(f"{command[0]} cannot run: {getattr(exc, 'strerror', None) or exc}") from None
    return done.returncode, done.stdout.decode("utf-8", "replace")


def look_source(watch, item, uses, today):
    found = file_digest(watch.at(item["look"]["path"]))
    if found == item["look"]["sha256"]:
        return result("same", [], "", uses)
    return result("differs", [f"{item['look']['path']} is not version {item['look']['version']}: its SHA-256 is "
                              f"{found}"], found, uses)


def look_exception(watch, item, uses, today):
    until = item["look"]["until"]
    if today <= until:
        return result("same", [], "", uses)
    return result("expired", [f"the exception ended on {until}"], str(until), uses)


def look_checker(watch, item, uses, today):
    look = item["look"]
    code, out = run(look["program"], watch.home, look["seconds"])
    if code or look["says"] not in out:
        raise Unverified(f"{look['program'][0]} exited {code}" if code else
                         f"{look['program'][0]} does not say {look['says']}")
    return result("same", [], "", uses)


def look_property(watch, item, uses, today):
    look, root = item["look"], watch.at(item["look"]["repository"])

    def compare():
        path = watch.at(look["map"])
        try:
            found, read = assurance.assess(path.read_bytes(), look["map"], root, path.parent)
        except (OSError, BadInput, assurance.Unavailable) as exc:
            raise Unverified(f"assurance.py cannot compare it: {exc}") from None
        one = next((p for p in found if p["id"] == look["id"]), None)
        if one is None:
            raise Unverified(f"{look['map']} has no property {look['id']}")
        return one, read

    def tried(command, fails):
        try:
            code, _ = run(command, root, look["seconds"])
        except Unverified as exc:
            return "none", str(exc)
        return (("pass", "") if code == 0 else ("fail", f"{command[0]} exited {code}") if code in fails else
                ("none", f"{command[0]} exited {code}, which says neither yes nor no"))

    prop, before = compare()
    check, check_says = tried(look["check"], look["check_fails"])
    witness, witness_says = tried(look["witness"], look["witness_fails"])
    if compare()[1] != before:
        raise Unverified("the code changed while it was being checked")
    facts = {"property": prop["says"], "last_verified_revision": prop["revision"], "claim": prop["outcome"]}
    facts["tried"] = tried_ = [prop["state"] == "current", check, witness]
    whole_ = [*prop["stale"], *prop["unknown"]]
    # assurance.py quotes the changed lines after a colon. The case keeps the reason and a digest, not the quote
    says = [reason.partition(": ")[0] for reason in whole_]
    if whole_:
        says.append(f"run assurance.py on {look['map']} to read the changes")
    if witness == "fail":
        return result("broken", [f"the property does not hold on the present code: {witness_says}", *says],
                      ["broken", whole_], uses, **facts)
    if disposition(*tried_, False) == "blocked":
        if witness == "none":
            says.append(f"the witness gave no result: {witness_says}")
        if check == "none":
            says.append(f"the check gave no result: {check_says}")
        if check == "fail":
            says.append("the check fails" + (" and the witness holds, so the model is out of date and not the code"
                                             if witness == "pass" else ""))
        return result("unverified", says, [whole_, says], uses, **facts)
    return result("same", [], "", uses, **facts)


def terms_now(watch, item):
    """What a terms item holds now: the labels, and every line that may be read, in order, with the concepts found on
    it. Labels and lines are digests, and spacing does not count: no text is kept."""
    look = item["look"]
    terms = sibling("ontology-discovery", "terms")
    extract, tc = terms.extract, terms.tc
    try:
        profile = terms.read_profile(watch.at(look["profile"]))
        matcher = terms.read_matcher(watch.at(look["matcher"]), profile)
        sources = tc.read_sources(watch.at(look["sources"]))
        source = extract.permitted_original(sources, look["source"], "match")
        doc = extract.Text(source, "match")
        parts, _, names, runs, _ = extract.screened(doc, source, sources)
        hit = extract.screen(names, runs)
        # terms.py withholds a block that repeats restricted material when it is read as one line
        withheld = {n for a, b in parts if hit(terms.one_space(extract.mapped(doc, a, b)[0])[0])
                    for n in range(a, b + 1)}
        _, report = extract.read_json(watch.at(look["report"]), "report")
        if not isinstance(report, dict) or report.get("terms") != terms.REPORT_VERSION:
            raise Unverified("the report is not one that terms.py match wrote")
        if report["matching"] != "done":
            raise Unverified("the report says that matching was skipped")
        if (report["source"]["id"], report["source"]["sha256"]) != (source["id"], doc.sha256):
            raise Unverified("the results are stale: they are about another version of the document")
        if report["matcher"]["sha256"] != matcher["sha256"]:
            raise Unverified("the results are stale: they were made with another matcher")
        code, said = extract.check_items(source, doc.sha256, report["items"], sources)
        if code:
            raise Unverified("the results do not replay: " + next(s for s in said if s.startswith("FAILED")))
        about, labels = {}, {}   # about: each line with a match, and its concepts
        for entry in report["items"]:
            for n in range(entry["lines"][0], entry["lines"][1] + 1):
                about.setdefault(n, set()).update(c["concept"] for c in entry["candidates"])
        seen = set(about)
        for entry in matcher["entries"]:
            labels.setdefault(entry["concept"], []).append(digest(entry))
        quiet = {n for a, b in report["unmatched_lines"] for n in range(a, b + 1)}
        readable = {n for a, b in parts for n in range(a, b + 1)}
        if (seen | quiet) - readable:
            raise Unverified("the results are stale: they cover lines that may not be read now")
        if readable - seen - quiet - withheld:
            raise Unverified("the results are stale or incomplete: they do not cover lines "
                             + ", ".join(map(str, sorted(readable - seen - quiet - withheld))))
        return {
            "baseline": BASELINE, "source": source["id"], "document": doc.sha256,
            "policy": extract.read_sha256(doc, parts), "tools": [matcher["tool_sha256"], report["spacy"]],
            "labels": {c: sorted(v) for c, v in sorted(labels.items())},
            "lines": [[n, digest(" ".join(doc.line(n).split())), sorted(about.get(n, ()))]
                      for n in sorted(seen | quiet)],
            "closed": sum(bool(doc.line(n).strip()) for n in range(1, len(doc.starts) + 1)
                          if n not in readable - withheld),
        }
    except tc.Invalid as exc:
        raise Unverified(f"the results cannot be used: {exc}") from None
    except (KeyError, TypeError, ValueError, IndexError) as exc:
        raise Unverified(f"the report does not have the shape that terms.py writes ({type(exc).__name__})") from None


def terms_changes(then, new):
    """Each difference as (what it says, the concept it is about, or None when that is not known)."""
    out = []
    for concept in sorted(then["labels"].keys() | new["labels"].keys()):
        old, now_ = set(then["labels"].get(concept, ())), set(new["labels"].get(concept, ()))
        if old - now_:
            out.append((f"{len(old - now_)} approved labels of {concept} were retired or changed", concept))
        if now_ - old:
            out.append((f"{len(now_ - old)} approved labels of {concept} are new", concept))
    was, is_ = then["lines"], new["lines"]
    touched, gone, fresh = set(), [], []   # concepts, and the numbers of lines without any concept
    for step, a, b, c, d in SequenceMatcher(None, [x[1] for x in was], [x[1] for x in is_], False).get_opcodes():
        if step == "equal":   # the same text, in which a concept may be found or lost all the same
            for old, now_ in zip(was[a:b], is_[c:d]):
                touched |= set(old[2]) ^ set(now_[2])
        else:
            touched |= {concept for x in was[a:b] + is_[c:d] for concept in x[2]}
            gone += [str(x[0]) for x in was[a:b] if not x[2]]
            fresh += [str(x[0]) for x in is_[c:d] if not x[2]]
    for concept in sorted(touched):
        if not any(concept in x[2] for x in was):
            out.append((f"{concept} is mentioned for the first time", concept))
        elif not any(concept in x[2] for x in is_):
            out.append((f"{concept} is no longer found", concept))
        else:
            out.append((f"the passages that mention {concept} changed", concept))
    if fresh:
        out.append((f"lines {', '.join(fresh)} hold no known term and are new: look whether a term is missing", None))
    if gone:
        out.append((f"lines {', '.join(gone)} of the approved version held no known term and are gone", None))
    if then["closed"] != new["closed"] or new["closed"] and then["document"] != new["document"]:
        out.append((f"{new['closed']} lines of this version may not be read here ({then['closed']} in the approved one)"
                    ": a person with access has to compare them", None))
    if then["tools"] != new["tools"]:
        out.append(("the matching tools are another version", None))
    if then["policy"] != new["policy"] and then["document"] == new["document"]:
        out.append(("what may be read of the document changed", None))
    return out


def look_terms(watch, item, uses, today):
    look = item["look"]
    raw = content(watch.at(look["baseline"]))   # read once: what is compared is what was approved
    if hashlib.sha256(raw).hexdigest() != look["sha256"]:
        raise Unverified(f"{look['baseline']} is not the baseline that was approved")
    try:
        then = json.loads(raw)
    except ValueError:
        raise Unverified(f"{look['baseline']} is not JSON") from None
    if not isinstance(then, dict) or then.get("baseline") != BASELINE or then.get("source") != look["source"]:
        raise Unverified(f"{look['baseline']} is not a baseline of source {look['source']}")
    new = terms_now(watch, item)
    try:
        changes = terms_changes(then, new)
    except (KeyError, TypeError, ValueError, IndexError, AttributeError):
        raise Unverified(f"{look['baseline']} does not have the shape that this script writes") from None
    if not changes:
        return result("same", [], "", uses)
    about = {concept for _, concept in changes}
    if uses is not None and None not in about:
        uses = [u for u in uses if "concepts" not in watch.uses[u] or about & set(watch.uses[u]["concepts"])]
    return result("differs", [says for says, _ in changes],
                  [new[k] for k in ("labels", "tools", "policy", "closed")] +
                  [[x[1:] for x in new["lines"]], new["document"] if new["closed"] else ""], uses)


LOOK = {"source": look_source, "property": look_property, "exception": look_exception, "checker": look_checker,
        "terms": look_terms}


def pin(watch, item):
    """A digest of what the item is compared with. When it changes, somebody repaired or moved the pin."""
    parts = [item["kind"], item["look"]]
    if item["kind"] == "property":
        with contextlib.suppress(Unverified):
            parts.append(file_digest(watch.at(item["look"]["map"])))
    return digest(parts)


def scope(watch, item):
    """The uses that rest on an item, each with the concepts it relies on: a look says nothing about any other."""
    names = watch.uses if item["uses"] == "unknown" else item["uses"]
    return {name: sorted(watch.uses[name]["concepts"]) if "concepts" in watch.uses[name] else None for name in names}


def look(watch, name, today):
    item = watch.items[name]
    uses = None if item["uses"] == "unknown" else sorted(item["uses"])
    before = pin(watch, item)
    try:
        found = LOOK[item["kind"]](watch, item, uses, today)
    except (Unverified, BadInput) as exc:
        more = {"tried": [False, "none", "none"]} if item["kind"] == "property" else {}
        said = str(exc).replace(f"{watch.home}{os.sep}", "")   # the same words on every computer
        found = result("unverified", [said], said, uses, **more)
    if pin(watch, item) != before:
        found = result("unverified", ["the pin changed during the look"], "", uses,
                       **{k: found[k] for k in ("tried",) if k in found})
    return {**found, "pin": before, "rests": uses, "scope": scope(watch, item), "respond_days": item["respond_days"]}


# ---- the ledger --------------------------------------------------------------------------

def in_order(events, at):
    """Refuse a clock that is behind the ledger, with the same reading of the clock that is used afterwards."""
    if events and events[-1]["at"] > at:
        raise BadInput(f"the last entry of the ledger is dated {events[-1]['at']}, later than this clock")


class Ledger:
    """Every scan, report and dismissal, one JSON line each. Each line names the digest of the line before it."""

    def __init__(self, path):
        self.path, self.lines, self.events = path, [], []
        try:
            raw = path.read_bytes()
        except FileNotFoundError:
            return
        except OSError as exc:
            raise BadInput(f"cannot read {path}: {exc.strerror}") from None
        before = ""
        for number, line in enumerate(raw.splitlines(), 1):
            try:
                event = json.loads(line)
                good = event["ledger"] == LEDGER and event["before"] == before
                datetime.fromisoformat(event["at"])
            except (ValueError, KeyError, TypeError):
                good = False
            if not good:
                raise BadInput(f"{path}, line {number}: not what this script wrote after the line before it")
            before = hashlib.sha256(line).hexdigest()
            self.lines.append(line)
            self.events.append(event)

    def add(self, *events):
        at = now().isoformat(timespec="seconds")
        in_order(self.events, at)
        for event in events:
            before = hashlib.sha256(self.lines[-1]).hexdigest() if self.lines else ""
            full = {"ledger": LEDGER, "before": before, "at": at, **event}
            self.lines.append(json.dumps(full, ensure_ascii=False).encode())
            self.events.append(full)
        fd, name = tempfile.mkstemp(dir=self.path.parent, prefix=self.path.name)
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(b"\n".join(self.lines) + b"\n")
                f.flush()
                os.fsync(f.fileno())
            os.replace(name, self.path)
        except OSError:
            os.unlink(name)
            raise


@contextlib.contextmanager
def alone(watch):
    """One writer at a time, from the first look to the last line written. The watch file is read again under the lock:
    it may have changed while this waited."""
    with open(str(watch.ledger) + ".lock", "a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield Watch(watch.path), Ledger(watch.ledger)


def finding(found):
    """What makes two findings the same: the outcome, the content, and the uses it reaches with their concepts."""
    reached = found["scope"] if found["uses"] is None else found["uses"]
    return [found["outcome"], found["key"], {use: found["scope"][use] for use in reached}]


def widen(case, uses):
    case["uses"] = None if case["uses"] is None or uses is None else sorted({*case["uses"], *uses})


class Standing:
    """What the ledger adds up to: the cases, and for each item its last attempt, verification and change."""

    def __init__(self, events):
        self.cases, self.items, self.open = {}, {}, {}
        self.accepted = {}   # (item, pin) to the findings that were dismissed as false alarms
        for event in events:
            getattr(self, "on_" + event["event"])(event)

    def case(self, name, at, pin_):
        if name not in self.open:
            case = {"id": f"C{len(self.cases) + 1}", "item": name, "opened": at, "pin": pin_, "findings": [],
                    "reports": [], "uses": [], "respond_days": None, "latest": None, "dismissed": None,
                    "renewed": False,   # whether another pin was ever seen while it was open
                    "whole": False}     # whether it is about the whole item, and not only about some concepts
            self.cases[case["id"]] = self.open[name] = case
        case = self.open[name]
        case["renewed"] = case["renewed"] or pin_ != case["pin"]
        return case

    def on_scan(self, event):
        for name, found in event["found"].items():
            at, kept = event["at"], self.items.setdefault(
                name, {"attempted": None, "compared": None, "verified": None, "changed": None, "about": None})
            kept["attempted"] = at
            if found["outcome"] != "unverified":
                kept["compared"], kept["about"] = at, [found["pin"], found["scope"]]
            accepted = found["outcome"] == "differs" and finding(found) in self.accepted.get((name, found["pin"]), [])
            same = found["outcome"] == "same" or accepted
            if same:
                kept["verified"] = at
            elif found["outcome"] in CONFLICT:
                kept["changed"] = at
            if same and name not in self.open:
                continue
            case = self.case(name, at, found["pin"])
            case["latest"] = found
            case["respond_days"] = case["respond_days"] or found["respond_days"]
            if not same:
                if all(finding(f) != finding(found) for f in case["findings"]):
                    case["findings"].append({"at": at, **found})
                widen(case, found["uses"])
                case["whole"] = case["whole"] or found["uses"] == found["rests"]
            if case["whole"]:
                widen(case, found["rests"])   # a use that came to rest on the item since is reached too

    def on_report(self, event):
        case = self.case(event["item"], event["at"], event["pin"])
        case["reports"].append({k: event[k] for k in ("at", "by", "words", "on")})
        case["respond_days"] = case["respond_days"] or event["respond_days"]
        case["whole"] = True
        widen(case, event["uses"])

    def on_dismiss(self, event):
        case = self.cases[event["case"]]
        case["dismissed"] = {k: event[k] for k in ("at", "by", "words", "evidence")}
        del self.open[case["item"]]
        latest = case["latest"]
        if latest and latest["outcome"] == "differs":
            self.accepted.setdefault((case["item"], latest["pin"]), []).append(finding(latest))


def review(case):
    """What a person who dismisses a case has read: everything in it, and the last look."""
    latest = case["latest"] or {}
    return digest([case["id"], case["uses"], [finding(f) for f in case["findings"]], case["reports"],
                   latest and finding(latest), latest.get("pin")])[:16]


def serious(case):
    return any(f["outcome"] in ("expired", "broken") for f in case["findings"])


# ---- the status --------------------------------------------------------------------------

def reaches(found, use):
    return found["uses"] is None or use in found["uses"]


def stand(watch, events, at):
    """Every use, every open case and everybody who has to act, from the ledger and the watch file."""
    in_order(events, at.isoformat(timespec="seconds"))
    today, standing, tell = at.date(), Standing(events), []
    late = {}   # an item that was not compared in time, with the reason. What a comparison found is in its case
    known = {}   # for each item, what its last comparison was about
    for name, item in watch.items.items():
        kept = standing.items.get(name, {})
        seen, (pinned, known[name]) = kept.get("compared"), kept.get("about") or (None, {})
        if seen is None:
            late[name] = f"{name} was never compared with its pin"
        elif pinned != pin(watch, item):
            late[name] = f"{name} was not compared since its pin changed"
        elif at - datetime.fromisoformat(seen) > timedelta(days=item["every_days"]):
            late[name] = f"{name} was last compared at {seen}, more than {item['every_days']} days ago"
    cases = []
    for case in standing.open.values():
        name, item = case["item"], watch.items.get(case["item"])
        if item:
            role = item[assignee(watch.here(item["owner"], today), watch.here(item["deputy"], today))]
            escalation = item["escalation"]
        else:
            role = escalation = watch.coverage["stated_by"]
        deadline = datetime.fromisoformat(case["opened"]).date() + timedelta(days=case["respond_days"])
        latest = case["latest"]
        shown = {"id": case["id"], "item": name, "opened": case["opened"], "assigned_to": role,
                 "contact": watch.people[role]["contact"], "respond_by": str(deadline),
                 "uses": case["uses"], "findings": case["findings"], "reports": case["reports"],
                 "last_look": latest and latest["outcome"], "review": review(case)}
        if latest and "tried" in latest:
            shown["disposition"] = disposition(*latest["tried"], latest["pin"] != case["pin"])
        cases.append(shown)
        tell.append((role, f"{case['id']} on {name}: answer by {deadline}"))
        if item and role == escalation:
            tell.append((escalation, f"{case['id']}: neither an owner nor a deputy of {name} is there"))
        if not item:
            tell.append((escalation, f"{case['id']}: no item of the watch file looks at {name}"))
        if case["uses"] is None:
            tell.append((escalation, f"{case['id']}: it is not known which uses it reaches, so it reaches all"))
        if today > deadline:
            tell.append((escalation, f"{case['id']} was to be answered by {deadline}"))
    uses = []
    for name, use in watch.uses.items():
        items = [n for n, i in watch.items.items() if i["uses"] == "unknown" or name in i["uses"]]
        reach = [c for c in standing.open.values() if reaches(c, name)]
        conflict = [c["id"] for c in reach if any(f["outcome"] in CONFLICT and reaches(f, name) for f in c["findings"])]
        why = [f"{c['id']} on {c['item']}" for c in reach]
        gaps = [late[n] for n in items if n in late] + ([] if items else ["no item of the watch file covers it"])
        gaps += [f"{n} was not compared since the watch file changed what {name} rests on" for n in items
                 if n not in late and (name, scope(watch, watch.items[n])[name]) not in known[n].items()]
        why += gaps
        unverified = bool(gaps) or any(
            c["latest"] and c["latest"]["outcome"] == "unverified" for c in reach)
        rule = use.get("restriction")
        if rule and rule["on"] > today:
            rule = None   # not approved yet
        state = use_state(bool(conflict), unverified, bool(reach), rule["level"] if rule else "")
        uses.append({"id": name, "what": use["what"], "state": state, "why": why,
                     "means": rule["means"] if rule and state == rule["level"] else None})
        if conflict and not rule:
            tell.append((use["owner"], f"{', '.join(conflict)} reaches {name}, and no restriction was approved for it: "
                                       "decide whether it stops"))
    coverage = watch.coverage
    if today > coverage["review_by"]:
        tell.append((coverage["stated_by"], f"review what is watched; it was due by {coverage['review_by']}"))
    for name, reason in late.items():
        if name not in standing.open:
            tell.append((watch.items[name]["owner"] or watch.items[name]["escalation"], reason))
    return {"status": STATUS, "at": at.isoformat(timespec="seconds"), "uses": uses, "open_cases": cases,
            "dismissed": [{k: c[k] for k in ("id", "item", "opened", "dismissed")}
                          for c in standing.cases.values() if c["dismissed"]],
            "items": {n: standing.items.get(n) for n in watch.items}, "not_watched": coverage["not_watched"],
            "tell": [{"role": r, "contact": watch.people[r]["contact"], "says": s} for r, s in dict.fromkeys(tell)]}


def show(report, only=None):
    uses = [u for u in report["uses"] if only in (None, u["id"])]
    for u in uses:
        print(f"{u['state'].upper()} {u['id']}: {u['what']}" + (f". {u['means']}" if u["means"] else ""))
        print("".join(f"  why: {w}\n" for w in u["why"]), end="")
    for c in report["open_cases"]:
        reach = "every use" if c["uses"] is None else ", ".join(c["uses"]) or "no use"
        print(f"CASE {c['id']} on {c['item']}, open since {c['opened']}: reaches {reach}"
              + (f"; {c['disposition']}" if "disposition" in c else "") + f"; review {c['review']}")
        for f in c["findings"]:
            print(f"  {f['at']} {f['outcome']}: " + "; ".join(f["says"]))
        for r in c["reports"]:
            print(f"  {r['at']} reported by {r['by']} for {r['on']}: {r['words']}")
    for name in report["not_watched"]:
        print(f"NOT WATCHED {name}")
    for t in report["tell"]:
        print(f"TELL {t['role']} ({t['contact']}): {t['says']}")
    states = {u["state"] for u in uses}
    return 1 if states & {"suspended", "restricted", "under review"} else 3 if "unknown" in states else 0


# ---- the commands ------------------------------------------------------------------------

def cmd_scan(watch, args):
    with alone(watch) as (watch, ledger):
        today = now().date()
        ledger.add({"event": "scan", "found": {name: look(watch, name, today) for name in watch.items}})
    return show(stand(watch, ledger.events, now()))


def cmd_status(watch, args):
    if args.use is not None and args.use not in watch.uses:
        raise BadInput(f"{args.use} is not a use of this file")
    report = stand(watch, Ledger(watch.ledger).events, now())
    if args.report:
        write_new(args.report, report)
    return show(report, args.use)


def cmd_report(watch, args):
    if not is_text(args.by) or not is_text(args.words):
        raise BadInput("--by and --words need text")
    try:
        on = str(date.fromisoformat(args.on))
    except ValueError:
        raise BadInput("--on must be a date such as 2026-12-01") from None
    with alone(watch) as (watch, ledger):
        item = watch.items.get(args.item)
        if item is None and args.item != UNWATCHED:
            raise BadInput(f'{args.item} is not an item of this file; "{UNWATCHED}" is for something that no item '
                           "looks at")
        event = {"event": "report", "item": args.item, "by": args.by, "words": args.words, "on": on,
                 "uses": None if item is None or item["uses"] == "unknown" else sorted(item["uses"]),
                 "pin": pin(watch, item) if item else "", "respond_days": item["respond_days"] if item else 1}
        if any(all(e.get(k) == event[k] for k in ("event", "item", "by", "words", "on")) for e in ledger.events):
            print("this report is on record already; nothing was added")
            return 0
        ledger.add(event)
    print(f"recorded in {Standing(ledger.events).open[args.item]['id']}")
    return 0


def cmd_dismiss(watch, args):
    if not is_text(args.words):
        raise BadInput("--words needs the reason")
    evidence = {}
    for name in args.evidence:
        try:
            evidence[os.path.relpath(Path(name).resolve(), watch.home)] = file_digest(name)
        except Unverified as exc:
            raise BadInput(str(exc)) from None
    with alone(watch) as (watch, ledger):
        case = Standing(ledger.events).cases.get(args.case)
        if case is None or case["dismissed"]:
            raise BadInput(f"{args.case} is not an open case")
        item = watch.items.get(case["item"])
        if item:
            ledger.add({"event": "scan", "found": {case["item"]: look(watch, case["item"], now().date())}})
            case = Standing(ledger.events).cases[args.case]
            accountable = {item["owner"], item["deputy"], item["escalation"]} - {""}
        elif case["item"] == UNWATCHED:
            accountable = {watch.coverage["stated_by"]}
        else:
            raise BadInput(f"{case['item']} is no longer in the watch file, so it cannot be looked at")
        latest = case["latest"]
        # Nothing looks at an unwatched report: the person who states the coverage decides on the evidence alone.
        outcome, same_pin = latest["outcome"] if latest else "same", not case["renewed"]
        facts = {"outcome": outcome, "was_serious": serious(case), "same_pin": same_pin,
                 "same_review": args.review == review(case), "accountable": args.by in accountable}
        if not may_dismiss(**facts):
            reasons = [says for bad, says in (
                (outcome not in ("same", "differs"), f"the last look gave {outcome}"),
                (facts["was_serious"], "it held a broken property or a lapsed exception, which is no false alarm"),
                (not same_pin, "what the item is compared with was changed since the case opened, which is a repair"),
                (not facts["same_review"], f"the case is not what was reviewed; it is now {review(case)}"),
                (not facts["accountable"], f"only {', '.join(sorted(accountable))} may dismiss it")) if bad]
            raise BadInput(f"{args.case} stays open: " + "; ".join(reasons))
        ledger.add({"event": "dismiss", "case": args.case, "by": args.by, "words": args.words, "evidence": evidence})
    print(f"{args.case} was dismissed as a false alarm")
    return 0


def cmd_baseline(watch, args):
    item = watch.items.get(args.item)
    if item is None or item["kind"] != "terms":
        raise BadInput(f"{args.item} is not a terms item of this file")
    try:
        write_new(args.out, terms_now(watch, item))
    except Unverified as exc:
        raise BadInput(str(exc)) from None
    print(f"{args.out}: sha256 {file_digest(args.out)}. It counts once its owner puts this digest in the watch file")
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog="watch.py", description=__doc__.split("\n")[0], allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    for name, options in (("scan", ()), ("status", ()), ("report", ("item", "by", "words", "on")),
                          ("dismiss", ("case", "review", "by", "words")), ("baseline", ("item", "out"))):
        sub = commands.add_parser(name, allow_abbrev=False)
        sub.add_argument("watch")
        for option in options:
            sub.add_argument("--" + option, required=True)
        if name == "status":
            sub.add_argument("--use")
            sub.add_argument("--report")
        if name == "dismiss":
            sub.add_argument("--evidence", nargs="+", required=True)
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return 2 if exc.code else 0
    try:
        return {"scan": cmd_scan, "status": cmd_status, "report": cmd_report, "dismiss": cmd_dismiss,
                "baseline": cmd_baseline}[args.command](Watch(args.watch), args)
    except (BadInput, OSError) as exc:
        print(f"ERROR {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
