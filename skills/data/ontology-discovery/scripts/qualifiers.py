#!/usr/bin/env python3
"""Find what may limit each claim in one permitted document: conditions, exceptions, negation, force, amounts and dates,
each with its place in the original file. It finds approved words. It settles nothing: a person confirms every limit.

    uv run --no-project --python=">=3.11" python qualifiers.py --sources SOURCES.toml --cues CUES.toml --source ID --report NEW.json \\
        [--candidates CANDIDATES.json] [--claim CLAIM.toml | --claims PATH...] [--authority AUTHORITY.toml]
    uv run --no-project --python=">=3.11" python qualifiers.py --compare FIRST.json N SECOND.json M --sources SOURCES.toml [--on DAY]
    a PDF source also needs: --with pypdf==7.4.2

SOURCES is the record trace_claim.py reads. CUES (ontology-cues/1, templates/cues.toml) holds the approved words, by
what they do. Leave approved_by out while nobody has approved them: the report is then a draft and says so. With
--authority, the roster of check_request.py, a person who may not approve is refused. The report keeps the state of the
approval: none, not checked, or checked. The roster cannot say that a person did approve, and approved words confirm no
limit. Give at least one of
  --candidates  a report of extract.py: each sentence that a claim candidate in it touches is read whole
  --claim       a claim for trace_claim.py: each sentence that a passage quoted from this source touches is read whole,
                also for the claim's exception, and each limit that is not found in the claim's own words is listed.
                A passage over several blocks (paragraphs, headings, or records of a .csv or .tsv file) is read block by
                block, and the report says so
  --claims      many claims about this source, as files and folders. The document is read for all of them together, and what stands in no
                claim is listed once for all of them. The console gives counts for each claim, and of the lines to review
                only the notes, such as open points and what could not be read, and the first kind below (first in the
                report); the report holds them all, and the counts. quoted_by names the claims that quote a part of each sentence. A
                sentence is listed too unless every claim quotes all the limits in it. At least one must rest on this source; one that does
                not is named under SKIPPED and not read. Give only claims that one route allows: the
                report shows them side by side. Nothing is kept from one run for the next
The tool needs no spaCy. Restricted lines, and lines that repeat restricted material, are not read, as in extract.py.

For each claim the report gives its text and place, the headings above it, and the approved words in it (qualifiers):
  modality    obligation, no obligation, prohibition, permission or recommendation
  negation    a word such as "not" that no longer cue explains
  condition, exception   with the rest of its sentence, because the words do not show where it ends
  threshold   above, at least, below or at most, with the amount beside it; nothing is converted
  amount      any other amount with a unit, such as "two approvals"
  date        its role (effective from, effective until, recorded, available) and the day, when it names just one
  vague date  a time that names no day, such as "next month"
A cue whose date or amount cannot be read is listed without one. A cue inside a longer one is listed under it (inside).
settled_by says who can answer. A trained parser may propose what a negation, a condition or an exception reaches; a
person confirms it. Only a person can say the rest.

The report also lists each sentence and heading that holds such words, in a claim or not (sentences). It stands beside
a claim when it is a heading above the claim, or in the same section, or in the text under one of those headings or
before the first one. Every cue counts as a limit, except the force of an obligation, a permission or a recommendation.
The reading of a claim is
  to confirm          it holds a limit, or states two different forces
  limits beside it    it holds none, and something beside it does
  no limit found      neither does. This does not show that the claim holds without conditions
When text of the document was withheld the report says so, because it may hold a limit. For a
file whose name ends in .html, .htm or .xhtml, the console of a run that writes a report says that tags and widths are
read as words, unless that line would repeat restricted material. The report does not say it, nor does --compare.

A claim's own words are compared with the sentences that it quotes from. to_review lists the cues not found in them:
  quoted                 first, the cues that the claim quotes itself
  beside its quotation   then those in the rest of a sentence that it quotes from
The tool looks for the cue and does not know whether the claim says the same in other words: a person compares them. Of
conditions, exceptions and negations it compares only the number, so another one can stand for the one that is lost. When
the same limit stands several times and the claim gives it less often, the line is of the first kind if one of them is quoted. A
word such as "from" or "effective" beside which no date could be read is not listed here, because nobody can tell whether it
limits the claim. It stays among the limits to confirm, and with --claims the console counts those that a claim quotes.

--compare shows two claims, such as a rule and its later version, from two reports (or one, twice): what limits each,
what stands beside each, and what differs. With --on it says whether the dates found in each cover a day (the days named
are included). It first checks both against the files. It refuses a report when what may be read of the source has
changed since, and says when the two reports used different cues. It never says that two claims mean the same.

Exit codes: 0 done, nothing to confirm; 1 done, and to_review (or the comparison) lists what to confirm; 2 invalid input
or an existing report: nothing is written. An error names a field and a position, never a value from the inputs.
"""
import bisect
import collections
import datetime
import hashlib
import itertools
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
PERSON, PARSER = "a person", "a person; a trained parser may propose an answer"
NOTE = ("Each entry is a candidate for review, and a person confirms every limit: what it limits, and where it ends. "
        "No cue does not show that a claim holds without conditions. No parser was run.")
ENDS, CLOSES = ".!?\u2026", "\"'\u2019\u201d)]"         # what ends a sentence, and what may close after it
SENTENCE_END = re.compile(rf"[{ENDS}]+[{re.escape(CLOSES)}]*(?=\s)")
COUNTED = ("condition", "exception", "negation")   # these reach further than their own words
FORCE = ("obligation", "permission", "recommendation")
QUOTED, BESIDE = "quoted", "beside its quotation"
PARTS = 24           # the most further parts in the amount of a threshold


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


def reading(own, beside):
    """What may be said of a claim that holds this many limits, with this many sentences beside it that hold one."""
    return "to confirm" if own else "limits beside it" if beside else "no limit found"


def coverage(starts, ends, day, unsure):
    """Whether the effective dates found in a claim cover a day."""
    if unsure or len(starts) > 1 or len(ends) > 1 or (starts and ends and starts[0] > ends[0]):
        return "cannot be said"
    if not starts and not ends:
        return "no dates found"
    if starts and day < starts[0]:
        return "not started"
    if ends and day > ends[0]:
        return "ended"
    return "inside the dates found"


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


def expanded(text):
    """The text with each letter that ignoring case turns into two or three written out, such as \u00df as ss, and the
    place each letter comes from. The dotted capital I stays, because the patterns match it themselves."""
    if text.isascii():
        return text, range(len(text))
    out, at = [], []
    for i, ch in enumerate(text):
        fold = ch.casefold()
        out.append(fold if len(fold) > 1 and ch != "\u0130" else ch)
        at += [i] * len(out[-1])
    return "".join(out), at


def pattern_of(phrase):
    """The pattern for the words of a phrase, however wide the space between them, in a text that is expanded."""
    return re.escape(expanded(phrase)[0]).replace(r"\ ", r"\s+")


def either(phrases):
    return "|".join(pattern_of(p) for p in sorted(phrases, key=len, reverse=True)) or r"(?!)"


def read_cues(path):
    data, sha256 = tc.toml_and_digest(path, "cues file")
    tc.fields(data, "the cues file", ("cues", "language", *PLAIN, *GROUPS, "number_words", "units", "months"),
              ("approved_by",))
    if data["cues"] != CUES_VERSION:
        raise Invalid(f"the cues file must say cues = \"{CUES_VERSION}\"")
    if not isinstance(data["language"], str) or not ex.LANGUAGE.fullmatch(data["language"]):
        raise Invalid("the cues file's language must be a two- or three-letter language code, such as en")
    out = {"language": data["language"], "approved_by": tc.text(data["approved_by"], "the cues file's approved_by") if "approved_by" in data else None,
           "file": os.path.basename(path), "sha256": sha256}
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
    numbers, units = (phrase_list(data[k], f"the cues file's {k}") for k in ("number_words", "units"))
    out["phrases"] = [p for g in (*groups.values(), *months, numbers, units) for p in g]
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

    out["unit"] = re.compile(rf"[$€£%]|\b(?:{either(units)})\b", re.IGNORECASE)

    def amount(most):
        """An amount: a number with its units and further numbers. most: how many parts it and each of its numbers may have."""
        # A run of digits is read whole (++). Otherwise a long code could be cut into numbers in a great many ways, and
        # each two digits more would take four times as long.
        number = rf"(?:\d++(?:[.,]\d++){{0,{most}}}|(?:{either(numbers)})\b)"
        return (rf"(?:(?:[$€£]|(?:{either(units)})\b)\s?)?[-+\u2212]?(?:[$€£]\s?)?{number}"
                rf"(?:[\s-]?(?:{number}|%|(?:{either(units)})\b)){{0,{most}}}")

    # A plain amount takes a whole row of numbers at once. A phrase such as "{amount} or more" that does not follow the
    # row would try again from each number in it, so there the row has a limit.
    whole, limited = amount(""), amount(PARTS)
    out["matchers"] = [("date", None, matcher("{date}", date(written), limited)),
                       ("amount", None, matcher("{amount}", date(written), whole))]
    out["alone"] = []   # the words of a cue without its value, so that one that cannot be read is listed and not lost
    for (kind, means), phrases in groups.items():
        for p in phrases:
            if ("{date}" in p) != (kind == "date") or ("{amount}" in p and kind != "threshold") or \
                    p.count("{date}") + p.count("{amount}") > 1:
                raise Invalid(f"the cues file's {kind}: every date phrase holds one {{date}}, only a threshold phrase "
                              "may hold {amount}, and only once")
            out["matchers"].append((kind, means, matcher(p, date(month), limited)))
            if "{" in p:
                words = max((w.strip() for w in re.split(r"\{(?:date|amount)\}", p)), key=len)
                if not words:
                    raise Invalid(f"the cues file's {kind}: a phrase needs words beside {{date}} or {{amount}}")
                out["alone"].append((kind, means, matcher(words, "", "")))
    return out


def matcher(phrase, date, amount):
    """The pattern for one phrase. Its group named slot holds the date or amount."""
    date = date.replace(r"([./-])", r"(?P<sep>[./-])").replace(r"\1", r"(?P=sep)")
    parts = [pattern_of(p) for p in re.split(r"\{(?:date|amount)\}", phrase)]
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


def overlap(spans):
    """Whether one of many (start, end) shares a character with the text from a to b, or holds the place a when b is a,
    without looking at each of them."""
    spans = sorted(spans)
    starts, reach = [a for a, _ in spans], list(itertools.accumulate((b for _, b in spans), max))

    def found(a, b):
        i = bisect.bisect_left(starts, b)
        return i > 0 and reach[i - 1] > a
    return found


def cues_in(text, cues):
    """The cues in one stretch of text, as dicts with start and end. A cue inside a longer one goes under it; cues over
    the same words, or that overlap in part, each stay."""
    words, at = expanded(text)

    def cue(kind, means, m, slot):
        a, b = (m.span("slot") if slot else (0, 0))
        return {"kind": kind, "means": means, "start": at[m.start()], "end": at[m.end() - 1] + 1,
                "value": text[at[a]:at[b - 1] + 1] if slot else None, "inside": []}

    found = []
    for kind, means, pattern in cues["matchers"]:
        for m in pattern.finditer(words):
            if kind == "amount" and not cues["unit"].search(m["slot"]):
                continue   # a number alone may count anything, such as a chapter
            found.append(cue(kind, means, m, "slot" in pattern.groupindex))
    read = {}
    for c in found:
        read.setdefault((c["kind"], c["means"]), []).append((c["start"], c["end"]))
    read = {key: overlap(spans) for key, spans in read.items()}
    for kind, means, pattern in cues["alone"]:
        found += [c for c in (cue(kind, means, m, False) for m in pattern.finditer(words))
                  if (kind, means) not in read or not read[kind, means](c["start"], c["end"])]
    # A date with a role says more than the same date alone.
    roles = {(c["start"], c["end"]) for c in found if c["means"]}
    found = [c for c in found if c["kind"] != "date" or c["means"] or (c["start"], c["end"]) not in roles]
    found.sort(key=lambda c: (c["start"], -c["end"]))
    top, near = [], []
    for c in found:
        near = [t for t in near if t["end"] > c["start"]]       # the others end before this one, so they cannot hold it
        outer = next((t for t in near if t["start"] <= c["start"] and c["end"] <= t["end"]
                      and (t["start"], t["end"]) != (c["start"], c["end"])), None)
        # A plain force such as "may only" does not hide the limit in it.
        if outer is None or (outer["means"] in FORCE and c["means"] not in FORCE):
            top.append(c)
            near.append(c)
        elif c["kind"] != "amount":
            outer["inside"].append(text[c["start"]:c["end"]])
    for c in top:
        if c["kind"] == "date":
            c["day"], c["why"] = day_of(c["value"], cues) if c["value"] else (None, "no date could be read beside it")
    return top


def sentences(text, found):
    """Where each sentence starts and ends. A full stop inside a cue, as in "31 Jan. 2026", ends none."""
    out, start, inside = [], 0, overlap((c["start"], c["end"]) for c in found)
    for m in SENTENCE_END.finditer(text):
        if inside(m.end(), m.end()):
            continue
        out.append((start, m.end()))
        start = m.end()
    out.append((start, len(text)))
    return [(a, b) for a, b in out if text[a:b].strip()]


def entry_of(c, text):
    """What a report says of one cue in a text, but for its place. rest: the text from a cue that reaches further than
    its own words."""
    return {"kind": c["kind"], "means": c["means"] and c["means"].replace("_", " "), "value": c["value"],
            **{k: c[k] for k in ("day", "why") if k in c}, "inside": c["inside"],
            **({"rest": tc.spaced(text[c["start"]:])} if c["kind"] in COUNTED else {}),
            "settled_by": PARSER if c["kind"] in COUNTED else PERSON}


def limiting(qualifiers):
    """The cues that may limit a claim: all but its plain force."""
    return [q for q in qualifiers if q["means"] not in FORCE]


# Reading the document.


class Page:
    """The permitted parts of one document, with the headings above each line."""

    def __init__(self, source, sources, cues=None):
        self.doc = ex.Text(source, then="read it", manual="its text cannot be read here, so a person must read it")
        self.cues, self.source = cues, source
        self.parts, self.withheld, self.names, self.runs, self.elsewhere = ex.screened(self.doc, source, sources)
        self.read_sha256 = ex.read_sha256(self.doc, self.parts)
        self.hidden = sorted({*self.withheld, *(n for a, b in source["ranges"] for n in range(a, b + 1))})
        self.above, stack, self.split = {}, [], {}
        for first, last in self.parts:
            line = self.doc.line(first)
            if self.doc.heading(first):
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
        """The part that holds a passage whole, or None."""
        found = self.parts_of(a, b)
        return found[0] if found and found[0][0] <= self.doc.line_of(a) and self.doc.line_of(b - 1) <= found[0][1] else None

    def parts_of(self, a, b):
        """The parts that a passage touches, or none when one of its lines may not be read."""
        first, last = self.doc.line_of(a), self.doc.line_of(b - 1)
        if bisect.bisect_left(self.hidden, first) < bisect.bisect_right(self.hidden, last):
            return []
        from_ = bisect.bisect_left(self.parts, first, key=lambda p: p[1])
        return self.parts[from_:bisect.bisect_right(self.parts, last, key=lambda p: p[0])]

    def around(self, a, b):
        """Each sentence that a passage touches, whole, so that nothing after a shortened quotation is missed."""
        return [p for part in self.parts_of(a, b) for p in self.sentences_of(part) if p[0] < b and a < p[1]]

    def sentences_of(self, part):
        """The place of each sentence in a part, worked out once."""
        if part not in self.split:
            text, original, _ = ex.mapped(self.doc, *part)
            self.split[part] = [ex.trim(self.doc, *original(*s)) for s in sentences(text, cues_in(text, self.cues))]
        return self.split[part]

    def read(self, a, b):
        """The qualifiers of the text from a to b, which lies in one part."""
        text, starts, ends = ex.normalize(self.doc.text[a:b])
        return [{**entry_of(c, text), **self.place(a + starts[c["start"]], a + ends[c["end"] - 1])}
                for c in cues_in(text, self.cues)]

    def sentences(self):
        """Each sentence that may be read and holds a limit, with the heading of its section, or its own line when it is
        a heading, or None before the first heading."""
        out = []
        for first, last in self.parts:
            section = first if self.doc.heading(first) else (self.above[first] or [None])[-1]
            for a, b in self.sentences_of((first, last)):
                qualifiers = self.read(a, b)
                if limiting(qualifiers):
                    out.append({**self.place(a, b), "section": section, "qualifiers": qualifiers})
        return out


def beside(entry, found):
    """The sentences with a limit that stand beside a claim, and may limit it by where they stand."""
    return [s for s in found if (s["section"] is None or s["section"] in entry["sections"])
            and not touches(s, entry["chars"])]


def touches(sentence, span):
    return sentence["chars"][0] < span[1] and span[0] < sentence["chars"][1]


def quoted(page, passage):
    """For each place of a claim's quotation in the lines it gives, where they may be read: the sentences it touches, the
    number of blocks that they stand in, and the place itself."""
    a, b = passage["lines"]
    if b > len(page.doc.starts):
        return []
    # Looked for ahead of each character, so that places which overlap are all found.
    words = r"\s+".join(re.escape(w) for w in passage["quote"].split())
    pattern = re.compile(f"(?=({words}))")
    out, hidden = [], page.hidden[bisect.bisect_left(page.hidden, a):bisect.bisect_right(page.hidden, b)]
    for first, last in zip((a, *(n + 1 for n in hidden)), (*(n - 1 for n in hidden), b)):
        if first > last:
            continue
        start = page.doc.first(first)       # no search over a withheld line, whose words could change what is found
        text = page.doc.text[start:page.doc.ends[last - 1]]
        for m in pattern.finditer(text):
            at, end = start + m.start(1), start + m.end(1)
            if tc.whole(text, *m.span(1)) and (parts := page.parts_of(at, end)):
                out.append((page.around(at, end), len(parts), (at, end)))
    return out


# Comparing.

def aspect(q):
    """What one cue says, as the aspect of a claim it is about and a value that can be compared."""
    kind, value = q["kind"].replace("_", " "), q["value"] or q["text"]
    if kind == "modality":
        value = q["means"]
    elif kind == "threshold":
        value = f"{q['means']} {q['value'] or 'an amount that was not read'}"
    elif kind == "date":
        kind, value = f"date, {q['means'] or 'role not known'}", q["day"] or q["text"]
    return kind, tc.spaced(q.get("rest") or value).casefold()


def aspects(qualifiers):
    out = {}
    for kind, value in map(aspect, qualifiers):
        out.setdefault(kind, set()).add(value)
    return out


def left_out(quotes, statement, exception, words):
    """What the source's sentences say and is not found in the claim's own words, with the number of the claim it is in, as
    (whether the claim quotes it, the line), the quoted ones first. words: the places of the claim's quotations. Each cue
    counts, so one limit does not stand for two; a force counts once. A person words a condition, an exception or a
    negation anew, so of those only the number is compared. quotes: for each sentence its number and its qualifiers,
    also of the passages behind the claim's exception. exception: the qualifiers of that exception, or None when this
    source gives it none."""
    def same(q):
        return q["kind"] if q["kind"] in COUNTED else aspect(q)
    have = collections.Counter(map(same, statement + (exception or [])))
    if exception is not None:   # the same exception may stand in both, so the larger number counts
        have["exception"] = max(1, *(sum(q["kind"] == "exception" for q in x) for x in (statement, exception)))
    places = {}
    for n, qualifiers in quotes:
        for q in qualifiers:
            if q["kind"] == "date" and not q["value"]:
                continue            # "from" without a date is no date that a claim could have lost
            kind, value = aspect(q)
            places.setdefault(same(q), []).append((any(a <= q["chars"][0] and q["chars"][1] <= b for a, b in words),
                                                   f"in claim {n}: {kind}: \"{q.get('rest') or value}\""))
    out = []
    for key, found in places.items():
        if key[0] == "modality":
            found = [max(found, key=lambda f: f[0])]
        # When some of them are missing, nobody can tell which: one that is quoted puts them all first.
        held = any(quoted for quoted, _ in found)
        says = "; ".join(line for _, line in found)
        if len(found) > have[key]:
            out.append((held, (QUOTED if held else BESIDE) + (
                f", but its own words give {have[key]} of the {len(found)} here: {says}" if have[key]
                else f", but not found in its own words: {says}")))
    return sorted(out, key=lambda line: not line[0])


# Running.

def digest(report):
    return hashlib.sha256(json.dumps(report, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def claims_from(paths, sources, chosen, many, page):
    """The claims to read, of which at least one quotes the source. None may repeat restricted material in its own
    words, also in those that the report leaves out."""
    files, claims, errors, wrong = tc.read_claims(paths, sources, many)
    for i, claim in claims:
        try:
            tc.refuse_words(claim, page.names, page.runs)
        except Invalid as exc:
            errors.append((i, exc))
    if errors and not many:
        raise errors[0][1]
    if errors or wrong:
        raise tc.all_wrong(files, errors, wrong)
    claims = [c for _, c in claims]
    if claims and not any(cites(c, chosen) for c in claims):
        raise Invalid("no claim rests on anything from this source" if many else "the claim rests on nothing from this source")
    return claims


def passages(claim):
    """The passages behind a claim and behind its exception, in the order of their numbers."""
    return [("basis", p) for p in claim["basis"]] + [
        ("exception basis", p) for p in (claim["exception"] or {"basis": []})["basis"]]


def cites(claim, chosen):
    return any(p["source"] == chosen for _, p in passages(claim))


def read_quotes(page, claim, chosen, who):
    """Each sentence that a claim's quotations touch, as (number of the passage, what it stands behind, place), what a
    person must know of the claim before its limits, and the place of each quotation."""
    quotes, words, notes = [], [], [f"{who}'s open point {i}: {p}" for i, p in enumerate(claim["open_points"], 1)]
    for k, (what, p) in enumerate(passages(claim), 1):
        if p["source"] != chosen:
            continue
        places = quoted(page, p)
        if not places:
            notes.append(f"passage {k} of {who} was not read: its quotation is not at its lines, or the "
                         "lines are withheld; run trace_claim.py")
            continue
        if len(places) > 1:
            notes.append(f"passage {k} of {who} fits {len(places)} places in its lines, and each was "
                         "read; a person says which one the claim rests on")
        if any(blocks > 1 for _, blocks, _ in places):
            notes.append(f"passage {k} of {who} runs over several blocks of text (paragraphs, headings or "
                         "records), and each was read by itself; a person says whether a limit in one reaches the others")
        quotes += [(k, what, at) for at in dict.fromkeys(s for place, *_ in places for s in place)]
        words += [place for *_, place in places]
    return quotes, notes, words


def quotes_limits(sentence, words):
    """Whether these places of a claim's quotations hold every limit of a sentence: the words of the cue, and for one that
    reaches further the rest of the sentence, but for the marks at its end."""
    text = sentence["text"]
    end = sentence["chars"][1] - (len(text) - len(text.rstrip(" \t\r\n" + ENDS + CLOSES)))
    return all(any(a <= q["chars"][0] and max(q["chars"][1], end if "rest" in q else 0) <= b for a, b in words)
               for q in limiting(sentence["qualifiers"]))


def unlinked(limits, spans, owners):
    """A line for each sentence with a limit that some claim does not quote. A sentence that a candidate holds is read
    with it. owners: for each claim of a run of many, the places of its quotations."""
    out = []
    for s in limits:
        held = [span for span in spans if touches(s, span)]
        partly = [cid for cid, words in owners.items() if any(touches(s, place) for place in words)]
        by = [cid for cid in partly if quotes_limits(s, owners[cid])]
        if not held:
            where = "in no claim that was read"
        elif owners and not partly:
            where = "in a candidate, and quoted by no claim that was read"
        elif owners and not by:
            where = f"in a sentence that {', '.join(partly)} quote{'s' * (len(partly) == 1)} without all its limits"
        elif len(by) < len(owners):
            where = f"in a sentence whose limits are quoted by {', '.join(by)} and by no other claim that was read"
        else:
            continue
        out.append(f"line {s['lines'][0]}, {where}: \"{tc.spaced(s['text'])}\"; a person "
                   f"says which {'other ' if by else ''}claims it limits")
    return out


def examine(sources_path, cues_path, chosen, candidates_path, claim_paths, authority_path=None, many=False):
    """The report on one document. With many, claim_paths names files and folders, and what stands in the document is
    listed once for all their claims."""
    sources = tc.read_sources(sources_path)
    cues = read_cues(cues_path)
    cues["approval"] = ex.approval(cues["approved_by"], authority_path, "cues file")
    source = ex.permitted_original(sources, chosen, "read")
    page = Page(source, sources, cues)
    hit = ex.screen(page.names, page.runs)
    if any(hit(p) for p in cues["phrases"]):
        raise Invalid("a phrase in the cues file repeats restricted material; ask the steward to remove it")
    skipped, to_review = ex.withheld_notes(source, sources, page.withheld, page.elsewhere, page.doc.broken)
    if cues["approval"] == "none":
        to_review.insert(0, ex.unapproved("cues file"))
    spans, origin = {}, {}
    if candidates_path:
        raw, read = ex.read_json(candidates_path, "report")
        found, sha256, items = ex.candidates_in(read, sources)
        seal = hashlib.sha256(raw).hexdigest() if read.get("extraction") == "done" else None
        if found["id"] != chosen:
            raise Invalid("the candidates report is about another source")
        if seal is None:
            to_review.append("extraction was skipped in the candidates report, so no claim was read from it; write a "
                             "claim by hand and give it with --claim")
        if ex.is_draft(read):
            to_review.append("nobody has approved the patterns that found the candidates")
        if read["source"].get("read_sha256") != page.read_sha256:
            raise Invalid("what may be read of the source has changed since the candidates report, or an earlier "
                          "extract.py wrote it; run extract.py again")
        if ex.check_items(found, sha256, items, sources)[0]:
            raise Invalid("the candidates report does not replay against the source; run extract.py again")
        for i in items:
            if i["label"] == "claim":
                for at in page.around(*i["chars"]):   # a candidate may stop before the end of its sentence
                    spans.setdefault(at, []).append(f"candidate {i['n']}")
        origin["candidates"] = seal
    claims, notes_of, quotes, words = claims_from(claim_paths, sources, chosen, many, page), {}, {}, {}
    if many:
        about = [c for c in claims if cites(c, chosen)]
        skipped += [f"the claim {c['id']} rests on nothing from this source, so it was not read" for c in claims if c not in about]
        claims, origin["claims"] = about, [c["id"] for c in about]
    elif claims:
        origin["claim"] = claims[0]["id"]
    for c in claims:
        quotes[c["id"]], notes_of[c["id"]], words[c["id"]] = read_quotes(page, c, chosen, f"the claim {c['id']}" if many else "the claim")
        for k, _, at in quotes[c["id"]]:
            name = f"claim {c['id']} passage {k}" if many else f"claim passage {k}"
            if name not in spans.setdefault(at, []):
                spans[at].append(name)
        to_review += notes_of[c["id"]]
    limits, entries = page.sentences(), []
    for n, (span, names) in enumerate(sorted(spans.items()), 1):
        first = page.part_of(*span)[0]
        sections = page.above[first] + ([first] if page.doc.heading(first) else [])
        entry = {"n": n, "from": names, **page.place(*span), "sections": sections,
                 "headings": [page.doc.line(h).strip() for h in sections], "qualifiers": page.read(*span)}
        own = limiting(entry["qualifiers"]) or len(forces(entry)) > 1
        entry["reading"] = reading(bool(own), len(beside(entry, limits)))
        if many:
            entry["quoted_by"] = [c for c, found in quotes.items() if any(at == span for *_, at in found)]
        entries.append(entry)
    # Never where: the place of withheld text stays out of the report.
    if page.hidden:
        to_review.append("text of this document was withheld, and may limit a claim; a person with access must check")
    told = {line for lines in notes_of.values() for line in lines}
    notes = [line for line in to_review if not (many and line in told)]
    number, counts, lost = {tuple(e["chars"]): e["n"] for e in entries}, {}, []
    for c in claims:
        found = quotes[c["id"]]
        exception = c["exception"] if any(what != "basis" for _, what, _ in found) else None
        spots = dict.fromkeys(at for *_, at in found)
        lines = left_out([(number[at], page.read(*at)) for at in spots], own_words(c["statement"], cues),
                         own_words(exception["statement"], cues) if exception else None, words[c["id"]])
        lost += [(quoted, f"the claim {c['id']}: {line}" if many else f"the claim: {line}") for quoted, line in lines]
        held = [entries[number[at] - 1] for at in spots]
        undated = {tuple(q["chars"]) for at in spots for q in page.read(*at) if q["kind"] == "date" and not q["value"]
                   and any(a <= q["chars"][0] and q["chars"][1] <= b for a, b in words[c["id"]])}
        counts[c["id"]] = {"quoted": sum(quoted for quoted, _ in lines), "beside_quotation": sum(not quoted for quoted, _ in lines),
                           "undated": len(undated), "to_confirm": sum(e["reading"] == "to confirm" for e in held),
                           "limits_beside": sum(bool(beside(e, limits)) for e in held)}
    first = [line for quoted, line in lost if quoted]
    to_review += first + [line for quoted, line in lost if not quoted]
    for e in entries:
        near = beside(e, limits)
        if e["reading"] == "to confirm":
            to_review.append(f"claim {e['n']}: a person confirms " + "; ".join(
                [said(q) for q in limiting(e["qualifiers"])]
                + (["which it states: " + ", ".join(sorted(forces(e)))] if len(forces(e)) > 1 else [])))
        if near:
            to_review.append(f"claim {e['n']}: a person says whether what stands beside it limits it: "
                             + some(near, "line {}", "sentence"))
    to_review += unlinked(limits, spans, words if many else {})
    if not entries:
        to_review.append("no claim was read; this does not show that the source makes none")
    report = {"qualifiers": REPORT_VERSION,
              "source": {"id": source["id"], "title": source["title"], "version": source["version"],
                         "sha256": page.doc.sha256, "read_sha256": page.read_sha256},
              "cues": {k: cues[k] for k in ("file", "sha256", "approved_by", "approval", "language")}, "origin": origin,
              "parser": "none was run", "note": NOTE, "skipped": skipped, "claims": entries, "sentences": limits,
              "notes": notes, **({"notes_of": notes_of, "counts": counts, "first": first} if many else {}), "to_review": list(dict.fromkeys(to_review))}
    report["digest"] = digest(report)
    return report, page


def forces(entry):
    return {q["means"] for q in entry["qualifiers"] if q["kind"] == "modality"}


def some(found, form, what):
    """The first lines of some sentences, and how many more there are."""
    more = len(found) - 5
    return ", ".join(form.format(s["lines"][0]) for s in found[:5]) + (
        f" and {ex.plural(more, f'more {what}', f'more {what}s')}" if more > 0 else "")


def own_words(text, cues):
    """The cues in a claim's own wording, which has no place in the document."""
    text = unicodedata.normalize("NFC", text)
    return [{**entry_of(c, text), "text": text[c["start"]:c["end"]]} for c in cues_in(text, cues)]


def said(q):
    """One cue in a line of text."""
    out = q["kind"].replace("_", " ") + (f", {q['means']}" if q["means"] else "")
    out += f": \"{tc.spaced(q.get('rest') or q['text'])}\""
    if q["kind"] == "date":
        out += f" = {q['day']}" if q["day"] else f" ({q['why']})"
        return out + ("" if q["means"] else " (no cue gives its role)")
    return out + (" (no amount could be read beside it)" if q["kind"] == "threshold" and not q["value"] else "")


def console(report):
    s = report["source"]
    read = (f"{ex.plural(len(report['counts']), 'claim', 'claims')} read, which quote from "
            f"{ex.plural(len(report['claims']), 'sentence', 'sentences')}" if "counts" in report
            else f"{ex.plural(len(report['claims']), 'claim', 'claims')} read")
    lines = [f"Source {s['id']} ({s['title']}, {s['version']}): {read}. {NOTE}",
             f"APPROVAL {ex.APPROVAL[report['cues']['approval']]}"]
    if "counts" in report:
        return "".join(tc.visible(line) + "\n" for line in (*lines, *in_short(report)))
    for e in report["claims"]:
        lines.append(f"{e['n']}. {e['reading'].upper()} lines {e['lines'][0]}-{e['lines'][1]}: \"{e['text']}\"")
        lines += [f"   {said(q)}" for q in e["qualifiers"]]
    lines += [f"SKIPPED {line}" for line in report["skipped"]]
    lines += [f"TO REVIEW {line}" for line in report["to_review"]]
    return "".join(tc.visible(line) + "\n" for line in lines)


def in_short(report):
    """What the console says of many claims: a line for each, and the lines to review that come first. The rest stays in
    the report, and the last line says how many there are."""
    for cid, n in report["counts"].items():
        yield (f"{cid}: not found in its own words: {n['quoted']} quoted, {n['beside_quotation']} beside its quotation; "
               f"date words without a date: {n['undated']} quoted; sentences "
               f"it quotes from: {n['to_confirm']} with limits to confirm, {n['limits_beside']} with limits beside them")
    yield from (f"SKIPPED {line}" for line in report["skipped"])
    told = {*report["notes"], *report["first"], *(n for notes in report["notes_of"].values() for n in notes)}
    told = [line for line in report["to_review"] if line in told]
    yield from (f"TO REVIEW {line}" for line in told)
    yield (f"TOTAL {ex.plural(len(report['counts']), 'claim', 'claims')}: {ex.plural(len(report['to_review']), 'line', 'lines')} "
           f"to review in the report, {len(told)} of them above")


def run(args):
    if os.path.lexists(args.report):
        raise Invalid("the report path already exists; nothing is replaced")
    report, page = examine(args.sources, args.cues, args.source, args.candidates, args.claims or args.claim or [],
                           args.authority, bool(args.claims))
    summary = console(report)
    tc.refuse_repeats("report", [*tc.strings(report), summary], page.names, page.runs)
    notice = tc.page_notice([args.source], {args.source: page.source})
    if not tc.repeated(summary + notice, page.names, page.runs):
        summary += notice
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
    page = Page(source, sources)
    if page.read_sha256 != report["source"].get("read_sha256"):
        raise Invalid(f"what may be read of the source has changed since the {which} report; run the tool again")
    return entry, report, page


def compare(args):
    try:
        if args.on is not None and datetime.date.fromisoformat(args.on).isoformat() != args.on:
            raise ValueError
    except ValueError:
        raise Invalid("--on must be a day, such as 2026-01-31") from None
    sources = tc.read_sources(args.sources)
    (*first, page), (*second, other_page) = (one_claim(args.compare[i], args.compare[i + 1], sources, w)
                                             for i, w in ((0, "first"), (2, "second")))
    lines, code, found, outside, began = [], 0, [], [], []
    for name, (entry, report) in (("FIRST", first), ("SECOND", second)):
        began.append(len(lines))
        near = beside(entry, report["sentences"])
        known = {tuple(s["chars"]) for s in near}
        rest = [s for s in report["sentences"] if tuple(s["chars"]) not in known and not touches(s, entry["chars"])]
        # An effective date may stand anywhere in the document, such as in a section of its own.
        dated = [s for s in rest if any(effective(s["qualifiers"]))]
        apart = len(rest) - len(dated)
        lines.append(f"{name} {entry['reading'].upper()}: \"{entry['text']}\"")
        lines += [f"   {said(q)}" for q in entry["qualifiers"]]
        lines += [f"   beside it: \"{tc.spaced(s['text'])}\"" for s in near]
        lines += [f"   elsewhere, with an effective date: \"{tc.spaced(s['text'])}\"" for s in dated]
        # The notes of the claims behind this sentence, and of those that stand behind none: nothing else would show them.
        placed = {c for e in report["claims"] for c in e.get("quoted_by", ())}
        own = [n for c, told in report.get("notes_of", {}).items() if c in entry.get("quoted_by", ()) or c not in placed
               for n in told]
        lines += [f"   note: {n}" for n in (*report["skipped"], *report["notes"], *own)]
        if report["cues"].get("approval") == "none":
            code = 1
            lines.append("   note: a draft: nobody has approved the cues that this report used")
        if apart > 0:
            lines.append(f"   its document holds {ex.plural(apart, 'more sentence', 'more sentences')} with a limit; "
                         "the report lists them")
        code |= entry["reading"] != "no limit found" or bool(rest or report["notes"] or own)
        # Two claims of one document may stand beside each other, which is no difference between them.
        other = [e for e, r in (first, second) if r["source"]["id"] == report["source"]["id"]]
        found.append({**aspects(entry["qualifiers"]), "beside the claim": {
            tc.spaced(s["text"]).casefold() for s in (*near, *dated)
            if not any(touches(s, e["chars"]) for e in other)}})
        outside.append(any(any(effective(s["qualifiers"])) for s in (*near, *dated)))
    began.append(len(lines))
    if first[1]["cues"]["sha256"] != second[1]["cues"]["sha256"]:
        code = 1
        lines.append("The two reports used different cues files, so a difference, or none, may come from the cues.")
    (a, b), same = found, True
    for aspect in sorted({*a, *b}):
        if (a.get(aspect) or set()) != (b.get(aspect) or set()):
            code, same = 1, False
            lines.append(f"DIFFERS {aspect}: first {listed(a.get(aspect))}; second {listed(b.get(aspect))}")
    if same and tc.spaced(first[0]["text"]).casefold() != tc.spaced(second[0]["text"]).casefold():
        code = 1
        lines.append("DIFFERS words: the cues show no difference, but the two sentences are worded differently; a "
                     "person compares them.")
    elif same:
        lines.append("No difference was found. This does not show that the two mean the same.")
    if args.on:
        for name, (entry, _), apart in zip(("FIRST", "SECOND"), (first, second), outside):
            starts, ends = effective(entry["qualifiers"])
            dates = [q for q in entry["qualifiers"] if q["kind"] in ("date", "vague_date")]
            unsure = any(not q.get("day") or not q["means"] for q in dates) or (
                len({tuple(q["chars"]) for q in dates}) < len(dates))   # one date in two lists has two roles
            state = coverage(starts, ends, args.on, unsure)
            code = 1
            lines.append(f"{name} on {args.on}, by the dates found in it: {state}; a person confirms" + (
                ", with the effective date outside the claim" if apart else ""))
    # What is restricted may have grown since the reports were written.
    text = "".join(tc.visible(line) + "\n" for line in lines)
    for p in (page, other_page):
        for which, a, b in (("first", *began[:2]), ("second", *began[1:])):
            tc.refuse_repeats(f"part of the comparison on the {which} report", lines[a:b], p.names, p.runs)
        tc.refuse_repeats("comparison", [*lines, text], p.names, p.runs)
    return code, text


def effective(qualifiers):
    """The days on which a claim starts and ends, by the dates found in it."""
    return tuple([q["day"] for q in qualifiers if q["kind"] == "date" and q["means"] == f"effective {w}"]
                 for w in ("from", "until"))


def listed(values):
    return ", ".join(f"\"{v}\"" for v in sorted(values)) if values else "none"


class Arguments(tc.Arguments):
    needs = "--sources with --cues, --source, --report and --candidates, --claim or --claims, or with --compare"


def main(argv=None):
    parser = Arguments(description=__doc__.splitlines()[0])
    parser.add_argument("--sources", required=True)
    for name in ("--cues", "--source", "--report", "--candidates", "--on", "--authority"):
        parser.add_argument(name)
    which = parser.add_mutually_exclusive_group()
    which.add_argument("--claim", action="append")
    which.add_argument("--claims", nargs="+", action="extend")
    parser.add_argument("--compare", nargs=4, metavar=("FIRST", "N", "SECOND", "M"))
    for stream, errors in ((sys.stdout, "backslashreplace"), (sys.stderr, "backslashreplace")):   # the same bytes on every host
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors=errors)
    args = parser.parse_args(argv)
    if args.claim and len(args.claim) > 1:
        parser.error("")
    try:
        if args.compare and any(value is not None for value in (
                args.cues, args.source, args.report, args.candidates, args.claim, args.claims, args.authority)):
            raise Invalid("--compare reads two reports; besides --sources and --on, give nothing else with it")
        if args.compare:
            code, summary = compare(args)
        elif args.cues and args.source and args.report and (args.candidates or args.claim or args.claims) and args.on is None:
            code, summary = run(args)
        else:
            raise Invalid("give --cues, --source, --report and --candidates, --claim or --claims; or --compare")
    except Invalid as exc:
        for line in str(exc).split("\n"):
            print(f"ERROR {tc.visible(line)}", file=sys.stderr)
        return 2
    sys.stdout.write(summary)
    return code


if __name__ == "__main__":
    sys.exit(main())
