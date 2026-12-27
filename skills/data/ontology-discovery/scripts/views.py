#!/usr/bin/env python3
"""Show each item once, with its place in every view, what is left out, and what each use can rely on. Nothing here
approves a model, merges two items or picks a parent.

    uv run --no-project --python=">=3.11" python views.py --sources SOURCES.toml --record VIEWS.toml --report REPORT.json
        [--previous EARLIER.json] [--candidates CANDIDATES.json]
    a PDF source also needs: --with pypdf==7.4.2

SOURCES is the sources record of trace_claim.py. Every piece of evidence is a passage in one of its sources, opened
and checked as trace_claim.py checks a claim's.

VIEWS (ontology-views/1, templates/views.toml):
  id, question
  [[item]]      one per thing, whatever the number of its views: id, label, and either [[item.definition]] passages or
                undefined, why there is no agreed definition. A department or a process step is an item too.
  [[view]]      one criterion for classifying (a facet): id, label, criterion (the question it answers) and strict,
                whether an item may have only one parent in it.
  [[place]]     an item's place in a view: item, view, under (its parent, another item), relation (how it belongs
                there) and [[place.basis]] passages. An item that is only a parent is at the top of that view.
  [[boundary]]  a domain, module or release: id, kind, label and holds, the items in it. It is never a view or a
                parent.
  [[term]]      one word with several meanings: label, state (open or agreed), glossary and decision (links relative to
                this file, with an optional #heading), and [[term.meaning]] tables, each an item and the context in
                which the word means it. Optionally [[term.counterexample]]: statement, fits and fails (items) and
                basis passages; and [[term.exception]]: statement, state (open or settled), affects (uses) and basis
                passages.
  [[omission]]  what is left out: what, kind ('excluded', left out on purpose, or 'uncovered', not looked at yet),
                reason, review_when (what brings it back), affects (uses; an uncovered part blocks them), and optionally
                the item and the view where it has no place.
  [[use]]       what the model is for: id, statement, needs (items) and views.
  [[phrase]]    the item that an approved pattern of extract.py stands for: pattern (its id) and item. Two patterns may
                stand for one item, and one phrase for two items when two patterns hold it.
Ids are unique across items, views, boundaries and uses. There is no way to write that two items are the same: that is
a decision for the ontology skill's mapping steps.

An item's place in a view has one standing:
  rejected    it is above itself, or the view is strict and it has a second parent. Every parent stays in the report,
              and the tool picks none.
  unverified  the evidence for it was not read, or is only an interview.
  for review  the view is not strict and it has several parents.
  stands      otherwise.
A use is ready to model when each item it needs is in each of its views, and this holds for that item and all above it
there: its place stands; its definition was read, and not only in an interview, and so was that of every item that
shares its label or a term record with it; each term record with it as a meaning is agreed, has links that resolve and a
counterexample, and the words of each were found; and it shares its label with no other item, unless a term record tells
them apart. An exception that affects the use must be settled, with evidence whose words were found, and no uncovered
omission may affect it. Otherwise the use is blocked, and the report says why. Ready is a judgment about evidence, never
permission to release.

An item that nothing is filed under needs an omission for each view it has no place in. A parent, such as a department,
does not: it belongs to its own view, and the report lists the views it is not in (not_in).

--candidates names a report of extract.py, whose items are checked against the document again: each must be what
extract.py writes for its place. The document is the same when its bytes are; its title and version are those of the
sources record. Every term stays in the report with its patterns, items and characters, short phrases inside a long one
included. Terms that overlap, and a term that stands for several items, are listed for the steward: the tool does not
pick the longest, and an overlap says nothing about how the items are related. It changes no place and no use.

--previous names an earlier report of this tool, which is not changed. Every difference between the two is listed,
except an item, view, boundary, use or phrase that is only new. The terms found in a document are not compared. What
this record does not have is named by its position in the earlier report, because its words may be restricted now. A
difference blocks each use that rests on it in either report. A use rests on the items it needs and all above them, with
their places in its views; on the label and definition of any other item that shares a label or a term record with one
of these; on each term with one of these as a meaning, or with an exception that affects it, as a whole; on each
omission that affects it or concerns one of these in its views; and on the version of each source that these cite. What
a report leaves out is not compared: a quotation that was not found, a link that does not resolve (the review list has a
line for each), and what a linked file says. Once a person has confirmed the changes, compare the next record with this
report.

A record that rests on restricted evidence is refused, and so is a report that would repeat restricted material, by
trace_claim.py's rules and limits. An error names the field and the position, never a value from the inputs.

Exit codes: 0 the report is written and nothing is left to settle; 1 it is written and lists what is (to_review);
2 invalid input or an existing report: nothing is written.
"""
import hashlib
import json
import os
import sys

import extract
import reconcile
import trace_claim as tc
from reuse import choice, distinct, each, label_words, passages, verified
from trace_claim import Invalid

RECORD_VERSION = "ontology-views/1"
REPORT_VERSION = "ontology-views-report/1"
BOUNDARIES = ("domain", "module", "release")
READY, BLOCKED = "ready to model", "blocked"


def standing(read, circular, strict, parents):
    """What an item's place in one view is worth: rejected, unverified, for review or stands."""
    if circular or (strict and parents > 1):
        return "rejected"
    if not read:
        return "unverified"
    return "for review" if parents > 1 else "stands"


# Reading the record.

def flag(value, where):
    if not isinstance(value, bool):
        raise Invalid(f"{where} must be true or false")
    return value


class Ids:
    """What each id in the record names. An id names one thing, so a module can never stand in for a view."""

    def __init__(self):
        self.kinds = {}

    def new(self, value, kind, where):
        if tc.ident(value, f"{where} id") in self.kinds:
            raise Invalid(f"{where} id is already the id of something else in the record")
        self.kinds[value] = kind
        return value

    def one(self, value, kind, where):
        found = self.kinds.get(value) if isinstance(value, str) else None
        if found != kind:
            article = "an" if found == "item" else "a"
            raise Invalid(f"{where} must be the id of {'an' if kind == 'item' else 'a'} {kind} in the record"
                          + (f"; it names {article} {found}" if found else ""))
        return value

    def many(self, value, kind, where, nonempty=True):
        out = distinct([self.one(v, kind, where) for v in each(value, where)], where)
        if nonempty and not out:
            raise Invalid(f"{where} must list at least one {kind}")
        return out


def tables(data, key, nonempty=False, name=None):
    """Each table of a list, with its name for messages."""
    name = name or f"{key} table"
    return [(t, f"{name} {i}") for i, t in enumerate(tc.table_list(data.get(key, []), key, nonempty), 1)]


def texts(table, where, *keys):
    return {k: tc.text(table[k], f"{where} {k}") for k in keys}


def read_term(t, where, ids, sources):
    tc.fields(t, where, ("label", "state", "glossary", "decision", "meaning"), ("counterexample", "exception"))
    term = {**texts(t, where, "label", "glossary", "decision"),
            "state": choice(t["state"], ("open", "agreed"), f"{where} state"),
            "meanings": [], "counterexamples": [], "exceptions": []}
    for m, w in tables(t, "meaning", True, f"{where} meaning"):
        tc.fields(m, w, ("item", "context"))
        term["meanings"].append({"item": ids.one(m["item"], "item", f"{w} item"), **texts(m, w, "context")})
    mine = [m["item"] for m in term["meanings"]]
    if len(set(mine)) != len(mine):
        raise Invalid(f"{where}: two meanings name one item, which would merge them; give each its own item")
    if len(mine) < 2:
        raise Invalid(f"{where} must give at least two meanings")
    for c, w in tables(t, "counterexample", name=f"{where} counterexample"):
        tc.fields(c, w, ("statement", "fits", "fails", "basis"))
        pair = {k: ids.one(c[k], "item", f"{w} {k}") for k in ("fits", "fails")}
        if pair["fits"] == pair["fails"] or not set(pair.values()) <= set(mine):
            raise Invalid(f"{w}: fits and fails must be two different meanings of the term")
        term["counterexamples"].append({**texts(c, w, "statement"), **pair, "basis": passages(c, "basis", w, sources)})
    for e, w in tables(t, "exception", name=f"{where} exception"):
        tc.fields(e, w, ("statement", "state", "affects", "basis"))
        term["exceptions"].append({**texts(e, w, "statement"),
                                   "state": choice(e["state"], ("open", "settled"), f"{w} state"),
                                   "affects": ids.many(e["affects"], "use", f"{w} affects", False),
                                   "basis": passages(e, "basis", w, sources)})
    return term


def read_omission(t, where, ids, there):
    tc.fields(t, where, ("what", "kind", "reason", "review_when", "affects"), ("item", "view"))
    if ("item" in t) != ("view" in t):
        raise Invalid(f"{where} must name both an item and a view, or neither")
    omission = {**texts(t, where, "what", "reason", "review_when"),
                "kind": choice(t["kind"], ("excluded", "uncovered"), f"{where} kind"),
                "item": ids.one(t["item"], "item", f"{where} item") if "item" in t else None,
                "view": ids.one(t["view"], "view", f"{where} view") if "view" in t else None,
                "affects": ids.many(t["affects"], "use", f"{where} affects", False)}
    if omission["item"] in there.get(omission["view"], ()):
        raise Invalid(f"{where}: its item has a place in that view")
    return omission


def read_record(path, sources):
    data = tc.read_toml(path, "views record")
    tc.fields(data, "the views record", ("views", "id", "question", "item", "view", "place", "use"),
              ("boundary", "term", "omission", "phrase"))
    if data["views"] != RECORD_VERSION:
        raise Invalid(f"the views record must say views = \"{RECORD_VERSION}\"")
    r = {"id": tc.ident(data["id"], "the record's id"), "question": tc.text(data["question"], "the question"),
         "folder": os.path.realpath(os.path.dirname(os.path.abspath(path))),
         "items": {}, "views": {}, "places": {}, "boundaries": [], "uses": []}
    ids = Ids()
    for t, w in tables(data, "item", True):
        tc.fields(t, w, ("id", "label"), ("definition", "undefined"))
        if ("definition" in t) == ("undefined" in t):
            raise Invalid(f"{w} must give either definition passages or undefined, why there is no agreed definition")
        r["items"][ids.new(t["id"], "item", w)] = {
            **texts(t, w, "label"),
            "undefined": tc.text(t["undefined"], f"{w} undefined") if "undefined" in t else None,
            "definition": passages(t, "definition", w, sources) if "definition" in t else []}
    for t, w in tables(data, "view", True):
        tc.fields(t, w, ("id", "label", "criterion", "strict"))
        r["views"][ids.new(t["id"], "view", w)] = {**texts(t, w, "label", "criterion"),
                                                   "strict": flag(t["strict"], f"{w} strict")}
    for t, w in tables(data, "boundary"):
        tc.fields(t, w, ("id", "kind", "label", "holds"))
        kind = choice(t["kind"], BOUNDARIES, f"{w} kind")
        r["boundaries"].append({"id": ids.new(t["id"], kind, w), "kind": kind, **texts(t, w, "label"),
                                "holds": ids.many(t["holds"], "item", f"{w} holds")})
    for t, w in tables(data, "use", True):
        tc.fields(t, w, ("id", "statement", "needs", "views"))
        r["uses"].append({"id": ids.new(t["id"], "use", w), **texts(t, w, "statement"),
                          "needs": ids.many(t["needs"], "item", f"{w} needs"),
                          "views": ids.many(t["views"], "view", f"{w} views")})
    for t, w in tables(data, "place", True):
        tc.fields(t, w, ("item", "view", "under", "relation", "basis"))
        key = ids.one(t["item"], "item", f"{w} item"), ids.one(t["view"], "view", f"{w} view")
        under = ids.one(t["under"], "item", f"{w} under")
        beside = r["places"].setdefault(key, [])
        if any(p["under"] == under for p in beside):
            raise Invalid(f"{w} gives an item the same parent in the same view as an earlier table")
        beside.append({"under": under, **texts(t, w, "relation"), "basis": passages(t, "basis", w, sources),
                       "where": w})
    r["up"] = {v: {i: {p["under"] for p in found} for (i, view), found in r["places"].items() if view == v}
               for v in r["views"]}
    r["there"] = {v: set(up).union(*up.values()) for v, up in r["up"].items()}   # with those that are only parents
    r["terms"] = [read_term(t, w, ids, sources) for t, w in tables(data, "term")]
    r["omissions"] = [read_omission(t, w, ids, r["there"]) for t, w in tables(data, "omission")]
    r["phrases"] = {}
    for t, w in tables(data, "phrase"):
        tc.fields(t, w, ("pattern", "item"))
        if tc.ident(t["pattern"], f"{w} pattern") in r["phrases"]:
            raise Invalid(f"{w} gives a pattern that an earlier table has; a pattern stands for one item")
        r["phrases"][t["pattern"]] = ids.one(t["item"], "item", f"{w} item")
    return r


def supported(items):
    """Whether evidence was read that is more than an interview."""
    return verified(items) and any("interview" not in t for t in items)


# Following the places.

def circular(up):
    """The items that are above themselves. up: the parents of each item that has any, in one view."""
    below = {}
    for i, over in up.items():
        for u in over:
            below.setdefault(u, []).append(i)
    # From the top down, take each item once all its parents are taken. What is left is a loop, or lies below one.
    left = {i: len(over) for i, over in up.items()}
    todo = [u for u in below if u not in up]
    while todo:
        for i in below.get(todo.pop(), ()):
            left[i] -= 1
            if not left[i]:
                todo.append(i)
    rest = {i: over for i, over in up.items() if left[i]}
    return {i for i in rest if i in above(rest, i)}


def above(up, iid):
    """Every item reached by going up from this one."""
    seen, todo = set(), list(up.get(iid, ()))
    while todo:
        i = todo.pop()
        if i not in seen:
            seen.add(i)
            todo += up.get(i, ())
    return seen


def path(up, iid):
    """The items above this one, from the top down, as far as each has one parent."""
    out = {}
    while len(over := up.get(iid, ())) == 1:
        (iid,) = over
        if iid in out:
            break
        out[iid] = True
    return list(out)[::-1]


# What to review.

def same_label(label):
    """What two labels have in common when they count as the same."""
    return tuple(label_words(label)) or label


def shared_labels(r):
    """The items and boundaries that share a label, group by group, and whether two items in the group are told apart by
    no term record that covers them all."""
    groups = {}
    for iid, i in [*r["items"].items(), *((b["id"], b) for b in r["boundaries"])]:
        groups.setdefault(same_label(i["label"]), []).append(iid)
    told = [{m["item"] for m in t["meanings"]} for t in r["terms"]]
    out = []
    for ids in groups.values():
        items = {i for i in ids if i in r["items"]}
        untold = len(items) > 1 and not any(items <= t for t in told)
        if untold or items and len(items) < len(ids):
            out.append((ids, untold))
    return out


def copied(term, r, sources):
    """Whether the term's decision record repeats the definition of one of its meanings, and is not its source."""
    try:
        raw = tc.read_regular(tc.inside(r["folder"], term["decision"].partition("#")[0], "link"), tc.SOURCE_LIMIT)
        body = raw.decode("utf-8")
    except (Invalid, OSError, ValueError):
        return False
    own = hashlib.sha256(raw).hexdigest()
    return any(tc.leaks(body, p["quote"]) for m in term["meanings"] for p in r["items"][m["item"]]["definition"]
               if sources[p["source"]]["sha256"] != own)


class Evidence:
    """Opens the record's passages, and collects what a person must review about them."""

    def __init__(self, sources):
        self.sources = sources
        self.docs = {sid: tc.Document(s) for sid, s in sources.items()
                     if s["kind"] != "workbook" or tc.withheld_whole(s, sources)}
        self.names, self.runs = tc.restricted_material(sources, self.docs)
        self.notes = []

    def open(self, items, where, alone=True):
        """The report's entry for each passage. alone: whether evidence from interviews alone is to be reviewed."""
        out = [tc.trace(p, self.sources, self.docs, self.runs) for p in items]
        if any(t["status"] == "withheld" for t in out):
            raise Invalid(f"{where} rests on restricted evidence; leave it out, or record it for an audience that may "
                          "read that evidence; nothing was written")
        self.notes += [f"{where}: passage {i} is {t['status']}" for i, t in enumerate(out, 1)
                       if t["status"] != "verified"]
        if alone and out and all("interview" in t for t in out):
            self.notes.append(f"{where} rests only on interviews; it needs an authoritative source before anyone "
                              "accepts it")
        return out


def show_items(r, evidence):
    """The report's entry for each item, with its place in each view."""
    loops = {view: circular(up) for view, up in r["up"].items()}
    entries = []
    for n, (iid, i) in enumerate(r["items"].items(), 1):
        entry = {"id": iid, "label": i["label"], "definition": evidence.open(i["definition"], f"item table {n}"),
                 "undefined": i["undefined"], "places": [],
                 "not_in": [v for v, there in r["there"].items() if iid not in there],
                 "held_by": {k: [b["id"] for b in r["boundaries"] if b["kind"] == k and iid in b["holds"]]
                             for k in BOUNDARIES}}
        for view, v in r["views"].items():
            found = r["places"].get((iid, view))
            if not found:
                continue
            up = [{"under": p["under"], "relation": p["relation"], "basis": evidence.open(p["basis"], p["where"])}
                  for p in found]
            entry["places"].append({
                "view": view, "path": path(r["up"][view], iid), "parents": up,
                "standing": standing(all(supported(p["basis"]) for p in up), iid in loops[view], v["strict"], len(up))})
        entries.append(entry)
    return entries, loops


def show_terms(r, evidence):
    """The report's entry for each term."""
    blocked = tc.unreadable_links(evidence.sources)
    entries = []
    for n, t in enumerate(r["terms"], 1):
        where = f"term table {n}"
        links = {k: t[k] if tc.link_resolves(t[k], r["folder"], blocked) else None for k in ("glossary", "decision")}
        evidence.notes += [f"{where}: its {k} link does not resolve" for k, link in links.items() if link is None]
        if t["state"] == "open":
            evidence.notes.append(f"{where} is open: its meanings stay apart until its decision is made")
        elif not t["counterexamples"]:
            evidence.notes.append(f"{where} is agreed, and no counterexample shows the meanings apart")
        if links["decision"] and copied(t, r, evidence.sources):
            evidence.notes.append(f"{where}: its decision record repeats a definition; link to the definition instead")
        meanings = []
        for m in t["meanings"]:
            in_views = [v for v in r["views"] if m["item"] in r["there"][v]]
            meanings.append({**m, "views": in_views})
            if not in_views:
                evidence.notes.append(f"{m['item']} is a meaning of {where} and has no place in any view")
        entry = {"label": t["label"], "state": t["state"], **links, "meanings": meanings}
        for key, name in (("counterexamples", "counterexample"), ("exceptions", "exception")):
            entry[key] = [{**x, "basis": evidence.open(x["basis"], f"{where} {name} {k}", False)}
                          for k, x in enumerate(t[key], 1)]
        evidence.notes += [f"exception {k} of {where} is open: {x['statement']}"
                           for k, x in enumerate(t["exceptions"], 1) if x["state"] == "open"]
        entries.append(entry)
    return entries


def place_notes(r, entries, loops):
    """What to review about the items' places, definitions and labels."""
    notes = [f"{e['id']} has no definition: {e['undefined']}" for e in entries if e["undefined"]]
    for e in entries:
        for p in e["places"]:
            view, up = p["view"], [q["under"] for q in p["parents"]]
            if e["id"] in loops[view]:
                notes.append(f"{e['id']} is above itself in {view}")
            if len(up) > 1:
                kind = "strict view" if r["views"][view]["strict"] else "view"
                notes.append(f"{e['id']} has {len(up)} parents in the {kind} {view} ({', '.join(up)}); its steward "
                             "decides, and nothing is picked")
    tops = {p["under"] for ps in r["places"].values() for p in ps}
    said = {(o["item"], o["view"]) for o in r["omissions"]}
    notes += [f"{iid} has no place in {view}, and no omission says why" for iid in r["items"] if iid not in tops
              for view in r["views"] if (iid, view) not in r["places"] and (iid, view) not in said]
    return notes


def rests_on(report):
    """What each use rests on: the items it needs and all above them, each with its view."""
    up = {}
    for i in report["items"]:
        for p in i["places"]:
            up.setdefault(p["view"], {})[i["id"]] = [q["under"] for q in p["parents"]]
    return {u["id"]: {(i, view) for view in u["views"] for need in u["needs"]
                      for i in {need} | above(up.get(view, {}), need)} for u in report["uses"]}


def set_apart(items, entries, terms):
    """These items, and each other one that shares a label or a term record with one of them."""
    labels = {same_label(e["label"]) for e in entries if e["id"] in items}
    told = [{m["item"] for m in t["meanings"]} for t in terms]
    return items.union({e["id"] for e in entries if same_label(e["label"]) in labels}, *(t for t in told if t & items))


def cited(what):
    """The sources that the passages somewhere in this entry cite, and those they were compiled from."""
    if isinstance(what, dict):
        return cited(list(what.values())) | {what[k]["source"] for k in ("locator", "compiled_from") if k in what}
    return set().union(*map(cited, what)) if isinstance(what, (list, tuple)) else set()


def readiness(r, use, reached, entries, terms, shared):
    """Why the use cannot be modelled yet; nothing when it can. reached: what it rests on."""
    by_id = {e["id"]: e for e in entries}
    chain = {i for i, _ in reached}
    why = [f"{i} has no place in {view}" for view in use["views"] for i in use["needs"] if i not in r["there"][view]]
    why += [f"{i}'s place in {p['view']} is {p['standing']}" for i in chain for p in by_id[i]["places"]
            if (i, p["view"]) in reached and p["standing"] != "stands"]
    why += [f"the definition of {i} has not been read, or only in an interview"
            for i in set_apart(chain, entries, terms) if not supported(by_id[i]["definition"])]
    why += [f"{i} shares its label with another item, and no term record tells them apart"
            for ids, untold in shared if untold for i in chain.intersection(ids)]
    for n, t in enumerate(terms, 1):
        if chain & {m["item"] for m in t["meanings"]}:
            why += [f"term table {n} is open"] * (t["state"] == "open")
            why += [f"term table {n} has a link that does not resolve"] * (None in (t["glossary"], t["decision"]))
            why += [f"term table {n} has no counterexample"] * (not t["counterexamples"])
            why += [f"counterexample {k} of term table {n} has not been read" for k, x in
                    enumerate(t["counterexamples"], 1) if not verified(x["basis"])]
        why += [f"exception {k} of term table {n} is " + ("open" if x["state"] == "open" else "settled, and its "
                "evidence has not been read") for k, x in enumerate(t["exceptions"], 1)
                if use["id"] in x["affects"] and (x["state"] == "open" or not verified(x["basis"]))]
    why += [f"omission table {n} is not covered" for n, o in enumerate(r["omissions"], 1)
            if o["kind"] == "uncovered" and use["id"] in o["affects"]]
    return sorted(set(why))


# Phrases in a document.

def as_written(doc, entry, k):
    """Whether item k of a candidates report is what extract.py writes for its place."""
    label, ids = entry.get("label"), entry.get("patterns")
    if label not in extract.LABELS or not isinstance(ids, list) or not ids \
            or not all(isinstance(p, str) and tc.ID.fullmatch(p) for p in ids):
        return False
    written = {**extract.item(doc, label, *entry["chars"], set(ids)), "n": k}
    # Compared as JSON: Python holds true, 1 and 1.0 for equal.
    return json.dumps(entry, sort_keys=True) == json.dumps(written, sort_keys=True)


def read_terms(path, sources):
    """The source of a candidates report, and its terms in order, checked against the document."""
    source, sha256, items, extraction = extract.read_candidates(path, sources)
    if extraction is None:
        raise Invalid("the candidates report holds no extraction")
    code, _ = extract.check_items(source, sha256, items, sources)
    if code:
        raise Invalid("the candidates report does not match the document and its restrictions now; "
                      "extract.py --replay says which items")
    doc = extract.Text(source)
    before = None
    for k, entry in enumerate(items, 1):
        if not as_written(doc, entry, k):
            raise Invalid(f"the candidates report's item {k} is not as extract.py writes it")
        place = (entry["chars"], extract.LABELS.index(entry["label"]))
        if before and place <= before:
            raise Invalid(f"the candidates report's item {k} is there twice or out of order")
        before = place
    return source, extraction, [{key: entry[key] for key in ("text", "chars", "lines", "patterns")}
                                for entry in items if entry["label"] == "term"]


def show_phrases(r, path, sources):
    """The report's entry for the terms of a document, and what a person must check or decide about them."""
    source, extraction, terms = read_terms(path, sources)
    groups, end = [], -1
    for n, t in enumerate(terms, 1):
        t.update(n=n, items=list(dict.fromkeys(r["phrases"][p] for p in t["patterns"] if p in r["phrases"])))
        if t["chars"][0] >= end:
            groups.append([])
        groups[-1].append(t)
        end = max(end, t["chars"][1])
    notes = [f"pattern {p} stands for no item in the record"
             for p in dict.fromkeys(p for t in terms for p in t["patterns"] if p not in r["phrases"])]
    elsewhere = extract.screened(extract.Text(source), source, sources)[-1]
    if elsewhere:   # as in extract.py's own report
        notes.append(extract.SCREEN_NOTE)
    overlaps = [g for g in groups if len(g) > 1 or len(g[0]["items"]) > 1]
    for g in overlaps:
        said = "; ".join(f"{t['n']} \"{tc.spaced(t['text'])}\" ({', '.join(t['items']) or 'no item'})" for t in g)
        first, last = g[0]["lines"][0], max(t["lines"][1] for t in g)
        where = f"line {first}" if first == last else f"lines {first}-{last}"
        notes.append(f"{where} can be read in more than one way: {said}. The "
                     "steward decides which is meant; nothing is merged or placed")
    return {"source": {"id": source["id"], "title": source["title"], "version": source["version"],
                       "sha256": source["sha256"]}, "candidates_sha256": extraction,
            "terms": terms, "overlaps": [[t["n"] for t in g] for g in overlaps]}, notes


# An earlier report.

def facts(report):
    """Each thing a report records: {(kind, id or position): (the thing, the uses that rest on it)}."""
    if any(type(report[k]) is not list for k in ("items", "by_view", "boundaries", "terms", "omissions", "uses",
                                                       "sources")):
        raise TypeError
    reached = rests_on(report)
    apart = {u: set_apart({i for i, _ in on}, report["items"], report["terms"]) for u, on in reached.items()}

    def uses(items, view=None):
        return {u for u, on in reached.items() if any(i in items and view in (None, v) for i, v in on)}

    out = {("record", k): (report["record"][k], set()) for k in ("id", "question")}
    for i in report["items"]:
        out["item", i["id"]] = ([i[k] for k in ("label", "definition", "undefined")],
                                {u for u, items in apart.items() if i["id"] in items})
        parents = {p["view"]: sorted(p["parents"], key=lambda q: q["under"]) for p in i["places"]}
        for view in [v["id"] for v in report["by_view"] if v["id"] not in i["not_in"]]:
            out["place", (i["id"], view)] = parents.get(view), uses({i["id"]}, view)   # None at the top of the view
    for v in report["by_view"]:
        out["view", v["id"]] = v, {u for u, on in reached.items() if v["id"] in {w for _, w in on}}
    for b in report["boundaries"]:
        out["boundary", b["id"]] = b, set()
    for u in report["uses"]:
        out["use", u["id"]] = [u[k] for k in ("statement", "needs", "views")], {u["id"]}
    for pattern, item in report.get("phrases", {}).items():   # an earlier report may have none
        out["phrase", pattern] = item, set()
    for n, t in enumerate(report["terms"], 1):
        affected = {u for x in t["exceptions"] for u in x["affects"]}
        meanings = [(m["item"], m["context"]) for m in t["meanings"]]
        out["term", n] = {**t, "meanings": meanings}, uses({m["item"] for m in t["meanings"]}) | affected
    for n, o in enumerate(report["omissions"], 1):
        out["omission", n] = o, uses({o["item"]}, o["view"]) | set(o["affects"])
    for s in report["sources"]:
        out["source", s["id"]] = s, set().union(*(on for what, on in out.values() if s["id"] in cited(what)))
    return out


def since(before, report):
    """Each difference between the earlier report and this one, with the uses that rest on it in either."""
    old, new = facts(before), facts(report)
    out, number = [], {}
    # Terms and omissions have no id, so each is matched with one that is the same.
    for kind in ("term", "omission"):
        left = [n for k, n in new if k == kind]
        for key in [key for key in old if key[0] == kind]:
            same = next((n for n in left if new[kind, n][0] == old[key][0]), None)
            if same is None:
                out.append((f"{kind} {key[1]} of the previous report is not in this record as it was", old[key][1]))
            else:
                left.remove(same)
        out += [(f"{kind} table {n} is not in the previous report as it is here", new[kind, n][1]) for n in left]
    for (kind, key), (was, touched) in old.items():
        if kind in ("term", "omission"):
            continue
        number[kind] = number.get(kind, 0) + 1
        name = f"{key[0]}'s place in {key[1]}" if kind == "place" else f"the {kind} {key}"
        if (kind, key) in new:
            if was != new[kind, key][0]:
                out.append((f"{name} is not as it was in the previous report", touched | new[kind, key][1]))
        elif kind == "source":   # whatever cited it is not as it was, and is listed
            continue
        elif kind != "place":
            out.append((f"{kind} {number[kind]} of the previous report is not in this record", touched))
        elif ("item", key[0]) in new and ("view", key[1]) in new:   # else the line for the item or the view says it
            out.append((f"{name} was in the previous report and is gone", touched))
    out += [(f"{key[0]}'s place in {key[1]} is not in the previous report", touched)
            for (kind, key), (_, touched) in new.items()
            if kind == "place" and (kind, key) not in old and ("item", key[0]) in old]
    return out


# The report.

def examine(sources_path, record_path, previous_path=None, candidates_path=None):
    sources = tc.read_sources(sources_path)
    r = read_record(record_path, sources)
    earlier, before = (reconcile.read_sealed(previous_path, "views", REPORT_VERSION) if previous_path
                       else (None, None))
    evidence = Evidence(sources)
    entries, loops = show_items(r, evidence)
    terms = show_terms(r, evidence)
    shared = shared_labels(r)
    report = {"views": REPORT_VERSION, "record": {"id": r["id"], "question": r["question"]},
              **({"previous": {"sha256": earlier}} if earlier else {}),
              "by_view": [{"id": view, **v} for view, v in r["views"].items()], "items": entries,
              "boundaries": r["boundaries"], "terms": terms, "omissions": r["omissions"], "uses": r["uses"],
              "sources": [{k: s[k] for k in ("id", "title", "version", "sha256")} for sid, s in sources.items()
                          if sid in cited([entries, terms])],
              "phrases": r["phrases"]}
    reached, changes = rests_on(report), []
    why = {u["id"]: readiness(r, u, reached[u["id"]], entries, terms, shared) for u in r["uses"]}
    if before:
        try:
            changes = since(before, report)
        except (AttributeError, KeyError, TypeError):   # sealed, and still not in the form this tool writes
            raise Invalid("the previous report is not one this tool wrote") from None
    for note, touched in changes:
        for u in touched & set(why):   # the use may be gone too
            why[u].append(note)
    for u in r["uses"]:
        u.update(state=BLOCKED if why[u["id"]] else READY, blocked_by=why[u["id"]],
                 leaves_out=[o["what"] for o in r["omissions"] if u["id"] in o["affects"]])
    review = place_notes(r, entries, loops) + evidence.notes
    review += [f"{', '.join(ids)} share a label; they stay separate things" for ids, _ in shared]
    review += [f"not covered: {o['what']}: {o['reason']} Review when: {o['review_when']}" for o in r["omissions"]
               if o["kind"] == "uncovered"]
    review += [f"the use {u['id']} is blocked: {w}" for u in r["uses"] for w in u["blocked_by"]]
    review += [f"{note}; a person must confirm it" for note, _ in changes]
    document, notes = show_phrases(r, candidates_path, sources) if candidates_path else (None, [])
    if r["phrases"] and not candidates_path:
        notes = ["the record's phrases were not looked for: no candidates report was given"]
    review += notes
    if tc.unread_workbooks(sources):
        review.append(tc.WORKBOOK_NOTE)
    report.update({"document": document} if document else {}, to_review=review)
    return report, evidence.names, evidence.runs


def console(report):
    label = {i["id"]: i["label"] for i in report["items"]}
    views = {v["id"]: v["label"] for v in report["by_view"]}
    lines = [f"{report['record']['id']}: {report['record']['question']}"]
    for i in report["items"]:
        lines.append(f"{i['label']} ({i['id']})")
        for p in i["places"]:
            where = " > ".join(label[x] for x in p["path"]) or " or ".join(label[q["under"]] for q in p["parents"])
            worth = "" if p["standing"] == "stands" else f" ({p['standing']})"
            lines.append(f"  {views[p['view']]}: {where}{worth}")
        lines += [f"  not in {views[v]}" for v in i["not_in"]]
        lines += [f"  {kind}: {', '.join(held)}" for kind, held in i["held_by"].items() if held]
    lines += [f"left out ({o['kind']}): {o['what']}: {o['reason']} Review when: {o['review_when']}"
              for o in report["omissions"]]
    lines += [f"use {u['id']}: {u['state'].upper()}: {u['statement']}" for u in report["uses"]]
    lines += [f"to review: {line}" for line in report["to_review"]]
    lines.append("Nothing here is approved, and ready to model is not permission to release.")
    return "".join(tc.visible(line) + "\n" for line in lines)


def run(sources_path, record_path, report_path, previous_path=None, candidates_path=None):
    report, names, runs = examine(sources_path, record_path, previous_path, candidates_path)
    summary = console(report)
    tc.refuse_repeats("report", [*tc.strings(report), summary], names, runs)
    data = reconcile.sealed(report)
    if len(data) > extract.REPORT_LIMIT:
        raise Invalid(f"the report would be larger than {extract.REPORT_LIMIT} bytes; split the record; nothing was "
                      "written")
    extract.write_new(report_path, data, "report")
    return (1 if report["to_review"] else 0), summary


class Arguments(tc.Arguments):
    needs = "--sources, --record and --report, each with one path (--previous and --candidates may follow)"


def main(argv=None):
    parser = Arguments(description=__doc__.splitlines()[0])
    for name in ("sources", "record", "report"):
        parser.add_argument(f"--{name}", required=True)
    parser.add_argument("--previous")
    parser.add_argument("--candidates")
    for stream, errors in ((sys.stdout, "backslashreplace"), (sys.stderr, "backslashreplace")):   # the same bytes on every host
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors=errors)
    args = parser.parse_args(argv)
    try:
        code, summary = run(args.sources, args.record, args.report, args.previous, args.candidates)
    except Invalid as exc:
        print(f"ERROR {tc.visible(str(exc))}", file=sys.stderr)
        return 2
    sys.stdout.write(summary)
    return code


if __name__ == "__main__":
    sys.exit(main())
