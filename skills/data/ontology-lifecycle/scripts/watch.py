#!/usr/bin/env python3
"""Find a change that nobody was told about, open one case for it, and say which uses may go on.

Run (uv run --no-project --python=">=3.11" python watch.py ...):
  watch.py scan <watch.toml>                     look at every watched item, record what was found, print the status
  watch.py status <watch.toml> [--use ID] [--report <new.json>]
                                                 the uses, the open cases and who has to act, by the last looks
  watch.py report <watch.toml> --item ID --by WHO --words TEXT --on DATE
                                                 record a notification or a person's report; "unwatched" names no item.
                                                 --case ID instead of --item opens a case again that had ended
  watch.py dismiss <watch.toml> --case ID --review DIGEST --by ROLE --words TEXT --evidence FILE [FILE ...]
                                                 end a case as a false alarm, after a fresh look at the item
  watch.py accept <watch.toml> --case ID --use ID --review DIGEST --by ROLE --words TEXT --evidence FILE [FILE ...]
                  [--unchanged ITEM ...]         the use's owner accepts the repair, after fresh looks at what it reads
  watch.py close <watch.toml> --case ID --review DIGEST --by ROLE --words TEXT --evidence FILE [FILE ...]
                  [--gone USE|USE/ITEM ...]      end a case whose repair was found at every use that it reaches
  watch.py baseline <watch.toml> --item ID --out <new.json>
                                                 write what a terms item holds now, for a person to approve and pin

Every scan compares each item with its pin, so a lost notification delays a finding until the next scan and no longer.
The script writes to its own ledger beside the watch file, <watch>.cases.jsonl, and to the new files named by --report
and --out. It never edits an ontology, a source, a vocabulary, a pin or the watch file.

watch.toml ("ontology-watch/1", example in templates/) holds, with paths relative to its folder:
  [coverage]    stated_by, on, review_by, words, and not_watched: the authoritative sources that nothing here looks at
  [[person]]    role and contact, and optionally away_from with away_until, both days included
  [[use]]       id, what, owner; optionally concepts (IRIs, for terms items) and restriction, the rule approved in
                advance: level ("restricted" or "suspended"), means, approved_by and on, the day from which it applies.
                Also served_by, the items that look at what the use really reads, with observe_days, how long a repair
                has to stay good there; without them a case that reaches the use cannot be closed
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
    rollout     path and release: a rollout file of ontology-change's rollout.py, and the hash of the release that the
                consumer's store and all its copies have to hold, with nothing left open. This look needs rdflib and
                pyoxigraph (--with rdflib --with pyoxigraph), and the skills that rollout.py needs
    receipt     path and holds: a file that the holder of a copy elsewhere writes, and what the copy has to hold. The
                file has receipt = "use-receipt/1", item, holds, looked_at (a time with its zone), by and words. It
                counts from looked_at, however late it is read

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
join it. It reaches the uses of the item, also one that rests on it only later, or only for a moment, while the case is
open. For terms it reaches those that rely on a concept that changed, or that do not list their concepts. When the scope
is unknown it reaches every use. Each use gets one state:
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
restriction, until the case is closed. A receipt that is older than every_days, a report, a reopening or another look
that the case holds ends nothing.

A case is closed after the repair, by the same roles, with evidence and against the review digest, after fresh looks at
its item and at everything in served_by of each use that it reaches. All of these must hold for each such use:
  - each of those items is the same as its pin, in a look made after the last trouble of the case. Trouble is a look at
    the item that gave anything but "same", a report, or a reopening
  - it stayed so for observe_days, with no gap longer than its every_days. This counts from the end of the first good
    look to the beginning of the last one, however long the other looks of a scan take
  - the use's owner accepted the repair after the last trouble and within that run of good looks. An item of served_by
    that is compared with the same thing as when the case opened has to be named with --unchanged, because it may be a
    consumer that everybody forgot
A run ends for good when a look goes wrong, cannot be made, comes too late or is older than the one before it. It also
ends when the item's pin or every_days changes, or a file that says how a copy of a rollout should look. An acceptance
ends with its runs, and when the use is described otherwise. Putting a thing back brings neither of them back. Every
command except status and baseline first notes in the ledger what the watch file says now. What was changed and put back
between two of them leaves no trace.
A use that the case reached and that is no longer in the watch file has to be named with --gone. So does an item that
looked at what such a use reads and no longer does (--gone use/item).
"to close" lines of status say what is missing. A closed case opens again, with its history, when an item that the
closing rested on differs, lapses or breaks under the pin of that time, or when a report names the case. Other content
of its own item is another change and another case. A dismissed case opens again on a report that names it, and its
content is no longer accepted. When the item has a newer open case, that one takes over the uses and shows the
contradiction.

Exit 0: every use shown is supported. 1: at least one is suspended, restricted or under review. 3: none of these, but
one is unknown. 2: an input or argument is not valid, what was asked is refused, or a file keeps changing. report,
dismiss, accept, close and baseline exit 0 when they wrote what was asked.
"""
import argparse
import contextlib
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
import portable  # noqa: E402
try:
    import assurance
    from assurance import BadInput, is_text
    from reading import A_DAY, A_LIST, A_NAME, A_TABLE, A_TEXT, SHA256, one_of, sibling, table, tables, texts
except ImportError as exc:
    sys.exit(f"watch.py needs the ontology-change skill beside this one, in {SKILLS}: {exc}")

WATCH, LEDGER = "ontology-watch/1", "ontology-cases/1"
BASELINE, STATUS, RECEIPT = "terms-baseline/1", "ontology-watch-status/1", "use-receipt/1"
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


def may_dismiss(outcome: str, was_serious: bool, same_pin: bool, current: bool, same_review: bool,
                accountable: bool) -> bool:
    return (outcome in ("same", "differs") and not was_serious and same_pin and current and same_review
            and accountable)


def carries_on(last: int, seen: int, same_pin: bool, allowed: int) -> bool:
    """Whether a good look belongs to the same unbroken run as the good look before it. All in seconds."""
    return same_pin and 0 <= seen - last <= allowed


def observed(first: int, last: int, incident: int, needed: int) -> bool:
    """Whether a run of good looks proves a repair: it began after the last trouble and lasted long enough."""
    return first > incident and last - first >= needed


def may_close(shown: bool, same_review: bool, accountable: bool) -> bool:
    return shown and same_review and accountable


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
        with open(path, "x", encoding="utf-8", newline="\n") as f:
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
A_MOMENT = (lambda v: isinstance(v, datetime) and v.tzinfo is not None,
            "a date and time with its zone, without quotes, such as 2026-12-01T09:00:00Z")
DAYS = (lambda v: type(v) is int and v >= 0, "a whole number of days")
LOOKS = {
    "source": {"path": A_TEXT, "sha256": SHA, "version": A_TEXT},
    "property": {"map": A_TEXT, "id": A_TEXT, "repository": A_TEXT, "check": COMMAND, "check_fails": CODES,
                 "witness": COMMAND, "witness_fails": CODES, "seconds": COUNT},
    "exception": {"until": A_DAY, "approved_by": A_TEXT},
    "checker": {"program": COMMAND, "says": A_TEXT, "seconds": COUNT},
    "terms": {"sources": A_TEXT, "source": A_TEXT, "profile": A_TEXT, "matcher": A_TEXT, "report": A_TEXT,
              "baseline": A_TEXT, "sha256": SHA},
    "rollout": {"path": A_TEXT, "release": SHA},
    "receipt": {"path": A_TEXT, "holds": A_TEXT},
}
COVERAGE = {"stated_by": A_TEXT, "on": A_DAY, "review_by": A_DAY, "words": A_TEXT, "not_watched": A_LIST}
PERSON = {"role": A_TEXT, "contact": A_TEXT, "away_from": A_DAY, "away_until": A_DAY}
USE = {"id": A_NAME, "what": A_TEXT, "owner": A_TEXT, "concepts": A_LIST, "restriction": A_TABLE,
       "served_by": A_LIST, "observe_days": DAYS}
RESTRICTION = {"level": one_of("restricted", "suspended"), "means": A_TEXT, "approved_by": A_TEXT, "on": A_DAY}
ITEM = {"id": A_NAME, "kind": one_of(*LOOKS), "what": A_TEXT, "owner": MAYBE, "deputy": MAYBE, "escalation": A_TEXT,
        "expected": A_TEXT, "every_days": COUNT, "respond_days": COUNT,
        "uses": (lambda v: v == "unknown" or (texts(v) and bool(v)), 'a list of use IDs, or "unknown"'),
        "look": A_TABLE}


def ledger_of(path):
    return Path(path).with_name(Path(path).name + ".cases.jsonl")


class Watch:
    """The watch file, checked, and where its ledger is."""

    def __init__(self, path):
        self.path = Path(path)
        self.home = self.path.resolve().parent
        self.ledger = ledger_of(path)
        try:
            self.data = self.path.read_bytes()
        except OSError as exc:
            raise BadInput(f"cannot read {path}: {exc.strerror}") from None
        self.kept = {}   # the content of each file that a pin names, or None when it cannot be read
        top = table(self.data, path, "watch", WATCH, {
            "coverage": A_TABLE, **{k: (tables, f"[[{k}]] tables") for k in ("person", "use", "item")}})
        self.coverage = table(top["coverage"], "coverage", None, None, COVERAGE)
        self.people = self.named(top["person"], "person", "role", PERSON, ("away_from", "away_until"))
        self.uses = self.named(top["use"], "use", "id", USE, (
            "concepts", "restriction", "served_by", "observe_days"))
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
        for name, use in self.uses.items():
            if ("served_by" in use) != ("observe_days" in use) or use.get("served_by") == []:
                raise BadInput(f"use {name}: served_by, with at least one item, and observe_days go together")
            for i in use.get("served_by", []):
                if i not in self.items or self.items[i]["uses"] != "unknown" and name not in self.items[i]["uses"]:
                    raise BadInput(f"use {name}: served_by names {i}, which is not an item that lists this use")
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

    def once(self, name):
        """The content of a file that a pin names, read once: a command judges everything by one version of it."""
        if name not in self.kept:
            self.kept[name] = None
            with contextlib.suppress(Unverified):
                self.kept[name] = content(self.at(name))
        if self.kept[name] is None:
            raise Unverified(f"cannot read {name}")
        return self.kept[name]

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
    return done.returncode, done.stdout.decode("utf-8", "replace").replace("\r\n", "\n")   # as a program ends its lines on Windows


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


def look_rollout(watch, item, uses, today):
    """What a consumer's store and copies hold, as ontology-change's rollout.py finds it now."""
    look = item["look"]
    rollout = sibling("ontology-change", "rollout")
    try:
        plan = rollout.Rollout(watch.at(look["path"]), watch.once(look["path"]))
        found = rollout.look_at(plan, rollout.Journal(plan.journal))
    except (BadInput, OSError, ImportError) as exc:
        raise Unverified(f"rollout.py cannot look at it: {exc}") from None
    on, releases = found["at"], found["releases"]
    # A part that can only be on a side with another release is wrong, also when another part cannot be read. A side
    # whose release is not known rules nothing out.
    stale = [u for u in found["units"] if all(releases[s] not in (None, look["release"]) for s in u["could_be_on"])]
    if stale:
        says = [f"{found['consumer']}: {u['unit']} does not hold release {look['release'][:12]} "
                f"(side of the rollout: {u['on']})" for u in stale]
        return result("differs", says, [says, releases], uses)
    if on == "unknown":
        raise Unverified(f"it is not known which release {found['consumer']} is on: {'; '.join(found['why'])}")
    if found["verdict"] in ("moved", "restored", "not started"):
        return result("same", [], "", uses, against=digest(   # before the first move no approval keeps these the same
            [found["compared_with"][s] for s in releases if releases[s] == look["release"]]))
    says = [f"{found['consumer']} is \"{found['verdict']}\", on {on}, and has to hold release {look['release'][:12]}",
            *found["waits_for"], *found["open"]]
    return result("differs", says, [says, found["releases"]], uses)


def look_receipt(watch, item, uses, today):
    """What the holder of a copy that cannot be read from here says it holds. It counts from the moment they looked."""
    path = watch.at(item["look"]["path"])
    said = table(content(path), path, "receipt", RECEIPT, {
        "item": A_NAME, "holds": A_TEXT, "looked_at": A_MOMENT, "by": A_TEXT, "words": A_TEXT})
    if said["item"] != item["id"]:
        raise Unverified(f"{item['look']['path']} is about {said['item']}")
    if said["looked_at"] > now():
        raise Unverified(f"{item['look']['path']} is dated later than this clock")
    as_of = said["looked_at"].astimezone(timezone.utc).isoformat(timespec="seconds")
    if said["holds"] == item["look"]["holds"]:
        return result("same", [], "", uses, as_of=as_of, by=said["by"])
    return result("differs", [f"by the receipt of {as_of} it does not hold {item['look']['holds']}"],
                  said["holds"], uses, as_of=as_of, by=said["by"])


def look_property(watch, item, uses, today):
    look, root = item["look"], watch.at(item["look"]["repository"])

    def compare():
        try:
            found, read = assurance.assess(watch.once(look["map"]), look["map"], root, watch.at(look["map"]).parent)
        except (OSError, BadInput, Unverified, assurance.Unavailable) as exc:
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
    about, more = {concept for _, concept in changes}, {}
    if uses is not None and None not in about:
        uses = [u for u in uses if "concepts" not in watch.uses[u] or about & set(watch.uses[u]["concepts"])]
        more = {"concepts": sorted(about)}
    return result("differs", [says for says, _ in changes],
                  [new[k] for k in ("labels", "tools", "policy", "closed")] +
                  [[x[1:] for x in new["lines"]], new["document"] if new["closed"] else ""], uses, **more)


LOOK = {"source": look_source, "property": look_property, "exception": look_exception, "checker": look_checker,
        "terms": look_terms, "rollout": look_rollout, "receipt": look_receipt}


def pin(watch, item):
    """A digest of what the item is compared with. When it changes, somebody repaired or moved the pin."""
    parts = [item["kind"], item["look"]]
    named = {"property": "map", "rollout": "path"}.get(item["kind"])
    if named:   # this file says what is looked at: the property, or the store and its copies
        with contextlib.suppress(Unverified):
            parts.append(hashlib.sha256(watch.once(item["look"][named])).hexdigest())
    return digest(parts)


def rule(pin_, every_days):
    """What a run of good looks is judged by. Under another rule it proves nothing."""
    return digest([pin_, every_days])


def scope(watch, item):
    """The uses that rest on an item, each with the concepts it relies on: a look says nothing about any other."""
    names = watch.uses if item["uses"] == "unknown" else item["uses"]
    return {name: sorted(watch.uses[name]["concepts"]) if "concepts" in watch.uses[name] else None for name in names}


def moment():
    return now().isoformat(timespec="seconds")


def look(watch, name, today):
    """One look, with the moments between which it was made. A receipt has its own moment."""
    item, started = watch.items[name], moment()
    uses = None if item["uses"] == "unknown" else sorted(item["uses"])
    try:
        found = LOOK[item["kind"]](watch, item, uses, today)
    except (Unverified, BadInput) as exc:
        more = {"tried": [False, "none", "none"]} if item["kind"] == "property" else {}
        said = str(exc).replace(f"{watch.home}{os.sep}", "")   # the same words on every computer
        found = result("unverified", [said], said, uses, **more)
    if "as_of" not in found:
        found |= {"as_of": started, "until": max(started, moment())}
    return {**found, "pin": pin(watch, item), "rests": uses, "scope": scope(watch, item),
            "respond_days": item["respond_days"], "every_days": item["every_days"]}


def around(watch):
    """What the ledger keeps of the watch file: what each item is compared with and how often, for each use its
    description and the items that look at what it reads, and for each item the uses that rest on it, each with its
    concepts."""
    pins = {name: pin(watch, item) for name, item in watch.items.items()}
    return {"event": "watched", "pins": pins, "rules": {
        name: rule(pins[name], item["every_days"]) for name, item in watch.items.items()},
            "known_uses": {name: [digest(use), use.get("served_by", [])] for name, use in watch.uses.items()},
            "rests": {name: scope(watch, item) for name, item in watch.items.items()}}


# ---- the ledger --------------------------------------------------------------------------

def in_order(events, at):
    """Refuse a clock that is behind the ledger, with the same reading of the clock that is used afterwards."""
    if events and events[-1]["at"] > at:
        raise BadInput(f"the last entry of the ledger is dated {events[-1]['at']}, later than this clock")


class Ledger:
    """Every scan, report and dismissal, one JSON line each. Each line names the digest of the line before it."""

    def __init__(self, path):
        self.path, self.lines, self.events = path, [], []
        self.sure = lambda: None   # called before anything is written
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
        if any(found.get("until", at) > at for e in events for found in e.get("found", {}).values()):
            raise BadInput("the clock went back while the items were looked at; run again")
        self.sure()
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
            portable.replace(name, self.path)
        except OSError:
            os.unlink(name)
            raise


class Moved(Exception):
    """The watch file, or a file that a pin names, is not what the command started with. said: what was there since."""

    def __init__(self, *said):
        super().__init__()
        self.said = said


def alone(path, command, args):
    """Run one command that writes. There is one writer at a time, from the first look to the last line written.

    The command judges everything by one version of the watch file and of the files that its pins name: the one that is
    there when it starts under the lock. That version is noted before anything else, also when the command is refused or
    has nothing to add. When another one is there as the command comes to write, that one is noted instead, and the
    command starts again. So every version that a command read is on record."""
    ledger_at = ledger_of(path)   # whatever the watch file says before the lock is taken, nobody has read it
    if not Path(path).is_file():
        raise BadInput(f"cannot read {path}: there is no such file")
    with contextlib.ExitStack() as held:
        lock = portable.open_plain(str(ledger_at) + ".lock", os.O_RDWR | os.O_CREAT, 0o644, steady=True)
        held.callback(os.close, lock)
        portable.lock(lock)
        held.callback(portable.unlock, lock)
        for _ in range(3):
            watch, ledger = Watch(path), Ledger(ledger_at)
            note(ledger, around(watch))
            ledger.sure = lambda started=watch: unmoved(started)
            try:
                return command(watch, ledger, args)
            except Moved as exc:
                ledger.sure = lambda: None
                for said in exc.said:
                    note(ledger, said)
    raise BadInput(f"{path}, or a file that it names, changes all the time; run again when nothing writes to it")


def unmoved(started):
    there = Watch(started.path)
    said = around(there)
    later = Watch(started.path)   # once more, so that the watch file and the files that it names were there together
    if later.data != there.data:
        raise Moved(said, around(later))
    if there.data != started.data or said != around(started):
        raise Moved(said)


def note(ledger, said):
    noted = next((e for e in reversed(ledger.events) if e["event"] == "watched"), {})
    if any(noted.get(k) != said[k] for k in said):
        ledger.add(said)


def finding(found):
    """What makes two findings the same: the outcome, the content, and the uses it reaches with their concepts."""
    reached = found["scope"] if found["uses"] is None else found["uses"]
    return [found["outcome"], found["key"], {use: found["scope"][use] for use in reached}]


def widen(case, uses):
    case["uses"] = None if case["uses"] is None or uses is None else sorted({*case["uses"], *uses})


class Standing:
    """What the ledger adds up to: the cases, and for each item its last attempt, verification and change."""

    def __init__(self, events):
        self.cases, self.items, self.open = {}, {}, {}   # open: an item to its one open case
        self.accepted = {}   # (item, pin) to the findings that were dismissed as false alarms
        self.uses = {}       # each use that the watch file last named, with the items that look at what it reads
        self.turns = {}      # each use that it ever named: the last digest of its description, how often that changed
        self.pins = {}       # what each item of the watch file was last compared with
        self.rests = {}      # for each item the uses that last rested on it, each with its concepts
        for event in events:
            self.note(event)

    def note(self, event):
        getattr(self, "on_" + event["event"])(event)
        for case in self.open.values():
            self.remember(case)

    def on_watched(self, event):
        """The watch file changed. A changed rule ends the runs that it judged, for good."""
        self.compared_with(event["pins"])
        known = event["known_uses"]
        for name in {*self.turns, *known}:
            now_ = known[name][0] if name in known else None   # a use that is taken out has changed too
            before, times = self.turns.get(name, (now_, 0))
            self.turns[name] = [now_, times + (before != now_)]
        self.uses, self.rests = {name: served for name, (_, served) in known.items()}, dict(event["rests"])
        for case in self.open.values():
            case["runs"] = {n: r for n, r in case["runs"].items() if event["rules"].get(n) == r["rule"]}

    def compared_with(self, pins):
        """What the items are compared with now. An open case remembers that its own item ever had another pin."""
        self.pins = pins
        for case in self.open.values():
            case["renewed"] = case["renewed"] or pins.get(case["item"], "") != case["pin"]

    def remember(self, case):
        """An open case reaches every use that ever rested on what it is about, also one that came later, or for a
        moment. Keep every use that it reached, and every item that looked at what one of them reads."""
        widen(case, [use for use, concepts in self.rests.get(case["item"], {}).items()
                     if case["whole"] or concepts is None or case["about"] & set(concepts)])
        case["named"].update(self.uses if case["uses"] is None else case["uses"])
        case["served"].update((use, item) for use in case["named"] & set(self.uses) for item in self.uses[use])

    def case(self, name, at, pin_):
        if name not in self.open:
            case = {"id": f"C{len(self.cases) + 1}", "item": name, "opened": at, "pin": pin_, "findings": [],
                    "reports": [], "uses": [], "respond_days": None, "latest": None,
                    "ended": None,      # how it ended, while it is not open
                    "held": {**self.pins, name: pin_},   # what each item was compared with when it opened
                    "named": set(),     # every use that it reached, also one that left since
                    "incident": at,     # the last trouble: a look that was not good, a report or a reopening
                    "questioned": "",   # the last report or reopening
                    "newest": "",       # the date of the newest look that compared its item
                    "served": set(),    # (use, item): every item that ever looked at what one of these uses reads
                    "runs": {},         # for each item its unbroken run of good looks since then
                    "count": 0,         # how many runs there were. A run is known by its number, never by its dates
                    "accepts": {}, "reopened": [], "contradicts": [],
                    "renewed": False,   # whether another pin was ever seen while it was open
                    "whole": False,     # whether it is about the whole item, and not only about some concepts
                    "about": set()}     # these concepts
            self.cases[case["id"]] = self.open[name] = case
        case = self.open[name]
        case["renewed"] = case["renewed"] or pin_ != case["pin"]
        return case

    def on_scan(self, event):
        # An older ledger has no "watched" entries. Its scans say what each item was compared with.
        self.compared_with({**self.pins, **{name: found["pin"] for name, found in event["found"].items()}})
        for name, found in event["found"].items():
            self.rests[name] = found["scope"]
            for use in found["scope"]:   # all that an older ledger says of the uses
                self.uses.setdefault(use, [])
            at, kept = event["at"], self.items.setdefault(
                name, {"attempted": None, "compared": None, "verified": None, "changed": None, "about": None,
                       "good": False, "last_rule": None, "bad": ""})
            kept["attempted"] = at
            # A scan can take long, and a receipt is as old as the look that its holder made. An older ledger says only
            # when the scan ended.
            seen = found.get("as_of", at)
            if found["outcome"] != "unverified":
                kept["compared"], kept["about"] = seen, [found["pin"], found["scope"]]
            accepted = found["outcome"] == "differs" and finding(found) in self.accepted.get((name, found["pin"]), [])
            same = found["outcome"] == "same" or accepted
            # A difference that was dismissed as harmless keeps a use going, and yet it never proves a repair.
            kept["good"], kept["last_rule"] = found["outcome"] == "same", rule(found["pin"], found.get("every_days"))
            if not kept["good"]:
                kept["bad"] = at
            if same:
                kept["verified"] = seen
            elif found["outcome"] in CONFLICT:
                kept["changed"] = at
            if found["outcome"] in CONFLICT:
                self.contradict(name, found, at)
            for case in self.open.values():
                self.follow(case, name, found, seen)
            if same and name not in self.open:
                continue
            case = self.case(name, at, found["pin"])
            case["latest"], case["newest"] = found, max(case["newest"], kept["compared"] or "")
            case["respond_days"] = case["respond_days"] or found["respond_days"]
            if not same:
                self.trouble(case, at)
                if all(finding(f) != finding(found) for f in case["findings"]):
                    case["findings"].append({"at": at, **found})
                widen(case, found["uses"])
                case["whole"] = case["whole"] or "concepts" not in found
                case["about"].update(found.get("concepts", []))

    def follow(self, case, name, found, seen):
        """Carry on, start or end the run of good looks of one item in one open case. A run lasts from the end of its
        first look to the beginning of its last one, because nobody knows when in between the item was read."""
        run, kept = case["runs"].get(name), self.items[name]
        if seen <= max(case["incident"], kept["bad"]):   # a look that is not good is itself the last bad one
            case["runs"].pop(name, None)
        elif run and carries_on(seconds(run["last"]), seconds(seen),
                                (run["rule"], run["against"]) == (kept["last_rule"], found.get("against")),
                                found.get("every_days", 0) * 86400):
            run["last"] = seen
        else:
            case["count"] += 1
            case["runs"][name] = {"number": case["count"], "rule": kept["last_rule"], "against": found.get("against"),
                                  "first": found.get("until", seen), "last": seen}

    def trouble(self, case, at):
        """Nothing that was shown before this moment proves the repair of the case."""
        case["incident"], case["runs"] = at, {}

    def contradict(self, name, found, at):
        """Reopen each case that was closed on this item, with this pin, and that this look proves wrong. On the case's
        own item other content is another change, and gets a case of its own."""
        for case in list(self.cases.values()):
            if not case["ended"] or case["ended"].get("rests_on", {}).get(name) != found["pin"]:
                continue
            again = any(f["outcome"] == found["outcome"] and f["key"] == found["key"] for f in case["findings"])
            if name != case["item"] or again or found["outcome"] != "differs":
                self.reopen(case, at, f"{name} {found['outcome']}")

    def reopen(self, case, at, why):
        """The case is open again. When its item has a newer open case, that one takes over what this one reached."""
        ended = case["ended"]
        newer = self.open.get(case["item"])
        if ended["how"] == "dismissed" and case["latest"]:   # nothing accepts this content any more
            key, content_ = (case["item"], case["latest"]["pin"]), finding(case["latest"])
            self.accepted[key] = [f for f in self.accepted.get(key, []) if f != content_]
        if newer:
            case["ended"] = {**ended, "rests_on": {}, "contradicted": at}
            newer["contradicts"].append({"case": case["id"], "at": at, "why": why})
            widen(newer, case["uses"])
            newer["whole"], newer["about"] = newer["whole"] or case["whole"], newer["about"] | case["about"]
            newer["named"] |= case["named"]
            newer["served"] |= case["served"]
            newer["questioned"] = at
            self.trouble(newer, at)
            return newer
        case["reopened"].append({"at": at, "why": why, "ended": ended})
        case["ended"], case["questioned"] = None, at
        self.trouble(case, at)
        self.open[case["item"]] = case
        return case

    def on_report(self, event):
        old = self.cases.get(event.get("case"))
        if old and old["ended"]:
            self.reopen(old, event["at"], f"reported by {event['by']}")
        case = self.case(event["item"], event["at"], event["pin"])
        case["questioned"] = event["at"]
        self.trouble(case, event["at"])
        case["reports"].append({k: event[k] for k in ("at", "by", "words", "on")})
        case["respond_days"] = case["respond_days"] or event["respond_days"]
        case["whole"] = True
        widen(case, event["uses"])

    def on_dismiss(self, event):
        case = self.cases[event["case"]]
        case["ended"] = {"how": "dismissed", **{k: event[k] for k in ("at", "by", "words", "evidence")}}
        del self.open[case["item"]]
        latest = case["latest"]
        if latest and latest["outcome"] == "differs":
            self.accepted.setdefault((case["item"], latest["pin"]), []).append(finding(latest))

    def on_accept(self, event):
        self.cases[event["case"]]["accepts"][event["use"]] = {
            k: event[k] for k in ("at", "by", "words", "evidence", "basis", "unchanged")}

    def on_close(self, event):
        case = self.cases[event["case"]]
        case["ended"] = {"how": "closed", **{
            k: event[k] for k in ("at", "by", "words", "evidence", "gone", "rests_on")}}
        del self.open[case["item"]]


def serious(case):
    return any(f["outcome"] in ("expired", "broken") for f in case["findings"])


# ---- the status --------------------------------------------------------------------------

def seconds(text):
    return int(datetime.fromisoformat(text).timestamp())


def shows(watch, case, use):
    """The items that have to be good before a case ends for one use: its own, and those that look at what it reads."""
    own = [case["item"]] if case["item"] in watch.items else []
    return list(dict.fromkeys(own + watch.uses[use].get("served_by", [])))


def reached(watch, case):
    return [u for u in watch.uses if case["uses"] is None or u in case["uses"]]


def shown_by(watch, case, names):
    """For each of these items its rule, and the number of its present run of good looks, or None when there is no such
    run."""
    out = {}
    for name in names:
        run, now_ = case["runs"].get(name), rule(pin(watch, watch.items[name]), watch.items[name]["every_days"])
        out[name] = [now_, run["number"] if run and run["rule"] == now_ else None]
    return out


def basis(watch, standing, case, use):
    """What an acceptance is for: the runs that showed the repair, and the use as it is described. How often its
    description changed counts too, so one that changed back is another one."""
    return {"use": standing.turns[use],
            "shown": shown_by(watch, case, shows(watch, case, use))}


def up_to_date(watch, standing, case, at):
    """Whether the last look at the item of a case answers everything that the case holds, and still counts. An old
    receipt does not: it was written before a report or a reopening, before another look that is on record, or longer
    ago than every_days."""
    item, seen = watch.items[case["item"]], standing.items[case["item"]]["compared"] or ""
    return seen > case["questioned"] and seen >= case["newest"] and (
        at - datetime.fromisoformat(seen) <= timedelta(days=item["every_days"]))


def review(watch, standing, case):
    """What a person who accepts, closes or dismisses a case has read: everything in it, the last look at its item, and
    what each use that it reaches rests on now. A look that only goes on finding the same does not change it."""
    latest = case["latest"] or {}
    return digest([case["id"], case["uses"], [finding(f) for f in case["findings"]], case["reports"],
                   case["reopened"], case["contradicts"], case["accepts"], latest and finding(latest),
                   latest.get("pin"), case["renewed"],
                   shown_by(watch, case, [case["item"]] if case["item"] in watch.items else []),
                   {use: basis(watch, standing, case, use) for use in reached(watch, case)}])[:16]


def last_of(run):
    """The day until which a run lasted. One look alone lasted no time."""
    return max(run["first"], run["last"])


def not_shown(watch, standing, case, name, days, at):
    """Why one item does not prove the repair for this many days, or ""."""
    kept, item, run = standing.items.get(name), watch.items[name], case["runs"].get(name)
    if not kept or not kept["good"]:
        return f"the last look at {name} did not find it good"
    if kept["last_rule"] != rule(pin(watch, item), item["every_days"]):
        return f"{name} was not looked at since its pin or its every_days changed"
    if run is None:
        return f"{name} has not been found good since the last trouble; the last good look is of {kept['verified']}"
    if at - datetime.fromisoformat(run["last"]) > timedelta(days=item["every_days"]):
        return f"{name} was last found good at {run['last']}, which is too long ago"
    if not observed(seconds(run["first"]), seconds(last_of(run)), seconds(case["incident"]), days * 86400):
        return f"{name} has to be found good for {days} days; it was, from {run['first']} to {last_of(run)}"
    return ""


def missing(watch, standing, case, at, gone=()):
    """What still has to be shown before a repaired case may be closed."""
    out = []
    if case["item"] in watch.items and not reached(watch, case):
        out.append(not_shown(watch, standing, case, case["item"], 0, at))
    if case["item"] not in watch.items and case["item"] != UNWATCHED:
        out.append(f"{case['item']} is no longer in the watch file, so it cannot be looked at")
    out += [f"{name}: this use is no longer in the watch file. If it really ended, name it with --gone {name}"
            for name in sorted(case["named"]) if name not in watch.uses and name not in gone]
    out += [f"{use}: {item} looked at what it reads while the case was open, and does so no longer. If that copy "
            f"really ended, name it with --gone {use}/{item}" for use, item in sorted(case["served"])
            if use in watch.uses and item not in watch.uses[use].get("served_by", []) and f"{use}/{item}" not in gone]
    for name in reached(watch, case):
        use, accept, now_ = watch.uses[name], case["accepts"].get(name), basis(watch, standing, case, name)
        if "served_by" not in use:
            out.append(f"{name}: served_by names nothing that looks at what it reads")
        reasons = [not_shown(watch, standing, case, i, use.get("observe_days", 0), at) for i in now_["shown"]]
        out += [f"{name}: {r}" for r in reasons if r]
        if accept is None or accept["basis"] != now_ or any(number is None for _, number in now_["shown"].values()):
            out.append(f"{name}: {use['owner']} has not accepted the repair as it is now")
    return [line for line in out if line]


def reaches(found, use):
    return found["uses"] is None or use in found["uses"]


def stand(watch, events, at):
    """Every use, every open case and everybody who has to act, from the ledger and the watch file."""
    in_order(events, at.isoformat(timespec="seconds"))
    today, standing, tell = at.date(), Standing(events), []
    standing.note(around(watch))   # as the next command will: the review digest shown here is the one it asks for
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
                 "last_look": latest and latest["outcome"], "review": review(watch, standing, case),
                 "reopened": case["reopened"], "contradicts": case["contradicts"],
                 "good": {n: case["runs"].get(n) for u in reached(watch, case) for n in shows(watch, case, u)},
                 "to_close": missing(watch, standing, case, at)}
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
            "ended": [{k: c[k] for k in ("id", "item", "opened", "ended", "reopened")}
                      for c in standing.cases.values() if c["ended"]],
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
        for r in c["reopened"]:
            print(f"  {r['at']} reopened: {r['why']}; it was {r['ended']['how']} at {r['ended']['at']}")
        for r in c["contradicts"]:
            print(f"  {r['at']} {r['case']} had ended wrongly: {r['why']}")
        for name, run in c["good"].items():
            if run:
                print(f"  good: {name}, from {run['first']} to {last_of(run)}")
        print("".join(f"  to close: {m}\n" for m in c["to_close"]), end="")
    for name in report["not_watched"]:
        print(f"NOT WATCHED {name}")
    for t in report["tell"]:
        print(f"TELL {t['role']} ({t['contact']}): {t['says']}")
    states = {u["state"] for u in uses}
    return 1 if states & {"suspended", "restricted", "under review"} else 3 if "unknown" in states else 0


# ---- the commands ------------------------------------------------------------------------

def cmd_scan(watch, ledger, args):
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


def cmd_report(watch, ledger, args):
    if (args.item is None) == (args.case is None):
        raise BadInput("name an item or a case, and not both")
    if not is_text(args.by) or not is_text(args.words):
        raise BadInput("--by and --words need text")
    try:
        on = str(date.fromisoformat(args.on))
    except ValueError:
        raise BadInput("--on must be a date such as 2026-12-01") from None
    name, about = args.item, {}
    if args.case:
        name = known_case(ledger, args.case)["item"]
        about = {"case": args.case}
    item = watch.items.get(name)
    if item is None and name != UNWATCHED and not about:
        raise BadInput(f'{name} is not an item of this file; "{UNWATCHED}" is for something that no item '
                       "looks at")
    event = {"event": "report", "item": name, "by": args.by, "words": args.words, "on": on, **about,
             "uses": None if item is None or item["uses"] == "unknown" else sorted(item["uses"]),
             "pin": pin(watch, item) if item else "", "respond_days": item["respond_days"] if item else 1}
    if any(all(e.get(k) == event.get(k) for k in ("event", "item", "by", "words", "on", "case"))
           for e in ledger.events):
        print("this report is on record already; nothing was added. If this was seen again, say so in the words")
        return 0
    ledger.add(event)
    print(f"recorded in {Standing(ledger.events).open[name]['id']}")
    return 0


def known_case(ledger, name, must_be_open=False):
    case = Standing(ledger.events).cases.get(name)
    if case is None or must_be_open and case["ended"]:
        raise BadInput(f"{name} is not {'an open' if must_be_open else 'a'} case")
    return case


def files(watch, names):
    """Each evidence file with its digest, named as the watch file sees it."""
    def named(path):   # a file on another Windows drive has no path from here, so it keeps its own
        return Path(os.path.relpath(path, watch.home) if path.drive.lower() == Path(watch.home).drive.lower() else path).as_posix()

    try:
        return {named(Path(name).resolve()): file_digest(name) for name in names}
    except Unverified as exc:
        raise BadInput(str(exc)) from None


def look_again(watch, ledger, names):
    """Fresh looks, on record. A case that is dismissed, accepted or closed is judged by what is there now."""
    today = now().date()
    if names:
        ledger.add({"event": "scan", "found": {name: look(watch, name, today) for name in names}})


def accountable_for(watch, case):
    item = watch.items.get(case["item"])
    if item:
        return {item["owner"], item["deputy"], item["escalation"]} - {""}
    if case["item"] == UNWATCHED:
        return {watch.coverage["stated_by"]}
    raise BadInput(f"{case['item']} is no longer in the watch file, so it cannot be looked at")


def refuse(case, reasons):
    said = [says for bad, says in reasons if bad]
    if said:
        raise BadInput(f"{case} stays open: " + "; ".join(said))


def cmd_dismiss(watch, ledger, args):
    if not is_text(args.words):
        raise BadInput("--words needs the reason")
    evidence = files(watch, args.evidence)
    case = known_case(ledger, args.case, must_be_open=True)
    accountable = accountable_for(watch, case)
    look_again(watch, ledger, [case["item"]] if case["item"] in watch.items else [])
    standing = Standing(ledger.events)
    case = standing.cases[args.case]
    latest = case["latest"]
    # Nothing looks at an unwatched report: the person who states the coverage decides on the evidence alone.
    outcome, same_pin = latest["outcome"] if latest else "same", not case["renewed"]
    facts = {"outcome": outcome, "was_serious": serious(case), "same_pin": same_pin,
             "current": latest is None or up_to_date(watch, standing, case, now()),
             "same_review": args.review == review(watch, standing, case), "accountable": args.by in accountable}
    if not may_dismiss(**facts):
        refuse(args.case, (
            (outcome not in ("same", "differs"), f"the last look gave {outcome}"),
            (facts["was_serious"], "it held a broken property or a lapsed exception, which is no false alarm"),
            (not same_pin, "what the item is compared with was changed since the case opened, which is a repair"),
            (not facts["current"], f"the last look at {case['item']} is too old, or older than a report, a "
                                   "reopening or another look that the case holds"),
            (not facts["same_review"],
             f"the case is not what was reviewed; it is now {review(watch, standing, case)}"),
            (not facts["accountable"], f"only {', '.join(sorted(accountable))} may dismiss it")))
    ledger.add({"event": "dismiss", "case": args.case, "by": args.by, "words": args.words, "evidence": evidence})
    print(f"{args.case} was dismissed as a false alarm")
    return 0


def cmd_accept(watch, ledger, args):
    if not is_text(args.words):
        raise BadInput("--words needs what the owner of the use said")
    evidence = files(watch, args.evidence)
    case = known_case(ledger, args.case, must_be_open=True)
    if args.use not in reached(watch, case):
        raise BadInput(f"{args.case} does not reach a use {args.use}")
    use, names = watch.uses[args.use], shows(watch, case, args.use)
    look_again(watch, ledger, names)
    standing = Standing(ledger.events)
    case = standing.cases[args.case]
    kept = [n for n in use.get("served_by", []) if n not in args.unchanged
            and case["held"].get(n) in (None, pin(watch, watch.items[n]))]
    refuse(args.case, [
        ("served_by" not in use, f"served_by of {args.use} names nothing that looks at what it reads"),
        *((True, reason) for n in names if (reason := not_shown(watch, standing, case, n, 0, now()))),
        (kept, f"{', '.join(kept)} is compared with what it was compared with when the case opened, or was not "
               "in the watch file then. If the repair needed no change there, name it with --unchanged"),
        (args.review != review(watch, standing, case),
         f"the case is not what was reviewed; it is now {review(watch, standing, case)}"),
        (args.by != use["owner"], f"only {use['owner']} may accept it for {args.use}")])
    ledger.add({"event": "accept", "case": args.case, "use": args.use, "by": args.by, "words": args.words,
                "evidence": evidence, "unchanged": sorted(args.unchanged),
                "basis": basis(watch, standing, case, args.use)})
    print(f"{args.case}: accepted for {args.use}")
    return 0


def cmd_close(watch, ledger, args):
    if not is_text(args.words):
        raise BadInput("--words needs what was repaired, and where that was approved")
    evidence = files(watch, args.evidence)
    case = known_case(ledger, args.case, must_be_open=True)
    accountable = accountable_for(watch, case)
    names = list(dict.fromkeys(
        [case["item"]] * (case["item"] in watch.items) + [
            i for use in reached(watch, case) for i in shows(watch, case, use)]))
    look_again(watch, ledger, names)
    standing = Standing(ledger.events)
    case = standing.cases[args.case]
    open_items = missing(watch, standing, case, now(), args.gone)
    facts = {"shown": not open_items, "same_review": args.review == review(watch, standing, case),
             "accountable": args.by in accountable}
    if not may_close(**facts):
        refuse(args.case, [(True, says) for says in open_items] + [
            (not facts["same_review"],
             f"the case is not what was reviewed; it is now {review(watch, standing, case)}"),
            (not facts["accountable"], f"only {', '.join(sorted(accountable))} may close it")])
    ledger.add({"event": "close", "case": args.case, "by": args.by, "words": args.words, "evidence": evidence,
                "gone": sorted(args.gone), "rests_on": {n: standing.pins[n] for n in names}})
    print(f"{args.case} is closed: the repair was found at every use that it reaches")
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
    for name, options in (("scan", ()), ("status", ()), ("report", ("by", "words", "on")),
                          ("dismiss", ("case", "review", "by", "words")),
                          ("accept", ("case", "use", "review", "by", "words")),
                          ("close", ("case", "review", "by", "words")), ("baseline", ("item", "out"))):
        sub = commands.add_parser(name, allow_abbrev=False)
        sub.add_argument("watch")
        for option in options:
            sub.add_argument("--" + option, required=True)
        if name == "status":
            sub.add_argument("--use")
            sub.add_argument("--report")
        if name == "report":
            sub.add_argument("--item")
            sub.add_argument("--case")
        if name == "accept":
            sub.add_argument("--unchanged", nargs="+", default=[], metavar="ITEM")
        if name == "close":
            sub.add_argument("--gone", nargs="+", default=[], metavar="USE|USE/ITEM")
        if name in ("dismiss", "accept", "close"):
            sub.add_argument("--evidence", nargs="+", required=True)
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return 2 if exc.code else 0
    reads = {"status": cmd_status, "baseline": cmd_baseline}
    writes = {"scan": cmd_scan, "report": cmd_report, "dismiss": cmd_dismiss, "accept": cmd_accept, "close": cmd_close}
    try:
        if args.command in reads:
            return reads[args.command](Watch(args.watch), args)
        return alone(args.watch, writes[args.command], args)   # also what is refused at once comes after the note
    except (BadInput, OSError) as exc:
        print(f"ERROR {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):   # the same bytes on every computer
        stream.reconfigure(encoding="utf-8", errors=stream.errors)
    sys.exit(main())
