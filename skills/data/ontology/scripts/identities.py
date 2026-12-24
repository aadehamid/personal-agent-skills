#!/usr/bin/env python3
"""Step 2: replay a ledger of identity events, say which identifier each record has now, and show how it came to be.
References/record-identity.md holds the rules; templates/identities.toml is a worked example.

    uv run --no-project --python=">=3.11" python identities.py --ledger IDENTITIES.toml --report NEW.json [--previous EARLIER.json]
    uv run --no-project --python=">=3.11" python identities.py --ledger IDENTITIES.toml --show ID

The ledger (ontology-identities/1) has an id and these tables:
  [[kind]]    a kind of thing. names = "terms" (vocabulary terms) or "records" (individuals that source records
              describe), authority (who issues the identifying key), scope (where the key is unique), valid (how long it
              holds) and review_when. For records also reissued (true when a key can pass to someone else) and
              apart_by (the names of keys that show two things: two people have two birth dates).
  [[rule]]    a rule approved in advance that may link records: id, version, kind, keys (all must agree), approved_by,
              date, decision, and [[rule.example]] tables, each two records and same = true or false.
  [[record]]  a source record, kept as it is: id, kind, source, label and [[record.key]] tables with name, issuer,
              value and, where known, from and until (its first and last day).
  [[event]]   what was decided, oldest first. Events are only added. Each has do, date, by and why:
    name      thing (a new identifier), kind, label and, for a kind of records, the one record it stands for
    rename    thing, label. The identifier stays
    role      thing, role, context, from and, once it ended, until. A role is never part of an identity
    propose   things (two that may be one), and optionally score and method. It waits for a person
    apart     things (two that are not one), decision
    merge     thing, into, impact (a list: what each affected consumer must do, [] when nobody is), and rule
              ("id@version") or decision; optionally score. The first identifier is retired and leads to the second;
              nothing is deleted
    split     thing, impact, decision and into: two or more tables, each a new thing, its label and its records
    correct   record, source and key tables: the keys the record has from now on, and where that was read
    policy    kind, decision and every field of that [[kind]] except id and names: its policy from now on
    undo      event (the number of an earlier event, except a name or an undo; to bring an event back, record it again)

Each event is judged on the records and policies as they stood then, so a later event never changes what an earlier one
did. The tables stay as first written: a correction or a new policy is an event. When it leaves an earlier merge
without support, the merge is listed for review.

A merge is held, not applied, when nothing decided it (a score or an equal name decides nothing), when the result would
hold two values of a key in apart_by, or when its rule does not settle it: the rule links an example that is not the
same, gets no example of each sort right or was approved after the event, its keys do not all agree at one time, another
thing fits too, an example of the rule keeps two of the joined records apart, a consumer is affected, or the pair waits
for a person. An event that breaks the ledger is refused: an
identifier used before, a retired one used as if it were live, two kinds, a rule for terms, a merge of two things that
are recorded as apart.

An undo gives what the ledger would say without that event. When a later event rests on it, that one must be undone
first. Identifiers from an undone split stay used up.

This tool says nothing about whether two vocabulary terms mean the same: record that as a mapping (check_sssom.py),
which joins no records.

--previous names an earlier report of this tool. The ledger is refused when an event, record, kind or rule of that
report is changed or gone. It cannot tell whether the person named in an event had the authority to decide, or whether
what a record says is true.

The report and --show repeat names from the ledger: keep them where the ledger may be read. An error names a table by
its place, never a value.

Exit codes: 0 the ledger is sound and nothing waits; 1 it is sound and something waits for a person (to_review);
2 invalid input or an existing report: nothing is written.
"""
import argparse
import datetime
import hashlib
import json
import os
import re
import sys
import tomllib
import unicodedata

LEDGER, REPORT = "ontology-identities/1", "ontology-identities-report/1"
ID = re.compile(r"[^\s\x00-\x20\x7f-\xa0]{1,300}")
COMMON = ("do", "date", "by", "why")
POLICY, RECORDS_ONLY = ("authority", "scope", "valid", "review_when"), ("reissued", "apart_by")
EVENTS = {"name": (("thing", "kind", "label"), ("record",)), "rename": (("thing", "label"), ()),
          "role": (("thing", "role", "context", "from"), ("until",)),
          "propose": (("things",), ("score", "method")), "apart": (("things", "decision"), ()),
          "merge": (("thing", "into", "impact"), ("rule", "decision", "score", "method")),
          "split": (("thing", "impact", "decision", "into"), ()),
          "correct": (("record", "source", "key"), ()),
          "policy": (("kind", "decision", *POLICY), RECORDS_ONLY),
          "undo": (("event",), ())}


class Invalid(Exception):
    """The input is refused; the message names a place, never a value."""


# The rule for a link.

def may_link(decided, tested, agree, conflict, unique, affects, waits):
    """Whether two things may become one. decided: a person decided it; tested: an approved rule passed its own
    examples; agree: its keys agree at one time; conflict: a key that tells things apart differs; unique: nothing else
    fits; affects: a consumer must do something; waits: the pair is waiting for a person."""
    if conflict:
        return False
    return decided or (tested and agree and unique and not affects and not waits)


# Reading the ledger.

def fields(table, where, required, optional=()):
    if not isinstance(table, dict):
        raise Invalid(f"{where} is not a table")
    for name in required:
        if name not in table:
            raise Invalid(f"{where} has no {name}")
    if set(table) - set(required) - set(optional):
        raise Invalid(f"{where} has a field that this ledger does not know")


def text(value, where):
    if not isinstance(value, str) or not value.strip() or value != value.strip():
        raise Invalid(f"{where} must be text, with no space around it")
    if any(unicodedata.category(c) in ("Cc", "Cs") for c in value):
        raise Invalid(f"{where} has a control character")
    return value


def ident(value, where):
    if not isinstance(value, str) or not ID.fullmatch(value):
        raise Invalid(f"{where} must be an identifier without spaces")
    return value


def day(value, where):
    if type(value) is str:
        try:
            value = datetime.date.fromisoformat(value)
        except ValueError:
            value = None
    if type(value) is not datetime.date:
        raise Invalid(f"{where} must be a date, such as 2026-12-22")
    return value.isoformat()


def period(table, where):
    out = {k: day(table[k], f"{where} {k}") for k in ("from", "until") if k in table}
    if out.get("from", "") > out.get("until", "9999-12-31"):
        raise Invalid(f"{where} ends before it starts")
    return out


def rows(data, key, where, least=0):
    out = data.get(key, [])
    if not isinstance(out, list) or len(out) < least or not all(isinstance(t, dict) for t in out):
        raise Invalid(f"{where} must be tables" + (f", at least {least}" if least else ""))
    return out


def read_file(path, what):
    """Its bytes. There is no limit on size: a ledger only grows, and a limit would one day stop it for good."""
    try:
        if not os.path.isfile(path):
            raise Invalid(f"the {what} is not a file")
        with open(path, "rb") as f:
            return f.read()
    except (OSError, ValueError) as exc:
        raise Invalid(f"cannot read the {what} ({type(exc).__name__})") from None


def read_ledger(path):
    try:
        data = tomllib.loads(read_file(path, "ledger").decode("utf-8"))
    except (ValueError, RecursionError):
        raise Invalid("the ledger is not UTF-8 TOML") from None
    fields(data, "the ledger", ("identities", "id", "kind", "event"), ("rule", "record"))
    if data["identities"] != LEDGER:
        raise Invalid(f"the ledger must say identities = \"{LEDGER}\"")
    book = {"id": text(data["id"], "the ledger's id"), "kinds": {}, "rules": {}, "records": {}, "events": []}
    for n, t in enumerate(rows(data, "kind", "kind", 1), 1):
        read_kind(book, t, f"kind table {n}")
    for n, t in enumerate(rows(data, "record", "record"), 1):
        read_record(book, t, f"record table {n}")
    for n, t in enumerate(rows(data, "rule", "rule"), 1):
        read_rule(book, t, f"rule table {n}")
    for n, t in enumerate(rows(data, "event", "event", 1), 1):
        event = read_event(book, t, f"event {n}")
        if book["events"] and event["date"] < book["events"][-1]["date"]:
            raise Invalid(f"event {n} is dated before the event in front of it; events are only added at the end")
        book["events"].append(event)
    return book


def read_kind(book, t, w):
    fields(t, w, ("id", "names", *POLICY), RECORDS_ONLY)
    if t["names"] not in ("terms", "records"):
        raise Invalid(f"{w} names must be \"terms\" or \"records\"")
    kid = ident(t["id"], f"{w} id")
    if kid in book["kinds"]:
        raise Invalid(f"{w} has an id that is already used")
    book["kinds"][kid] = {"names": t["names"], **read_policy(t, t["names"], w)}


def read_policy(t, named, w):
    out = {k: text(t[k], f"{w} {k}") for k in POLICY}
    if any((k in t) != (named == "records") for k in RECORDS_ONLY):
        raise Invalid(f"{w} needs {' and '.join(RECORDS_ONLY)} for a kind of records, and neither for a kind of terms")
    if named == "records":
        if type(t["reissued"]) is not bool:
            raise Invalid(f"{w} reissued must be true or false")
        out.update(reissued=t["reissued"], apart_by=names(t["apart_by"], f"{w} apart_by"))
    return out


def names(value, where, least=0):
    if not isinstance(value, list) or len(value) < least:
        raise Invalid(f"{where} must be a list of names")
    out = [ident(v, where) for v in value]
    if len(set(out)) != len(out):
        raise Invalid(f"{where} has a name twice")
    return out


def read_record(book, t, w):
    fields(t, w, ("id", "kind", "source", "label"), ("key",))
    rid = ident(t["id"], f"{w} id")
    if rid in book["records"]:
        raise Invalid(f"{w} has an id that is already used")
    if records_kind(book, t["kind"], w) is None:
        raise Invalid(f"{w} is of a kind that names terms, not records")
    book["records"][rid] = {"kind": t["kind"], "source": text(t["source"], f"{w} source"),
                            "label": text(t["label"], f"{w} label"), "keys": read_keys(t, w)}


def read_keys(t, w):
    keys = []
    for k, key in enumerate(rows(t, "key", f"{w} key"), 1):
        at = f"{w} key {k}"
        fields(key, at, ("name", "issuer", "value"), ("from", "until"))
        keys.append({"name": ident(key["name"], f"{at} name"), "issuer": text(key["issuer"], f"{at} issuer"),
                     "value": text(key["value"], f"{at} value"), **period(key, at)})
    return keys


def records_kind(book, kind, w):
    """The kind, when it names records; None when it names terms."""
    if not isinstance(kind, str) or kind not in book["kinds"]:
        raise Invalid(f"{w} names a kind that has no table")
    return book["kinds"][kind] if book["kinds"][kind]["names"] == "records" else None


def read_rule(book, t, w):
    fields(t, w, ("id", "version", "kind", "keys", "approved_by", "date", "decision"), ("example",))
    name = f"{ident(t['id'], f'{w} id')}@{ident(t['version'], f'{w} version')}"
    if name in book["rules"]:
        raise Invalid(f"{w} has an id and version that are already used")
    if records_kind(book, t["kind"], w) is None:
        raise Invalid(f"{w} is for terms; no rule may merge terms")
    examples = []
    for k, x in enumerate(rows(t, "example", f"{w} example"), 1):
        at = f"{w} example {k}"
        fields(x, at, ("records", "same"))
        pair = names(x["records"], f"{at} records")
        if len(pair) != 2 or any(book["records"].get(r, {}).get("kind") != t["kind"] for r in pair):
            raise Invalid(f"{at} must name two records of the rule's kind")
        if type(x["same"]) is not bool:
            raise Invalid(f"{at} same must be true or false")
        examples.append({"records": pair, "same": x["same"]})
    book["rules"][name] = {"kind": t["kind"], "keys": names(t["keys"], f"{w} keys", 1), "examples": examples,
                           "approved_by": text(t["approved_by"], f"{w} approved_by"),
                           "date": day(t["date"], f"{w} date"), "decision": text(t["decision"], f"{w} decision")}


def read_event(book, t, w):
    do = t.get("do")
    if not isinstance(do, str) or do not in EVENTS:
        raise Invalid(f"{w} do must be one of {', '.join(EVENTS)}; that two terms mean the same is a mapping, not an "
                      "identity event")
    required, optional = EVENTS[do]
    fields(t, w, COMMON + required, optional)
    out = {"do": do, "date": day(t["date"], f"{w} date"), "by": text(t["by"], f"{w} by"),
           "why": text(t["why"], f"{w} why")}
    for k in ("label", "role", "context", "decision", "method", "source"):
        if k in t:
            out[k] = text(t[k], f"{w} {k}")
    for k in ("thing", "kind", "record", "rule"):
        if k in t:
            out[k] = ident(t[k], f"{w} {k}")
    if do == "role":
        out.update(period(t, w))
    if do == "correct":
        if out["record"] not in book["records"]:
            raise Invalid(f"{w} names a record that has no table")
        out["key"] = read_keys(t, w)
    if do == "policy":
        records_kind(book, t["kind"], w)
        out.update(read_policy(t, book["kinds"][t["kind"]]["names"], w))
    if "score" in t:
        if type(t["score"]) not in (int, float) or not 0 <= t["score"] <= 1:
            raise Invalid(f"{w} score must be a number from 0 to 1")
        out["score"] = t["score"]
    if "impact" in t:
        if not isinstance(t["impact"], list):
            raise Invalid(f"{w} impact must be a list: what each affected consumer must do, or []")
        out["impact"] = [text(i, f"{w} impact") for i in t["impact"]]
    if "things" in t:
        out["things"] = names(t["things"], f"{w} things")
        if len(out["things"]) != 2:
            raise Invalid(f"{w} things must be two identifiers")
    if do == "merge":
        out["into"] = ident(t["into"], f"{w} into")
        if "rule" in out and "decision" in out:
            raise Invalid(f"{w} gives a rule and a decision; say which one links the two")
        if "rule" in out and out["rule"] not in book["rules"]:
            raise Invalid(f"{w} names a rule and version that have no table")
    if do == "split":
        out["into"] = [read_part(p, f"{w} into {k}") for k, p in enumerate(rows(t, "into", f"{w} into", 2), 1)]
    if do == "undo":
        if type(t["event"]) is not int:
            raise Invalid(f"{w} event must be the number of an event")
        out["event"] = t["event"]
    return out


def read_part(p, w):
    fields(p, w, ("thing", "label"), ("records",))
    return {"thing": ident(p["thing"], f"{w} thing"), "label": text(p["label"], f"{w} label"),
            "records": names(p.get("records", []), f"{w} records")}


# What the ledger says after each event.

def role_of(e):
    return {k: e[k] for k in ("role", "context", "from", "until") if k in e}


class State:
    """The things as the applied events leave them. A merged thing keeps its own record and roles and points at the
    thing it went into, so leaving a merge out gives both back."""

    def __init__(self, book):
        self.book, self.things, self.apart = book, {}, {}
        self.proposed, self.held = {}, {}   # pairs that wait for an answer: proposals, and merges that were held
        self.joined = {}   # the records on both sides of each merge
        self.home, self.holders = {}, {}   # the thing each record was last given to; the records with each key value
        self.kinds, self.keys = dict(book["kinds"]), {}   # as they stand now
        for r, record in book["records"].items():
            self.set_keys(r, record["keys"])

    def set_keys(self, record, keys):
        self.keys[record] = keys
        for k in keys:
            self.holders.setdefault((k["name"], k["issuer"], k["value"]), {})[record] = True

    def now(self, thing):
        """The live identifiers that this one leads to: itself, the thing it went into, or the parts it was split in."""
        out, seen, todo = [], set(), [thing]
        while todo:
            x = todo.pop()
            if x not in seen:
                seen.add(x)
                t = self.things[x]
                onward = [t["into"]] if t["into"] else t["parts"]
                out += [] if onward else [x]
                todo += reversed(onward)
        return out

    def members(self, live):
        """The live thing and everything merged into it."""
        out = [live]
        for m in out:
            out += self.things[m]["took_in"]
        return out

    def records(self, live):
        return [r for m in self.members(live) for r in self.things[m]["records"]]

    def roles(self, live):
        return [r for m in self.members(live) for r in self.things[m]["roles"]]

    def live_of(self, record):
        """The live thing that holds a record which was given to one."""
        return self.now(self.home[record])[0]

    def live(self, thing, w):
        if thing not in self.things:
            raise Invalid(f"{w} uses an identifier that no event has named")
        if self.now(thing) != [thing]:
            raise Invalid(f"{w} uses a retired identifier; --show says where it leads")
        return self.things[thing]

    def pair(self, two, pairs):
        """The event that recorded this pair, or things now part of it."""
        a, b = two
        return next((n for n, (x, y) in pairs.items()
                     if a in self.now(x) and b in self.now(y) or a in self.now(y) and b in self.now(x)), None)

    def answer(self):
        """Forget the pairs that are one thing now, or whose parts were each joined or recorded as apart. A later split
        does not open them again."""
        for pairs in (self.proposed, self.held):
            for n, (a, b) in list(pairs.items()):
                if all(x == y or self.pair((x, y), self.apart) for x in self.now(a) for y in self.now(b)):
                    del pairs[n]

    def add(self, thing, kind, label, records):
        self.things[thing] = {"kind": kind, "labels": [label], "records": list(records), "roles": [], "into": None,
                              "took_in": [], "parts": []}
        self.home.update(dict.fromkeys(records, thing))

    def apply(self, n, e):
        """Let event n take effect, or say why it cannot."""
        w, do = f"event {n}", e["do"]
        if do == "name":
            self.add(e["thing"], e["kind"], e["label"], [e["record"]] if "record" in e else [])
            return
        if do == "correct":
            self.set_keys(e["record"], e["key"])
            return
        if do == "policy":
            self.kinds[e["kind"]] = {k: v for k, v in e.items() if k in POLICY + RECORDS_ONLY} | {
                "names": self.kinds[e["kind"]]["names"]}
            return
        two = [self.live(x, w) for x in ([e["thing"], e["into"]] if do == "merge" else e.get("things") or
                                         [e["thing"]])]
        if len({t["kind"] for t in two}) > 1:
            raise Invalid(f"{w} joins or compares two kinds of thing")
        if do == "rename":
            two[0]["labels"].append(e["label"])
        elif do == "role":
            if self.kinds[two[0]["kind"]]["names"] == "terms":
                raise Invalid(f"{w} gives a term a role; only things that records describe have roles")
            two[0]["roles"].append(role_of(e))
        elif do in ("propose", "apart"):
            if self.pair(e["things"], self.apart):
                raise Invalid(f"{w} is about two things that are already recorded as apart")
            (self.proposed if do == "propose" else self.apart)[n] = e["things"]
            self.answer()
        elif do == "merge":
            if e["thing"] == e["into"]:
                raise Invalid(f"{w} merges a thing into itself")
            if self.pair((e["thing"], e["into"]), self.apart):
                raise Invalid(f"{w} merges two things that are recorded as apart; undo that event first")
            self.joined[n] = [self.records(x) for x in (e["thing"], e["into"])]
            two[0]["into"] = e["into"]
            two[1]["took_in"].append(e["thing"])
            self.answer()
        elif do == "split":
            given = [r for p in e["into"] for r in p["records"]]
            if sorted(given) != sorted(self.records(e["thing"])):
                raise Invalid(f"{w} must give each record of the thing to exactly one part")
            if given and not all(p["records"] for p in e["into"]):
                raise Invalid(f"{w} has a part without a record")
            for p in e["into"]:
                self.add(p["thing"], two[0]["kind"], p["label"], p["records"])
            two[0]["parts"] = [p["thing"] for p in e["into"]]

    def fitting(self, rule, live):
        """The other live things that the rule could join to this one."""
        records, first = self.records(live), rule["keys"][0]
        near = {h for k in values(self, records, first) for h in self.holders[first, k["issuer"], k["value"]]
                if h in self.home and self.book["records"][h]["kind"] == rule["kind"]
                and agreeing(self, rule, [h], records)}
        return {x for x in {self.live_of(h) for h in near} - {live}
                if not self.pair((x, live), self.apart) and not kept_apart([rule], records + self.records(x))
                and not differing(self, records + self.records(x), rule["kind"])}

    def why_not(self, n, e):
        """Why a merge is held: a list of reasons, empty when it may take effect."""
        a, b = self.records(e["thing"]), self.records(e["into"])
        differs = differing(self, a + b, self.things[e["into"]]["kind"])
        rule = self.book["rules"].get(e.get("rule"))
        if rule and rule["kind"] != self.things[e["into"]]["kind"]:
            raise Invalid(f"event {n} uses a rule for another kind")
        problem = rule and ("the rule was approved after this event" if rule["date"] > e["date"] else
                            untested(self, rule) or kept_apart([rule], a + b) and
                            "an example of the rule keeps two of these records apart")
        agree = bool(rule) and agreeing(self, rule, a, b)
        both = {e["thing"], e["into"]}
        others = set().union(*(self.fitting(rule, x) for x in both)) - both if rule else ()
        waits = self.pair((e["thing"], e["into"]), self.proposed)
        if may_link("decision" in e, bool(rule) and not problem, agree, bool(differs), not others, bool(e["impact"]),
                    bool(waits)):
            return []
        out = [f"the key {k} differs" for k in differs]
        if rule:
            out += [problem] if problem else []
            out += [] if agree else ["the rule's keys do not agree at one time"]
            out += [f"{x} fits the rule too" for x in self.things if x in others]
            out += ["a consumer is affected, so a person must decide"] if e["impact"] else []
            out += [f"event {waits} leaves this pair to a person"] if waits else []
        elif "decision" not in e:
            out.append("no approved rule and no decision links the two; a score or an equal name does not")
        return out


def values(state, records, name):
    return [k for r in records for k in state.keys[r] if k["name"] == name]


def differing(state, records, kind):
    """The keys in apart_by that have two values among these records."""
    return [name for name in state.kinds[kind].get("apart_by", [])
            if len({k["value"] for k in values(state, records, name)}) > 1]


def agreeing(state, rule, a, b):
    """Whether one record on each side has every key of the rule with the same issuer and value. All of them must
    be valid on one day. Without a first day, a key that can pass to something else is not known to be valid."""
    reissued = state.kinds[rule["kind"]]["reissued"]

    def held(record, name, on):
        return {(k["issuer"], k["value"]) for k in values(state, [record], name)
                if ("from" in k or not reissued) and k.get("from", "") <= on <= k.get("until", "9999-12-31")}

    def match(r, s):
        days = {k.get("from", "") for x in (r, s) for k in state.keys[x]}
        return any(all(held(r, name, on) & held(s, name, on) for name in rule["keys"]) for on in days)

    return any(match(r, s) for r in a for s in b)


def kept_apart(rules, records):
    """Whether an example of these rules says that two of these records are not the same."""
    held = set(records)
    return any(not x["same"] and held.issuperset(x["records"]) for rule in rules for x in rule["examples"])


def tries(state, rule):
    """Each example of a rule with what the rule would do."""
    for x in rule["examples"]:
        yield x["same"], agreeing(state, rule, *([r] for r in x["records"])) and not differing(
            state, x["records"], rule["kind"])


def untested(state, rule):
    """Why the rule may not link anything, or None."""
    seen = list(tries(state, rule))
    if any(links and not same for same, links in seen):
        return "the rule links two records that its own example keeps apart"
    if {(True, True), (False, False)} - set(seen):
        return "the rule has no example of each sort, same and not the same, that it gets right"
    return None


# Replaying.

def replay(book):
    """The state after every event, and each event's outcome: applied, held or undone, with the reasons."""
    events, used, held, out = book["events"], set(), {}, []
    state = State(book)
    for n, e in enumerate(events, 1):
        w = f"event {n}"
        new = [e["thing"]] if e["do"] == "name" else [p["thing"] for p in e["into"]] if e["do"] == "split" else []
        for thing in new:
            if thing in book["records"] or plain(thing) in used:
                raise Invalid(f"{w} takes an identifier that is or was in use, or differs from one only in case")
            used.add(plain(thing))
        if e["do"] == "name":
            check_name(book, state, e, w)
        if e["do"] == "undo":
            check_undo(events, n, e, undone(events[:n - 1]))
            state = without(book, events, n, undone(events[:n]), held)
            continue
        if e["do"] == "merge":
            for thing in (e["thing"], e["into"]):
                state.live(thing, w)
            why = [] if e["thing"] == e["into"] else state.why_not(n, e)
            state.apply(n, e)   # an event that breaks the ledger is refused, held or not
            if why:
                held[n] = why
                state = without(book, events, n, undone(events[:n]), held)
            continue
        state.apply(n, e)
    gone = undone(events)
    for n in range(1, len(events) + 1):
        out.append({"outcome": "undone" if n in gone else "held" if n in held else "applied",
                    **({"undone_by": gone[n]} if n in gone else {}), **({"reasons": held[n]} if n in held else {})})
    return state, out


def plain(thing):
    return unicodedata.normalize("NFKC", thing).casefold()


def check_name(book, state, e, w):
    if e["kind"] not in book["kinds"]:
        raise Invalid(f"{w} names a kind that has no table")
    if (book["kinds"][e["kind"]]["names"] == "records") != ("record" in e):
        raise Invalid(f"{w} must name one record for a kind of records, and none for a kind of terms")
    if "record" in e:
        if book["records"].get(e["record"], {}).get("kind") != e["kind"]:
            raise Invalid(f"{w} must name a record of its kind")
        if any(e["record"] in t["records"] for t in state.things.values()):
            raise Invalid(f"{w} names a record that already has an identifier")


def undone(events):
    """The events that a later event undoes, each with the number of that event."""
    return {e["event"]: n for n, e in enumerate(events, 1) if e["do"] == "undo"}


def check_undo(events, n, e, gone):
    target = e["event"]
    if not 1 <= target < n:
        raise Invalid(f"event {n} must undo an earlier event")
    if events[target - 1]["do"] == "name":
        raise Invalid(f"event {n} undoes a name; an identifier once given stays, so retire it with a merge or a split")
    if events[target - 1]["do"] == "undo":
        raise Invalid(f"event {n} undoes an undo; to bring an event back, record it again")
    if target in gone:
        raise Invalid(f"event {n} undoes an event that event {gone[target]} already undid")


def without(book, events, n, gone, held):
    """The state after the first n events when the undone ones never took effect. A held merge stays held: an undo
    never links anything new."""
    state = State(book)
    for m, e in enumerate(events[:n], 1):
        if m in gone or e["do"] == "undo":
            continue
        try:
            for thing in (e["thing"], e["into"]) if e["do"] == "merge" else ():
                state.live(thing, "")
            if m in held:
                state.held[m] = (e["thing"], e["into"])
                continue
            if e["do"] == "merge" and state.why_not(m, e):   # what it rested on is gone
                raise Invalid("")
            state.apply(m, e)
        except Invalid:
            raise Invalid(f"event {n} cannot take effect: event {m} rests on what it undoes; undo event {m} "
                          "first") from None
    return state


# The report.

def touches(e):
    """The identifiers and records that an event names."""
    out = [e[k] for k in ("thing", "record") if k in e] + e.get("things", [])
    if e["do"] == "merge":
        out.append(e["into"])
    if e["do"] == "split":
        out += [x for p in e["into"] for x in (p["thing"], *p["records"])]
    return out


def mentions(book):
    """The numbers of the events that name each identifier or record, and of the undo events of each event."""
    named, undos = {}, {}
    for n, e in enumerate(book["events"], 1):
        for x in dict.fromkeys(touches(e)):
            named.setdefault(x, []).append(n)
        if e["do"] == "undo":
            undos.setdefault(e["event"], []).append(n)
    return named, undos


def history(state, name, outcomes):
    """The numbers of the events about an identifier or a record, and about all that went into what it is now. An undo
    belongs to what it undoes, and what was recorded while an undone merge held belongs to the merge. A part of an
    undone split has a history too."""
    named, undos = mentions(state.book)
    if name in state.things:
        todo = [name, *state.now(name)]
    elif name in state.book["records"]:
        given = [state.book["events"][n - 1] for n in named.get(name, [])]   # also to a part of an undone split
        todo = [x["thing"] for e in given for x in [e, *(e["into"] if e["do"] == "split" else [])]
                if name == x.get("record") and "thing" in x or name in x.get("records", [])]
        todo += [state.live_of(name)] if todo else []
    else:
        todo = [name]
    about = set()
    while todo:   # all that went into it
        t = todo.pop()
        if t not in about:
            about.add(t)
            todo += state.things[t]["took_in"] if t in state.things else []
            todo += [e["thing"] for e in (state.book["events"][n - 1] for n in named.get(t, [])) if e["do"] == "split"]
    found = [n for t in about | {name} for n in named.get(t, [])]
    held = {r for t in about if t in state.things for r in state.things[t]["records"]}
    found += [n for r in held for n in named.get(r, []) if state.book["events"][n - 1]["do"] == "correct"]
    kinds = {state.things[t]["kind"] for t in about if t in state.things}
    found += [n for n, e in enumerate(state.book["events"], 1) if e["do"] == "policy" and e["kind"] in kinds]
    out, meanwhile = set(), after_undo(state.book, outcomes)
    while found:
        n = found.pop()
        if n not in out:
            out.add(n)
            found += undos.get(n, []) + meanwhile.get(n, [])
    return sorted(out)


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=True, sort_keys=True).encode("ascii")).hexdigest()


def build(book, earlier=None):
    state, outcomes = replay(book)
    review = []
    for n, (e, o) in enumerate(zip(book["events"], outcomes), 1):
        if n in state.held:
            review.append(f"event {n} is held, so {e['thing']} and {e['into']} stay two things: "
                          + "; ".join(o["reasons"]))
    review += [f"event {n} proposes that {a} and {b} are one; a person must decide"
               for n, (a, b) in state.proposed.items()]
    things = []
    for thing, t in state.things.items():
        now = state.now(thing)
        entry = {"id": thing, "kind": t["kind"], "label": t["labels"][-1], "former_labels": t["labels"][:-1],
                 "state": "live" if now == [thing] else "merged" if t["into"] else "split", "now": now}
        if entry["state"] == "live":
            entry.update(records=state.records(thing), roles=state.roles(thing), was=state.members(thing)[1:])
        things.append(entry)
    same = {}
    for t in things:
        if t["state"] == "live":
            same.setdefault((t["kind"], plain(t["label"])), []).append(t["id"])
    for ids in same.values():
        open_pairs = [(a, b) for k, a in enumerate(ids) for b in ids[k + 1:] if not state.pair((a, b), state.apart)]
        if open_pairs:
            review.append(f"{', '.join(ids)} share a label; they stay separate things until a person has compared them")
    for n, roles in roles_to_place(book, state, outcomes).items():
        review.append(f"{book['events'][n - 1]['thing']} had roles before event {n} split it; record each one again on "
                      "the part it belongs to: " + ", ".join(f"{r['role']} in {r['context']}" for r in roles))
    for n, meanwhile in after_undo(book, outcomes).items():
        a, b = book["events"][n - 1]["thing"], book["events"][n - 1]["into"]
        review.append(f"event {outcomes[n - 1]['undone_by']} undid the merge of {a} into {b}; check whether what was "
                      f"recorded in between belongs to {a}: events {', '.join(map(str, meanwhile))}")
    review += unsupported(book, state, outcomes)
    named = {r for t in state.things.values() for r in t["records"]}
    review += [f"record {r} has no identifier yet" for r in book["records"] if r not in named]
    rules = []
    for name, rule in book["rules"].items():
        seen = list(tries(state, rule))
        false, missed = sum(k and not s for s, k in seen), sum(s and not k for s, k in seen)
        rules.append({"rule": name, "examples": len(seen), "false_matches": false, "missed_matches": missed})
        why = untested(state, rule)
        if why or missed:
            review.append(f"{name}: " + (why or f"it misses {missed} of its examples that are the same"))
    report = {"identities": REPORT, "ledger": book["id"], "things": things, "rules": rules,
              "events": [{**e, **o, "sha256": digest(e)} for e, o in zip(book["events"], outcomes)],
              "tables": {k: {i: digest(v) for i, v in book[f"{k}s"].items()} for k in ("record", "kind", "rule")}}
    if earlier:
        since(earlier, report)
    return {**report, "to_review": review}


def roles_to_place(book, state, outcomes):
    """For each split, the roles that the thing had then and that still wait for the part they belong to. A role that
    is recorded again on what a part became answers for one of them, the latest split first."""
    lines, waiting = {}, {}   # by split: what its parts are or became, and the roles that wait
    for n, (e, o) in enumerate(zip(book["events"], outcomes), 1):
        if o["outcome"] != "applied":
            continue
        for k in reversed(lines):
            if e.get("thing") not in lines[k]:
                continue
            if e["do"] == "merge":
                lines[k].add(e["into"])
            elif e["do"] == "split":
                lines[k] |= {p["thing"] for p in e["into"]}
            elif e["do"] == "role" and role_of(e) in waiting[k]:
                waiting[k].remove(role_of(e))
                break
        if e["do"] == "split":
            lines[n], waiting[n] = {p["thing"] for p in e["into"]}, list(state.roles(e["thing"]))
    return {n: roles for n, roles in waiting.items() if roles}


def unsupported(book, state, outcomes):
    """What still stands, although a later correction or policy took away what it rested on."""
    out = []
    for thing, t in state.things.items():
        differs = differing(state, state.records(thing), t["kind"]) if state.now(thing) == [thing] else []
        out += [f"{thing} holds records in which the key {k} differs; correct a record, split it or undo a merge"
                for k in differs]
    for n, (e, o) in enumerate(zip(book["events"], outcomes), 1):
        if e["do"] != "merge" or "rule" not in e or o["outcome"] != "applied":
            continue
        rule, (a, b) = book["rules"][e["rule"]], state.joined[n]
        together = {state.live_of(r) for r in a} & {state.live_of(r) for r in b}
        if together:
            why = [untested(state, rule)] + ([] if agreeing(state, rule, a, b) else
                                             ["the rule's keys do not agree at one time"])
            fits = set().union(*(state.fitting(rule, x) for x in together)) - together
            why += [f"{x} fits the rule too" for x in state.things if x in fits]
            parts = {}
            for r in a + b:
                parts.setdefault(state.live_of(r), []).append(r)
            why += ["an approved example keeps two of these records apart"] if any(
                kept_apart(book["rules"].values(), part) for part in parts.values()) else []
            if any(why):
                out.append(f"event {n} made {e['thing']} and {e['into']} one by a rule that no longer supports it: "
                           + "; ".join(filter(None, why)))
    return out


def after_undo(book, outcomes):
    """For each undone merge: what was recorded while it held, on the thing that held the merged one then. It may
    belong to the merged one."""
    out = {}
    for n, (e, o) in enumerate(zip(book["events"], outcomes), 1):
        if e["do"] != "merge" or o["outcome"] != "undone" or "reasons" in o:
            continue
        moves, meanwhile = {}, []   # where the thing went on to, by the events that still counted then
        for m in range(n + 1, o["undone_by"]):
            f = book["events"][m - 1]
            if f["do"] == "undo":
                moves.pop(f["event"], None)
            if f["do"] == "undo" or "reasons" in outcomes[m - 1]:
                continue
            holders = {e["into"]}
            for thing, onward in moves.values():
                holders |= onward if thing in holders else set()
            if holders & set(touches(f)):
                meanwhile += [m] if outcomes[m - 1]["outcome"] == "applied" else []
                if f["do"] in ("merge", "split"):
                    moves[m] = f["thing"], {f["into"]} if f["do"] == "merge" else {p["thing"] for p in f["into"]}
        if meanwhile:
            out[n] = meanwhile
    return out


def since(earlier, report):
    """Refuse a ledger that rewrites what an earlier report recorded."""
    old, new = [e["sha256"] for e in earlier["events"]], [e["sha256"] for e in report["events"]]
    if earlier["ledger"] != report["ledger"]:
        raise Invalid("the previous report is about another ledger")
    if new[:len(old)] != old:
        k = next((k for k, (a, b) in enumerate(zip(old, new), 1) if a != b), len(new) + 1)
        raise Invalid(f"event {k} of the previous report is changed or gone; events are only added, so undo it instead")
    for what, event in (("record", "a correct event"), ("kind", "a policy event"),
                        ("rule", "a rule with a new version")):
        if any(report["tables"][what].get(k) != v for k, v in earlier["tables"][what].items()):
            raise Invalid(f"a {what} of the previous report is changed or gone; add {event} instead")


def one_each(pairs):
    """An object of a report. A name given twice is no report of ours: json would keep the last and hide the first."""
    if len({k for k, _ in pairs}) != len(pairs):
        raise ValueError
    return dict(pairs)


def read_previous(path):
    try:
        data = json.loads(read_file(path, "previous report").decode("utf-8"), object_pairs_hook=one_each)
        seal = data.pop("digest")
        if data["identities"] != REPORT or seal != digest(data):
            raise ValueError
        if not data["events"] or not all(isinstance(e["sha256"], str) for e in data["events"]) or not all(
                isinstance(data["tables"][k], dict) for k in ("record", "kind", "rule")) or "ledger" not in data:
            raise ValueError
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        raise Invalid("the previous report is not one this tool wrote, or was edited") from None
    return data


def visible(line):
    return "".join(c if c.isprintable() else c.encode("unicode_escape").decode() for c in line)


def said(e):
    do = e["do"]
    return {"name": lambda: f"{e['thing']} is given to \"{e['label']}\"" + (f" (record {e['record']})" if "record" in e
                                                                             else ""),
            "rename": lambda: f"{e['thing']} is now called \"{e['label']}\"",
            "role": lambda: f"{e['thing']} is {e['role']} in {e['context']} from {e['from']}"
                            + (f" until {e['until']}" if "until" in e else ""),
            "propose": lambda: f"{' and '.join(e['things'])} may be one",
            "apart": lambda: f"{' and '.join(e['things'])} are not one",
            "merge": lambda: f"{e['thing']} goes into {e['into']}",
            "split": lambda: f"{e['thing']} becomes {', '.join(p['thing'] for p in e['into'])}",
            "correct": lambda: f"record {e['record']} has other keys, read in {e['source']}",
            "policy": lambda: f"{e['kind']} has a new policy",
            "undo": lambda: f"event {e['event']} is undone"}[do]()


def show(book, state, outcomes, name):
    events = history(state, name, outcomes)
    if not events:
        raise Invalid("no event is about the identifier or record given with --show")
    live = state.now(name) if name in state.things else [x for x in state.things if state.now(x) == [x]
                                                         and name in state.records(x)]
    lines = [f"{name}: now {', '.join(live) or 'not in use'}"]
    for x in live:
        t = state.things[x]
        lines.append(f"  {x}: \"{t['labels'][-1]}\"" + (f", records {', '.join(state.records(x))}" if state.records(x)
                                                       else ""))
    for n in events:
        e, o = book["events"][n - 1], outcomes[n - 1]
        basis = f"; rule {e['rule']}" if "rule" in e else f"; decision {e['decision']}" if "decision" in e else ""
        state_of = {"applied": "", "held": " [held: " + "; ".join(o.get("reasons", [])) + "]",
                    "undone": f" [undone by event {o.get('undone_by')}]"}[o["outcome"]]
        lines.append(f"  {n}. {e['date']} {said(e)}: {e['why']} ({e['by']}{basis}){state_of}")
    return lines


def write_new(path, data):
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        raise Invalid("the report path already exists; nothing is replaced") from None
    except OSError as exc:
        raise Invalid(f"cannot create the report ({type(exc).__name__})") from None
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
    except OSError as exc:
        try:
            os.unlink(path)   # this run made it
        except OSError:
            raise Invalid(f"cannot write the report in full ({type(exc).__name__}); remove the part written") from None
        raise Invalid(f"cannot write the report ({type(exc).__name__})") from None


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--ledger", required=True)
    parser.add_argument("--report")
    parser.add_argument("--previous")
    parser.add_argument("--show", metavar="ID")
    args = parser.parse_args(argv)
    for stream, errors in ((sys.stdout, "backslashreplace"), (sys.stderr, "backslashreplace")):   # the same bytes on every host
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors=errors)
    try:
        if bool(args.report) == bool(args.show) or args.show and args.previous:
            raise Invalid("give --report, with or without --previous, or --show")
        book = read_ledger(args.ledger)
        if args.show:
            state, outcomes = replay(book)
            lines, code = show(book, state, outcomes, args.show), 0
        else:
            report = build(book, read_previous(args.previous) if args.previous else None)
            data = json.dumps({**report, "digest": digest(report)}, ensure_ascii=False, indent=2) + "\n"
            write_new(args.report, data.encode("utf-8"))
            live = sum(t["state"] == "live" for t in report["things"])
            lines = [f"{report['ledger']}: {live} live identifiers, {len(report['things']) - live} retired"]
            lines += [f"to review: {line}" for line in report["to_review"]]
            code = 1 if report["to_review"] else 0
    except Invalid as exc:
        print(f"ERROR {exc}")
        return 2
    print("\n".join(visible(line) for line in lines))
    return code


if __name__ == "__main__":
    sys.exit(main())
