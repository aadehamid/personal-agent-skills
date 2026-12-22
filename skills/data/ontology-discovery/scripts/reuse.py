#!/usr/bin/env python3
"""Compare a term with what already exists, and check a ruling on it. Nothing here approves or mints anything.

    uv run --no-project python reuse.py --sources SOURCES.toml --question REUSE.toml --report REPORT.json
        [--authority AUTHORITY.toml]

SOURCES is the sources record of trace_claim.py. Every definition, licence and ruling is a passage in one of its
sources: lines and exact words, opened and checked as trace_claim.py checks a claim's passages.

REUSE (ontology-reuse/1, templates/reuse.toml) holds one question about one term:
  id, question, and [term]: label, kind (concept, class, property or individual), scope, purpose and one or more
  [[term.definition]] passages.
  [[search]]       one per place searched: where (local, owner, industry, registry or publisher), name, date, query,
                   and either found, the numbers of the alternatives it found (empty for no hits), with record, a link
                   to a local file of what it returned, or not_run, why it could not run.
  [[alternative]]  one per existing term, each listed by a search: id (a whole number, 1 to 9999, kept from one run
                   to the next), label, kind, from (the place its definition was copied from, as for where),
                   publisher, scope, scope_is (its scope beside the term's: same, narrower, wider, overlaps, different
                   or unknown), correspondence (exact, close, broader, narrower, related, distinct or unresolved),
                   difference (what tells the two apart; required unless exact), optionally consequences (what follows
                   from adopting it, in the author's words), licence with [[alternative.licence_basis]] passages and
                   allows (map, import), and either [[alternative.definition]] passages or unread, why nobody could
                   read it.
  [conflict]       when definitions disagree: statement, decision (a link to the local record of the open decision,
                   relative to the question file, with an optional #heading) and optional [[conflict.research]]
                   tables: question, state (open or done) and record, a link that a done one must have. Keep each
                   research record in a file of its own: a ruling is tied to its contents.
  [ruling]         the expert's answer, absent until there is one: outcome (map, import, reject or gap), alternative
                   (its number; none for a gap), rationale and [[ruling.words]] passages. They come from one
                   interview source, whose named speaker and date are who ruled and when, and one of them gives the
                   ruling in its fixed form: the question's id, the outcome, the alternative's number and the code of
                   the report the expert ruled on, such as "R1 map 1 3f2a9c1b" or "R1 gap 3f2a9c1b". A written ruling
                   is recorded the same way, its author as the speaker.

A proposed correspondence has one standing:
  unverified  a definition on either side was not read, or the scopes were not compared.
  unresolved  its author says so.
  rejected    the two are of different kinds and are not called distinct; or it is called exact and the scopes are
              not the same; or it is called broader with a narrower scope, or narrower with a wider one.
  stands      otherwise. It is still a proposal.
A shared label is reported and counts for nothing. An alternative whose definition comes from a registry's listing is
a lead: it is never ground for a ruling until its publisher's own copy is read. A definition from an interview is
not a publisher's or an industry source's copy.

The decision has one state:
  recorded  a ruling stands. Always needed: the term's own definition was read; the person who ruled may grant
            approve in the authority roster; their words are in the transcript and give this ruling; the transcript
            gives no other ruling on the same report; nothing it was given on has changed since (the question, the
            versions of the sources it cites, and the search and research records); a conflict record exists when
            an alternative shares the term's label and is not a standing exact match; and the conflict's research is
            done. Also:
              map     the alternative is no registry lead, was read, stands as exact, close, broader, narrower or
                      related, and its licence was read and allows mapping (one of the project's own terms, from
                      local or owner, needs no licence)
              import  the same, with a standing exact match and a licence that allows import
              reject  the alternative is no registry lead and was read
              gap     each of the five places was searched and has its record, every alternative was read at
                      its publisher and stands, and none is exact
  blocked   something is missing, listed in why: evidence nobody could read, a search not run, open research, or a
            ruling that lacks one of the needs above. This is not a negative search.
  open      nothing is missing but the expert's ruling.

The tool finds the ruling's fixed form in the quoted words; it does not read the sentence around them. A person checks
that nothing there takes it back, and that the comparison of scopes and meanings is right.

An alternative that rests on restricted evidence appears as its number and nothing else. Its search shows that some
hits were withheld, by count. A licence that rests on it is withheld with its text. The restricted-material rules, the
screen and its limits are trace_claim.py's.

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
import request
import trace_claim as tc
from trace_claim import Invalid

QUESTION_VERSION = "ontology-reuse/1"
REPORT_VERSION = "ontology-reuse-report/1"
KINDS = ("concept", "class", "property", "individual")
PLACES = ("local", "owner", "industry", "registry", "publisher")
OWN = ("local", "owner")                 # the project's own terms
SCOPES = ("same", "narrower", "wider", "overlaps", "different", "unknown")
CORRESPONDENCES = ("exact", "close", "broader", "narrower", "related", "distinct", "unresolved")
MATCHES = CORRESPONDENCES[:5]
CONTRADICTS = {"exact": ("narrower", "wider", "overlaps", "different"), "broader": ("narrower",),
               "narrower": ("wider",)}
CODE = re.compile(r"[0-9a-f]{8}")        # the start of the question's sha256, which an expert can repeat
ALWAYS = ("term", "authority", "words", "one ruling", "unchanged", "conflict", "research")
NEEDS = {"map": ("published", "read", "fits", "licence"), "import": ("published", "read", "fits", "licence"),
         "reject": ("published", "read"), "gap": ("searched", "settled", "nothing fits")}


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


def ruling_form(question, outcome, chosen):
    """The words a ruling must hold before the report's code: "R1 map 1", or "R1 gap"."""
    return " ".join([question, outcome] + ([] if chosen is None else [str(chosen)]))


def rulings(text, question):
    """Every ruling on the question that a text gives in the fixed form, as (outcome, number or None, code)."""
    said, start, out = tc.words(text), tc.words(question), set()
    for i in range(len(said)):
        rest = said[i + len(start):] if said[i:i + len(start)] == start else []
        if rest[:1] == ["gap"] and len(rest) > 1 and CODE.fullmatch(rest[1]):
            out.add(("gap", None, rest[1]))
        elif len(rest) > 2 and rest[0] in NEEDS and rest[1].isdecimal() and CODE.fullmatch(rest[2]):
            out.add((rest[0], int(rest[1]), rest[2]))
    return out


def codes(quote, form):
    """The codes that follow the ruling's form in the quote, compared as whole words in a row."""
    said, wanted = tc.words(quote), tc.words(form)
    return {said[i + len(wanted)] for i in range(len(said) - len(wanted))
            if said[i:i + len(wanted)] == wanted and CODE.fullmatch(said[i + len(wanted)])}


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
    return tc.read_passages(tc.table_list(table[key], f"{where} {key}"), f"{where} {key}", sources)


def read_term(table, sources):
    where = "the term"
    tc.fields(table, where, ("label", "kind", "scope", "purpose", "definition"))
    return {**{k: tc.text(table[k], f"{where}'s {k}") for k in ("label", "scope", "purpose")},
            "kind": choice(table["kind"], KINDS, f"{where}'s kind"),
            "definition": passages(table, "definition", where, sources)}


def read_alternative(table, where, sources):
    tc.fields(table, where, ("id", "label", "kind", "from", "publisher", "scope", "scope_is", "correspondence"),
              ("difference", "consequences", "licence", "licence_basis", "allows", "definition", "unread"))
    a = {"id": number(table["id"], f"{where} id"),
         **{k: tc.text(table[k], f"{where} {k}") for k in ("label", "publisher", "scope")},
         "kind": choice(table["kind"], KINDS, f"{where} kind"),
         "from": choice(table["from"], PLACES, f"{where} from"),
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
    for key in ("definition", "licence_basis"):
        a[key] = passages(table, key, where, sources) if key in table else []
    return a


def read_search(table, where, known):
    tc.fields(table, where, ("where", "name", "date", "query"), ("found", "not_run", "record"))
    if ("found" in table) == ("not_run" in table):
        raise Invalid(f"{where} must give either found, a list of alternatives' numbers, or not_run, the reason")
    if ("found" in table) != ("record" in table):
        raise Invalid(f"{where} must link the record of what it returned when it ran, and only then")
    found = [number(n, f"{where} found") for n in each(table.get("found", []), f"{where} found")]
    if not set(distinct(found, f"{where} found")) <= known:
        raise Invalid(f"{where} found a number that no alternative has")
    return {"where": choice(table["where"], PLACES, f"{where} where"), "name": tc.text(table["name"], f"{where} name"),
            "date": date(table["date"], f"{where} date"), "query": tc.text(table["query"], f"{where} query"),
            "found": found, "record": tc.text(table["record"], f"{where} record") if "record" in table else None,
            "not_run": tc.text(table["not_run"], f"{where} not_run") if "not_run" in table else None}


def read_conflict(table):
    tc.fields(table, "the conflict", ("statement", "decision"), ("research",))
    research = []
    for i, r in enumerate(tc.table_list(table.get("research", []), "conflict research", nonempty=False), 1):
        where = f"conflict research {i}"
        tc.fields(r, where, ("question", "state"), ("record",))
        state = choice(r["state"], ("open", "done"), f"{where} state")
        if state == "done" and "record" not in r:
            raise Invalid(f"{where} is done, so it must link its record")
        research.append({"question": tc.text(r["question"], f"{where} question"), "state": state,
                         "record": tc.text(r["record"], f"{where} record") if "record" in r else None})
    return {"statement": tc.text(table["statement"], "the conflict statement"),
            "decision": tc.text(table["decision"], "the conflict decision"), "research": research}


def read_ruling(table, known, sources):
    where = "the ruling"
    tc.fields(table, where, ("outcome", "rationale", "words"), ("alternative",))
    outcome = choice(table["outcome"], tuple(NEEDS), f"{where}'s outcome")
    if (outcome == "gap") == ("alternative" in table):
        raise Invalid(f"{where} must name one alternative to map, import or reject, and none for a gap")
    chosen = number(table["alternative"], f"{where}'s alternative") if "alternative" in table else None
    if chosen is not None and chosen not in known:
        raise Invalid(f"{where} names a number that no alternative has")
    return {"outcome": outcome, "alternative": chosen, "rationale": tc.text(table["rationale"], f"{where}'s rationale"),
            "words": passages(table, "words", where, sources)}


def contents(link, folder, blocked):
    """The digest of the file a link names, or None when the link does not resolve."""
    if link is None or not tc.link_resolves(link, folder, blocked):
        return None
    real = tc.inside(folder, link.partition("#")[0], "link")
    return hashlib.sha256(tc.read_regular(real, tc.SOURCE_LIMIT)).hexdigest()


def read_question(path, sources):
    data = tc.read_toml(path, "reuse question")
    tc.fields(data, "the reuse question", ("reuse", "id", "question", "term", "search"),
              ("alternative", "conflict", "ruling"))
    if data["reuse"] != QUESTION_VERSION:
        raise Invalid(f"the reuse question must say reuse = \"{QUESTION_VERSION}\"")
    alternatives = [read_alternative(t, f"alternative table {i}", sources) for i, t in
                    enumerate(tc.table_list(data.get("alternative", []), "alternative", nonempty=False), 1)]
    known = set(distinct([a["id"] for a in alternatives], "the alternatives' id"))
    searches = [read_search(t, f"search {i}", known) for i, t in enumerate(tc.table_list(data["search"], "search"), 1)]
    if known - {n for s in searches for n in s["found"]}:
        raise Invalid("an alternative is in no search's found list; record where it was found")
    q = {"id": tc.ident(data["id"], "the question's id"), "question": tc.text(data["question"], "the question"),
         "term": read_term(data["term"], sources), "alternatives": alternatives, "searches": searches,
         "conflict": read_conflict(data["conflict"]) if "conflict" in data else None,
         "ruling": read_ruling(data["ruling"], known, sources) if "ruling" in data else None,
         "folder": os.path.realpath(os.path.dirname(os.path.abspath(path)))}
    # What an expert rules on: every word of the question, the version of each source it cites, and what the searches
    # and the research found. The decision's own record is left out, because the ruling is written up there.
    asked = {k: v for k, v in data.items() if k != "ruling"}
    cited = {p["source"] for p in q["term"]["definition"]}
    cited |= {p["source"] for a in alternatives for p in a["definition"] + a["licence_basis"]}
    records = [r["record"] for r in searches + (q["conflict"] or {"research": []})["research"]]
    blocked = tc.unreadable_links(sources)
    for s in searches:
        s["kept"] = s["not_run"] is None and tc.link_resolves(s["record"], q["folder"], blocked)
    asked = [asked, [[sid, sources[sid]["sha256"], sources[sid]["version"]] for sid in sorted(cited)],
             [contents(link, q["folder"], blocked) for link in records]]
    q["sha256"] = hashlib.sha256(json.dumps(asked, sort_keys=True, ensure_ascii=True, default=str).encode()).hexdigest()
    return q


def read_roster(path):
    try:
        return request.read_roster(tc.read_toml(path, "authority roster"))
    except request.Invalid:   # its message can repeat a name
        raise Invalid("the authority roster is not valid; check_request.py says what is wrong with it") from None


# Comparing.

def verified(items):
    return bool(items) and all(i["status"] == "verified" for i in items)


def withheld(items):
    return any(i["status"] == "withheld" for i in items)


def compare(a, term, term_read, trace):
    """The report's entry for one alternative, and what a ruling needs to know about it."""
    definition, basis = trace(a["definition"]), trace(a["licence_basis"])
    if withheld(definition):
        return ({"id": a["id"], "status": "withheld", "reason": "restricted evidence"},
                {"read": False, "lead": False, "standing": "unverified", "match": None, "licence": (), "same": False})
    spoken = a["from"] in ("industry", "publisher") and any("interview" in i for i in definition)
    read = verified(definition) and not spoken
    result = standing(a["correspondence"], read and term_read, a["kind"] == term["kind"], a["scope_is"])
    same = label_words(a["label"]) == label_words(term["label"])
    own = a["from"] in OWN
    licensed = ("map", "import") if own else tuple(a["allows"]) if a["licence"] and verified(basis) else ()
    licence = {"text": a["licence"], "allows": a["allows"], "basis": basis}
    if withheld(basis):
        licence = {"status": "withheld", "reason": "restricted evidence"}
    entry = {"id": a["id"], "status": "read" if read else "unverified",
             **{k: a[k] for k in ("label", "kind", "from", "publisher", "scope", "scope_is")},
             "lead_only": a["from"] == "registry", "same_label": same,
             "correspondence": {"proposed": a["correspondence"], "standing": result},
             "difference": a["difference"], "consequences": a["consequences"],
             "licence": licence,
             "definition": definition, "unread": a["unread"]}
    if spoken:
        entry["unread"] = "an interview is not the publisher's copy"
    return entry, {"read": read, "lead": a["from"] == "registry", "standing": result, "match": a["correspondence"],
                   "licence": licensed, "same": same and not (result == "stands" and a["correspondence"] == "exact")}


def survey(q, seen):
    """What the searches and alternatives leave missing before anyone can call the term a gap."""
    ran = {s["where"] for s in q["searches"] if s["kept"]}
    unsearched = [f"no search of a {p} source has been run" for p in PLACES if p not in ran]
    unsearched += [f"search {i} ({s['where']}) was not run" for i, s in enumerate(q["searches"], 1) if s["not_run"]]
    unsearched += [f"search {i} ({s['where']}): its record does not resolve" for i, s in enumerate(q["searches"], 1)
                   if not (s["not_run"] or s["kept"])]
    unread = [f"alternative {n}: its definition has not been read" for n, f in seen.items() if not f["read"]]
    leads = [f"alternative {n}: a registry's listing is a lead; read its publisher's own copy"
             for n, f in seen.items() if f["lead"]]
    unsettled = [f"alternative {n}: its correspondence is {f['standing']}" for n, f in seen.items()
                 if f["read"] and f["standing"] != "stands"]
    return unsearched, unread, leads, unsettled


def attributed(ruling, words, sources):
    """Who ruled and when, from the one interview the words come from, or None when it does not name its speaker."""
    cited = {p["source"] for p in ruling["words"]}
    source = sources[min(cited)]
    if len(cited) > 1 or not verified(words) or source["kind"] != "interview" or source["attribution"] != "named":
        return None, None
    return source["speaker"], source["date"]


def spoken(ruling, sources, docs, question):
    """Every ruling on the question that the permitted lines of the words' sources give."""
    out = set()
    for source in (sources[sid] for sid in {p["source"] for p in ruling["words"]}):
        if not tc.withheld_whole(source, sources):
            doc = docs[source["id"]]
            for first, last in extract.permitted_runs(len(doc.lines), source["ranges"]):
                out |= rulings(doc.text(first, last), question)
    return out


def judge(q, seen, term_read, words, by, said, roster, blocked):
    """The state of the decision and why, from the ruling's needs."""
    unsearched, unread, leads, unsettled = survey(q, seen)
    why, facts = {}, set()

    def need(name, met, *reasons):
        if met:
            facts.add(name)
        else:
            why[name] = list(reasons)

    need("term", term_read, "the term's own definition has not been read")
    conflict, open_links = q["conflict"], []
    if conflict:
        links = [("the conflict's decision", conflict["decision"])]
        links += [(f"conflict research {i}'s record", r["record"]) for i, r in enumerate(conflict["research"], 1)
                  if r["record"]]
        open_links = [f"{what} link does not resolve" for what, link in links
                      if not tc.link_resolves(link, q["folder"], blocked)]
    same = [n for n, f in seen.items() if f["same"]]
    need("conflict", not open_links and (conflict or not same), *(open_links or [
        f"alternative {n} has the term's label and is not a standing exact match: record the conflict" for n in same]))
    waiting = [i for i, r in enumerate(conflict["research"], 1) if r["state"] == "open"] if conflict else []
    need("research", not waiting, *[f"conflict research {i} is open" for i in waiting])
    unread += leads
    ruling = q["ruling"]
    if ruling is None:
        reasons = [r for rs in why.values() for r in rs] + unsearched + unread
        return ("blocked", reasons) if reasons else ("open", ["an authorized expert has not ruled"])
    outcome, n = ruling["outcome"], ruling["alternative"]
    need("authority", by is None or "approve" in roster.get(by, ()),
         "the authority roster does not let the person who ruled approve")
    form = ruling_form(q["id"], outcome, n)
    code = q["sha256"][:8]
    given = set().union(*[codes(p["quote"], form) for p in ruling["words"]])
    need("words", verified(words) and by is not None and bool(given),
         *([] if verified(words) else ["the ruling's words are not verified in their source"]),
         *([] if by is not None or not verified(words) else [
             "the ruling's words are not from one interview that names its speaker"]),
         *([] if given else [f"the ruling's words do not give this ruling, as in \"{form} {code}\""]))
    need("one ruling", len({r for r in said if r[2] == code}) < 2,
         "the transcript gives more than one ruling on this report; ask the expert which one stands")
    need("unchanged", not given or code in given,
         "the question, an alternative or a cited source has changed since the ruling")
    if n is None:
        need("searched", not unsearched, *unsearched)
        need("settled", not (unread or unsettled), *unread, *unsettled)
        exact = [k for k, f in seen.items() if (f["standing"], f["match"]) == ("stands", "exact")]
        need("nothing fits", not exact, *[f"alternative {k} is a standing exact match" for k in exact])
    else:
        f = seen[n]
        need("published", not f["lead"],
             f"alternative {n}: a registry's listing is a lead, not authority; read its publisher's own copy")
        need("read", f["read"], f"alternative {n}: its definition has not been read")
        wanted = ("exact",) if outcome == "import" else MATCHES
        lacks = "an import needs a standing exact match" if outcome == "import" else "no match stands"
        need("fits", f["standing"] == "stands" and f["match"] in wanted, f"alternative {n}: {lacks}")
        need("licence", outcome in f["licence"], f"alternative {n}: no licence was read that allows this use")
    reasons = [r for name in missing(outcome, facts) for r in why[name]]
    return ("blocked", reasons) if reasons else ("recorded", [])


def notes(q, seen, entries, term_items, state):
    """What a person must still look at, beside the reasons a decision is blocked or open."""
    out = [f"the term's definition {i}: {t['status']}" for i, t in enumerate(term_items, 1)
           if t["status"] != "verified"]
    if state == "recorded":   # otherwise the reasons say so
        unsearched, _, leads, _ = survey(q, seen)
        out += unsearched + leads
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
        if a["from"] in OWN and not (a["licence"] and verified(e["licence"].get("basis"))):
            out.append(f"{n}: no licence was read; check that the wording is the project's own")
        elif e["correspondence"]["standing"] == "stands" and a["correspondence"] in MATCHES \
                and not seen[a["id"]]["licence"]:
            out.append(f"{n}: no licence was read that allows mapping or import")
    if state == "recorded" and q["ruling"]["outcome"] == "reject":
        out.append("one alternative is rejected; the question itself still needs a ruling")
    return out


def examine(sources_path, question_path, authority_path):
    """The report, and the restricted names and runs of words it may not repeat."""
    sources = tc.read_sources(sources_path)
    q = read_question(question_path, sources)
    if q["ruling"] and authority_path is None:
        raise Invalid("a ruling needs the authority roster: give --authority")
    roster = read_roster(authority_path) if authority_path else {}
    docs = {sid: tc.Document(s) for sid, s in sources.items() if s["kind"] != "workbook"}
    names, runs = tc.restricted_material(sources, {**docs, **tc.restricted_docs(sources, sources)})

    def trace(items):
        return [tc.trace(p, sources, docs, runs) for p in items]

    term_items = trace(q["term"]["definition"])
    term_read = verified(term_items)
    pairs = [compare(a, q["term"], term_read, trace) for a in q["alternatives"]]
    entries = [e for e, _ in pairs]
    seen = {a["id"]: facts for a, (_, facts) in zip(q["alternatives"], pairs)}
    hidden = {e["id"] for e in entries if e["status"] == "withheld"}
    words = trace(q["ruling"]["words"]) if q["ruling"] else []
    ruling = q["ruling"] or {}
    by, when = attributed(ruling, words, sources) if ruling else (None, None)
    said = spoken(ruling, sources, docs, q["id"]) if ruling else set()
    state, why = judge(q, seen, term_read, words, by, said, roster, tc.unreadable_links(sources))
    report = {
        "reuse": REPORT_VERSION,
        "question": {"id": q["id"], "text": q["question"], "sha256": q["sha256"],
                     "code": q["sha256"][:8]},
        "term": {**{k: q["term"][k] for k in ("label", "kind", "scope", "purpose")}, "definition": term_items},
        "searches": [{**{k: s[k] for k in ("where", "name", "date", "query", "record", "not_run")},
                      "result": "not run" if s["not_run"] else "no record" if not s["kept"] else
                      "found" if s["found"] else "no hits",
                      "found": [n for n in s["found"] if n not in hidden],
                      "withheld": sum(n in hidden for n in s["found"])} for s in q["searches"]],
        "alternatives": entries,
        "conflict": q["conflict"],
        "decision": {"state": state, "why": why,
                     **{k: ruling.get(k) for k in ("outcome", "alternative", "rationale")}, "by": by, "date": when,
                     "words": words},
        "to_review": [f"the decision is {state}: {w}" for w in why]
        + notes(q, seen, entries, term_items, state),
    }
    if tc.unread_workbooks(sources):
        report["to_review"].append(tc.WORKBOOK_NOTE)
    return report, names, runs


def console(report):
    d = report["decision"]
    lines = [f"{report['question']['id']}: {report['question']['text']}",
             f"to rule, the expert answers in one line, such as: {report['question']['id']} "
             f"map 1 {report['question']['code']}, or {report['question']['id']} gap {report['question']['code']}"]
    for e in report["alternatives"]:
        if e["status"] == "withheld":
            lines.append(f"alternative {e['id']}: WITHHELD restricted evidence")
        else:
            c = e["correspondence"]
            lines.append(f"alternative {e['id']}: {e['label']} ({e['publisher']}): {c['proposed']}, {c['standing']}")
    chosen = "" if d["alternative"] is None else f" {d['alternative']}"
    ruled = f" ({d['outcome']}{chosen}, by {d['by'] or 'nobody named'})"
    lines.append(f"decision: {d['state'].upper()}{ruled if d['outcome'] else ''}")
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
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
    try:
        code, summary = run(args.sources, args.question, args.report, args.authority)
    except Invalid as exc:
        print(f"ERROR {tc.visible(str(exc))}", file=sys.stderr)
        return 2
    sys.stdout.write(summary)
    return code


if __name__ == "__main__":
    sys.exit(main())
