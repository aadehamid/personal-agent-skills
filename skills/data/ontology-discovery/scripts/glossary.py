#!/usr/bin/env python3
"""Check a proposed glossary against the claims that it rests on, and write it as a page for its reviewer.

    uv run --no-project --python=">=3.11" python trace_claim.py --sources SOURCES.toml --claims CLAIMS... --report NEW.json
    uv run --no-project --python=">=3.11" python glossary.py --glossary GLOSSARY.toml --traces NEW.json [--write NEW.md]
    uv run --no-project --python=">=3.11" python glossary.py --glossary GLOSSARY.toml --traces NEW.json --beside NEW.txt [--sample N] [--cues CUES.toml]
    a PDF source also needs, for trace_claim.py: --with pypdf==7.4.2

Trace the claims first, in the same sitting: this tool reads the claims from that report, not from their files.

GLOSSARY (ontology-glossary/1, templates/glossary.toml) holds a title and one or more [[entry]] tables:
  id, term, kind (such as kind of thing, property, relation, rule or status: an aid to drafting, no model yet),
  definition (what the claims say about the term, in your own words, and no more)
  rests_on       the claims that the definition uses, each as {claim, content_sha256}. Copy the digest from the report
                 (claim.content_sha256) when you have read the claim there
  limits         what the claims leave out, each as {text} or {text, waits_for = [claim ids]}
  confused_with  optional: other terms, each as {term} or {term, difference}
  other_names    optional: other names of the term
  compared       optional: where the comparison of the term with existing ones is recorded, such as the path of a report
                 of reuse.py. The tool does not open it. The console and the page of --write count the entries without it
and optionally a [sample]: how many entries somebody read against their claims, and in how many they found a fault, as
{by, date, read, faults}. The page of --write then says so at its top. The date cannot be in the future.
by is refused when it holds an invisible character, or any space but one between two words: the page could not show it.

An entry is out of order when
  - it rests on a claim that the report does not hold, that is not accepted-for-review, whose mark is out of date or
    gives another disposition, or that cites a passage which is not verified. A withheld passage is not: trace with a sources record for people who
    may read it
  - a claim that it rests on has another content_sha256 now: read the claim again, then the entry, then record the digest
  - its definition or a difference names a claim that it does not rest on, or a limit names one that it neither rests on
    nor waits for. A claim is named by its id, when that id holds a letter and a digit. Words of the same form, such as
    C9 beside C1, name a claim that the report does not hold
  - a limit waits for a claim that is accepted by now, or that the report does not hold

--beside writes a reading page, whether the entries are in order or not. It gives each definition whole and, under it, each
claim that the definition names: its statement, inference, exception, contrary evidence, open points and verified
quotations, so that a dropped condition can be seen. Which sentence rests on which claim is for the reader to see. A claim
that the entry rests on and that its definition does not name comes after them, under a line that says so. With --cues, the
approved list of limiting words (templates/cues.toml), it also lists the words in those texts that may limit the claim.
That is an aid to reading: no word found does not mean no limit.
The page is plain text, and its name must end in .txt. The words of a source stand on it as they are, with two exceptions:
an invisible character is shown as its number, such as [U+200B], and where a text itself holds "[U+", its bracket is
doubled, "[[U+".
--sample N gives N entries only. The digest of the glossary chooses them, so nobody picks them by hand and everybody gets
the same ones. A changed glossary is drawn from again, and an entry can come up twice. The page shows words of the report, so it is for the same people.

The tool cannot tell whether a definition says what its claims say, and it approves nothing: both are for the reviewer.
It has no access to the sources record, so it does not screen your words for restricted material.

Exit codes: 0 every entry is in order; 1 the console lists what is not; 2 invalid input or an existing page: nothing is
written. A glossary may have 16 MiB, and a report 256 MiB. The page of --write is written with exit 0 only. The console names entries and claims by id, and never repeats a text.
"""
import datetime
import hashlib
import json
import os
import re
import sys
import unicodedata

import qualifiers
import trace_claim as tc
from trace_claim import Invalid

GLOSSARY_VERSION = "ontology-glossary/1"
ACCEPTED = "accepted-for-review"
REPORT_LIMIT = 256 << 20       # the traces of many claims, with every passage
# Characters that show nothing, besides the control and format characters: joiners, fillers and variation selectors.
UNSEEN = re.compile("[\u034f\u115f\u1160\u17b4\u17b5\u180b-\u180f\u2065\u2800\u3164\ufe00-\ufe0f\uffa0\ufff0-\ufff8\U000e0000-\U000e0fff]")
REPORT_NEEDED = "the traces must be a report that trace_claim.py wrote with --claims"


def read_glossary(path):
    data, sha256 = tc.toml_and_digest(path, "glossary", limit=tc.SOURCE_LIMIT)
    g = tc.fields(data, "the glossary", ("glossary", "title", "entry"), ("sample",))
    if g["glossary"] != GLOSSARY_VERSION:
        raise Invalid(f'the glossary must say glossary = "{GLOSSARY_VERSION}"')
    entries = [read_entry(e, f"entry {i}") for i, e in enumerate(tc.table_list(g["entry"], "entry"), 1)]
    for key, what in (("id", "id"), ("term", "term")):
        seen = {}
        for i, e in enumerate(entries, 1):
            if seen.setdefault(e[key].casefold(), i) != i:
                raise Invalid(f"entry {i} has the same {what} as entry {seen[e[key].casefold()]}")
    return {"title": tc.text(g["title"], "the glossary's title"), "entries": entries, "sha256": sha256,
            "sample": read_sample(g["sample"], len(entries)) if "sample" in g else None}


def exact(value, where):
    """A text of which a page shows every character, so that two different ones never look alike by what is hidden."""
    if tc.text(value, where) != " ".join(value.split()) or UNSEEN.search(value) or any(unicodedata.category(ch) in ("Cc", "Cf", "Cn", "Co", "Cs") for ch in value):
        raise Invalid(f"{where} must hold no invisible character, and no space but one between two words")
    return value


def read_sample(s, entries):
    tc.fields(s, "the sample", ("by", "date", "read", "faults"))
    try:
        date = tc.day(s["date"])
    except Invalid:
        raise Invalid("the sample's date must be a day as YYYY-MM-DD") from None
    # The day begins first at UTC+14, so no reader anywhere has a later date.
    if date > (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=14)).date().isoformat():
        raise Invalid("the sample's date is in the future")
    if type(s["read"]) is not int or type(s["faults"]) is not int or not 0 <= s["faults"] <= s["read"] or not 0 < s["read"] <= entries:
        raise Invalid("the sample must give how many entries were read, from 1 to all of them, and in how many a fault was found")
    return {"by": exact(s["by"], "the sample's by"), "date": date, "read": s["read"], "faults": s["faults"]}


def read_entry(e, where):
    tc.fields(e, where, ("id", "term", "kind", "definition", "rests_on", "limits"), ("confused_with", "other_names", "compared"))
    out = {"id": tc.ident(e["id"], f"{where}: id"),
           **{key: tc.text(e[key], f"{where}: {key}") for key in ("term", "kind", "definition")}}
    out["rests_on"] = {}
    for i, r in enumerate(tc.table_list(e["rests_on"], f"{where}: rests_on"), 1):
        at = f"{where}: rests_on {i}"
        tc.fields(r, at, ("claim", "content_sha256"))
        if not isinstance(r["content_sha256"], str) or not tc.SHA256.fullmatch(r["content_sha256"]):
            raise Invalid(f"{at}: content_sha256 must be 64 lowercase hexadecimal digits")
        if tc.ident(r["claim"], f"{at}: claim") in out["rests_on"]:
            raise Invalid(f"{at} names a claim twice")
        out["rests_on"][r["claim"]] = r["content_sha256"]
    out["limits"] = []
    for i, limit in enumerate(tc.table_list(e["limits"], f"{where}: limits", nonempty=False), 1):
        at = f"{where}: limit {i}"
        tc.fields(limit, at, ("text",), ("waits_for",))
        out["limits"].append((tc.text(limit["text"], f"{at}: text"),
                              [tc.ident(c, f"{at}: waits_for") for c in listed(limit, "waits_for", at)]))
    out["confused_with"] = []
    for i, other in enumerate(tc.table_list(e.get("confused_with", []), f"{where}: confused_with", nonempty=False), 1):
        at = f"{where}: confused_with {i}"
        tc.fields(other, at, ("term",), ("difference",))
        out["confused_with"].append((tc.text(other["term"], f"{at}: term"),
                                     tc.text(other["difference"], f"{at}: difference") if "difference" in other else None))
    out["other_names"] = [tc.text(n, f"{where}: other_names") for n in listed(e, "other_names", where)]
    out["compared"] = tc.text(e["compared"], f"{where}: compared") if "compared" in e else None
    if out["compared"] is not None and not any(ch.isalpha() or ch.isdecimal() for ch in out["compared"]):
        raise Invalid(f"{where}: compared must hold a letter or a digit")
    return out


def listed(table, key, where):
    value = table.get(key, [])
    if not isinstance(value, list) or (key in table and not value):
        raise Invalid(f"{where}: {key} must be a non-empty list")
    return value


def read_traces(path):
    """The claims of a report: each id with its disposition, digest, whether its mark is out of date, and the status of
    each passage that is not verified."""
    try:
        raw = tc.read_regular(path, REPORT_LIMIT)
    except OSError:
        raise Invalid("cannot read the traces: the file is missing or cannot be opened") from None
    except ValueError:
        raise Invalid(f"the traces must be a regular file of at most {REPORT_LIMIT >> 20} MiB") from None
    try:
        report = json.loads(raw.decode("utf-8"))
    except (ValueError, RecursionError):
        raise Invalid(REPORT_NEEDED) from None
    try:
        if report["report"] != tc.PACKETS_VERSION:
            raise Invalid(REPORT_NEEDED)
        claims = {}
        for packet in report["claims"]:
            c = packet["claim"]
            # The tracer's own digest covers the claim's words and what its passages say, with their sources and lines.
            # When it does not match, those were changed after the tracer wrote the report. It does not cover the rest,
            # such as a source's title, and it reads an empty value of any kind as an empty list.
            if tc.ident(c["id"], "a claim's id in the traces") in claims or not packet["basis"] or (
                    not isinstance(packet["contrary"], list)) or (
                    tc.content_digest(c, packet["basis"], packet["exception"], packet["contrary"]) != c["content_sha256"]):
                raise Invalid(REPORT_NEEDED)
            texts = says(packet)
            if not isinstance(c["open_points"], list) or not all(isinstance(t, str) for t in (c["disposition"], *(t for _, t in texts))):
                raise Invalid(REPORT_NEEDED)
            claims[c["id"]] = {
                "disposition": c["disposition"], "digest": c["content_sha256"],
                "old_mark": "mark" in c and c["mark"]["current"] is not True,
                "other_mark": "mark" in c and c["mark"]["disposition"] != c["disposition"],
                "unverified": {item["status"] for _, item in tc.unverified(packet)}, "says": texts}
        return claims
    except (KeyError, TypeError, AttributeError):
        raise Invalid(REPORT_NEEDED) from None


def says(packet):
    """What a claim says, as (what it is, text), for a person who compares a definition with it."""
    def passage(item):
        return '"' + tc.spaced(item["original_wording"]) + '"' if item["status"] == "verified" else f"a passage that is {item['status']}"

    c, exception = packet["claim"], packet["exception"]
    out = [("Statement", c["statement"])]
    out += [("The drafter's inference", c["inference"])] if c["inference"] else []
    out += [("Open point", p) for p in c["open_points"]]
    out += [("Source", passage(item)) for item in packet["basis"]]
    if exception:
        out += [("Exception", exception["statement"]), *(("Source of the exception", passage(item)) for item in exception["basis"])]
    for i, item in enumerate(packet["contrary"], 1):
        out.append((f"Contrary evidence {i}", passage(item)))
        out += [(f"The drafter's note on contrary evidence {i}", item["note"])] if "note" in item else []
    return out


def named(text, claims):
    """The claims that a text names: each word of the form of an id, whatever its numbers. An id without a digit could be
    a plain word, and one without a letter a plain number, so they do not count."""
    forms = {re.sub(r"[0-9]+", "[0-9]+", re.escape(c)) for c in claims if re.search(r"\d", c) and re.search(r"[^\W\d_]", c)}
    words = re.findall(rf"(?<![\w-])(?:{'|'.join(sorted(forms, key=len, reverse=True))})(?![\w-])", text) if forms else []
    return {w for w in words if tc.ID.fullmatch(w)}


def problems(entry, claims):
    """What is out of order in an entry."""
    out = []
    for claim, digest in entry["rests_on"].items():
        now = claims.get(claim)
        if now is None:
            out.append(f"it rests on {claim}, which is not in the traces")
            continue
        if now["disposition"] != ACCEPTED:
            out.append(f"it rests on {claim}, which is not {ACCEPTED}")
        if now["old_mark"]:
            out.append(f"it rests on {claim}, whose mark is out of date")
        if now["other_mark"]:
            out.append(f"it rests on {claim}, whose mark gives another disposition")
        if now["unverified"]:
            out.append(f"it rests on {claim}, which cites a passage that is "
                       + ("withheld" if now["unverified"] == {"withheld"} else "not verified"))
        if now["digest"] != digest:
            out.append(f"{claim} is not as it was when the entry was written: read both again")
    texts = [("the definition", entry["definition"], ())]
    texts += [(f"difference {i}", d, ()) for i, (_, d) in enumerate(entry["confused_with"], 1) if d]
    texts += [(f"limit {i}", t, waits) for i, (t, waits) in enumerate(entry["limits"], 1)]
    for where, text, waits in texts:
        for claim in sorted(named(text, {*claims, *entry["rests_on"], *waits}) - set(entry["rests_on"]) - set(waits)):
            out.append(f"{where} names {claim}, which the entry "
                       + ("neither rests on nor waits for" if where.startswith("limit") else "does not rest on"))
        for claim in waits:
            if claim not in claims:
                out.append(f"{where} waits for {claim}, which is not in the traces")
            elif claims[claim]["disposition"] == ACCEPTED:
                out.append(f"{where} waits for {claim}, which is {ACCEPTED} now")
    return out


def chosen(glossary, number):
    """The entries of a sample, in the glossary's order. The digest of the glossary decides, and not a person."""
    entries = glossary["entries"]
    rank = sorted(entries, key=lambda e: hashlib.sha256(f"{glossary['sha256']} {e['id']}".encode()).digest())
    ids = {e["id"] for e in rank[:number]}
    return [e for e in entries if e["id"] in ids]


def plain(text):
    """A text on one line, with the number of each character that shows nothing."""
    return "".join(f"[U+{ord(ch):04X}]" if unicodedata.category(ch) in ("Cc", "Cf", "Zl", "Zp") or UNSEEN.match(ch) else ch
                   for ch in tc.spaced(text).replace("[U+", "[[U+"))


def beside(glossary, claims, number, cues):
    """The reading page: each definition with what the claims that it names say."""
    entries = chosen(glossary, number)
    out = [f"{plain(glossary['title'])}: definitions beside their claims", "",
           f"{len(entries)} of {len(glossary['entries'])} entries. Glossary sha256 {glossary['sha256']}.", "",
           "For each sentence of a definition: do the claims under it say this? Does it keep each of their conditions, exceptions and doubts?"]
    for e in entries:
        names = sorted(named(e["definition"], {*claims, *e["rests_on"]}))
        left = [c for c in dict.fromkeys(e["rests_on"]) if c not in names]
        out += ["", "=" * 80, f"{e['id']}: {plain(e['term'])}", "", f"Definition: {plain(e['definition'])}", ""]
        out += [line for c in names for line in shown(c, claims, cues)] or ["The definition names no claim."]
        if left:
            out += ["", "The entry rests on these claims, and its definition does not name them:", ""] + [line for c in left for line in shown(c, claims, cues)]
        if e["limits"]:
            out += ["", "Limits that the entry gives:"] + [f"  {plain(t)}" for t, _ in e["limits"]]
    return "\n".join(out) + "\n"


def shown(claim, claims, cues):
    """The lines of one claim on the reading page."""
    if claim not in claims:
        return [f"{claim} is not in the traces."]
    out = [f"{claim}, {claims[claim]['disposition']}"]
    for what, text in claims[claim]["says"]:
        out.append(f"  {what}: {plain(text)}")
        if cues:
            words = dict.fromkeys(text[c["start"]:c["end"]] for c in qualifiers.limiting(qualifiers.cues_in(text, cues)))
            out += [f"    May limit it: {', '.join(map(plain, words))}"] if words else []
    return out


def uncompared(glossary):
    """How many entries do not say where their term was compared with existing ones."""
    return sum(e["compared"] is None for e in glossary["entries"])


def literal(text):
    """A text from exact() that Markdown shows as it is: a backslash before each ASCII punctuation mark takes away its meaning."""
    return re.sub(r"([!-/:-@\[-`{-~])", r"\\\1", text)


def page(glossary):
    """The glossary as Markdown, one heading for each term, so that a claim can link its entry."""
    out = [f"# {glossary['title']}", "", "Proposed. Nothing here is approved: that is for the owner of the terms."]
    if n := uncompared(glossary):
        out += ["", f"{n} of the {len(glossary['entries'])} entries name no comparison with existing terms."]
    if s := glossary["sample"]:
        out += ["", f"{literal(s['by'])} read {s['read']} of the {len(glossary['entries'])} entries against their claims on {s['date']} and "
                    f"found a fault in {s['faults']}. Other entries may have faults too."]
    for e in glossary["entries"]:
        out += ["", f"## {e['term']}", "", f"{e['id']}. Kind: {e['kind']}."
                + (f" Other names: {', '.join(e['other_names'])}." if e["other_names"] else ""),
                "", f"**Proposed definition.** {e['definition']}", "", f"**Rests on.** {', '.join(e['rests_on'])}."]
        if e["compared"]:
            out += ["", f"**Comparison with existing terms, as the entry names it.** {literal(e['compared'])}"]
        if e["limits"]:
            out += ["", "**Limits.**", ""]
            out += [f"- {t}" + (f" (Waits for {', '.join(waits)}.)" if waits else "") for t, waits in e["limits"]]
        if e["confused_with"]:
            out += ["", "**Often confused with.**", ""]
            out += [f"- {term}" + (f": {difference}" if difference else ": no claim states the difference yet.")
                    for term, difference in e["confused_with"]]
    return "\n".join(out) + "\n"


def run(glossary_path, traces_path, page_path=None, beside_path=None, number=None, cues_path=None):
    if any(p is not None and (not p or os.path.lexists(p)) for p in (page_path, beside_path)):
        raise Invalid("the page path is empty or already exists; nothing is replaced")
    if page_path is not None and beside_path is not None:
        raise Invalid("give --write or --beside, not both")
    if beside_path is not None and not beside_path.lower().endswith(".txt"):
        raise Invalid("the page of --beside is plain text, so its name must end in .txt")
    if beside_path is None and (number is not None or cues_path is not None):
        raise Invalid("--sample and --cues go with --beside")
    glossary, claims = read_glossary(glossary_path), read_traces(traces_path)
    if number is not None and not 0 < number <= len(glossary["entries"]):
        raise Invalid("--sample must be a number from 1 to the number of entries")
    cues = qualifiers.read_cues(cues_path) if cues_path is not None else None
    found = [(e["id"], problems(e, claims)) for e in glossary["entries"]]
    lines = [f"OUT OF ORDER {eid}: {why}" for eid, whys in found for why in whys]
    bad = sum(bool(whys) for _, whys in found)
    if page_path is not None and not bad:
        tc.write_file(page_path, page(glossary).encode("utf-8"), "page")
    if beside_path is not None:
        tc.write_file(beside_path, beside(glossary, claims, number, cues).encode("utf-8"), "page")
    lines.append(f"TOTAL {len(found)} entries: {len(found) - bad} in order, {bad} not. Whether a definition says what its "
                 "claims say is for the reviewer.")
    if n := uncompared(glossary):
        lines.append(f"NOT COMPARED {n} of {len(found)} entries name no comparison with existing terms. A term needs one before "
                     "it is proposed for the ontology.")
    if page_path is not None and bad:
        lines.append("No page was written.")
    return int(bad > 0), "".join(tc.visible(line) + "\n" for line in lines)


class Arguments(tc.Arguments):
    needs = "--glossary and --traces, and optionally --write or --beside, each with one path; --beside takes --sample N and --cues"


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):     # the same bytes on every host
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    parser = Arguments(description=__doc__.splitlines()[0])
    parser.add_argument("--glossary", required=True)
    parser.add_argument("--traces", required=True)
    parser.add_argument("--write")
    parser.add_argument("--beside")
    parser.add_argument("--sample", type=int)
    parser.add_argument("--cues")
    args = parser.parse_args(argv)
    try:
        code, summary = run(args.glossary, args.traces, args.write, args.beside, args.sample, args.cues)
    except Invalid as exc:
        print(f"ERROR {tc.visible(str(exc))}", file=sys.stderr)
        return 2
    sys.stdout.write(summary)
    return code


if __name__ == "__main__":
    sys.exit(main())
