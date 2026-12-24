#!/usr/bin/env python3
"""Move one consumer to another release and back, and say when it may use what it reads.

Run (uv run --no-project --python=">=3.11" --with pyoxigraph --with rdflib python rollout.py ...):
  rollout.py plan <rollout.toml>      compare both sides and print the digest that an approval names
  rollout.py move <rollout.toml> --approval <approval.toml> [--clear] [--apart]
                                      load the new release beside the old one and switch the store to it
  rollout.py back <rollout.toml> [--clear] [--apart]
                                      switch the store back to the old release
  rollout.py status <rollout.toml> [--report <new.json>]
                                      look at the store, every copy and every consequence, and say where it stands

The rdf-store skill's deliver.py loads and checks the store. This script adds what a store cannot know: which inputs
were approved, which other copies the consumer reads, and what was done on the strength of an answer that was wrong. It
writes to the store that is not in use, the store's record and its own journal, <rollout>.journal.json. It never writes
to a copy: whoever holds the copy refreshes it, and status reads what is there. It needs the ontology,
ontology-validation and rdf-store skills beside this one.

Files, all TOML (examples in templates/rollout/). Paths are relative to the file that names them.
  rollout.toml       "consumer-rollout/1": the consumer, the assessment (a report of impact.py), the roles, the old and
                     the new side as delivery files of deliver.py, every other copy, and each answer that is to change
  approval.toml      "rollout-approval/1": the digest that plan printed, and the words of the person who approved it
  consequences.toml  "rollout-consequences/1": what was done on the strength of an answer and cannot be switched back.
                     Each one names a question of an evidence ledger (the ontology skill's conclusions.py), which gives
                     the answer as known on that day and the answer by all that is recorded now

plan is ready when the assessment knows this consumer, both sides answer their questions from their files, each answer
that differs is named in answers_to_change with a reason and no other is, each copy's file on each side is a file of
that release or shows the text it must show, and a live rollout names a rehearsal of these two releases that went there
and back. The digest covers all of that. move compares it with what it read just now, and loads what it read.

status looks at the things themselves, never at a version number alone, and it looks twice. The store is on a side when
deliver.py calls it current for that side's delivery file and it answers that side's questions as approved. A copy is on
a side when it is byte for byte that side's file, and that file shows what the rollout file says. From this:
  before, after   the store and every copy are on that side, and the side is still what was approved
  partial         they are on different sides
  unknown         something could not be read, is on neither side, or changed between two looks. The list of
                  consequences counts too: when it cannot be read, nobody can say what is still to be put right
A file that does not show its side says nothing for that copy on that side, and status names it. What is known of the
store and of the other copies stands.
The consumer may use what it reads on "before", and on "after" while the move stands. After "back" was asked for,
"after" is no longer good. Everywhere else it stops. The verdict is
  not started     nothing was moved
  moved           the consumer is on "after" as asked, and every consequence is settled
  restored        the same for "before", after a move
  repair open     it is where it was asked to be, and a consequence is not settled: a switch undoes no payment or notice
  under way       anything else. When it takes longer than finish_within_hours, status names the role to tell

A consequence is settled when the ledger gives the same answer now as then, or when its repair is on record with its
evidence, done on or after the day from which the ledger gives the new answer.

Exit 0: ready, moved, restored or not started. 1: not ready, a load was refused, or the consumer must stop. 3: the
consumer may use what it reads, but the rollout is not finished. 2: an input or argument is not valid; nothing was
written.
"""
import argparse
import hashlib
import http.client
import json
import os
import sys
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path

from assurance import BadInput, is_text
from reading import A_DAY, A_NAME, A_TABLE, A_TEXT, SHA256, Inputs, one_of, sibling, table, tables, texts

ROLLOUT, APPROVAL, JOURNAL = "consumer-rollout/1", "rollout-approval/1", "rollout-journal/1"
CONSEQUENCES, STATUS = "rollout-consequences/1", "rollout-status/1"
SIDES = ("before", "after")
DATED = ("statement", "rule", "completeness", "withdrawal")   # the entries of a ledger that change its answers
SETTLED = ("supported", "contradicted", "absent")   # answers of conclusions.py that one can act on
WAIT = 30   # seconds for a copy that is read from a URL


# ---- the rules ---------------------------------------------------------------------------

def where(units: list) -> str:
    """Where a consumer stands. Each unit is the sides that one store or copy is on: 0 none, 1 before, 2 after, 3 both.
    test_rollout.where_rule states this rule for CrossHair."""
    before, after = all(u in (1, 3) for u in units), all(u in (2, 3) for u in units)
    return "unknown" if not units or 0 in units else "before" if before else "after" if after else "partial"


def may_use(at: str, asked: str) -> bool:
    """asked is the side that the last step asked for, or "" before the first move. test_rollout.use_rule states it."""
    return at == "before" or at == "after" and asked == "after"


def verdict(at: str, asked: str, open_consequences: bool) -> str:
    """test_rollout.verdict_rule states this rule for CrossHair."""
    if not asked:
        return "not started" if at == "before" else "under way"
    if at != asked:
        return "under way"
    return "repair open" if open_consequences else "moved" if asked == "after" else "restored"


# ---- reading -----------------------------------------------------------------------------

WEB = ("http://", "https://")
SAID = {"role": A_TEXT, "words": A_TEXT, "on": A_DAY}
ROLLOUT_FIELDS = {
    "id": A_NAME, "request": A_NAME, "consumer": A_NAME, "assessment": A_TEXT,
    "environment": one_of("rehearsal", "live"), "rehearsal": A_TEXT, "operator": A_TEXT, "approver": A_TEXT,
    "escalate_to": A_TEXT, "finish_within_hours": (lambda v: type(v) is int and v > 0, "a whole number above 0"),
    "stop_when": (lambda v: texts(v) and bool(v), "a list of different texts, with at least one"),
    "answers_to_change": (lambda v: isinstance(v, dict) and all(map(is_text, v.values())),
                          "a table from each question to the reason; {} says that every answer stays"),
    "consequences": A_TEXT, "before": A_TABLE, "after": A_TABLE,
    "copy": (tables, "[[copy]] tables"), "no_copies": A_TABLE}
FILE_FIELDS = {"at": A_TEXT, "before": A_TEXT, "after": A_TEXT, "shows_before": A_TEXT, "shows_after": A_TEXT}
A_REPAIR = {"what": A_TEXT, "by": A_TEXT, "on": A_DAY, "evidence": A_TEXT,
            "sha256": (lambda v: isinstance(v, str) and bool(SHA256.fullmatch(v)), "a SHA-256")}


def deliver():
    sibling("rdf-store", "rdfstore")
    return sibling("rdf-store", "deliver")


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def load_json(data, name, key, version):
    try:
        found = json.loads(data)
        if found[key] == version:
            return found
    except (ValueError, KeyError, TypeError):
        pass
    raise BadInput(f'{name} is no "{version}" file')


class Rollout:
    """A rollout file, checked field by field. It reads the two sides only when they are asked for."""

    def __init__(self, path, data=None):
        """data is the content of the file for a caller that judges by one version of it. It is not read again then."""
        self.path, self.data = Path(path), data
        self.inputs = Inputs(self.path.parent)
        self.home, name = self.inputs.home, self.path.name
        self.fields = f = table(self.inputs.read(path, data), name, "rollout", ROLLOUT, ROLLOUT_FIELDS,
                                ("rehearsal", "copy", "no_copies"))
        if (f["environment"] == "live") != ("rehearsal" in f):
            raise BadInput(f"{name}: a live rollout names its rehearsal, and a rehearsal names none")
        if bool(f.get("copy")) == ("no_copies" in f):
            raise BadInput(f"{name}: list every other copy that the consumer reads in [[copy]], or say in no_copies "
                           "who knows that there is none")
        if "no_copies" in f:
            table(f["no_copies"], f"{name}, no_copies", None, None, SAID)
        for side in SIDES:
            table(f[side], f"{name}, {side}", None, None, {"delivery": A_TEXT, "slot": A_NAME})
        if f["before"]["slot"] == f["after"]["slot"]:
            raise BadInput(f"{name}: both sides name slot {f['after']['slot']}; the new release goes beside the old")
        self.copies = f.get("copy", [])
        for number, copy in enumerate(self.copies, 1):
            table(copy, f"{name}, copy {number}", None, None, {
                "id": A_NAME, "kind": A_TEXT, "holder": A_TEXT,
                "files": (lambda v: tables(v) and bool(v), "a list of tables")})
            for item in copy["files"]:
                table(item, f"{name}, copy {copy['id']}", None, None, FILE_FIELDS, ("shows_before", "shows_after"))
        for what, named in (("copies have the id", [c["id"] for c in self.copies]),
                            ("copies read the file", [i["at"] for c in self.copies for i in c["files"]])):
            twice = sorted({n for n in named if named.count(n) > 1})
            if twice:
                raise BadInput(f"{name}: two {what} {twice[0]}")
        self.journal = self.home / f"{self.path.stem}.journal.json"   # no field, so no edit can hide what was done
        self.consequences = self.home / f["consequences"]

    def side(self, name):
        """(the delivery, what an approval binds of it) of one side, each file read once."""
        tool, wanted = deliver(), self.fields[name]
        try:
            delivery = tool.Delivery(self.home / wanted["delivery"], True)
            record = os.path.realpath(delivery.record)
        except Exception as exc:   # whatever is wrong with one side must not stop the way back to the other
            raise BadInput(f"{wanted['delivery']}: {exc}") from None
        if wanted["slot"] not in delivery.slots:
            raise BadInput(f"{wanted['delivery']} has no slot {wanted['slot']}")
        asked = [q[1]["question"] for q in delivery.questions]
        for question in sorted({q for q in asked if asked.count(q) > 1}):
            raise BadInput(f"{wanted['delivery']}: two contracts are named {question}, so one would hide the other")
        places = [i["at"] if i["at"].startswith(WEB) else os.path.realpath(self.home / i["at"])
                  for c in self.copies for i in c["files"]]
        return delivery, {
            "rollout": self.inputs.digest(self.path, self.data),
            "release": delivery.release, "terms": delivery.terms,
            "slot": wanted["slot"], "slots": delivery.slots, "record": record,
            "uses": sorted({record, *places, *(u for s in delivery.slots.values() for u in s.values())}),
            "copies": {c["id"]: {i["at"]: self.inputs.digest(self.home / i[name]) for i in c["files"]}
                       for c in self.copies}}


# ---- the plan ----------------------------------------------------------------------------

def shown(result):
    rows = [" ".join(map(str, r if isinstance(r, list) else [r])) for r in result["observed"] or []]
    return "; ".join(rows if result["ordered"] else sorted(rows)) or "no rows"


def compare_answers(rollout, before, after):
    """(each question on both sides, what is wrong with them)"""
    tool, wrong, rows, results = deliver(), [], [], {}
    for name, delivery in (("before", before), ("after", after)):
        try:
            results[name] = {r["question"]: r for r in tool.answers(delivery, delivery.dataset)}
        except tool.rs.BadInput as exc:
            raise BadInput(str(exc)) from None
        wrong += [f"the files of the {name} side do not answer {q}: {r['diagnostic']}"
                  for q, r in results[name].items() if r["status"] != "pass"]
    planned = rollout.fields["answers_to_change"]
    for q in sorted(results["before"].keys() | results["after"].keys() | planned.keys()):
        old, new = (results[name].get(q) for name in SIDES)
        same = bool(old and new) and tool.rows_key(old["observed"] or [], old["ordered"]) == tool.rows_key(
            new["observed"] or [], new["ordered"]) and old["ordered"] == new["ordered"]
        rows.append({"question": q, "before": old and shown(old), "after": new and shown(new), "same": same,
                     "reason": planned.get(q)})
        if not (old or new):
            wrong.append(f"{q} is named in answers_to_change and asked on neither side")
        elif same and q in planned:
            wrong.append(f"{q} is named in answers_to_change and keeps its answer")
        elif not same and q not in planned:
            wrong.append(f"{q} is asked on one side only, and answers_to_change does not say why" if not (old and new)
                         else f"{q} changes from {shown(old)} to {shown(new)}, and answers_to_change does not say why")
    return rows, wrong


def check_copies(rollout, parts):
    """What is wrong with the files that say how each copy looks on each side, as (copy, number of the side, words)."""
    wrong = []
    for copy in rollout.copies:
        for item in copy["files"]:
            data = {name: rollout.inputs.read(rollout.home / item[name]) for name in parts}
            for name in parts:
                about = copy["id"], SIDES.index(name) + 1
                if hashlib.sha256(data[name]).hexdigest() in {f["sha256"] for f in parts[name]["release"]["files"]}:
                    continue
                text, other = item.get(f"shows_{name}"), data.get(SIDES[name == "before"])
                here = f"copy {copy['id']}: {item[name]}"
                if text is None:
                    wrong.append((*about, f"{here} is no file of that release; give in shows_{name} a text that only "
                                          "this side shows"))
                elif text.encode() not in data[name]:
                    wrong.append((*about, f"{here} does not show {text!r}"))
                elif other not in (None, data[name]) and text.encode() in other:
                    wrong.append((*about, f"{here}: the other side shows {text!r} too, so it does not tell them "
                                          "apart"))
    return wrong


def check_report(rollout, parts, field, version, check):
    """What is wrong with a report that the rollout names, which another run of a tool wrote."""
    if field not in rollout.fields:
        return []
    name = rollout.fields[field]
    report = load_json(rollout.inputs.read(rollout.home / name), name, "report", version)
    try:
        return check(report, rollout.fields, parts)
    except (KeyError, TypeError, AttributeError) as exc:
        raise BadInput(f"{name} is not a whole {version} report: {type(exc).__name__} {exc}") from None


def check_assessment(report, f, parts):
    if report["request"] != f["request"]:
        return [f"the assessment is about request {report['request']}, not {f['request']}"]
    found = [c for c in report["consumers"] if c["id"] == f["consumer"]]
    if not found:
        return [f"the assessment does not know the consumer {f['consumer']}"]
    wrong = [f"the assessment leaves {f['consumer']} unknown: {'; '.join(found[0]['unsettled'])}"
             ] if found[0]["state"] == "unknown" else []
    known = set(report["inputs"]["before"].values())
    return wrong + [f"the assessment did not read {file['name']}, which the before side delivers"
                    for file in parts["before"]["release"]["files"] if file["sha256"] not in known]


def check_rehearsal(report, f, parts):
    wrong = []
    if report["environment"] != "rehearsal" or report["verdict"] != "restored" or report["went_over"] is not True:
        wrong.append("the rehearsal did not go to the new release and come back whole")
    if report["releases"] != {name: parts[name]["release"]["hash"] for name in SIDES}:
        wrong.append("the rehearsal was of other releases")
    shared = sorted({u for name in SIDES for u in parts[name]["uses"]} & set(report["uses"]))
    if shared:
        wrong.append(f"the rehearsal used {', '.join(shared)}, which this consumer uses, so it was not apart from it")
    return wrong


def make_plan(rollout):
    """(the deliveries, the parts that an approval binds, the answers, what is wrong)"""
    deliveries, parts = {}, {}
    for name in SIDES:
        deliveries[name], parts[name] = rollout.side(name)
    before, after = parts["before"], parts["after"]
    wrong = []
    if before["record"] != after["record"] or deliveries["before"].slots != deliveries["after"].slots:
        wrong.append("the two delivery files must name the same record and the same slots")
    if before["release"]["hash"] == after["release"]["hash"]:
        wrong.append("both sides deliver the same release, so there is nothing to move")
    rows, more = compare_answers(rollout, deliveries["before"], deliveries["after"])
    wrong += more + [says for *_, says in check_copies(rollout, parts)] + check_report(
        rollout, parts, "assessment", "change-impact/1", check_assessment) + check_report(
        rollout, parts, "rehearsal", STATUS, check_rehearsal)
    parts["evidence"] = {rollout.fields[k]: rollout.inputs.digest(rollout.home / rollout.fields[k])
                         for k in ("assessment", "rehearsal") if k in rollout.fields}
    return deliveries, parts, rows, wrong


# ---- the journal -------------------------------------------------------------------------

class Journal:
    """What was asked for and how it ended. An entry is written before the step that it announces."""

    def __init__(self, path):
        self.path = path
        try:
            self.raw = path.read_bytes()
        except FileNotFoundError:
            self.raw, self.events = None, []
        except OSError as exc:
            raise BadInput(f"cannot read {path}: {exc.strerror}") from None
        else:
            self.events = load_json(self.raw, path.name, "journal", JOURNAL)["events"]

    def add(self, event, **more):
        tool = deliver()
        if Journal(self.path).raw != self.raw:
            raise BadInput(f"another run changed {self.path}")
        self.events.append({"event": event, "at": tool.now().isoformat(timespec="seconds"), **more})
        self.raw = (json.dumps({"journal": JOURNAL, "events": self.events}, indent=2) + "\n").encode()
        tool.rs.write_atomically(str(self.path), self.raw)

    def last(self, *events):
        return next((e for e in reversed(self.events) if e["event"] in events), None)


# ---- looking at what is there ------------------------------------------------------------

def read_copy(at, home):
    """The bytes of a copy as it is now, from its file or its address."""
    if at.startswith(WEB):
        request = urllib.request.Request(at, headers={"Cache-Control": "no-cache"})
        with urllib.request.urlopen(request, timeout=WAIT) as reply:
            return reply.read()
    return (home / at).read_bytes()


def unknown_sides(parts):
    """The sides that nothing can be compared with, because they could not be read or changed after their approval."""
    return sum(number for number, name in enumerate(SIDES, 1) if name not in parts)


def look_store(parts, deliveries):
    """(the side that the store is on, 0 to 2; the sides that it still could be on, 0 to 3, as far as it answered; why
    it is on none)"""
    tool = deliver()
    try:
        record, _ = tool.read_record(next(iter(parts.values()))["record"])
    except tool.rs.BadInput as exc:
        return 0, 3, [str(exc)]
    if record is None:
        return 0, 3, ["the store has no record of a current copy"]
    current, why, could = record["current"], [], unknown_sides(parts)
    for number, name in enumerate(SIDES, 1):
        if name in parts and current["release"]["hash"] == parts[name]["release"]["hash"]:
            found = tool.look(current, deliveries[name])
            could += number * (found["state"] != "damaged")
            why = [f"the store is {found['state']}: {w}" for w in found["why"]]
            if deliveries[name].slots.get(current["slot"]) != current["urls"]:
                why.append(f"the store's record gives slot {current['slot']} other addresses than the delivery file")
            if found["state"] == "current" and not why:
                try:   # the approved questions, because the record says itself which ones it holds
                    wrong = [r for r in tool.answers(deliveries[name], deliveries[name].dataset, current["urls"])
                             if r["status"] != "pass"]
                    why = [f"the store does not answer {r['question']} as approved: "
                           + (r["mismatch"] if isinstance(r["mismatch"], str) else r["diagnostic"]) for r in wrong]
                    could -= number * any(r["status"] == "fail" and r["diagnostic"] != "no-answer" for r in wrong)
                except tool.rs.BadInput as exc:
                    why = [str(exc)]
                if not why:
                    return number, number, []
    return 0, could, why or ["the store's current copy is neither side of this rollout"]


def look_copy(copy, parts, home):
    """(the sides that a copy is on: 0 none, 1 before, 2 after, 3 both; those that it still could be on, as far as it
    can be read; why it is on none)"""
    sides, could, why, unread = 3, 3, [], False
    for item in copy["files"]:
        try:
            found = hashlib.sha256(read_copy(item["at"], home)).hexdigest()
        except (OSError, ValueError, http.client.HTTPException) as exc:
            why.append(f"{item['at']} could not be read: {exc}")
            unread = True
            continue
        on = sum(number for number, name in enumerate(SIDES, 1)
                 if name in parts and parts[name]["copies"][copy["id"]][item["at"]] == found)
        if not on:
            why.append(f"{item['at']} is neither the old nor the new file")
        sides &= on
        could &= on | unknown_sides(parts)
    return 0 if unread else sides, could, why or ([] if sides else ["its files are on different sides"])


# ---- consequences ------------------------------------------------------------------------

def read_consequences(rollout, since):
    """(each consequence with both answers, what is open). since is the day of the last step."""
    path = rollout.consequences
    if not path.exists():
        return [], [f"nobody has said what was done on the strength of these answers: {path.name} is not there"]
    inputs, today = Inputs(path.parent), deliver().now().date()
    found = table(inputs.read(path), path.name, "consequences", CONSEQUENCES, {
        "rollout": A_NAME, "complete": A_TABLE, "consequence": (tables, "[[consequence]] tables")}, ("consequence",))
    said = table(found["complete"], f"{path.name}, complete", None, None, SAID)
    if found["rollout"] != rollout.fields["id"]:
        raise BadInput(f"{path.name} is about rollout {found['rollout']}")
    wrong, rows = [], []
    if not since <= said["on"] <= today:
        wrong.append(f"the statement that the list of consequences is complete is of {said['on']}; it must be of the "
                     f"last step's day, {since}, or later, and not of a day to come")
    for number, item in enumerate(found.get("consequence", []), 1):
        here = f"{path.name}, consequence {number}"
        table(item, here, None, None, {"id": A_NAME, "what": A_TEXT, "owner": A_TEXT, "ledger": A_TEXT,
                                       "question": A_TEXT, "repair": A_TABLE}, ("repair",))
        if item["id"] in {r["id"] for r in rows}:
            raise BadInput(f"{path.name}: two consequences have the id {item['id']}")
        answer, learned, known = dated_answer(inputs, path.parent / item["ledger"], item["question"], here)
        then, now = answer["as_known"]["answer"], answer["now"]["answer"]
        row = {"id": item["id"], "what": item["what"], "owner": item["owner"], "effective": answer["asked"]["on"],
               "known_then": answer["as_known"]["known"], "answer_then": then, "known_now": answer["now"]["known"],
               "answer_now": now, "answer_now_since": known, "changed_by": learned, "repair": None}
        acted_on = answer["asked"].get("expect")
        if now not in SETTLED:
            row["state"] = "open"
            wrong.append(f"{item['id']}: the ledger gives no settled answer now ({now}); {item['owner']} decides")
        elif then != acted_on:
            row["state"] = "open"
            wrong.append(f"{item['id']}: by what was known on {row['known_then']} the ledger says {then}, and the "
                         f"question names {acted_on or 'nothing'} in expect as the answer that was acted on; "
                         f"{item['owner']} says which is right")
        elif then == now:
            row["state"] = "stands"
        else:
            problem = check_repair(inputs, path.parent, item.get("repair"), known, today, here)
            row["state"], row["repair"] = "open" if problem else "repaired", (
                None if problem else {**item["repair"], "on": str(item["repair"]["on"])})
            if problem:
                wrong.append(f"{item['id']}: the answer was {then} and is now {now}, and {problem}. "
                             f"{item['owner']} repairs it; no switch undoes it")
        rows.append(row)
    return rows, wrong


def dated_answer(inputs, path, question, here):
    """A ledger's two answers to one question, the entries recorded between the two, and the day from which the ledger
    gives the present one."""
    tool = sibling("ontology", "conclusions")
    data = inputs.read(path)
    try:
        book = tool.read_ledger(path, data)   # the very bytes that count as read
        built = tool.build(book)
        if built["last"] > str(deliver().now().date()):
            raise BadInput(f"{here}: the ledger holds something of {built['last']}, a day to come, so its last answer "
                           "is not today's")
        answers = {a["id"]: a for a in built["answers"]}
        if question in answers:
            asked, now, since = answers[question]["asked"], answers[question]["now"]["answer"], None
            days = {x["recorded"] for t in DATED for x in book[t].values()}
            for day in sorted((d for d in days if d > asked["known"]), reverse=True):
                on_day = tool.build({**book, "question": {question: {**asked, "known": day}}})["answers"][0]["as_known"]
                if on_day["answer"] != now:
                    break
                since = day
    except tool.Invalid as exc:
        raise BadInput(f"{here}: the ledger: {exc}") from None
    if question not in answers:
        raise BadInput(f"{here}: the ledger has no question {question}")
    answer = answers[question]
    learned = [{"id": i, "effective": x.get("from"), "recorded": x["recorded"]}
               for t in DATED for i, x in book[t].items()
               if x["recorded"] > answer["as_known"]["known"]]
    return answer, learned, since


def check_repair(inputs, home, repair, known, today, here):
    """Why a repair does not count, or None. known is the day from which the ledger gives the present answer."""
    if repair is None:
        return "no repair is on record"
    table(repair, f"{here}, repair", None, None, A_REPAIR)
    if not known <= str(repair["on"]) <= str(today):
        return f"the repair is dated {repair['on']}, and the new answer is on record since {known}"
    try:
        same = inputs.digest(home / repair["evidence"]) == repair["sha256"]
    except BadInput as exc:
        return str(exc)
    return None if same else f"{repair['evidence']} is not the evidence that the record names"


# ---- commands ----------------------------------------------------------------------------

def cmd_plan(args):
    rollout = Rollout(args.rollout)
    _, parts, rows, wrong = make_plan(rollout)
    for name in SIDES:
        print(f"{name}: {', '.join(parts[name]['release']['graphs'])} in slot {parts[name]['slot']}")
    for r in rows:
        print(f"{'same' if r['same'] else 'CHANGES'} {r['question']}: {r['before']} -> {r['after']}"
              + (f" ({r['reason']})" if r["reason"] else ""))
    for copy in rollout.copies:
        files = ", ".join(i["at"] for i in copy["files"])
        print(f"copy {copy['id']} ({copy['kind']}): {copy['holder']} refreshes {files}")
    if wrong:
        print("\n".join(f"OPEN {w}" for w in wrong))
        print("NOT READY: nobody can approve this rollout yet")
        return 1
    print(f"READY for the approval of {rollout.fields['approver']}, with this digest:\n{digest(parts)}")
    return 0


def check_approval(rollout, path, wanted, today):
    f = table(Inputs(Path(path).parent).read(path), Path(path).name, "approval", APPROVAL, {
        "rollout": A_NAME, "digest": A_TEXT, "who": A_TEXT, "by": one_of("person"), **SAID, "until": A_DAY,
        "recorded_in": A_TEXT})
    if f["rollout"] != rollout.fields["id"]:
        return f, f"the approval is for rollout {f['rollout']}"
    if f["role"] != rollout.fields["approver"]:
        return f, f"the approval is of the {f['role']}, and the rollout asks for the {rollout.fields['approver']}"
    if not f["on"] <= today <= f["until"]:
        return f, f"the approval counts from {f['on']} to {f['until']}, and today is {today}"
    if f["digest"] != wanted:
        return f, "the approval is of other inputs: something changed after it. Run plan again and ask for another"
    return f, None


def switch(rollout, journal, name, part, delivery, args):
    """Load one side into its slot, unless the store is on that side already, and write in the journal how it ended."""
    tool = deliver()
    if look_store({name: part}, {name: delivery})[0]:
        journal.add("ended", side=name, accepted=True)
        print(f"the store is on the {name} side already; nothing was loaded")
        return 0
    print(f"loading the {name} side into slot {rollout.fields[name]['slot']}")
    try:
        accepted, _ = tool.cmd_load(argparse.Namespace(
            delivery=str(rollout.home / rollout.fields[name]["delivery"]), slot=rollout.fields[name]["slot"],
            clear=args.clear, apart=args.apart, report=None), delivery)
    except tool.rs.BadInput as exc:
        journal.add("ended", side=name, accepted=False, why=str(exc))
        print(f"REFUSED {exc}")
        return 1
    journal.add("ended", side=name, accepted=accepted)
    return 0 if accepted else 1


def cmd_move(args):
    rollout = Rollout(args.rollout)
    journal = Journal(rollout.journal)
    deliveries, parts, _, wrong = make_plan(rollout)
    if wrong:
        print("\n".join([*(f"OPEN {w}" for w in wrong), "REFUSED the plan is not ready; nothing was written"]))
        return 1
    today = deliver().now().date()
    approval, problem = check_approval(rollout, args.approval, digest(parts), today)
    if problem:
        print(f"REFUSED {problem}. Nothing was written")
        return 1
    if journal.last("back"):
        print("REFUSED this rollout was taken back; plan a new one. Nothing was written")
        return 1
    earlier = journal.last("move")
    if earlier and earlier["parts"]["before"] != parts["before"]:
        print("REFUSED this rollout has begun with another before side or another rollout file, and the way back must "
              "stay. Nothing was written")
        return 1
    if not earlier:
        units, why, _ = look_all(rollout, parts, deliveries)
        if where([u["on"] for u in units]) != "before":
            print("\n".join([*(f"OPEN {w}" for w in why),
                             "REFUSED the consumer is not whole on the before side, so there is no way back to it. "
                             "Nothing was written"]))
            return 1
    journal.add("move", rollout=rollout.fields["id"], digest=digest(parts), parts=parts, approval={
        k: str(v) for k, v in approval.items()})
    code = switch(rollout, journal, "after", parts["after"], deliveries["after"], args)
    print("now each holder refreshes the copies; the consumer stops until status says that it may use them"
          if not code else "the consumer stays on the before side")
    return code


def cmd_back(args):
    rollout = Rollout(args.rollout)
    journal = Journal(rollout.journal)
    move = journal.last("move")
    if not move:
        raise BadInput("this rollout moved nothing, so there is nothing to take back")
    delivery, part = rollout.side("before")
    if part != move["parts"]["before"]:
        changed = sorted(k for k in part if part[k] != move["parts"]["before"].get(k))
        print(f"REFUSED the before side is not the one that was approved ({', '.join(changed)} changed). Restore those "
              "files first. Nothing was written")
        return 1
    came_from = stand(rollout, journal)[3]
    journal.add("back", rollout=rollout.fields["id"], came_from=came_from)
    code = switch(rollout, journal, "before", part, delivery, args)
    if not code:
        print("now each holder puts the old copies back; the consumer stops until status says that it may use them")
    return code


def look_all(rollout, parts, deliveries, between=lambda: None, doubt=()):
    """The store and every copy with the sides each is on, why something is on none, and what between() gave. It looks
    at everything twice, so it notices whatever changed and stayed changed. What went there and back between the two
    looks stays unseen: a store and its copies have no common moment at which a program could read them all. doubt
    holds (copy, number of a side) for each file that does not show how that copy looks on that side. It says nothing
    for that side, and nothing about any other copy."""
    units, reasons = look_once(rollout, parts, deliveries)
    found = between()
    again, _ = look_once(rollout, parts, deliveries)
    for unit, later in zip(units, again):
        unit["could_be_on"] &= later["could_be_on"]   # a side that one look ruled out was not held all the time
        if unit["on"] != later["on"]:
            unit["on"] = 0
            reasons.append(f"{unit['unit']} changed while it was looked at; run it again")
    for name, side in doubt:
        for unit in (u for u in units if u["unit"] == name and u["kind"] != "store"):
            unit["on"], unit["could_be_on"] = unit["on"] & ~side, unit["could_be_on"] | side
    return units, reasons, found


def look_once(rollout, parts, deliveries):
    on, could, why = look_store(parts, deliveries) if parts else (0, 3, [])
    units, reasons = [{"unit": "store", "kind": "store", "holder": rollout.fields["operator"], "on": on,
                       "could_be_on": could}], list(why)
    for copy in rollout.copies:
        on, could, why = look_copy(copy, parts, rollout.home)
        units.append({"unit": copy["id"], "kind": copy["kind"], "holder": copy["holder"], "on": on,
                      "could_be_on": could})
        reasons += [f"copy {copy['id']}: {w}" for w in why]
    return units, reasons


def stand(rollout, journal, between=lambda: None):
    """(the parts that still are what was approved, the units, the reasons, where the consumer is, what between() gave)
    """
    move, parts, deliveries, reasons = journal.last("move"), {}, {}, []
    for name in SIDES:
        try:
            delivery, part = rollout.side(name)
        except BadInput as exc:
            reasons.append(f"the {name} side cannot be read: {exc}")
            continue
        if move and part != move["parts"][name]:
            reasons.append(f"the {name} side changed after its approval, so nothing counts as being on it")
        else:
            deliveries[name], parts[name] = delivery, part
    wrong = check_copies(rollout, parts)   # before the first move no approval vouches for these files yet
    reasons += [says for *_, says in wrong]
    units, why, found = look_all(rollout, parts, deliveries, between, [about for *about, _ in wrong])
    at = where([u["on"] for u in units])
    if Journal(rollout.journal).raw != journal.raw:
        why, at = [*why, "another run wrote to the journal meanwhile; run it again"], "unknown"
    return parts, units, reasons + why, at, found


def look_at(rollout, journal):
    """The whole status report."""
    now, move, back = deliver().now(), journal.last("move"), journal.last("back")
    asked = "" if not move else "before" if back else "after"
    since = datetime.fromisoformat((back or move)["at"]) if move else None

    def consequences():
        try:
            return *(read_consequences(rollout, since.date()) if move else ([], [])), None
        except (BadInput, OSError) as exc:   # what the store and the copies hold is known all the same
            return [], [], f"nobody can say what the answers led to: {exc}"

    parts, units, why, at, (rows, open_items, unread) = stand(rollout, journal, consequences)
    if unread:
        why, at = [*why, unread], "unknown"
    if journal.events and journal.events[-1]["event"] != "ended":
        last = journal.events[-1]
        why.append(f"the step \"{last['event']}\" of {last['at']} was interrupted; what counts is what is there now")
    result = verdict(at, asked, bool(open_items))
    late = since and result in ("under way", "repair open") and now - since > timedelta(
        hours=rollout.fields["finish_within_hours"])
    names, target = {0: "neither side", 1: "before", 2: "after", 3: "both sides"}, asked or "before"
    whole = {**(move["parts"] if move else {}), **parts}
    return {
        "report": STATUS, "rollout": rollout.fields["id"], "consumer": rollout.fields["consumer"],
        "environment": rollout.fields["environment"], "looked_at": now.isoformat(timespec="seconds"),
        "asked": asked or None, "at": at, "consumer_may": "use" if may_use(at, asked) else "stop", "verdict": result,
        "releases": {n: whole[n]["release"]["hash"] if n in whole else None for n in SIDES},
        "compared_with": {n: digest(parts[n]) if n in parts else None for n in SIDES},
        "uses": sorted({u for n in SIDES if n in whole for u in whole[n]["uses"]}),
        "went_over": any(e["event"] == "back" and e["came_from"] == "after" for e in journal.events),
        "units": [{**u, "on": names[u["on"]], "could_be_on": [
            n for number, n in enumerate(SIDES, 1) if u["could_be_on"] & number]} for u in units],
        "waits_for": [f"{u['holder']}: {u['unit']} is on {names[u['on']]}" for u in units
                      if not u["on"] & (SIDES.index(target) + 1)],
        "why": why, "consequences": rows, "open": open_items, "tell": rollout.fields["escalate_to"] if late else None,
        "events": [{k: v for k, v in e.items() if k != "parts"} for e in journal.events]}


def cmd_status(args):
    rollout = Rollout(args.rollout)
    report = look_at(rollout, Journal(rollout.journal))
    print(f"{report['verdict']}: the consumer {report['consumer']} is on {report['at']}")
    print(f"the consumer: {report['consumer_may']}")
    for label, items in (("waits for", report["waits_for"]), ("why", report["why"])):
        print("\n".join(f"  {label} {i}" for i in items), end="\n" if items else "")
    for c in report["consequences"]:
        print(f"consequence {c['id']}: {c['state']}. On {c['effective']}, as known on {c['known_then']}: "
              f"{c['answer_then']}; as known on {c['known_now']}: {c['answer_now']}")
        for x in c["changed_by"]:
            print(f"  {x['id']}: effective {x['effective'] or 'when recorded'}, recorded {x['recorded']}")
    print("\n".join(f"OPEN {i}" for i in report["open"]), end="\n" if report["open"] else "")
    if report["tell"]:
        print(f"TELL {report['tell']}: this has taken longer than {rollout.fields['finish_within_hours']} hours")
    if args.report:
        with open(args.report, "x", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(report, indent=2) + "\n")
    if report["verdict"] in ("not started", "moved", "restored"):
        return 0
    return 3 if report["consumer_may"] == "use" else 1


def main(argv=None):
    p = argparse.ArgumentParser(prog="rollout.py", description=__doc__.split("\n")[0])
    sub = p.add_subparsers(dest="command", required=True)
    for name in ("plan", "move", "back", "status"):
        s = sub.add_parser(name)
        s.add_argument("rollout")
        if name == "move":
            s.add_argument("--approval", required=True)
        if name in ("move", "back"):
            s.add_argument("--clear", action="store_true")
            s.add_argument("--apart", action="store_true")
        if name == "status":
            s.add_argument("--report")
    try:
        args = p.parse_args(argv)
    except SystemExit as exc:
        return 2 if exc.code else 0
    try:
        return {"plan": cmd_plan, "move": cmd_move, "back": cmd_back, "status": cmd_status}[args.command](args)
    except (BadInput, OSError) as exc:
        print(f"ERROR {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):   # the same bytes on every computer
        stream.reconfigure(encoding="utf-8", errors=stream.errors)
    sys.exit(main())
