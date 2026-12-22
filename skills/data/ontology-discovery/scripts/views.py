#!/usr/bin/env python3
"""Show each item once, with its place in every view, what is left out, and what each use can rely on. Nothing here
approves a model, merges two items or picks a parent.

    uv run --no-project python views.py --sources SOURCES.toml --record VIEWS.toml --report REPORT.json
        [--previous EARLIER.json]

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
  [[omission]]  what is left out: what, kind (excluded on purpose, or uncovered), reason, review_when (what brings it
                back), affects (uses), and optionally the item and the view where it has no place.
  [[use]]       what the model is for: id, statement, needs (items) and views.
Ids are unique across items, views, boundaries and uses. There is no way to write that two items are the same: that is
a decision for the ontology skill's mapping steps.

An item's place in a view has one standing:
  rejected    it is above itself, or the view is strict and it has a second parent. Every parent stays in the report,
              and the tool picks none.
  unverified  the evidence for it was not read, or is only an interview.
  for review  the view is not strict and it has several parents.
  stands      otherwise.
A use is ready to model when each item it needs is in each of its views, and this holds for that item and all above it
there: its place stands; its definition was read, and not only in an interview; each term record with it as a meaning is
agreed, has links that resolve and counterexamples whose words were found; and it shares its label with no other item,
unless a term record tells them apart. An exception that affects the use must be settled, with evidence whose words were
found, and no uncovered omission may affect it. Otherwise the use is blocked, and the report says why. Ready is a
judgment about evidence, never permission to release.

An item that nothing is filed under needs an omission for each view it has no place in. A parent, such as a department,
does not: it belongs to its own view, and the report lists the views it is not in (not_in).

--previous names an earlier report of this tool, which is not changed. Whatever it recorded and this record does not, or
not in the same way, is listed: by its id when this record has it too, and otherwise by its position there, because its
words may be restricted now. Such a change blocks each use it touches. Once a person has confirmed the changes, compare
the next record with this report.

A record that rests on restricted evidence is refused, and so is a report that would repeat restricted material, by
trace_claim.py's rules and limits. An error names the field and the position, never a value from the inputs.

Exit codes: 0 the report is written and nothing is left to settle; 1 it is written and lists what is (to_review);
2 invalid input or an existing report: nothing is written.
"""
import hashlib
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
              ("boundary", "term", "omission"))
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

def shared_labels(r):
    """The items and boundaries that share a label, group by group, and whether two items in the group are told apart by
    no term record that covers them all."""
    groups = {}
    for iid, i in [*r["items"].items(), *((b["id"], b) for b in r["boundaries"])]:
        groups.setdefault(tuple(label_words(i["label"])) or i["label"], []).append(iid)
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


def readiness(r, use, entries, terms, shared):
    """Why the use cannot be modelled yet, nothing when it can; and the items it rests on, each with its view."""
    by_id = {e["id"]: e for e in entries}
    why, reached = [], set()
    for view in use["views"]:
        for iid in use["needs"]:
            if iid not in r["there"][view]:
                why.append(f"{iid} has no place in {view}")
            reached |= {(i, view) for i in {iid} | above(r["up"][view], iid)}
    chain = {i for i, _ in reached}
    why += [f"{i}'s place in {p['view']} is {p['standing']}" for i in chain for p in by_id[i]["places"]
            if (i, p["view"]) in reached and p["standing"] != "stands"]
    why += [f"the definition of {i} has not been read, or only in an interview" for i in chain
            if not supported(by_id[i]["definition"])]
    why += [f"{i} shares its label with another item, and no term record tells them apart"
            for ids, untold in shared if untold for i in chain.intersection(ids)]
    for n, t in enumerate(terms, 1):
        if chain & {m["item"] for m in t["meanings"]}:
            why += [f"term table {n} is open"] * (t["state"] == "open")
            why += [f"term table {n} has a link that does not resolve"] * (None in (t["glossary"], t["decision"]))
            why += [f"counterexample {k} of term table {n} has not been read" for k, x in
                    enumerate(t["counterexamples"], 1) if not verified(x["basis"])]
        why += [f"exception {k} of term table {n} is " + ("open" if x["state"] == "open" else "settled, and its "
                "evidence has not been read") for k, x in enumerate(t["exceptions"], 1)
                if use["id"] in x["affects"] and (x["state"] == "open" or not verified(x["basis"]))]
    why += [f"omission table {n} is not covered" for n, o in enumerate(r["omissions"], 1)
            if o["kind"] == "uncovered" and use["id"] in o["affects"]]
    return sorted(set(why)), reached


# An earlier report.

def recorded(report):
    """What a report records, without what the tool worked out: its entries by id, and its terms and omissions."""
    def only(entry, *keys):
        return {k: entry[k] for k in keys}

    return ({"item": {i["id"]: {**only(i, "label", "definition", "undefined"), **{
                f"place in {p['view']}": sorted(p["parents"], key=lambda q: q["under"]) for p in i["places"]}}
                for i in report["items"]},
             "view": {v["id"]: only(v, "label", "criterion", "strict") for v in report["by_view"]},
             "boundary": {b["id"]: only(b, "kind", "label", "holds") for b in report["boundaries"]},
             "use": {u["id"]: only(u, "statement", "needs", "views") for u in report["uses"]}},
            [{**t, "meanings": [only(m, "item", "context") for m in t["meanings"]]} for t in report["terms"]],
            report["omissions"])


def since(before, report, reached):
    """Each change since the earlier report, with the uses it touches. reached: what each use rests on."""
    (old, old_terms, old_omissions), (new, new_terms, new_omissions) = recorded(before), recorded(report)

    def touching(items=(), view=None, uses=()):
        return {u for u, on in reached.items() if u in uses or any(i in items and view in (None, v) for i, v in on)}

    out = []
    for kind, entries in old.items():
        for n, (key, was) in enumerate(entries.items(), 1):
            now = new[kind].get(key)
            if now is None:   # an item that is gone may have been merged into any other
                out.append((f"{kind} {n} of the previous report is not in this record",
                            set(reached) if kind == "item" else set()))
                continue
            for field in dict.fromkeys([*was, *now]):
                if was.get(field) != now.get(field):
                    view = field.removeprefix("place in ") if field.startswith("place in ") else None
                    touched = {"item": touching([key], view), "use": {key}, "boundary": set(),
                               "view": {u for u, on in reached.items() if key in {v for _, v in on}}}[kind]
                    named = field if view is None or view in new["view"] else "a place in a view that is gone"
                    out.append((f"{key} changed since the previous report: {named}", touched))
    for n, t in enumerate(old_terms, 1):
        if t not in new_terms:
            out.append((f"term {n} of the previous report is not in this record as it was",
                        touching([m["item"] for m in t["meanings"]],
                                 uses=[u for x in t["exceptions"] for u in x["affects"]])))
    for n, o in enumerate(old_omissions, 1):
        if o not in new_omissions:
            out.append((f"omission {n} of the previous report is not in this record as it was",
                        touching([o["item"]], o["view"], o["affects"])))
    return out


# The report.

def examine(sources_path, record_path, previous_path=None):
    sources = tc.read_sources(sources_path)
    r = read_record(record_path, sources)
    earlier, before = (reconcile.read_sealed(previous_path, "views", REPORT_VERSION) if previous_path
                       else (None, None))
    evidence = Evidence(sources)
    entries, loops = show_items(r, evidence)
    terms = show_terms(r, evidence)
    shared = shared_labels(r)
    why, reached = {}, {}
    for u in r["uses"]:
        why[u["id"]], reached[u["id"]] = readiness(r, u, entries, terms, shared)
    report = {"views": REPORT_VERSION, "record": {"id": r["id"], "question": r["question"]},
              **({"previous": {"sha256": earlier}} if earlier else {}),
              "by_view": [{"id": view, **v} for view, v in r["views"].items()], "items": entries,
              "boundaries": r["boundaries"], "terms": terms, "omissions": r["omissions"], "uses": r["uses"]}
    changes = []
    if before:
        try:
            changes = since(before, report, reached)
        except (AttributeError, KeyError, TypeError):   # sealed, and still not in the form this tool writes
            raise Invalid("the previous report is not one this tool wrote") from None
    for note, touched in changes:
        for u in touched:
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
    if tc.unread_workbooks(sources):
        review.append(tc.WORKBOOK_NOTE)
    report["to_review"] = review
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


def run(sources_path, record_path, report_path, previous_path=None):
    report, names, runs = examine(sources_path, record_path, previous_path)
    summary = console(report)
    tc.refuse_repeats("report", [*tc.strings(report), summary], names, runs)
    data = reconcile.sealed(report)
    if len(data) > extract.REPORT_LIMIT:
        raise Invalid(f"the report would be larger than {extract.REPORT_LIMIT} bytes; split the record; nothing was "
                      "written")
    extract.write_new(report_path, data, "report")
    return (1 if report["to_review"] else 0), summary


class Arguments(tc.Arguments):
    needs = "--sources, --record and --report, each with one path (--previous may follow)"


def main(argv=None):
    parser = Arguments(description=__doc__.splitlines()[0])
    for name in ("sources", "record", "report"):
        parser.add_argument(f"--{name}", required=True)
    parser.add_argument("--previous")
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
    try:
        code, summary = run(args.sources, args.record, args.report, args.previous)
    except Invalid as exc:
        print(f"ERROR {tc.visible(str(exc))}", file=sys.stderr)
        return 2
    sys.stdout.write(summary)
    return code


if __name__ == "__main__":
    sys.exit(main())
