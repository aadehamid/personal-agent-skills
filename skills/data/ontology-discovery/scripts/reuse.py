#!/usr/bin/env python3
"""Compare a term with what already exists, and check a ruling on it. Nothing here approves or mints anything.

    uv run --no-project --python=">=3.11" python reuse.py --sources SOURCES.toml --question REUSE.toml --report REPORT.json
        [--authority AUTHORITY.toml]
    a PDF source also needs: --with pypdf==7.4.2

SOURCES is the sources record of trace_claim.py. Every definition, licence, search result and research answer is a
passage in one of its sources: lines and exact words, opened and checked as trace_claim.py checks a claim's passages.

REUSE (ontology-reuse/1, templates/reuse.toml) holds one question about one term:
  id, question, and [term]: label, kind (concept, class, property or individual), scope, purpose and one or more
  [[term.definition]] passages.
  [[search]]       one per place searched: where (local, owner, industry, registry or publisher), name, date, query,
                   and either not_run, why it could not run, or both found, the numbers of the alternatives it found
                   (empty for no hits), and [[search.result]] passages, the words that show what it returned. saved
                   lists the sources saved from that place: the definitions and licences read there.
  [[alternative]]  one per existing term, each found by a search: id (a whole number, 1 to 9999, kept from one run to
                   the next), label, kind, publisher, scope, scope_is (its scope beside the term's: same, narrower,
                   wider, overlaps, different or unknown), correspondence (exact, close, broader, narrower, related,
                   distinct or unresolved), difference (what tells the two apart; required unless exact), optionally
                   consequences (what follows from adopting it, in the author's words), licence with
                   [[alternative.licence_basis]] passages and allows (map, import), [[alternative.ownership]] passages,
                   the words that say the project wrote the definition's wording, and either
                   [[alternative.definition]] passages or unread, why nobody could read it.
  [conflict]       when definitions disagree: statement, decision (a link to the local record of the open decision,
                   relative to the question file, with an optional #heading) and optional [[conflict.research]]
                   tables: question, state (open or done) and, when done, [[conflict.research.answer]] passages.
  [ruling]         absent until the expert has ruled: source, the interview source that holds the ruling and nothing
                   else. Its first line is one of the lines the report offers, and the lines after it say why. Its
                   named speaker and date are who ruled and when.

A proposed correspondence has one standing:
  unverified  a definition on either side was not read, or the scopes were not compared.
  unresolved  its author says so.
  rejected    the two are of different kinds and are not called distinct; or it is called exact and the scopes are
              not the same; or it is called broader with a narrower scope, or narrower with a wider one.
  stands      otherwise. It is still a proposal.
A shared label is reported and counts for nothing. A search counts when its result can be read and is not hearsay: an
interview shows only what a local or owner search returned. A definition is a lead, and a licence is not read, unless
each of its sources was saved by a search outside a registry that counts and found the alternative. A source that a
registry returned, or that was saved there, never qualifies. Neither does a copy that the tool can see:
a file with the same bytes, or a source recorded as compiled from it. An edited copy recorded as an original is not seen.
Where a search found a term says nothing about who wrote it: a project's own documents quote other people's words. An
alternative's ownership is "evidence cited" when all its ownership passages were read and none comes from a registry,
"withheld" when one is restricted, and "not established" otherwise.

The report offers every possible ruling as a line, such as "R1 map 1 <digest>" or "R1 gap <digest>", with what each one
still lacks. The digest covers the question, everything the report shows and the content of every source it cites, so
a ruling fits only the evidence the expert was given. The conflict's decision record is left out: the ruling is
written up there. Every ruling needs the term's own definition to be read, the conflict's research to be done, and a
conflict record when an alternative shares the term's label and is not a standing exact match, or is withheld. Also:
  map     the alternative is no lead, was read, stands as exact, close, broader, narrower or related, and its licence
          was read and allows mapping (or its ownership has evidence cited, which needs no
          licence)
  import  the same, with a standing exact match, and a licence that allows import (or ownership evidence)
  reject  the alternative is no lead and was read
  gap     a search of each of the five places counts and none is left to run, every alternative is no lead, was read
          and stands, and none is exact

The decision has one state:
  recorded  the ruling's first line is one that is offered, spaces around it aside, and lacks nothing; the whole file
            can be shown and read, says why and holds no other ruling's digest; its speaker may grant approve in the
            authority roster, without a limit to named files; and it is not dated before a search.
  blocked   there is a ruling and it lacks one of these, or no ruling could be recorded yet. This is not a negative
            search.
  open      no ruling, and at least one could be recorded now.

What the tool cannot check, a person must: that the numbers a search found fit the words it returned, that the
comparison of scopes and meanings is right, that the licence allows what allows says, that the ownership passages show
that the project wrote the wording, and that the expert wrote the ruling. An empty missing list says that this tool found
nothing else missing. It is not a permission to use the term.

An alternative that rests on restricted evidence appears as its number and nothing else. A search that found one, or
whose result is restricted, shows its place, its date and a count, and a licence or an ownership that rests on
restricted evidence is withheld with its text. No other words may repeat a withheld alternative's label or publisher,
unless the term or another alternative has the same one. The restricted-material rules, the screen and its limits are
trace_claim.py's.

Exit codes: 0 the decision is recorded and nothing is left to settle; 1 the report is written and lists what is left;
2 invalid input, an existing report, or restricted material repeated or unable to be checked: nothing is written.
"""
import datetime
import hashlib
import json
import os
import re
import sys

import extract
import trace_claim as tc
from trace_claim import Invalid

LOADED = sys._getframe().f_code     # terms.py of ontology-discovery takes the version of this script from it

QUESTION_VERSION = "ontology-reuse/1"
REPORT_VERSION = "ontology-reuse-report/2"
KINDS = ("concept", "class", "property", "individual")
PLACES = ("local", "owner", "industry", "registry", "publisher")
OWN = ("local", "owner")                 # where an interview can show what a search returned
SCOPES = ("same", "narrower", "wider", "overlaps", "different", "unknown")
CORRESPONDENCES = ("exact", "close", "broader", "narrower", "related", "distinct", "unresolved")
MATCHES = CORRESPONDENCES[:5]
CONTRADICTS = {"exact": ("narrower", "wider", "overlaps", "different"), "broader": ("narrower",),
               "narrower": ("wider",)}
LISTED = "a registry returned or saved this definition's source, so it is a lead; read the publisher's own copy"
LEAD = ("no readable search outside a registry saved this definition, so it is a lead; read the publisher's own copy "
        "and record where it was saved")
ALWAYS = ("term", "conflict", "research")
NEEDS = {"map": ("published", "read", "fits", "licence"), "import": ("published", "read", "fits", "licence"),
         "reject": ("published", "read"), "gap": ("searched", "settled", "nothing fits")}
DIGEST = re.compile(r"[0-9a-fA-F]{64}")
WITHHELD = {"status": "withheld", "reason": "restricted evidence"}


# The rules, as pure functions.

def standing(correspondence, both_read, same_kind, scope):
    """What a proposed correspondence is worth: unverified, unresolved, rejected or stands."""
    if not both_read:
        return "unverified"
    if correspondence == "unresolved":
        return "unresolved"
    if scope == "unknown":
        return "unverified"
    if correspondence == "distinct":
        return "stands"
    if not same_kind:
        return "rejected"
    return "rejected" if scope in CONTRADICTS.get(correspondence, ()) else "stands"


def missing(outcome, facts):
    """The needs of a ruling with this outcome that the facts do not meet. It stands when there are none."""
    return [need for need in ALWAYS + NEEDS[outcome] if need not in facts]


def ruling_line(question, outcome, n, digest):
    """The line an expert answers with: "R1 map 1 <digest>", or "R1 gap <digest>"."""
    return " ".join([question, outcome] + ([] if n is None else [str(n)]) + [digest])


def label_words(label):
    """A label as words: "CreditExposure" and "credit exposure" are the same two."""
    return tc.words(re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", label))


# Reading the question.

def choice(value, allowed, where):
    if not isinstance(value, str) or value not in allowed:
        raise Invalid(f"{where} must be one of {', '.join(allowed)}")
    return value


def date(value, where):
    try:
        if not isinstance(value, str) or not tc.DATE.fullmatch(value):
            raise ValueError
        datetime.date.fromisoformat(value)
    except ValueError:
        raise Invalid(f"{where} must be a date, YYYY-MM-DD") from None
    return value


def number(value, where):
    if type(value) is not int or not 1 <= value <= 9999:
        raise Invalid(f"{where} must be a whole number from 1 to 9999")
    return value


def distinct(values, where):
    if len(set(values)) != len(values):
        raise Invalid(f"{where} lists a value twice")
    return values


def each(value, where):
    if not isinstance(value, list):
        raise Invalid(f"{where} must be a list")
    return value


def passages(table, key, where, sources):
    tables = tc.table_list(table[key], f"{where} {key}")
    for i, t in enumerate(tables, 1):   # one message, so that it does not tell a restricted source's kind
        sid = t.get("source") if isinstance(t, dict) else None
        if not isinstance(sid, str) or sid not in sources or sources[sid]["kind"] == "workbook":
            raise Invalid(f"{where} {key} {i}: its source is not a source in the record whose lines can be cited")
    return tc.read_passages(tables, f"{where} {key}", sources)


def read_term(table, sources):
    where = "the term"
    tc.fields(table, where, ("label", "kind", "scope", "purpose", "definition"))
    return {**{k: tc.text(table[k], f"{where}'s {k}") for k in ("label", "scope", "purpose")},
            "kind": choice(table["kind"], KINDS, f"{where}'s kind"),
            "definition": passages(table, "definition", where, sources)}


def within(part, whole):
    """Whether the words of one text stand together in the other."""
    return f" {' '.join(tc.words(part))} " in f" {' '.join(tc.words(whole))} "


def read_alternative(table, where, sources):
    tc.fields(table, where, ("id", "label", "kind", "publisher", "scope", "scope_is", "correspondence"),
              ("difference", "consequences", "licence", "licence_basis", "allows", "ownership", "definition",
               "unread"))
    a = {"id": number(table["id"], f"{where} id"),
         **{k: tc.text(table[k], f"{where} {k}") for k in ("label", "publisher", "scope")},
         "kind": choice(table["kind"], KINDS, f"{where} kind"),
         "scope_is": choice(table["scope_is"], SCOPES, f"{where} scope_is"),
         "correspondence": choice(table["correspondence"], CORRESPONDENCES, f"{where} correspondence"),
         **{k: tc.text(table[k], f"{where} {k}") if k in table else None for k in ("difference", "licence", "unread")},
         "consequences": [tc.text(c, f"{where} consequences") for c in each(table.get("consequences", []),
                                                                            f"{where} consequences")],
         "allows": distinct([choice(u, ("map", "import"), f"{where} allows")
                             for u in each(table.get("allows", []), f"{where} allows")], f"{where} allows")}
    if a["correspondence"] != "exact" and a["difference"] is None:
        raise Invalid(f"{where}: say in difference what tells the two terms apart, unless the match is exact")
    if ("definition" in table) == ("unread" in table):
        raise Invalid(f"{where} must give either definition passages or unread, why nobody could read it")
    for key in ("definition", "licence_basis", "ownership"):
        a[key] = passages(table, key, where, sources) if key in table else []
    pairs = [(p["quote"], d["quote"]) for p in a["ownership"] for d in a["definition"]]
    if any(within(*pair) or within(*reversed(pair)) for pair in pairs):
        raise Invalid(f"{where} ownership must cite only the words that say who wrote the definition, and none of the "
                      "definition")
    return a


def read_search(table, where, known, sources):
    tc.fields(table, where, ("where", "name", "date", "query"), ("found", "not_run", "result", "saved"))
    if not ("found" in table) == ("result" in table) == ("not_run" not in table):
        raise Invalid(f"{where} must give either not_run, the reason, or both found, a list of alternatives' numbers, "
                      "and result, the words that show what it returned")
    saved = distinct([sid if isinstance(sid, str) else None for sid in each(table.get("saved", []), f"{where} saved")],
                     f"{where} saved")
    if "not_run" in table and saved or not set(saved) <= set(sources):
        raise Invalid(f"{where} saved must list sources in the record, and only when the search ran")
    found = [number(n, f"{where} found") for n in each(table.get("found", []), f"{where} found")]
    if not set(distinct(found, f"{where} found")) <= known:
        raise Invalid(f"{where} found a number that no alternative has")
    return {"where": choice(table["where"], PLACES, f"{where} where"), "name": tc.text(table["name"], f"{where} name"),
            "date": date(table["date"], f"{where} date"), "query": tc.text(table["query"], f"{where} query"),
            "found": found, "saved": saved,
            "result": passages(table, "result", where, sources) if "result" in table else [],
            "not_run": tc.text(table["not_run"], f"{where} not_run") if "not_run" in table else None}


def read_conflict(table, sources):
    tc.fields(table, "the conflict", ("statement", "decision"), ("research",))
    research = []
    for i, r in enumerate(tc.table_list(table.get("research", []), "conflict research", nonempty=False), 1):
        where = f"conflict research {i}"
        tc.fields(r, where, ("question", "state"), ("answer",))
        state = choice(r["state"], ("open", "done"), f"{where} state")
        if (state == "done") != ("answer" in r):
            raise Invalid(f"{where} must cite its answer when it is done, and only then")
        research.append({"question": tc.text(r["question"], f"{where} question"), "state": state,
                         "answer": passages(r, "answer", where, sources) if "answer" in r else []})
    return {"statement": tc.text(table["statement"], "the conflict statement"),
            "decision": tc.text(table["decision"], "the conflict decision"), "research": research}


def read_ruling(table, sources):
    tc.fields(table, "the ruling", ("source",))
    if not isinstance(table["source"], str) or table["source"] not in sources:
        raise Invalid("the ruling's source is not in the sources record")
    return table["source"]


def read_question(path, sources):
    data = tc.read_toml(path, "reuse question")
    tc.fields(data, "the reuse question", ("reuse", "id", "question", "term", "search"),
              ("alternative", "conflict", "ruling"))
    if data["reuse"] != QUESTION_VERSION:
        raise Invalid(f"the reuse question must say reuse = \"{QUESTION_VERSION}\"")
    alternatives = [read_alternative(t, f"alternative table {i}", sources) for i, t in
                    enumerate(tc.table_list(data.get("alternative", []), "alternative", nonempty=False), 1)]
    known = set(distinct([a["id"] for a in alternatives], "the alternatives' id"))
    searches = [read_search(t, f"search {i}", known, sources)
                for i, t in enumerate(tc.table_list(data["search"], "search"), 1)]
    if known - {n for s in searches for n in s["found"]}:
        raise Invalid("an alternative is in no search's found list; record where it was found")
    return {"id": tc.ident(data["id"], "the question's id"), "question": tc.text(data["question"], "the question"),
            "term": read_term(data["term"], sources), "alternatives": alternatives, "searches": searches,
            "conflict": read_conflict(data["conflict"], sources) if "conflict" in data else None,
            "ruling": read_ruling(data["ruling"], sources) if "ruling" in data else None,
            "asked": {k: v for k, v in data.items() if k != "ruling"},
            "folder": os.path.realpath(os.path.dirname(os.path.abspath(path)))}


# Comparing.

def verified(items):
    return bool(items) and all(i["status"] == "verified" for i in items)


def withheld(items):
    return any(i["status"] == "withheld" for i in items)


def interviewed(items):
    return any("interview" in i for i in items)


def cited(items, sources):
    """The sources that passages come from, with the original of each compiled copy."""
    direct = {p["source"] for p in items}
    return direct | {sources[sid]["compiled_from"] for sid in direct if sources[sid]["kind"] == "compiled"}


def origins(items, sources):
    """The contents that passages come from, by digest, so a copy under another name is the same content."""
    return {sources[sid]["sha256"] for sid in cited(items, sources)}


def from_registry(items, q, sources):
    """Whether any passage comes from what a registry returned or was saved there, or from a copy of it."""
    held = [{"source": sid} for s in q["searches"] if s["where"] == "registry" for sid in s["saved"]]
    held += [p for s in q["searches"] if s["where"] == "registry" for p in s["result"]]
    tainted, size = origins(held, sources), -1
    while size != len(tainted):   # a compiled copy carries what it was made from, and so does each copy of that copy
        size = len(tainted)
        tainted |= {s["sha256"] for s in sources.values()
                    if s["kind"] == "compiled" and sources[s["compiled_from"]]["sha256"] in tainted}
    return not tainted.isdisjoint(origins(items, sources))


def firsthand(items, a, q, sources, counted):
    """Whether every passage comes from a source that a search outside a registry, which counts and found the
    alternative, saved; and none from a registry."""
    saved = {sid for s, counts in zip(q["searches"], counted) if counts and a["id"] in s["found"]
             for sid in s["saved"]}
    return all(p["source"] in saved for p in items) and not from_registry(items, q, sources)


def compare(a, q, sources, term_read, trace, counted):
    """The report's entry for one alternative, and what a ruling needs to know about it. counted: for each search
    whether it counts."""
    definition, basis, wrote = (trace(a[k]) for k in ("definition", "licence_basis", "ownership"))
    if withheld(definition):
        return {"id": a["id"], **WITHHELD}, {"read": False, "lead": None, "standing": "unverified", "match": None,
                                             "licence": (), "same": None}
    term = q["term"]
    finders = [s["where"] for s, counts in zip(q["searches"], counted) if counts and a["id"] in s["found"]]
    lead = None         # or why the definition is only a lead
    if a["definition"] and not firsthand(a["definition"], a, q, sources, counted):
        lead = LISTED if from_registry(a["definition"], q, sources) else LEAD
    near = bool(finders) and all(s["where"] in OWN for s in q["searches"] if a["id"] in s["found"])
    spoken = not near and interviewed(definition)
    own = verified(wrote) and not from_registry(a["ownership"], q, sources)
    read = verified(definition) and not spoken
    result = standing(a["correspondence"], read and term_read, a["kind"] == term["kind"], a["scope_is"])
    same = label_words(a["label"]) == label_words(term["label"])
    licensed = (a["licence"] is not None and verified(basis) and not interviewed(basis)
                and firsthand(a["licence_basis"], a, q, sources, counted))
    licence = WITHHELD if withheld(basis) else {"text": a["licence"], "allows": a["allows"], "basis": basis}
    entry = {"id": a["id"], "status": "read" if read else "unverified",
             **{k: a[k] for k in ("label", "kind", "publisher", "scope", "scope_is")},
             "found_by": [w for w in PLACES if w in finders], "lead_only": lead is not None,
             "same_label": same,
             "correspondence": {"proposed": a["correspondence"], "standing": result},
             "difference": a["difference"], "consequences": a["consequences"], "licence": licence,
             "licence_read": licensed, "definition": definition,
             "ownership": WITHHELD if withheld(wrote) else {"status": "evidence cited" if own else "not established",
                                                            "basis": wrote},
             "unread": "an interview is not the publisher's copy" if spoken else a["unread"]}
    return entry, {"read": read, "lead": lead, "standing": result, "match": a["correspondence"],
                   "licence": ("map", "import") if own else tuple(a["allows"]) if licensed else (),
                   "same": same and not (result == "stands" and a["correspondence"] == "exact")}


def show_search(s, result, counts, hidden, sources):
    """The report's entry for one search. One that touches withheld evidence keeps its words to itself."""
    seen = {"where": s["where"], "date": s["date"], "found": [n for n in s["found"] if n not in hidden],
            "withheld": sum(n in hidden for n in s["found"])}
    restricted = any(tc.withheld_whole(sources[sid], sources) for sid in s["saved"])
    if seen["withheld"] or withheld(result) or restricted:
        return {**seen, "status": "withheld"}
    status = ("not run" if s["not_run"] else "unverified" if not counts else
              "found" if s["found"] else "no hits")
    return {**seen, "status": status, "name": s["name"], "query": s["query"], "saved": s["saved"],
            "not_run": s["not_run"], "result": result}


def show_conflict(q, trace, blocked):
    """The report's entry for the conflict, and what its research and its links lack."""
    conflict = q["conflict"]
    if conflict is None:
        return None, [], []
    resolves = tc.link_resolves(conflict["decision"], q["folder"], blocked)
    research, waiting = [], []
    for i, r in enumerate(conflict["research"], 1):
        answer = trace(r["answer"])
        research.append(WITHHELD if withheld(answer) else {**r, "answer": answer})
        if r["state"] == "open":
            waiting.append(f"conflict research {i} is open")
        elif not verified(answer):
            waiting.append(f"conflict research {i}: its answer cannot be read in its source")
    return ({"statement": conflict["statement"], "decision": conflict["decision"] if resolves else None,
             "research": research}, [] if resolves else ["the conflict's decision link does not resolve"], waiting)


def survey(q, counted, seen):
    """What the searches and alternatives leave missing before anyone can call the term a gap."""
    done = {s["where"] for s, counts in zip(q["searches"], counted) if counts}
    unsearched = [f"no search of {'an' if p[0] in 'io' else 'a'} {p} source has a result that can be read"
                  for p in PLACES if p not in done]
    unsearched += [f"search {i} ({s['where']}) was not run" if s["not_run"] else
                   f"search {i} ({s['where']}): no saved result of it can be read"
                   for i, (s, counts) in enumerate(zip(q["searches"], counted), 1) if not counts]
    unread = [f"alternative {n}: its definition has not been read" for n, f in seen.items() if not f["read"]]
    leads = [f"alternative {n}: {f['lead']}" for n, f in seen.items() if f["lead"]]
    unsettled = [f"alternative {n}: its correspondence is {f['standing']}" for n, f in seen.items()
                 if f["read"] and f["standing"] != "stands"]
    return unsearched, unread, leads, unsettled


def options(q, counted, seen, term_read, broken, waiting):
    """Every ruling the expert could give, as (outcome, number or None, what it lacks)."""
    unsearched, unread, leads, unsettled = survey(q, counted, seen)
    # Whether a withheld alternative shares the label is not shown, so a record is always asked for.
    clash = [f"alternative {n} is withheld: record the conflict, or that there is none" if f["same"] is None else
             f"alternative {n} has the term's label and is not a standing exact match: record the conflict"
             for n, f in seen.items() if f["same"] is not False]
    exact = [n for n, f in seen.items() if (f["standing"], f["match"]) == ("stands", "exact")]
    lacks = {"term": [] if term_read else ["the term's own definition has not been read"],
             "conflict": broken if q["conflict"] else clash, "research": waiting,
             "searched": unsearched, "settled": unread + leads + unsettled,
             "nothing fits": [f"alternative {n} is a standing exact match" for n in exact]}

    def one(outcome, n):
        mine = lacks
        if n is not None:
            f = seen[n]
            wanted = ("exact",) if outcome == "import" else MATCHES
            fits = f["standing"] == "stands" and f["match"] in wanted
            no_fit = "an import needs a standing exact match" if outcome == "import" else "no match stands"
            mine = {**lacks, "published": [f"alternative {n}: {f['lead']}"] if f["lead"] else [],
                    "read": [] if f["read"] else [f"alternative {n}: its definition has not been read"],
                    "fits": [] if fits else [f"alternative {n}: {no_fit}"],
                    "licence": [] if outcome in f["licence"] else [
                        f"alternative {n}: no licence was read that allows this use, and nothing cited shows that "
                        "the project wrote the wording"]}
        met = {need for need, reasons in mine.items() if not reasons}
        return outcome, n, [reason for need in missing(outcome, met) for reason in mine[need]]

    return [one(outcome, n) for n in seen for outcome in ("map", "import", "reject")] + [one("gap", None)]


def judge(source, sources, docs, offers, approving, last_search):
    """The decision a ruling's source gives: every value None, and why, unless the whole of it can be shown."""
    d = {"state": "blocked", "why": [], "outcome": None, "alternative": None, "by": None, "date": None,
         "rationale": None}
    s = sources[source]
    doc = docs.get(source)
    if s["kind"] != "interview" or s["attribution"] != "named" or tc.withheld_whole(s, sources) or s["ranges"] \
            or not (doc.all_readable() and doc.current):
        d["why"] = ["the ruling must be an interview source with a named speaker, recorded as it is now, that can be "
                    "shown and read in full"]
        return d
    first, rest = doc.text(1, 1).strip(), " ".join(doc.text(2).split())
    d.update(by=s["speaker"], date=s["date"], rationale=rest or None)
    offer = next((o for o in offers if o["line"] == first), None)
    if offer is None:
        d["why"].append("the ruling's first line is not one of the lines this report offers; if anything changed since "
                        "the expert ruled, they must rule again")
    else:
        d.update(outcome=offer["outcome"], alternative=offer["alternative"])
        d["why"] += offer["missing"]
    if not any(ch.isalnum() for ch in rest):
        d["why"].append("the ruling gives no rationale after its first line")
    if DIGEST.search(rest):   # of this report or of an earlier one
        d["why"].append("the ruling's reasons hold a ruling's digest too, so it may give more than one answer; ask "
                        "the expert which one stands")
    if s["speaker"] not in approving:
        d["why"].append("the authority roster does not let the person who ruled approve, or limits them to named files")
    try:
        if date(s["date"], "the date") < last_search:
            d["why"].append("the ruling is dated before a search it rests on")
    except Invalid:
        d["why"].append("the ruling's date is not in the calendar")
    d["state"] = "blocked" if d["why"] else "recorded"
    return d


def notes(q, counted, seen, entries, term_items, decision):
    """What a person must still look at, whatever the decision's state."""
    unsearched, _, leads, _ = survey(q, counted, seen)
    out = [f"the term's definition {i}: {t['status']}" for i, t in enumerate(term_items, 1)
           if t["status"] != "verified"] + unsearched + leads
    for a, e in zip(q["alternatives"], entries):
        n = f"alternative {a['id']}"
        if e["status"] == "withheld":
            out.append(f"{n}: withheld as restricted evidence; a person with access must check it")
            continue
        out += [f"{n}: definition {i} is {d['status']}" for i, d in enumerate(e["definition"], 1)
                if d["status"] != "verified"]
        if e["unread"]:
            out.append(f"{n}: not read: {e['unread']}")
        if e["status"] == "read" and e["correspondence"]["standing"] != "stands":
            out.append(f"{n}: the proposed {a['correspondence']} correspondence is {e['correspondence']['standing']}")
        if e["scope_is"] == "same" and tc.words(a["scope"]) != tc.words(q["term"]["scope"]):
            out.append(f"{n}: the scopes are written differently; check that they are the same")
        own = e["ownership"]["status"] == "evidence cited"
        if own:
            out.append(f"{n}: {'' if e['licence_read'] else 'no licence was read; '}check that the ownership evidence shows "
                       "that the project wrote this wording")
        elif e["correspondence"]["standing"] == "stands" and a["correspondence"] in MATCHES \
                and "map" not in seen[a["id"]]["licence"]:
            out.append(f"{n}: no licence was read that allows mapping, and who wrote the wording is not established")
    if decision["state"] == "recorded" and decision["outcome"] == "reject":
        out.append("one alternative is rejected; the question itself still needs a ruling")
    return out


def withheld_names(q, hidden):
    """The labels and publishers of the withheld alternatives, except those that a visible term has too."""
    shown = [a for a in q["alternatives"] if a["id"] not in hidden]
    known = {tc.folded(v) for v in [q["term"]["label"]] + [a[k] for a in shown for k in ("label", "publisher")]}
    return [(f"a withheld alternative's {k}", a[k]) for a in q["alternatives"] if a["id"] in hidden
            for k in ("label", "publisher") if tc.folded(a[k]) not in known]


def evidence(q, sources, docs, body):
    """The digest of what an expert rules on: the question, all the report shows, and each source it cites."""
    items = q["term"]["definition"] + [p for a in q["alternatives"] for p in a["definition"] + a["licence_basis"]
                                     + a["ownership"]]
    items += [p for s in q["searches"] for p in s["result"]]
    items += [p for r in (q["conflict"] or {"research": []})["research"] for p in r["answer"]]
    versions = [[sid, docs[sid].digest, sources[sid]["sha256"], sources[sid]["version"]]
                for sid in sorted(cited(items, sources))]
    seen = json.dumps([q["asked"], body, versions], sort_keys=True, default=str)
    return hashlib.sha256(seen.encode()).hexdigest()


def examine(sources_path, question_path, authority_path):
    """The report, and the restricted names and runs of words it may not repeat."""
    sources = tc.read_sources(sources_path)
    q = read_question(question_path, sources)
    if q["ruling"] and authority_path is None:
        raise Invalid("a ruling needs the authority roster: give --authority")
    approving = extract.approvers(authority_path) if authority_path else set()
    # Each file is read once; a workbook only when it is restricted, to check that it is the version recorded.
    docs = {sid: tc.Document(s) for sid, s in sources.items()
            if s["kind"] != "workbook" or tc.withheld_whole(s, sources)}
    names, runs = tc.restricted_material(sources, docs)

    def trace(items):
        return [tc.trace(p, sources, docs, runs) for p in items]

    term_items = trace(q["term"]["definition"])
    term_read = verified(term_items)
    results = [trace(s["result"]) for s in q["searches"]]
    counted = [verified(r) and (s["where"] in OWN or not interviewed(r)) for s, r in zip(q["searches"], results)]
    pairs = [compare(a, q, sources, term_read, trace, counted) for a in q["alternatives"]]
    entries = [e for e, _ in pairs]
    seen = {a["id"]: facts for a, (_, facts) in zip(q["alternatives"], pairs)}
    hidden = {e["id"] for e in entries if e["status"] == "withheld"}
    conflict, broken, waiting = show_conflict(q, trace, tc.unreadable_links(sources))
    offers = [{"outcome": outcome, "alternative": n, "missing": lacks}
              for outcome, n, lacks in options(q, counted, seen, term_read, broken, waiting)]
    body = {"reuse": REPORT_VERSION, "question": {"id": q["id"], "text": q["question"]},
            "term": {**{k: q["term"][k] for k in ("label", "kind", "scope", "purpose")}, "definition": term_items},
            "searches": [show_search(s, r, c, hidden, sources) for s, r, c in zip(q["searches"], results, counted)],
            "alternatives": entries, "conflict": conflict, "options": offers}
    digest = evidence(q, sources, docs, body)
    offers = [{"line": ruling_line(q["id"], o["outcome"], o["alternative"], digest), **o} for o in offers]
    if q["ruling"]:
        decision = judge(q["ruling"], sources, docs, offers, approving, max(s["date"] for s in q["searches"]))
    else:
        ready = any(not o["missing"] for o in offers)
        why = ["an authorized expert has not ruled"] if ready else list(dict.fromkeys(
            reason for o in offers for reason in o["missing"]))
        decision = {"state": "open" if ready else "blocked", "why": why,
                    **dict.fromkeys(("outcome", "alternative", "by", "date", "rationale"))}
    review = [f"the decision is {decision['state']}: {w}" for w in decision["why"]]
    review += notes(q, counted, seen, entries, term_items, decision)
    if tc.unread_workbooks(sources):
        review.append(tc.WORKBOOK_NOTE)
    report = {**body, "evidence_sha256": digest, "options": offers, "decision": decision, "to_review": review}
    return report, names + withheld_names(q, hidden), runs


def console(report):
    d = report["decision"]
    lines = [f"{report['question']['id']}: {report['question']['text']}"]
    for e in report["alternatives"]:
        if e["status"] == "withheld":
            lines.append(f"alternative {e['id']}: WITHHELD restricted evidence")
        else:
            c = e["correspondence"]
            lines.append(f"alternative {e['id']}: {e['label']} ({e['publisher']}): {c['proposed']}, {c['standing']}")
    chosen = "" if d["alternative"] is None else f" {d['alternative']}"
    ruled = f" ({d['outcome']}{chosen}, by {d['by']})"
    lines.append(f"decision: {d['state'].upper()}{ruled if d['outcome'] else ''}")
    if d["state"] != "recorded":
        lines += [f"to rule, the expert can answer: {o['line']}" for o in report["options"] if not o["missing"]]
    lines += [f"to review: {line}" for line in report["to_review"]]
    lines.append("Nothing here is approved or minted: a recorded ruling goes to the ontology skill's change steps.")
    return "".join(tc.visible(line) + "\n" for line in lines)


def run(sources_path, question_path, report_path, authority_path=None):
    report, names, runs = examine(sources_path, question_path, authority_path)
    summary = console(report)
    tc.refuse_repeats("report", [*tc.strings(report), summary], names, runs)
    extract.write_new(report_path, (json.dumps(report, ensure_ascii=False, indent=2) + "\n").encode("utf-8"), "report")
    return (1 if report["to_review"] else 0), summary


class Arguments(tc.Arguments):
    needs = "--sources, --question and --report, and --authority once there is a ruling, each with one path"


def main(argv=None):
    parser = Arguments(description=__doc__.splitlines()[0])
    for name in ("sources", "question", "report"):
        parser.add_argument(f"--{name}", required=True)
    parser.add_argument("--authority")
    for stream, errors in ((sys.stdout, "backslashreplace"), (sys.stderr, "backslashreplace")):   # the same bytes on every host
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors=errors)
    args = parser.parse_args(argv)
    try:
        code, summary = run(args.sources, args.question, args.report, args.authority)
    except Invalid as exc:
        print(f"ERROR {tc.visible(str(exc))}", file=sys.stderr)
        return 2
    sys.stdout.write(summary)
    return code


if __name__ == "__main__":
    sys.exit(main())
