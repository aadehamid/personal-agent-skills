#!/usr/bin/env python3
"""Explain what a ledger of evidence supports on a date, as it was known on another date. Nothing here approves a
statement or a rule, and an answer is no ontology assertion.

    uv run --no-project --python=">=3.11" python conclusions.py --ledger LEDGER.toml --report NEW.json [--previous EARLIER.json]

LEDGER (ontology-conclusions/1, templates/conclusions.toml) holds these tables. Every id is used once.
  source        id, title, recorded; copy_of, when it repeats an earlier source and so adds no independent support
  predicate     id, meaning, from and to (the kinds at each end), one_way (whether the opposite direction rules it
                out), says (fact, obligation or cause), evidence (the origins that may support it), example, and
                counterexample, a pair that can never hold, such as the example turned round; no statement, rule or
                question may give it
  thing         id, kind
  statement     id, predicate, subject, object, origin (source statement, observed event, observed pattern or model
                suggestion), method, verdict (APPROVE, STAND or HOLD), source, where, from, recorded; until; holds,
                false when the source says that it is not so; context, a table of names and values. from may be
                "unknown", and the statement then supports nothing
  rule          id (NAME@VERSION), if (what must hold), then (what follows), source, where, approved_by, decision, from,
                recorded; until; context; overrides, the earlier rules it goes before; its exceptions as
                [[rule.exception]] tables (id, statement, if), or no_exceptions, who looked and where; drops, each
                exception of any earlier version that this one leaves out. In if and then, ?name stands for any thing.
                From the day it starts, a new version replaces the ones before it
  completeness  id, predicate, source, where, approved_by, from, recorded; until; subject; context: within these, the
                source would show it, so no evidence means no
  withdrawal    id (what is withdrawn: a source, statement, rule or completeness), recorded, by, why
  question      id, predicate, subject, object, on (the day asked about), known (the day of the knowledge used);
                context; expect, the answer agreed before
from, until and known include the day named.

Answers:
  supported     evidence or an approved rule supports it, and nothing that counts is against it
  contradicted  the same, against it
  absent        nothing for or against it, a completeness table covers it, and no statement that waits for a verdict or
                a start could change that. Where the tool can not be sure of the last, it says unknown
  unresolved    evidence or rules on both sides and no precedence, or a rule that waits: settling something unresolved
                could make it apply
  unknown       none of these. Missing evidence is never a no
Each question is answered twice: with what was known on the day it names, and with everything in the ledger. For each
answer the report gives needs, the sources without which it would be another answer, and its steps: what each source
says apart from what a rule infers, what settled each premise and each exception, the exceptions that nobody has ruled
out, what was not counted and why, and looks_at, the steps it leads to. The opposite direction of a one-way relation is
a step of its own. copies gives what each copied source of a step repeats; a reason (why) names the original itself.
When a rule fails on a ?name that the question does not fix, needs can name a source that no step shows.

A rule applies when every part of its if holds. It concludes nothing that its predicate rules out: the counterexample,
or a one-way relation of a thing to itself. A predicate is neither so nor not so of a kind of thing that it does not
name, and a part that asks for either does not hold. A rule's exception blocks it only with evidence that the exception
holds. An exception is open, and listed, when some part of it has no evidence either way. When its parts are only
unresolved, the rule waits. The tool looks at each part by itself. When two unresolved parts could never hold together,
the rule waits all the same, so the answer can be unresolved where a person sees that it is settled; it never claims
more for it.
Two rules that disagree leave the answer unresolved, unless one names the other in overrides. While a rule that goes
before another waits, the other one waits too. A rule never overrides evidence. The rules may not form a circle on
any day; use a reasoner for transitive and other recursive meaning.

--previous takes the report of an earlier run. It refuses a ledger in which an entry of that report was changed or
removed, its rules stand in another order, or a new entry is dated before the last day that report knew. So an answer
as known before that day stays the same. The report's digest shows an edit made by accident. Somebody who rewrites a
report can also give it a new digest, so keep earlier reports where a change is on record, such as version control.

The tool cannot tell whether a source is right, whether a passage says what a statement claims (trace_claim.py checks a
quotation), or whether an exception is missing that nobody wrote down. The report repeats the ledger's words: keep it
where the ledger may be read. An error names a table by its place, never a value.

Exit codes: 0 every answer is as expected and nothing waits; 1 something waits for a person (to_review); 2 invalid input
or an existing report: nothing is written.
"""
import argparse
import json
import re
import sys
import tomllib

from identities import Invalid, day, digest, fields, ident, names, one_each, read_file, rows, text, visible, write_new

LEDGER, REPORT = "ontology-conclusions/1", "ontology-conclusions-report/1"
TABLES = ("source", "predicate", "thing", "statement", "rule", "completeness", "withdrawal", "question")
ORIGINS = ("source statement", "observed event", "observed pattern", "model suggestion")
VERSIONED = re.compile(r"([^@]+)@([^@]+)")
SOLID = ("supported", "contradicted", "absent")
HELD, UNDATED = "it waits for a verdict", "the day it starts is not known"
IMPOSSIBLE = "gives a pair that its predicate rules out; check the rule"


# The rule for an answer.

def answer_of(for_it, against, waits_for, waits_against, complete, pending):
    """for_it, against: something that counts supports that side; waits_for, waits_against: a rule would, once
    something unresolved is settled; complete: no evidence means no; pending: a statement about it waits for a verdict
    or a date."""
    if for_it and against or waits_for and not for_it or waits_against and not against:
        return "unresolved"
    if for_it or against:
        return "supported" if for_it else "contradicted"
    return "absent" if complete and not pending else "unknown"


# Reading the ledger.

def read_ledger(path, content=None):
    """content is what the file holds, for a caller that has read it already."""
    try:
        data = tomllib.loads((read_file(path, "ledger") if content is None else content).decode("utf-8"))
    except (ValueError, RecursionError):
        raise Invalid("the ledger is not UTF-8 TOML") from None
    fields(data, "the ledger", ("conclusions", "id", "source", "predicate", "thing", "question"), TABLES)
    if data["conclusions"] != LEDGER:
        raise Invalid(f"the ledger must say conclusions = \"{LEDGER}\"")
    book = {"id": text(data["id"], "the ledger's id"), **{t: {} for t in TABLES}}
    used = set()
    for table in TABLES:
        for n, t in enumerate(rows(data, table, table), 1):
            where = f"{table} table {n}"
            entry = READERS[table](book, t, where)
            name = ident(t["id"], f"{where} id")
            if table != "withdrawal":
                if name in used or name.startswith("?"):
                    raise Invalid(f"{where} has an id that is already used, or starts with a question mark")
                used.add(name)
            book[table][name] = entry
    for n, p in enumerate(book["predicate"].values(), 1):
        for k in ("example", "counterexample"):
            kinds = [book["thing"][known_id(book, "thing", x, f"predicate table {n} {k}")]["kind"] for x in p[k]]
            if k == "example" and not (kinds[0] in p["from"] and kinds[1] in p["to"]):
                raise Invalid(f"predicate table {n} example does not fit its own from and to")
    return book


def one_of(value, choices, where):
    if value not in choices:
        raise Invalid(f"{where} must be one of: {', '.join(choices)}")
    return value


def flag(t, key, where, default=None):
    value = t.get(key, default)
    if type(value) is not bool:
        raise Invalid(f"{where} {key} must be true or false")
    return value


def known_id(book, table, value, where):
    if not isinstance(value, str) or value not in book[table]:
        raise Invalid(f"{where} names a {table} that has no table, or none in front of it")
    return value


def context(t, where):
    value = t.get("context", {})
    if not isinstance(value, dict):
        raise Invalid(f"{where} context must be a table of names and values")
    return {ident(k, f"{where} context"): text(v, f"{where} context") for k, v in value.items()}


def term(t, where, undated=False):
    """When it holds, and since when the ledger has it. undated: its start may be unknown."""
    start = "unknown" if undated and t["from"] == "unknown" else day(t["from"], f"{where} from")
    out = {"from": start, "until": day(t["until"], f"{where} until")} if "until" in t else {"from": start}
    if start != "unknown" and start > out.get("until", start):
        raise Invalid(f"{where} ends before it starts")
    return {**out, "recorded": day(t["recorded"], f"{where} recorded")}


def ends(book, t, where, variables=False):
    """The subject and the object, each of a kind that the predicate allows at that end."""
    p = book["predicate"][known_id(book, "predicate", t["predicate"], where)]
    pair = tuple(ident(t[k], f"{where} {k}") for k in ("subject", "object"))
    kinds = []
    for x in pair:
        if variables and x.startswith("?"):
            kinds.append(None)
        else:
            kinds.append(book["thing"][known_id(book, "thing", x, where)]["kind"])
    fits = [k is None or k in p[end] for k, end in zip(kinds, ("from", "to"))]
    if not all(fits):
        turned = all(k is None or k in p[end] for k, end in zip(kinds, ("to", "from")))
        raise Invalid(f"{where} is written backwards: its two ends fit the predicate only the other way round" if turned
                      else f"{where} has an end of a kind that the predicate does not allow there")
    if p["one_way"] and pair[0] == pair[1]:
        raise Invalid(f"{where} relates a thing to itself, which a one-way predicate rules out")
    return {"predicate": t["predicate"], "subject": pair[0], "object": pair[1]}


def read_source(book, t, w):
    fields(t, w, ("id", "title", "recorded"), ("copy_of",))
    out = {"title": text(t["title"], f"{w} title"), "recorded": day(t["recorded"], f"{w} recorded")}
    return {**out, "copy_of": known_id(book, "source", t["copy_of"], w)} if "copy_of" in t else out


def read_predicate(book, t, w):
    fields(t, w, ("id", "meaning", "from", "to", "one_way", "says", "evidence", "example", "counterexample"))
    out = {"meaning": text(t["meaning"], f"{w} meaning"), "one_way": flag(t, "one_way", w),
           "says": one_of(t["says"], ("fact", "obligation", "cause"), f"{w} says"),
           **{k: names(t[k], f"{w} {k}", 1) for k in ("from", "to")}}
    if not isinstance(t["evidence"], list) or not t["evidence"]:
        raise Invalid(f"{w} evidence must be a list of origins")
    out["evidence"] = [one_of(o, ORIGINS, f"{w} evidence") for o in t["evidence"]]
    if out["says"] != "fact" and "observed pattern" in out["evidence"]:
        raise Invalid(f"{w}: how often something happens shows no obligation and no cause; leave out observed pattern")
    for k in ("example", "counterexample"):
        out[k] = t[k]
        if not isinstance(t[k], list) or len(t[k]) != 2 or not all(isinstance(x, str) for x in t[k]):
            raise Invalid(f"{w} {k} must be a subject and an object")
    if out["example"] == out["counterexample"]:
        raise Invalid(f"{w} has one pair as its example and its counterexample")
    return out


def read_thing(book, t, w):
    fields(t, w, ("id", "kind"))
    return {"kind": ident(t["kind"], f"{w} kind")}


def read_statement(book, t, w):
    fields(t, w, ("id", "predicate", "subject", "object", "origin", "method", "verdict", "source", "where", "from",
                  "recorded"), ("until", "holds", "context"))
    out = {**ends(book, t, w), "holds": flag(t, "holds", w, True),
           "origin": one_of(t["origin"], ORIGINS, f"{w} origin"), "method": text(t["method"], f"{w} method"),
           "verdict": one_of(t["verdict"], ("APPROVE", "STAND", "HOLD"), f"{w} verdict"),
           "source": known_id(book, "source", t["source"], w), "where": text(t["where"], f"{w} where"),
           **term(t, w, True), "context": context(t, w)}
    p = book["predicate"][out["predicate"]]
    if out["origin"] not in p["evidence"]:
        raise Invalid(f"{w} has an origin that its predicate does not accept as evidence")
    if out["holds"]:
        no_counterexample(book, out, w)
    return out


def no_counterexample(book, part, where):
    if [part["subject"], part["object"]] == book["predicate"][part["predicate"]]["counterexample"]:
        raise Invalid(f"{where} gives the counterexample of its predicate, which can never hold; check its direction")


def parts(book, t, key, where):
    """A list of what must hold, each part a predicate with its two ends."""
    if not isinstance(t[key], list) or not t[key]:
        raise Invalid(f"{where} {key} must be a list of tables")
    out = []
    for n, part in enumerate(t[key], 1):
        at = f"{where} {key} {n}"
        fields(part, at, ("predicate", "subject", "object"), ("holds",))
        out.append({**ends(book, part, at, True), "holds": flag(part, "holds", at, True)})
        if out[-1]["holds"]:
            no_counterexample(book, out[-1], at)
    return out


def name_kinds(book, several, where):
    """The kinds of thing that each ?name can stand for, by every place that these parts give it."""
    out = {}
    for part in several:
        p = book["predicate"][part["predicate"]]
        for x, end in ((part["subject"], "from"), (part["object"], "to")):
            if x.startswith("?"):
                out[x] = out.get(x, set(p[end])) & set(p[end])
                if not out[x]:
                    raise Invalid(f"{where} uses a ?name where no one kind of thing fits; check the direction")
    return out


def variables(*several):
    return {x for part in several for x in (part["subject"], part["object"]) if x.startswith("?")}


def read_rule(book, t, w):
    fields(t, w, ("id", "if", "then", "source", "where", "approved_by", "decision", "from", "recorded"),
           ("until", "context", "overrides", "exception", "no_exceptions", "drops"))
    version = VERSIONED.fullmatch(ident(t["id"], f"{w} id"))
    if not version:
        raise Invalid(f"{w} id must be a name and a version, such as two-approvals@1")
    out = {"if": parts(book, t, "if", w), "then": parts(book, {"then": [t["then"]]}, "then", w)[0],
           "source": known_id(book, "source", t["source"], w), **term(t, w), "exceptions": {},
           **{k: text(t[k], f"{w} {k}") for k in ("where", "approved_by", "decision")},
           "overrides": [known_id(book, "rule", r, w) for r in names(t.get("overrides", []), f"{w} overrides")]}
    if "context" in t:
        out["context"] = context(t, w)
    bound = variables(*(x for x in out["if"] if x["holds"]))
    if variables(out["then"], *out["if"]) - bound:
        raise Invalid(f"{w} uses a ?name that no positive part of its if fixes")
    kinds = name_kinds(book, [x for x in out["if"] if x["holds"]], f"{w} if")
    p = book["predicate"][out["then"]["predicate"]]
    if any(not kinds.get(out["then"][k], set()) <= set(p[end]) for k, end in (("subject", "from"), ("object", "to"))):
        raise Invalid(f"{w} then uses a ?name that can be of a kind its predicate does not allow there; check the "
                      "direction, or narrow the kind in the if")
    name_kinds(book, out["if"], f"{w} if")
    for n, x in enumerate(rows(t, "exception", f"{w} exception"), 1):
        at = f"{w} exception {n}"
        fields(x, at, ("id", "statement", "if"))
        name = ident(x["id"], f"{at} id")
        if name in out["exceptions"]:
            raise Invalid(f"{at} has an id that is already used")
        out["exceptions"][name] = {"statement": text(x["statement"], f"{at} statement"),
                                   "if": parts(book, x, "if", at)}
        if variables(*out["exceptions"][name]["if"]) - bound:
            raise Invalid(f"{at} uses a ?name that no positive part of the rule's if fixes")
        name_kinds(book, [x for x in out["if"] if x["holds"]] + out["exceptions"][name]["if"], at)
    if bool(out["exceptions"]) == ("no_exceptions" in t):
        raise Invalid(f"{w} needs its exceptions, or no_exceptions with who looked for one and where, and not both")
    if "no_exceptions" in t:
        out["no_exceptions"] = text(t["no_exceptions"], f"{w} no_exceptions")
    earlier = [book["rule"][v] for v in versions(book, t["id"])]
    if any(out["recorded"] < v["recorded"] for v in earlier):
        raise Invalid(f"{w} is recorded before an earlier version of the same rule")
    out["drops"] = names(t.get("drops", []), f"{w} drops")
    if set(out["drops"]) != {e for v in earlier for e in v["exceptions"]} - set(out["exceptions"]):
        raise Invalid(f"{w} must name in drops each exception of any earlier version that it leaves out, and no other")
    def says(several):
        return [book["predicate"][x["predicate"]]["says"] for x in several]
    then = book["predicate"][out["then"]["predicate"]]["says"]
    if then != "obligation" and "obligation" in says(out["if"] + [
            q for x in out["exceptions"].values() for q in x["if"]]):
        raise Invalid(f"{w} infers a fact or a cause from an obligation, or from its absence; that something must be "
                      "done does not show that it was")
    if then == "cause" and "cause" not in says(x for x in out["if"] if x["holds"]):
        raise Invalid(f"{w} infers a cause from facts alone; that two things go together does not show a cause")
    return out


def versions(book, name):
    """The versions of this rule that the ledger holds, in its order."""
    return [r for r in book["rule"] if VERSIONED.fullmatch(r)[1] == VERSIONED.fullmatch(name)[1]]


def read_completeness(book, t, w):
    fields(t, w, ("id", "predicate", "source", "where", "approved_by", "from", "recorded"),
           ("until", "subject", "context"))
    out = {"predicate": known_id(book, "predicate", t["predicate"], w),
           "source": known_id(book, "source", t["source"], w), "where": text(t["where"], f"{w} where"),
           "approved_by": text(t["approved_by"], f"{w} approved_by"),
           **term(t, w), "context": context(t, w)}
    return {**out, "subject": known_id(book, "thing", t["subject"], w)} if "subject" in t else out


def read_withdrawal(book, t, w):
    fields(t, w, ("id", "recorded", "by", "why"))
    what = next((book[k][t["id"]] for k in ("source", "statement", "rule", "completeness")
                 if isinstance(t["id"], str) and t["id"] in book[k]), None)
    if what is None:
        raise Invalid(f"{w} names nothing that can be withdrawn")
    if t["id"] in book["withdrawal"]:
        raise Invalid(f"{w} withdraws something for the second time")
    out = {"recorded": day(t["recorded"], f"{w} recorded"), "by": text(t["by"], f"{w} by"),
           "why": text(t["why"], f"{w} why")}
    if out["recorded"] < what["recorded"]:
        raise Invalid(f"{w} is dated before the entry that it withdraws")
    return out


def read_question(book, t, w):
    fields(t, w, ("id", "predicate", "subject", "object", "on", "known"), ("context", "expect"))
    out = {**ends(book, t, w), "on": day(t["on"], f"{w} on"), "known": day(t["known"], f"{w} known"),
           "context": context(t, w)}
    no_counterexample(book, out, w)
    if "expect" in t:
        out["expect"] = one_of(t["expect"], (*SOLID, "unresolved", "unknown"), f"{w} expect")
    return out


READERS = {"source": read_source, "predicate": read_predicate, "thing": read_thing, "statement": read_statement,
           "rule": read_rule, "completeness": read_completeness, "withdrawal": read_withdrawal,
           "question": read_question}


# What the ledger supports.

def atom(part, binding=None):
    """The predicate and its two ends, with each ?name replaced by the thing it stands for."""
    b = binding or {}
    return part["predicate"], b.get(part["subject"], part["subject"]), b.get(part["object"], part["object"])


def match(part, found, binding):
    """The binding that makes this part the atom found, or None."""
    out = dict(binding)
    for x, y in zip((part["subject"], part["object"]), found[1:]):
        if (out.setdefault(x, y) if x.startswith("?") else x) != y:
            return None
    return out


class Time:
    """What counts on one day in one context, by what was recorded up to another day. gone: sources left out."""

    def __init__(self, book, on, known, context, gone=()):
        self.book, self.on, self.known, self.context, self.gone = book, on, known, context, gone

    def unknown_yet(self, table, name):
        """Why the ledger did not have this on that day, or no longer had it, or None."""
        entry, w = self.book[table][name], self.book["withdrawal"].get(name)
        if entry["recorded"] > self.known:
            return f"recorded only on {entry['recorded']}"
        if w and w["recorded"] <= self.known:
            return f"withdrawn on {w['recorded']}"
        if name in self.gone:
            return "left out"
        for key in ("source", "copy_of"):
            why = self.unknown_yet("source", entry[key]) if key in entry else None
            if why:
                return f"its {'source' if key == 'source' else 'original'} {entry[key]}" + (
                    f": {why}" if why.startswith("its ") else f" was {why}")
        return None

    def left_out(self, table, name):
        """Why an entry does not count here, or None."""
        entry, why = self.book[table][name], self.unknown_yet(table, name)
        if why:
            return why
        if entry["from"] != "unknown" and self.on < entry["from"]:
            return f"it starts on {entry['from']}"
        if self.on > entry.get("until", self.on):
            return f"it ended on {entry['until']}"
        if table == "rule":
            family = versions(self.book, name)
            for later in family[family.index(name) + 1:]:
                x = self.book["rule"][later]
                if x["from"] <= self.on and self.suits(x) and not self.unknown_yet("rule", later):
                    return f"{later} (from {cite(self.book, x['source'])}) replaces it from {x['from']}"
        if not self.suits(entry):
            return "it holds in another context"
        return HELD if entry.get("verdict") == "HOLD" else UNDATED if entry["from"] == "unknown" else None

    def suits(self, entry):
        """A rule that names no context holds in each one. Anything else holds only in the context it gives."""
        return entry.get("context", self.context) == self.context


class World(Time):
    """What holds at that time."""

    def __init__(self, book, on, known, context, gone=(), settled=False):
        super().__init__(book, on, known, context, gone)
        self.sides = {}    # atom -> what supports it (True) and what is against it (False)
        self.near = {}     # (predicate, subject or None, object or None) -> the atoms of sides with these ends
        self.blocked = {}  # (rule, atom) -> each reason why the rule does not count for it, and the atoms behind it
        out = {(t, x): self.left_out(t, x) for t in ("statement", "rule", "completeness") for x in book[t]}
        self.why_not = {key: why for key, why in out.items() if why}
        waiting = [x for x in book["statement"] if out["statement", x] in (HELD, UNDATED)]
        # What could count once each waiting statement is settled: nothing it touches is called absent.
        self.hopeful = World(book, on, known, context, gone, True) if waiting and not settled else None
        self.complete = {x: c for x, c in book["completeness"].items() if not out["completeness", x]}
        for x, s in book["statement"].items():
            if not out["statement", x]:
                self.add(atom(s), s["holds"], {"evidence": x, "origin": s["origin"], "source": s["source"]})
        for x in waiting if settled else []:
            s = book["statement"][x]
            self.add(atom(s), s["holds"], {"evidence": x, "waits": [list(atom(s))]})
        rules = {r: x for r, x in book["rule"].items() if not out["rule", r]}
        for p in in_order(rules):
            self.infer([r for r in rules if rules[r]["then"]["predicate"] == p])

    def add(self, about, holds, support):
        if about not in self.sides:
            self.sides[about] = {True: [], False: []}
            p, s, o = about
            for ends in ((None, None), (s, None), (None, o), (s, o)):
                self.near.setdefault((p, *ends), []).append(about)
        self.sides[about][holds].append(support)

    def support(self, about, holds):
        """What supports one side. For a one-way predicate, the opposite direction is against it."""
        out = list(self.sides.get(about, {True: [], False: []})[holds])
        p, s, o = about
        if not holds and self.book["predicate"][p]["one_way"] and self.fits(about):
            out += [{**x, "reversed": True} for x in self.sides.get((p, o, s), {True: []})[True]]
        return out

    def fits(self, about):
        """Whether the predicate is about things of these kinds. Of any other thing it is neither so nor not so."""
        p = self.book["predicate"][about[0]]
        return all(self.book["thing"][x]["kind"] in p[end] for x, end in zip(about[1:], ("from", "to")))

    def answer(self, about):
        sides = [self.support(about, holds) for holds in (True, False)]
        return answer_of(*(any(not x.get("waits") for x in side) for side in sides),
                         *(any(x.get("waits") for x in side) for side in sides),
                         bool(self.covering(about)), bool(self.hopeful) and any(
                             self.hopeful.support(about, holds) for holds in (True, False)))

    def covering(self, about):
        """The completeness tables by which no evidence about this means no."""
        return [x for x, c in self.complete.items() if self.fits(about) and covers(c, about)]

    def met(self, part, binding):
        """yes, no, waits or unknown: whether this part of a rule or an exception holds."""
        about = atom(part, binding)
        if not self.fits(about):
            return "no"
        got = self.answer(about)
        if got == "unresolved":   # it waits only when settling this could make the part hold
            return "waits" if self.support(about, part["holds"]) or not part["holds"] and self.covering(about) else \
                "unknown"
        if got == "unknown":
            return got
        return "yes" if (got == "supported") == part["holds"] else "no"

    def bindings(self, rule):
        """Each way to fill the ?names so that no part of the if fails."""
        found = [{}]
        for part in (x for x in rule["if"] if x["holds"]):
            found = [b for old in found for a in self.near.get(tuple(None if x.startswith("?") else x for x in atom(
                part, old)), []) if (b := match(part, a, old)) is not None and self.met(part, b) in ("yes", "waits")]
        return [b for b in found if all(self.met(part, b) in ("yes", "waits") for part in rule["if"])]

    def unsettled(self, parts, binding):
        return [list(atom(part, binding)) for part in parts if self.met(part, binding) == "waits"]

    def infer(self, rules):
        """Add what these rules conclude. They share one predicate, and all they rest on is settled already."""
        drawn = []
        for name in rules:
            rule = self.book["rule"][name]
            for b in self.bindings(rule):
                about, waits = atom(rule["then"], b), self.unsettled(rule["if"], b)
                exceptions, blocked = [], []
                if rule["then"]["holds"] and ruled_out(self.book, about):
                    blocked.append(f"{say(about)} {IMPOSSIBLE}")
                for x, exception in rule["exceptions"].items():
                    met = [self.met(part, b) for part in exception["if"]]
                    # Settling a part changes nothing while another one is unknown, so the rule waits only without one.
                    state = ("ruled out" if "no" in met else "open" if "unknown" in met else
                             "unresolved" if "waits" in met else "applies")
                    exceptions.append({"id": x, "state": state, "if": filled(exception["if"], b)})
                    if state == "applies":
                        blocked.append(f"its exception {x} applies: " + ", ".join(
                            say(q[:3], q[3]) for q in exceptions[-1]["if"]))
                    elif state == "unresolved":
                        waits += self.unsettled(exception["if"], b)
                found = {"rule": name, "source": rule["source"], "premises": filled(rule["if"], b),
                         "exceptions": exceptions, "waits": waits}
                for why in blocked:
                    self.block(about, why, found)
                if blocked:
                    continue
                drawn.append((about, rule["then"]["holds"], found))
        kept, by_side = [], {}
        for about, holds, support in reversed(drawn):   # a rule overrides only earlier ones, so those come last
            p, s, o = about
            opposed = by_side.get((about, not holds), []) + (
                by_side.get(((p, o, s), True), []) if holds and s != o and self.book["predicate"][p]["one_way"] else [])
            before = [x for x in opposed if support["rule"] in self.book["rule"][x["rule"]]["overrides"]]
            over = [x["rule"] for x in before if not x["waits"]]
            # While a rule that goes before this one waits, this one waits for the same things.
            support["waits"] += [q for x in before for q in x["waits"] if q not in support["waits"]]
            if over:
                self.block(about, " and ".join(f"{r} (from {cite(self.book, self.book['rule'][r]['source'])}) goes "
                                               "before it" for r in dict.fromkeys(over)), support)
            else:
                kept.append((about, holds, support))
                by_side.setdefault((about, holds), []).append(support)
        for about, holds, support in reversed(kept):
            self.add(about, holds, support)

    def block(self, about, why, found):
        self.blocked.setdefault((found["rule"], about), []).append((why, found))


def cite(book, source):
    """A source as an explanation names it: a copy with what it repeats."""
    original = book["source"][source].get("copy_of")
    return f"{source}, a copy of {cite(book, original)}" if original else source


def ruled_out(book, about):
    """Whether the predicate itself says that this pair never holds."""
    p = book["predicate"][about[0]]
    return list(about[1:]) == p["counterexample"] or p["one_way"] and about[1] == about[2]


def covers(completeness, about):
    return completeness["predicate"] == about[0] and completeness.get("subject", about[1]) == about[1]


def filled(several, binding):
    """These parts with each ?name replaced, as lists for the report: predicate, subject, object, holds."""
    return [[*atom(part, binding), part["holds"]] for part in several]


def in_order(rules):
    """The predicates that rules conclude, each after all that it rests on."""
    rests = {}
    for x in rules.values():
        needs = rests.setdefault(x["then"]["predicate"], {})
        for part in [*x["if"], *(p for e in x["exceptions"].values() for p in e["if"])]:
            needs[part["predicate"]] = True
    out, state = [], {}
    for start in rests:
        todo = [start]
        while todo:
            p = todo[-1]
            waiting = [q for q in rests.get(p, {}) if q in rests and state.get(q) != "done"]
            if state.get(p) != "done" and not waiting:
                state[p] = "done"
                out.append(p)
            if state.get(p) == "done":
                todo.pop()
                continue
            if any(state.get(q) == "open" or q == p for q in waiting):
                raise Invalid("the rules in force together form a circle: a conclusion rests on itself")
            state[p] = "open"
            todo.append(waiting[0])
    return out


def no_circle(book, last):
    """Refuse rules that form a circle on any day, also on one that no question asks about."""
    rules = book["rule"]
    try:
        in_order(rules)
    except Invalid:   # one may be withdrawn, or they may never be in force together
        for on in {x["from"] for x in rules.values()}:
            for context in [{}, *(x["context"] for x in rules.values() if "context" in x)]:
                time = Time(book, on, last, context)
                in_order({r: x for r, x in rules.items() if not time.left_out("rule", r)})


# Explaining an answer.

def steps(world, about):
    """What the answer rests on, the question first: for each atom its answer, what supports each side, the completeness
    entries about it while no side is settled, and what does not count and why. It follows each premise and each part
    of an exception. While something waits for a verdict, it also follows what would decide the answer then."""
    out, todo = {}, [about]
    while todo:
        a = todo.pop(0)
        if a in out:
            continue
        got, for_it, against = world.answer(a), world.support(a, True), world.support(a, False)
        left, near = not_counted(world, a)
        more = [q for x in for_it + against for q in behind(x)] + near + opposite(world, a)
        if world.hopeful and got not in ("supported", "contradicted"):
            then, near = not_counted(world.hopeful, a)
            left += [{**x, "why": f"once what waits is accepted, {x['why']}"} for x in then if x not in left]
            more += near + [q for h in (True, False) for x in world.hopeful.support(a, h) for q in behind(x)]
        more = list(dict.fromkeys(more))
        out[a] = {"about": list(a), "answer": got, "for": for_it, "against": against,
                  "complete_by": [] if got in ("supported", "contradicted") else [
                      {"id": x, "source": world.complete[x]["source"]} for x in world.covering(a)],
                  "not_counted": left, "looks_at": [list(q) for q in more]}
        todo += more
    return list(out.values())


def behind(found):
    """The atoms that a rule's conclusion, or its failure to conclude, rests on."""
    return [tuple(q[:3]) for q in found.get("premises", []) + [q for x in found.get("exceptions", []) for q in x["if"]]]


def opposite(world, about):
    """The opposite direction of a one-way relation, when the ledger says anything about it."""
    p, s, o = about
    if not world.book["predicate"][p]["one_way"] or s == o or not world.fits(about):
        return []
    said = [*world.book["statement"].values(), *(x["then"] for x in world.book["rule"].values())]
    return [(p, o, s)] if any(x["predicate"] == p and match(x, (p, o, s), {}) is not None for x in said) else []


def not_counted(world, about):
    """Each entry that is about this and does not count, with the reason, and the atoms to look at next."""
    out, more = [], []
    p = about[0]
    if not world.fits(about):
        return [{"id": p, "source": None, "why": "the predicate is not about things of these kinds"}], []
    settled = world.answer(about) in ("supported", "contradicted")
    for name, x in world.book["completeness"].items():
        if not settled and covers(x, about) and ("completeness", name) in world.why_not:
            out.append({"id": name, "why": world.why_not["completeness", name]})
    for name, x in world.book["statement"].items():
        if atom(x) == about and ("statement", name) in world.why_not:
            out.append({"id": name, "why": world.why_not["statement", name]})
    for name, rule in world.book["rule"].items():
        b = match(rule["then"], about, {}) if rule["then"]["predicate"] == p else None
        if b is None:
            continue
        blocked = world.blocked.get((name, about), [])
        for why, found in blocked:
            out.append({"id": name, "why": why + "".join(f"; its exception {x['id']} is {x['state']}" for x in found[
                "exceptions"] if x["state"] in ("open", "unresolved"))})
            more += behind(found)
        if blocked or any(x.get("rule") == name for side in world.sides.get(about, {}).values() for x in side):
            continue
        why = world.why_not.get(("rule", name))
        if not why:
            lacks = [q for q in rule["if"] if variables(q) <= set(b) and world.met(q, b) in ("no", "unknown")]
            why = "nothing shows that " + (", or that ".join(say(atom(q, b), q["holds"]) for q in lacks)
                                           or "its if holds")
            more += [atom(q, b) for q in rule["if"] if variables(q) <= set(b)]
            # What fits one part of the if, or would have, had it counted.
            left = [atom(x) for n, x in world.book["statement"].items() if ("statement", n) in world.why_not]
            more += [x for x in dict.fromkeys([*world.sides, *(x for _, x in world.blocked), *left])
                     if any(q["predicate"] == x[0] and match(q, x, b) is not None for q in rule["if"])]
        out.append({"id": name, "why": why})
    source = {k: x["source"] for t in ("statement", "rule", "completeness") for k, x in world.book[t].items()}
    out = [{"id": x["id"], "source": source[x["id"]], "why": x["why"]} for x in out]
    return [dict(t) for t in dict.fromkeys(tuple(x.items()) for x in out)], more


def explain(worlds, book, question, known):
    about = atom(question)
    world = worlds(question["on"], known, question["context"])
    got = world.answer(about)
    roots = [s for s, x in book["source"].items() if "copy_of" not in x and not world.unknown_yet("source", s)]
    found = steps(world, about)
    named = [x["source"] for s in found for k in ("for", "against", "complete_by", "not_counted") for x in s[k]]
    return {"known": known, "answer": got, "steps": found, "copies": copies(book, named), "needs": [
        s for s in roots if worlds(question["on"], known, question["context"], (s,)).answer(about) != got]}


def copies(book, named):
    """Each source in named that repeats another one, with that one, up to the original."""
    out = {}
    for s in named:
        while s and s not in out and "copy_of" in book["source"][s]:
            out[s] = s = book["source"][s]["copy_of"]
    return out


def build(book, earlier=None):
    cache = {}

    def worlds(on, known, context, gone=()):
        key = on, known, tuple(sorted(context.items())), gone
        if key not in cache:
            cache[key] = World(book, on, known, context, gone)
        return cache[key]

    last = max([x["recorded"] for t in TABLES for x in book[t].values() if "recorded" in x]
               + [q["known"] for q in book["question"].values()], default="")
    no_circle(book, last)
    answers, review, rejected = [], [], {}   # rejected: also what no question asks about shows that a rule is wrong
    for name, q in book["question"].items():
        then, now = explain(worlds, book, q, q["known"]), explain(worlds, book, q, last)
        answers.append({"id": name, "asked": q, "as_known": then, "now": now})
        if q.get("expect", then["answer"]) != then["answer"]:
            review.append(f"{name}: the answer is {then['answer']}, and {q['expect']} was expected")
        if then["answer"] != now["answer"]:
            review.append(f"{name}: known on {q['known']} it was {then['answer']}; by all that is recorded now it is "
                          f"{now['answer']}")
        review += [f"{name}: {line}" for line in dict.fromkeys(open_points(book, then) + open_points(book, now))]
        rejected.update((f"{rule} is not counted: {why}", True) for known in (q["known"], last)
                        for (rule, _), found in worlds(q["on"], known, q["context"]).blocked.items()
                        for why, _ in found if why.endswith(IMPOSSIBLE))
    tables = {t: {k: digest(v) for k, v in book[t].items()} for t in TABLES}
    if earlier:
        since(book, earlier, tables)
    return {"conclusions": REPORT, "ledger": book["id"], "last": last, "answers": answers, "tables": tables,
            "rule_order": list(book["rule"]), "to_review": review + list(rejected)}


def open_points(book, got):
    """What a person must look at before anyone relies on the answer."""
    out, found = [], {tuple(s["about"]): s for s in got["steps"]}
    for s in got["steps"]:
        p = book["predicate"][s["about"][0]]
        if p["says"] != "fact" and s["answer"] != "unknown":
            out += [f"{x} is an observed pattern behind the {p['says']} {say(s['about'])}, which is {s['answer']}; "
                    "check that no rule on the way comes from how often it happens" for x in patterns(found, s)]
        if s["answer"] == "unresolved":
            out.append(f"{say(s['about'])} is unresolved; a person must decide")
        for x in s["for"] + s["against"]:
            out += [f"{x['rule']} counts although nobody has ruled out its exception {e['id']}: "
                    f"{book['rule'][x['rule']]['exceptions'][e['id']]['statement']}"
                    for e in x.get("exceptions", []) if e["state"] == "open"]
        out += [f"{x['id']} is not counted: {x['why']}" for x in s["not_counted"]
                if x["why"] in (HELD, UNDATED)]
    return out


def patterns(found, step):
    """The observed patterns that count somewhere on the way to this step, also behind a no or a rule that fails."""
    out, seen, todo = {}, set(), [step]
    while todo:
        s = todo.pop()
        out.update((x["evidence"], True) for x in s["for"] + s["against"] if x.get("origin") == "observed pattern")
        new = [a for a in map(tuple, s["looks_at"]) if a not in seen]
        seen.update(new)
        todo += [found[a] for a in new]
    return list(out)


def since(book, earlier, tables):
    """Refuse a ledger that rewrites what an earlier report knew."""
    if earlier["ledger"] != book["id"]:
        raise Invalid("the previous report is about another ledger")
    for t in TABLES:
        old, new = earlier["tables"][t], tables[t]
        if any(new.get(k) != v for k, v in old.items()):
            raise Invalid(f"a {t} of the previous report is changed or gone; withdraw it and add another entry instead")
        if any(x.get("recorded", earlier["last"]) < earlier["last"] for k, x in book[t].items() if k not in old):
            raise Invalid(f"a new {t} is dated before the last day of the previous report; give the day it was added")
    if list(book["rule"])[:len(earlier["rule_order"])] != earlier["rule_order"]:
        raise Invalid("the rules of the previous report are in another order; their order says which one replaces or "
                      "overrides which, so add new ones at the end")


def read_previous(path):
    try:
        data = json.loads(read_file(path, "previous report").decode("utf-8"), object_pairs_hook=one_each)
        seal = data.pop("digest")
        if data["conclusions"] != REPORT or seal != digest(data) or not isinstance(data["ledger"], str):
            raise ValueError
        if day(data["last"], "last") != data["last"] or not all(isinstance(data["tables"][t], dict) for t in TABLES):
            raise ValueError
        if sorted(data["rule_order"]) != sorted(data["tables"]["rule"]):
            raise ValueError
    except (Invalid, ValueError, KeyError, TypeError, AttributeError, RecursionError):
        raise Invalid("the previous report is not one this tool wrote, or was edited") from None
    return data


def say(about, holds=True):
    return f"{about[1]} {about[0]} {about[2]}" + ("" if holds else " is not so")


def lines_of(book, answer):
    """The answers as text: what is asked, then each answer with its steps."""
    q = answer["asked"]
    where = "".join(f", {k} {v}" for k, v in q["context"].items())
    lines = [f"{answer['id']}: {say(atom(q))}, on {q['on']}{where}"]
    for got in (answer["as_known"], answer["now"]):
        needs = f"; it depends on {', '.join(got['needs'])}" if got["needs"] else (
            "; no single source decides it" if got["answer"] != "unknown" else "")
        lines.append(f"  known on {got['known']}: {got['answer']}{needs}")
        for s in got["steps"]:
            for side, verb in (("for", ""), ("against", "against: ")):
                for x in s[side]:
                    if "rule" in x:
                        body = f"inferred by {x['rule']}, from {cite(book, x['source'])}, because "
                        body += ", ".join(say(p, p[3]) for p in x["premises"])
                        body += f"; it waits for {', '.join(map(say, x['waits']))}" if x["waits"] else ""
                        body += "".join(f"; its exception {e['id']} is {e['state']}" for e in x["exceptions"])
                    else:
                        body = f"{x['origin']} {x['evidence']}, from {cite(book, x['source'])}"
                    lines.append(f"    {verb}{say(s['about'])}: {body}"
                                 + (" (it states the opposite direction)" if x.get("reversed") else ""))
            lines += [f"    {say(s['about'])}: no evidence {'counts' if s['answer'] == 'absent' else 'would count'} "
                      f"as no, by {c['id']}, from {cite(book, c['source'])}" for c in s["complete_by"]]
            lines += [f"    {say(s['about'])}: not counted: {x['id']}"
                      f"{', from ' + cite(book, x['source']) if x['source'] else ''}: {x['why']}"
                      for x in s["not_counted"]]
    return lines


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--ledger", required=True)
    parser.add_argument("--report", required=True)
    parser.add_argument("--previous")
    args = parser.parse_args(argv)
    for stream, errors in ((sys.stdout, "backslashreplace"), (sys.stderr, "backslashreplace")):   # the same bytes on every host
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors=errors)
    try:
        book = read_ledger(args.ledger)
        report = build(book, read_previous(args.previous) if args.previous else None)
        data = json.dumps({**report, "digest": digest(report)}, ensure_ascii=False, indent=2) + "\n"
        write_new(args.report, data.encode("utf-8"))
    except Invalid as exc:
        print(f"ERROR {exc}")
        return 2
    lines = [line for a in report["answers"] for line in lines_of(book, a)]
    print("\n".join(visible(line) for line in lines + [f"to review: {x}" for x in report["to_review"]]))
    return 1 if report["to_review"] else 0


if __name__ == "__main__":
    sys.exit(main())
