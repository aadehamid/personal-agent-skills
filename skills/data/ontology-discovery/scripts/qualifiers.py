#!/usr/bin/env python3
"""Find what limits each claim in one permitted document: conditions, exceptions, negation, force, amounts and dates,
each with its place in the original file. Nothing here decides what a sentence means or approves anything.

    uv run --no-project python qualifiers.py --sources SOURCES.toml --cues CUES.toml --source ID --report NEW.json \\
        [--candidates CANDIDATES.json] [--claim CLAIM.toml]
    uv run --no-project python qualifiers.py --compare FIRST.json N SECOND.json M --sources SOURCES.toml [--on DAY]

SOURCES is the record trace_claim.py reads. CUES (ontology-cues/1, templates/cues.toml) holds the approved words, by
what they do. Give at least one of
  --candidates  a report of extract.py: each claim candidate in it is read
  --claim       a claim for trace_claim.py: each sentence that a passage quoted from this source touches is read whole,
                also for the claim's exception, and what limits it and is missing from the claim's own words is listed
The tool needs no spaCy. Restricted lines, and lines that repeat restricted material, are not read, as in extract.py.

For each claim the report gives its text and place, the headings above it, and its qualifiers:
  modality    obligation, no obligation, prohibition, permission or recommendation
  negation    a word such as "not" that no longer cue explains
  condition, exception   with the words from the cue to the end of its clause
  threshold   above, at least, below or at most, with the amount as written; nothing is converted
  amount      any other amount with a unit, such as "two approvals": it is no limit, but another number is another claim
  date        its role (effective from, effective until, recorded, available) and the day, when it names just one
A cue inside a longer one is listed under it (inside) and does not count again.

It also gives a reading of each claim:
  unresolved          something below is not settled
  qualified           it holds under the conditions, exceptions, amounts or dates listed
  no limit found      no cue for a limit occurs, only its force if it gives one. This does not show that the claim
                      holds without conditions
What stays unresolved, and who can settle it:
  a trained parser, or a person   what a "not" negates; where a condition or exception ends when a comma or a joining
                                  word such as "and" follows it, and which statement it limits when the sentence makes
                                  several or joins words outside it
  a person                        a date with two readings (03/04/2026), no year or no day; a date with no role; an
                                  amount with no unit, or that is not one plain number; a date or an amount that a cue
                                  announces and the tool cannot read, or that may go on beside it ("500 to 1,000
                                  dollars"); effective dates that give no one period; a cue with two readings; a
                                  condition or exception in another sentence of the same section, or a limit in a
                                  heading above the claim; a quotation that fits several places
The end and the reach of a condition or exception are settled only in a plain sentence: "if X, Y" or "Y if X", with no
other comma, bracket, dash or joining word that could part it. A date may stand in front.
A sentence that is itself a claim and gives a condition or exception with nothing in it to limit, such as "This does not
apply to a city", may limit the other claims of its section, and they say so. So may a "not" or a threshold in a
sentence with no force, such as "This is not for retail customers".
This tool runs no parser and says so in each report. Limits in a section with no claim, and effective dates outside
every claim, are listed once: a person says which claims they limit. When withheld text stands next to a claim, the
report says so without its place, because it may hold a limit.

--compare says how two claims differ, such as a rule and its later version, from two reports (or one, twice), and with
--on whether the dates in each cover a day (the days named are included). It first checks both against the files. It
refuses a report when what may be read of the source has changed since, and says when the two reports used different
cues. It compares what limits each claim from outside its sentence as well. It never says that two claims mean the same.

Exit codes: 0 done, nothing to settle; 1 done, and to_review (or the comparison) lists what to settle; 2 invalid input
or an existing report: nothing is written. An error names a field and a position, never a value from the inputs.
"""
import datetime
import hashlib
import json
import os
import re
import sys
import unicodedata

import extract as ex
import trace_claim as tc
from trace_claim import Invalid

CUES_VERSION, REPORT_VERSION = "ontology-cues/1", "ontology-qualifiers/1"
PLAIN = ("negation", "condition", "exception", "vague_date")
GROUPS = {"modality": ("obligation", "no_obligation", "prohibition", "permission", "recommendation"),
          "threshold": ("above", "at_least", "below", "at_most"),
          "date": ("effective_from", "effective_until", "recorded", "available")}
PERSON, PARSER = "a person", "a trained parser, or a person"
NOTE = ("Each entry is a candidate for review. No cue does not show that a claim holds without conditions. No parser "
        "was run: what a negation, a condition or an exception reaches is settled by a person where the words alone "
        "do not show it.")
SENTENCE_END = re.compile(r"[.!?\u2026]+[\"'\u2019\u201d)\]]*(?=\s)")
DASH = r"[-~/\u2010-\u2015\u2212]"
NUMERAL = re.compile(r"\d+(?:[.,]\d+)?|\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d{1,3}(?:\.\d{3})+(?:,\d+)?")
LIMITS = ("condition", "exception", "threshold", "date", "vague_date")
NEARBY = ("negation", "threshold")   # in a sentence with no force, these may say what the claims beside it cover


# The rules, as pure functions.

def days(first, second, year, digits):
    """The days that two numbers and a year can name, as (month, day), when nobody says which number is the month.
    A year of two digits names none."""
    if digits != 4:
        return []
    out = []
    for month, day in ((first, second), (second, first)):
        try:
            datetime.date(year, month, day)
        except (ValueError, OverflowError):
            continue
        if (month, day) not in out:
            out.append((month, day))
    return out


def reading(unresolved, limits):
    """What may be said of a claim with this many unresolved points and this many limits."""
    return "unresolved" if unresolved else "qualified" if limits else "no limit found"


def clash(starts, ends):
    """Whether these effective dates give no one period."""
    return len(starts) > 1 or len(ends) > 1 or bool(starts and ends and starts[0] > ends[0])


def coverage(starts, ends, day, unsure):
    """Whether the effective dates in a claim cover a day."""
    if unsure or clash(starts, ends):
        return "unresolved"
    if not starts and not ends:
        return "no dates given"
    if starts and day < starts[0]:
        return "not started"
    if ends and day > ends[0]:
        return "ended"
    return "covered"


# Reading the cues.

def phrase_list(value, where):
    if not isinstance(value, list):
        raise Invalid(f"{where} must be a list of phrases")
    out = []
    for i, p in enumerate(value, 1):
        p = unicodedata.normalize("NFC", tc.spaced(tc.text(p, f"{where} phrase {i}")))
        if len(p) > ex.PHRASE_LIMIT or not any(ch.isalnum() for ch in p):
            raise Invalid(f"{where} phrase {i} must hold a letter or digit, and at most {ex.PHRASE_LIMIT} characters")
        out.append(p)
    return out


def either(phrases):
    return "|".join(re.escape(p).replace(r"\ ", r"\s+") for p in sorted(phrases, key=len, reverse=True)) or r"(?!)"


def read_cues(path):
    data = tc.read_toml(path, "cues file")
    tc.fields(data, "the cues file", ("cues", "language", "approved_by", *PLAIN, *GROUPS, "number_words", "units",
                                      "months", "joining"))
    if data["cues"] != CUES_VERSION:
        raise Invalid(f"the cues file must say cues = \"{CUES_VERSION}\"")
    if not isinstance(data["language"], str) or not ex.LANGUAGE.fullmatch(data["language"]):
        raise Invalid("the cues file's language must be a two- or three-letter language code, such as en")
    out = {"language": data["language"], "approved_by": tc.text(data["approved_by"], "the cues file's approved_by"),
           "file": os.path.basename(path), "sha256": hashlib.sha256(tc.read_regular(path, tc.INPUT_LIMIT)).hexdigest()}
    groups = {(kind, None): phrase_list(data[kind], f"the cues file's {kind}") for kind in PLAIN}
    for kind, meanings in GROUPS.items():
        tc.fields(data[kind], f"the cues file's {kind}", (), meanings)
        for means, value in data[kind].items():
            groups[kind, means] = phrase_list(value, f"the cues file's {kind} {means}")
    months = data["months"]
    if not isinstance(months, list) or len(months) != 12:
        raise Invalid("the cues file's months must be twelve lists of names")
    months = [phrase_list(m, f"the cues file's month {i}") for i, m in enumerate(months, 1)]
    names = [n.casefold() for m in months for n in m]
    if len(set(names)) != len(names) or not all(months):
        raise Invalid("the cues file's months must each have a name, and no name twice")
    numbers, units, joining = (phrase_list(data[k], f"the cues file's {k}")
                               for k in ("number_words", "units", "joining"))
    out["phrases"] = [p for g in (*groups.values(), *months, numbers, units, joining) for p in g]
    out["joining"] = re.compile(rf"(?<!\w)(?:{either(joining)})(?!\w)", re.IGNORECASE)
    unit = rf"[%€£$]|(?:{either(units)})\b"
    out["month"] = {re.sub(r"\s+", " ", n.casefold()): i for i, m in enumerate(months, 1) for n in m}
    month = f"(?:{either([n for m in months for n in m])})"
    written = f"(?-i:{month})"   # as the cues file writes it: "20 may" is no "20 May"

    def date(short):
        """A date. short: how the name of a month is written where no year follows it."""
        return (r"\d{4}-\d{2}-\d{2}"
                rf"|\d{{1,2}}(?:st|nd|rd|th|\.)?\s+(?:\w{{2}}\s+)?(?:{month}\b\.?,?\s+(?:\w{{2}}\s+)?\d{{4}}"
                rf"|{short}\b\.?)|{month}\.?\s+\d{{1,2}}(?:st|nd|rd|th)?\b,?\s+\d{{4}}"
                rf"|{short}\.?\s+\d{{1,2}}(?:st|nd|rd|th)?\b"
                r"|\d{1,2}([./-])\d{1,2}\1(?:\d{4}|\d{2})"
                rf"|{month}\.?\s+\d{{4}}|(?<![$€£])(?:19|20)\d{{2}}(?!\s?(?:{unit}))|{written}\b")

    number = rf"(?:\d+(?:[.,]\d+)*|(?:{either(numbers)})\b)"
    out["unit"] = re.compile(rf"[$€£%]|\b(?:{either(units)})\b", re.IGNORECASE)
    amount = (rf"(?:(?:[$€£]|(?:{either(units)})\b)\s?)?[-+\u2212]?(?:[$€£]\s?)?{number}"
              rf"(?:[\s-]?(?:{number}|%|(?:{either(units)})\b))*")
    # In the place of a value, a cue may also announce a vague word ("effective immediately") or a unit alone.
    vague = either(groups["vague_date", None])
    out["number"] = re.compile(rf"\d|\b(?:{either(numbers)})\b", re.IGNORECASE)
    out["matchers"] = [("date", None, matcher("{date}", date(written), amount)),
                       ("amount", None, matcher("{amount}", date(written), amount))]
    # A value that a cue announces and that neither pattern reads, so that it is listed and not lost.
    strange = r"(?>[^\s,;]{0,40}\d(?:[^\s,;]{0,40}[^\s,;.!?)\"'])?)"
    looks = r"(?=[^\s,;]{0,40}(?:\d[^\s\d,;.%$€£)]|[^\s\d,;.%$€£(]\d|\d\.\d))"
    out["unread"] = []
    for (kind, means), phrases in groups.items():
        for p in phrases:
            if ("{date}" in p) != (kind == "date") or ("{amount}" in p and kind != "threshold") or \
                    p.count("{date}") + p.count("{amount}") > 1:
                raise Invalid(f"the cues file's {kind}: every date phrase holds one {{date}}, only a threshold phrase "
                              "may hold {amount}, and only once")
            out["matchers"].append((kind, means, matcher(p, rf"(?:{date(month)}|{vague})",
                                                         rf"(?:{amount}|{vague}|{unit})")))
            if "{" in p:
                out["unread"].append((kind, means, matcher(p, rf"{looks}{strange}(?!\s?(?:{unit}))", strange)))
    return out


def matcher(phrase, date, amount):
    """The pattern for one phrase. The groups named slot and all hold the date or amount, and the whole match."""
    date = date.replace(r"([./-])", r"(?P<sep>[./-])").replace(r"\1", r"(?P=sep)")
    parts = [re.escape(p).replace(r"\ ", r"\s+") for p in re.split(r"\{(?:date|amount)\}", phrase)]
    slot = date if "{date}" in phrase else amount
    body = f"(?P<slot>{slot})".join(parts)
    return re.compile(rf"(?<![\w]){body}(?!\w)", re.IGNORECASE)


# Finding the cues.

def day_of(value, cues):
    """The one day a date names, or why it names none."""
    numbers = [int(n) for n in re.findall(r"\d+", value)]
    last = re.findall(r"\d+", value)[-1] if numbers else ""
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        try:
            return datetime.date(*numbers).isoformat(), None
        except ValueError:
            return None, "there is no such day"
    if len(numbers) == 3:
        found = days(numbers[0], numbers[1], numbers[2], len(last))
        if len(found) == 1:
            return datetime.date(numbers[2], *found[0]).isoformat(), None
        return None, ("its year has two digits" if len(last) == 2 else "it names two possible days" if found
                      else "there is no such day")
    name = max((n for n in cues["month"] if re.search(rf"(?<!\w){re.escape(n)}(?!\w)", tc.spaced(value).casefold())),
               key=len, default=None)
    if name and len(numbers) == 2:   # with a month's name, the second number is always the year
        try:
            return datetime.date(numbers[1], cues["month"][name], numbers[0]).isoformat(), None
        except ValueError:
            return None, "there is no such day"
    return None, "it names no year" if name and len(last) < 4 else "it names no single day"


def cues_in(text, cues):
    """The cues in one stretch of text, as dicts with start and end. A cue inside a longer one goes under it; cues over
    the same words, or that overlap in part, each stay and say so."""
    found = []
    for kind, means, pattern in cues["matchers"]:
        for m in pattern.finditer(text):
            slot = m.group("slot") if "slot" in pattern.groupindex else None
            if kind == "amount" and not cues["unit"].search(slot):
                continue   # a number alone may count anything, such as a chapter
            found.append({"kind": kind, "means": means, "start": m.start(), "end": m.end(), "slot": slot, "inside": [],
                          "unresolved": []})
    for kind, means, pattern in cues["unread"]:
        for m in pattern.finditer(text):
            if not any(c["kind"] == kind and c["slot"] and c["start"] < m.end() and m.start() < c["end"]
                       for c in found):
                found.append({"kind": kind, "means": means, "start": m.start(), "end": m.end(), "slot": None,
                              "inside": [], "unresolved": [], "unread": m.group("slot")})
    # A date with a role says more than the same date alone.
    roles = {(c["start"], c["end"]) for c in found if c["means"]}
    found = [c for c in found if c["kind"] != "date" or c["means"] or (c["start"], c["end"]) not in roles]
    found.sort(key=lambda c: (c["start"], -c["end"]))
    top = []
    for c in found:
        outer = next((t for t in top if t["start"] <= c["start"] and c["end"] <= t["end"]
                      and (t["start"], t["end"]) != (c["start"], c["end"])), None)
        if outer:
            if c["kind"] != "amount":
                outer["inside"].append(text[c["start"]:c["end"]])
            continue
        for t in top:
            if c["start"] < t["end"] and c["kind"] != "amount":
                same = (t["start"], t["end"]) == (c["start"], c["end"])
                for one in (t, c):
                    one["unresolved"].append(("a cue with two readings" if same else "two cues that overlap", PERSON))
        top.append(c)
    for c in top:
        settle(c, cues)
        more = goes_on(text, c, {t["start"] for t in top}, cues["number"]) if c.get("slot") else None
        if more:
            what = "date" if c["kind"] == "date" else "amount"
            c["unresolved"].append((f"what stands beside it may belong to the {what}: {tc.spaced(more)}", PERSON))
    return top


def goes_on(text, c, starts, number):
    """What stands beside a date or an amount and may belong to it, such as the other half of a range, or None: what a
    dash joins to it, or a number one word away. Words in front count only when no word of the cue stands between."""
    before, after = text[:c["start"]], text[c["end"]:]
    dash = re.search(rf"\S+\s*{DASH}\s*\Z", before) or re.match(rf"\s*{DASH}\s*\S+", after)
    if dash:
        return dash[0]
    before = before if text.startswith(c["slot"], c["start"]) else ""
    m, n = re.search(r"(\S+)\s+\w+\s+\Z", before), re.match(r"\s+(\w+\s+[^\s\w]?(\S+))", after)
    if m and number.search(m[1]):
        return m[0]
    return n[1] if n and number.match(n[2]) and c["end"] + n.start(1) not in starts else None


def settle(c, cues):
    """Read the slot of a cue, and list what the cue alone leaves open."""
    if c.get("unread"):
        c["day" if c["kind"] == "date" else "amount"] = None
        what = "a date" if c["kind"] == "date" else "an amount"
        c["unresolved"].append((f"{what} that cannot be read: {c['unread']}", PERSON))
    elif c["kind"] == "date":
        c["day"], why = day_of(c["slot"], cues)
        if why:
            c["unresolved"].append((f"a date: {why}", PERSON))
        if c["means"] is None:
            c["unresolved"].append(("a date whose role no cue gives", PERSON))
    elif c["kind"] == "vague_date":
        c["unresolved"].append(("a time that names no day", PERSON))
    elif c["kind"] in ("threshold", "amount"):
        c["amount"] = c["slot"] and tc.spaced(c["slot"])
        if c["amount"] is None:
            c["unresolved"].append(("a limit without its amount", PERSON))
        elif not cues["number"].search(c["amount"]):
            c["unresolved"].append(("an amount without a number", PERSON))
        elif len(written := re.findall(r"\d[\d.,]*", c["amount"])) > 1 or not all(
                map(NUMERAL.fullmatch, written)) or any(cues["number"].match(c["amount"], m.end())
                                                        for m in re.finditer(r"(?<=\w)-", c["amount"])):
            c["unresolved"].append(("an amount that is not one plain number", PERSON))
        elif not cues["unit"].search(c["amount"]):
            c["unresolved"].append(("an amount without a unit", PERSON))
    elif c["kind"] == "negation":
        c["unresolved"].append(("what the negation reaches", PARSER))


def clauses(text, found, joining):
    """Give each condition and exception in one sentence its words, and say when its end or its reach is unclear. Both
    are clear only in a plain sentence: "if X, Y" or "Y if X", with nothing else that could part it. alone: nothing with
    a cue for force is left in the sentence that it, or an effective date, could limit."""
    forces = [c for c in found if c["kind"] == "modality"]
    limits = [c for c in found if c["kind"] in ("condition", "exception")]
    opening = {c["start"] for c in limits}   # a comma before one ends nothing
    joins = [m.start() for m in joining.finditer(text)
             if not any(o["start"] <= m.start() < o["end"] for o in found)]
    parts = [m.start() for m in re.finditer(r"[,;:()\[\]\u2013\u2014]|(?<=\s)-|--", text)
             if not any(o["start"] <= m.start() < o["end"] for o in found)
             and m.end() + len(text[m.end():]) - len(text[m.end():].lstrip()) not in opening]
    # What may stand in front of a plain sentence: a date, as in "From 1 May 2026, the clerk must sign if X".
    first = {o["end"] for o in found if o["kind"] == "date" and not re.search(r"\w", text[:o["start"]])}
    for c in limits:
        breaks = [b for b in parts if b >= c["end"]]
        leading = not re.search(r"\w", text[:c["start"]])
        c["to"] = breaks[0] if leading and breaks else len(text)
        others = [o for o in limits if o is not c and c["end"] <= o["start"] < c["to"]]
        if (len(breaks) != 1 if leading else breaks or any(j >= c["end"] for j in joins)) or others:
            c["unresolved"].append((f"where the {c['kind']} ends", PARSER))
    for c in limits:
        reached = [f for f in forces if not c["start"] <= f["start"] < c["to"]]
        c["alone"] = not reached
        if len(reached) > 1 or any(b < c["start"] and b not in first and b not in {o["to"] for o in limits}
                                   for b in parts) or any(
                not any(o["start"] <= j < o["to"] for o in limits) for j in joins):
            c["unresolved"].append((f"which statement the {c['kind']} limits", PARSER))
    for c in found:
        if c["kind"] in ("date", *NEARBY):
            c["alone"] = not forces


def sentences(text, found):
    """Where each sentence starts and ends. A full stop inside a cue, as in "31 Jan. 2026", ends none."""
    out, start = [], 0
    for m in SENTENCE_END.finditer(text):
        if any(c["start"] < m.end() < c["end"] for c in found):
            continue
        out.append((start, m.end()))
        start = m.end()
    out.append((start, len(text)))
    return [(a, b) for a, b in out if text[a:b].strip()]


def limits_in(text, cues):
    """The cues in a text of one or more sentences, each clause within its own sentence."""
    found = cues_in(text, cues)
    for a, b in sentences(text, found):
        own = [c for c in found if a <= c["start"] < b]
        for c in own:
            c.update(start=c["start"] - a, end=c["end"] - a)
        clauses(text[a:b], own, cues["joining"])
        for c in own:
            c.update({k: c[k] + a for k in ("start", "end", "to") if k in c})
    return found


# Reading the document.


class Page:
    """The permitted parts of one document, with the headings above each line."""

    def __init__(self, source, sources, cues=None):
        self.doc = ex.Text(source, then="read it", manual="its text cannot be read here, so a person must read it")
        self.cues, self.source = cues, source
        self.parts, self.withheld, self.names, self.runs, self.elsewhere = ex.screened(self.doc, source, sources)
        self.read_sha256 = ex.read_sha256(self.doc, self.parts)
        self.hidden = set(self.withheld) | {n for a, b in source["ranges"] for n in range(a, b + 1)}
        self.above, stack = {}, []
        for first, last in self.parts:
            line = self.doc.line(first)
            if ex.HEADING.match(line):
                level = len(line.strip()) - len(line.strip().lstrip("#"))
                stack = [h for h in stack if h[0] < level]
                self.above[first] = [n for _, n in stack]
                stack.append((level, first))
            else:
                self.above[first] = [n for _, n in stack]

    def place(self, a, b):
        return {"text": self.doc.text[a:b], "chars": [a, b], "bytes": [self.doc.byte(a), self.doc.byte(b)],
                "lines": [self.doc.line_of(a), self.doc.line_of(b - 1)]}

    def part_of(self, a, b):
        first, last = self.doc.line_of(a), self.doc.line_of(b - 1)
        return next(((x, y) for x, y in self.parts if x <= first and last <= y), None)

    def around(self, a, b):
        """Each sentence that a passage touches, whole, so that nothing after a shortened quotation is missed."""
        first, last = self.part_of(a, b)
        text, original, _ = ex.mapped(self.doc, first, last)
        return [p for s in sentences(text, cues_in(text, self.cues))
                if (p := ex.trim(self.doc, *original(*s)))[0] < b and a < p[1]]

    def read(self, a, b):
        """The qualifiers of the text from a to b, which lies in one part."""
        text, starts, ends = ex.normalize(self.doc.text[a:b])
        out = []
        for c in limits_in(text, self.cues):
            entry = {"kind": c["kind"], "means": c["means"] and c["means"].replace("_", " "),
                     **self.place(a + starts[c["start"]], a + ends[c["end"] - 1])}
            entry.update({k: c[k] for k in ("day", "amount") if k in c})
            if "to" in c:
                entry["clause"] = self.place(*ex.trim(self.doc, a + starts[c["start"]], a + ends[c["to"] - 1]))
            entry.update(inside=c["inside"], **({"alone": c["alone"]} if "alone" in c else {}))
            entry["unresolved"] = [{"what": what, "settled_by": who} for what, who in c["unresolved"]]
            out.append(entry)
        return out

    def outside(self, claims):
        """The limits that may reach beyond their own sentence, each with that sentence: in a heading, in a sentence
        that is no claim, or in a claim (claimed) with nothing in it to limit."""
        out = []
        for first, last in self.parts:
            text, original, _ = ex.mapped(self.doc, first, last)
            heading = bool(ex.HEADING.match(self.doc.line(first)))
            for s in sentences(text, cues_in(text, self.cues)):
                a, b = ex.trim(self.doc, *original(*s))
                claimed = any(a < y and x < b for x, y in claims)
                for q in self.read(a, b):
                    if claimed and not heading and not q.get("alone"):
                        continue
                    if q["kind"] in ("condition", "exception") or (
                            heading and q["kind"] in (*LIMITS, "negation", "amount")) or (
                            q["kind"] in NEARBY and q["alone"]) or (
                            q["kind"] == "date" and (q["means"] or "").startswith("effective")):
                        out.append({**q, "sentence": self.place(a, b), "heading": heading, "claimed": claimed,
                                    "section": first if heading else (self.above[first] or [None])[-1]})
        return out


def quoted(page, passage):
    """For each place of a claim's quotation in the lines it gives, where they may be read: the sentences it touches."""
    a, b = passage["lines"]
    if b > len(page.doc.starts):
        return []
    start = page.doc.first(a)
    text = page.doc.text[start:page.doc.ends[b - 1]]
    pattern = r"\s+".join(re.escape(w) for w in passage["quote"].split())
    at = [(start + m.start(), start + m.end()) for m in re.finditer(pattern, text) if tc.whole(text, *m.span())]
    return list(dict.fromkeys(tuple(page.around(*x)) for x in at if page.part_of(*x)))


# Comparing.

def aspects(qualifiers):
    """What limits a claim, by aspect, in a form that can be compared."""
    out = {}
    for q in qualifiers:
        kind, value = q["kind"], q["text"]
        if kind == "modality":
            value = q["means"]
        elif kind == "threshold":
            value = f"{q['means']} {q['amount'] or 'an amount that is not given'}"
        elif kind == "amount":
            value = q["amount"]
        elif kind == "date":
            kind, value = f"date, {q['means'] or 'role not known'}", q["day"] or q["text"]
        elif "clause" in q:
            value = q["clause"]["text"]
        if "sentence" in q and kind in (*NEARBY, "amount"):   # outside the claim, the cue alone does not say of what
            value = q["sentence"]["text"]
        out.setdefault(kind.replace("_", " "), set()).add(tc.spaced(value).casefold())
    return out


def effective(qualifiers):
    """The days on which a claim starts and ends, None for a date that names no day."""
    return tuple([q["day"] for q in qualifiers if q["kind"] == "date" and q["means"] == f"effective {w}"]
                 for w in ("from", "until"))


COUNTED = ("condition", "exception", "negation")


def left_out(quotes, statement, exception):
    """What limits the source's sentences and is not in the claim's own words, with the number of the claim it is in. A
    person words a condition or an exception anew, so for those only their number counts. quotes: for each sentence its
    number and its qualifiers, also of the passages behind the claim's exception. exception: the qualifiers of that
    exception, or None when this source gives it none."""
    mine = aspects(statement + (exception or []))
    have = {k: sum(q["kind"] == k for q in statement + (exception or [])) for k in COUNTED}
    if exception is not None:   # the same exception may stand in both, so the larger number counts
        have["exception"] = max(sum(q["kind"] == "exception" for q in x) for x in (statement, exception))
        have["exception"] = max(have["exception"], 1)
    out, counted = [], {k: [] for k in COUNTED}
    for n, qualifiers in quotes:
        for q in qualifiers:
            if q["kind"] in COUNTED:
                counted[q["kind"]].append(f"in claim {n}: {q['kind']}: \"{tc.spaced(q.get('clause', q)['text'])}\"")
        for aspect, values in sorted(aspects(qualifiers).items()):
            if aspect not in COUNTED:
                out += [f"the claim's own words leave out what its source says in claim {n}: {aspect}: \"{v}\""
                        for v in sorted(values - mine.get(aspect, set()))]
    for aspect, places in counted.items():
        if len(places) > have[aspect]:
            says = "; ".join(places)
            out.append(f"the claim's own words give {have[aspect]} of the {len(places)} here: {says}" if have[aspect]
                       else f"the claim's own words leave out what its source says {says}")
    return out


# Running.

def digest(report):
    return hashlib.sha256(json.dumps(report, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def examine(sources_path, cues_path, chosen, candidates_path, claim_path):
    sources = tc.read_sources(sources_path)
    cues = read_cues(cues_path)
    source = ex.permitted_original(sources, chosen, "read")
    page = Page(source, sources, cues)
    hit = ex.screen(page.names, page.runs)
    if any(hit(p) for p in cues["phrases"]):
        raise Invalid("a phrase in the cues file repeats restricted material; ask the steward to remove it")
    skipped, to_review = ex.withheld_notes(source, sources, page.withheld, page.elsewhere)
    spans, origin = {}, {}
    if candidates_path:
        found, sha256, items, seal = ex.read_candidates(candidates_path, sources)
        if found["id"] != chosen:
            raise Invalid("the candidates report is about another source")
        if seal is None:
            to_review.append("extraction was skipped in the candidates report, so no claim was read from it; write a "
                             "claim by hand and give it with --claim")
        then = ex.read_json(candidates_path, "candidates report")[1]["source"].get("read_sha256")
        if then is None:
            to_review.append("the candidates report does not say what could be read then; run extract.py again if the "
                             "restrictions changed")
        elif then != page.read_sha256:
            raise Invalid("what may be read of the source has changed since the candidates report; run extract.py "
                          "again")
        if ex.check_items(found, sha256, items, sources)[0]:
            raise Invalid("the candidates report does not replay against the source; run extract.py again")
        for i in items:
            if i["label"] == "claim":
                spans.setdefault(tuple(i["chars"]), []).append(f"candidate {i['n']}")
        origin["candidates"] = seal
    claim, quotes = None, []
    if claim_path:
        claim = tc.read_claim(claim_path, sources)
        passages = [("basis", p) for p in claim["basis"]]
        passages += [("exception basis", p) for p in (claim["exception"] or {"basis": []})["basis"]]
        for k, (what, p) in enumerate(passages, 1):
            if p["source"] != chosen:
                continue
            places = quoted(page, p)
            if not places:
                to_review.append(f"passage {k} of the claim was not read: its quotation is not at its lines, or the "
                                 "lines are withheld; run trace_claim.py")
                continue
            if len(places) > 1:
                to_review.append(f"passage {k} of the claim fits {len(places)} places in its lines, and each was "
                                 "read; a person says which one the claim rests on")
            for at in dict.fromkeys(s for place in places for s in place):
                if f"claim passage {k}" not in spans.setdefault(at, []):
                    spans[at].append(f"claim passage {k}")
                quotes.append((what, at))
        if not any(p["source"] == chosen for _, p in passages):
            raise Invalid("the claim quotes nothing from this source")
        origin["claim"] = claim["id"]
    above = {}
    for span in spans:
        first = page.part_of(*span)[0]
        above[span] = page.above[first] + ([first] if ex.HEADING.match(page.doc.line(first)) else [])

    def limits(q, span):
        """Whether this limit outside the claim may limit it by where it stands."""
        a, b = q["sentence"]["chars"]
        return not (q["kind"] == "date" and not q["heading"]) and not (a < span[1] and span[0] < b) and (
            q["section"] in above[span] if q["heading"] else q["section"] == (above[span] or [None])[-1])

    outside = [q for q in page.outside(list(spans)) if q["kind"] == "date" or any(limits(q, span) for span in spans)
               or not (q["claimed"] or q["kind"] in NEARBY and not q["heading"])]
    entries = []
    for n, (span, names) in enumerate(sorted(spans.items()), 1):
        near = [k for k, q in enumerate(outside, 1) if limits(q, span)]
        qualifiers = page.read(*span)
        open_points = [(q["text"], u) for q in qualifiers for u in q["unresolved"]]
        forces = {q["means"] for q in qualifiers if q["kind"] == "modality"}
        if len(forces) > 1:
            open_points.append((", ".join(sorted(forces)), {"what": "which of these the claim states",
                                                            "settled_by": PARSER}))
        starts, ends = effective(qualifiers)
        if clash([d for d in starts if d], [d for d in ends if d]):
            open_points.append((", ".join(d for d in starts + ends if d), {
                "what": "which period the effective dates give", "settled_by": PERSON}))
        open_points += [(outside[k - 1]["text"], {
            "what": f"whether this {outside[k - 1]['kind']} outside the claim (outside {k}) limits it",
            "settled_by": PERSON}) for k in near]
        entries.append({"n": n, "from": names, **page.place(*span), "headings": [
            page.doc.line(h).strip() for h in above[span]], "qualifiers": qualifiers, "near": near,
            "reading": reading(len(open_points), sum(q["kind"] in LIMITS for q in qualifiers)),
            "unresolved": [{"cue": cue, **u} for cue, u in open_points]})
    for e in entries:
        to_review += [f"claim {e['n']}: \"{tc.spaced(u['cue'])}\": {u['what']}; settled by {u['settled_by']}"
                      for u in e["unresolved"]]
    tied = {k for e in entries for k in e["near"]}
    to_review += [f"outside {k}: \"{tc.spaced(q['text'])}\" (lines {q['lines'][0]}-{q['lines'][1]}), "
                  f"{(q['means'] or q['kind']).replace('_', ' ')}, stands apart from the claims; a person says "
                  "which ones it limits" for k, q in enumerate(outside, 1) if k not in tied]
    # Never where: the place of withheld text stays out of the report.
    if any(n in page.hidden for a, b in spans for n in (page.part_of(a, b)[0] - 1, page.part_of(a, b)[1] + 1)):
        to_review.append("withheld text stands next to a claim that was read, and may limit it; a person with access "
                         "must check")
    if claim:
        number = {tuple(e["chars"]): e["n"] for e in entries}
        exception = claim["exception"] if any(what != "basis" for what, _ in quotes) else None
        to_review += left_out([(number[span], page.read(*span)) for span in dict.fromkeys(at for _, at in quotes)],
                              own_words(claim["statement"], cues),
                              own_words(exception["statement"], cues) if exception else None)
    if not entries:
        to_review.append("no claim was read; this does not show that the source makes none")
    report = {"qualifiers": REPORT_VERSION,
              "source": {"id": source["id"], "title": source["title"], "version": source["version"],
                         "sha256": page.doc.sha256, "read_sha256": page.read_sha256},
              "cues": {k: cues[k] for k in ("file", "sha256", "approved_by", "language")}, "origin": origin,
              "parser": "none was run", "note": NOTE, "skipped": skipped, "claims": entries, "outside": outside,
              "to_review": list(dict.fromkeys(to_review))}
    report["digest"] = digest(report)
    return report, page


def own_words(text, cues):
    """The cues in a claim's own wording, which has no place in the document."""
    text = unicodedata.normalize("NFC", text)
    return [{"kind": c["kind"], "means": c["means"] and c["means"].replace("_", " "), "day": c.get("day"),
             "text": text[c["start"]:c["end"]], "amount": c.get("amount"),
             **({"clause": {"text": text[c["start"]:c["to"]]}} if "to" in c else {})}
            for c in limits_in(text, cues)]


def console(report):
    s = report["source"]
    lines = [f"Source {s['id']} ({s['title']}, {s['version']}): "
             + ex.plural(len(report["claims"]), "claim", "claims") + f" read. {NOTE}"]
    for e in report["claims"]:
        lines.append(f"{e['n']}. {e['reading'].upper()} lines {e['lines'][0]}-{e['lines'][1]}: \"{e['text']}\"")
        for q in e["qualifiers"]:
            more = q.get("day") or q.get("amount") or (f"\"{q['clause']['text']}\"" if "clause" in q else "")
            lines.append(f"   {q['kind'].replace('_', ' ')}{', ' + q['means'] if q['means'] else ''}: "
                         f"\"{q['text']}\"{' = ' + more if more else ''}")
    lines += [f"SKIPPED {line}" for line in report["skipped"]]
    lines += [f"TO REVIEW {line}" for line in report["to_review"]]
    return "".join(tc.visible(line) + "\n" for line in lines)


def run(args):
    if os.path.lexists(args.report):
        raise Invalid("the report path already exists; nothing is replaced")
    report, page = examine(args.sources, args.cues, args.source, args.candidates, args.claim)
    summary = console(report)
    tc.refuse_repeats("report", [*tc.strings(report), summary], page.names, page.runs)
    ex.write_report(report, args.report, "--compare reads", "read fewer claims at once")
    return (1 if report["to_review"] else 0), summary


def one_claim(path, number, sources, which):
    """A claim of an earlier report, once its text and every place in it are checked against the file."""
    _, report = ex.read_json(path, f"{which} report")
    bad = Invalid(f"the {which} report is not one this tool wrote, or it was edited")
    if not isinstance(report, dict) or report.get("qualifiers") != REPORT_VERSION:
        raise bad
    seal = report.pop("digest", None)
    if seal != digest(report):
        raise bad
    entry = next((e for e in report["claims"] if str(e["n"]) == number), None)
    if entry is None:
        raise Invalid(f"the {which} report has no claim with that number")
    if report["source"]["id"] not in sources:
        raise Invalid(f"the {which} report's source is not in the sources record")
    source = ex.permitted_original(sources, report["source"]["id"], "read")
    if ex.check_items(source, report["source"]["sha256"], [entry, *entry["qualifiers"]], sources)[0]:
        raise Invalid(f"the {which} report does not replay against its source; run the tool again")
    if Page(source, sources).read_sha256 != report["source"].get("read_sha256"):
        raise Invalid(f"what may be read of the source has changed since the {which} report; run the tool again")
    apart = [k for k, q in enumerate(report["outside"], 1) if q["kind"] == "date"
             and (q["means"] or "").startswith("effective")
             and not (q["chars"][0] < entry["chars"][1] and entry["chars"][0] < q["chars"][1])]
    limits, dates = aspects(entry["qualifiers"]), bool(apart)
    limits.update({f"{kind}, outside the claim": v for kind, v in aspects(
        report["outside"][k - 1] for k in sorted({*entry["near"], *apart})).items()})
    return entry, dates, report["cues"]["sha256"], limits


def compare(args):
    try:
        if args.on is not None and datetime.date.fromisoformat(args.on).isoformat() != args.on:
            raise ValueError
    except ValueError:
        raise Invalid("--on must be a day, such as 2026-01-31") from None
    sources = tc.read_sources(args.sources)
    first, second = (one_claim(args.compare[i], args.compare[i + 1], sources, w)
                     for i, w in ((0, "first"), (2, "second")))
    lines, code = [], 0
    for name, (entry, *_) in (("FIRST", first), ("SECOND", second)):
        lines.append(f"{name} {entry['reading'].upper()}: \"{entry['text']}\"")
        lines += [f"   unresolved: \"{tc.spaced(u['cue'])}\": {u['what']}; settled by {u['settled_by']}"
                  for u in entry["unresolved"]]
        code |= bool(entry["unresolved"])
    if first[2] != second[2]:
        code = 1
        lines.append("The two reports used different cues files, so a difference, or none, may come from the cues.")
    a, b = first[3], second[3]
    for aspect in sorted({*a, *b}):
        if a.get(aspect) != b.get(aspect):
            code = 1
            lines.append(f"DIFFERS {aspect}: first {listed(a.get(aspect))}; second {listed(b.get(aspect))}")
    if a == b:
        lines.append("No difference was found in what the cues show. This does not show that the two mean the same.")
    if args.on:
        for name, (entry, dates, *_) in (("FIRST", first), ("SECOND", second)):
            starts, ends = effective(entry["qualifiers"])
            unsure = any(d["unresolved"] for d in entry["qualifiers"] if d["kind"] in ("date", "vague_date"))
            state = coverage(starts, ends, args.on, unsure)
            code |= state != "covered" or dates
            lines.append(f"{name} on {args.on}, by its own dates: {state}" + (
                "; an effective date outside the claim may change this, and a person decides" if dates else ""))
    return code, "".join(tc.visible(line) + "\n" for line in lines)


def listed(values):
    return ", ".join(f"\"{v}\"" for v in sorted(values)) if values else "none"


class Arguments(tc.Arguments):
    needs = "--sources with --cues, --source, --report and --candidates or --claim, or with --compare"


def main(argv=None):
    parser = Arguments(description=__doc__.splitlines()[0])
    parser.add_argument("--sources", required=True)
    for name in ("--cues", "--source", "--report", "--candidates", "--claim", "--on"):
        parser.add_argument(name)
    parser.add_argument("--compare", nargs=4, metavar=("FIRST", "N", "SECOND", "M"))
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
    try:
        if args.compare:
            code, summary = compare(args)
        elif args.cues and args.source and args.report and (args.candidates or args.claim) and args.on is None:
            code, summary = run(args)
        else:
            raise Invalid("give --cues, --source, --report and --candidates or --claim; or --compare")
    except Invalid as exc:
        print(f"ERROR {tc.visible(str(exc))}", file=sys.stderr)
        return 2
    sys.stdout.write(summary)
    return code


if __name__ == "__main__":
    sys.exit(main())
