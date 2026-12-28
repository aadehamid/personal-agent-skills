#!/usr/bin/env python3
"""Check a proposed glossary against the claims that it rests on, and write it as a page for its reviewer.

    uv run --no-project --python=">=3.11" python trace_claim.py --sources SOURCES.toml --claims CLAIMS... --report NEW.json
    uv run --no-project --python=">=3.11" python glossary.py --glossary GLOSSARY.toml --traces NEW.json [--write NEW.md]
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

An entry is out of order when
  - it rests on a claim that the report does not hold, that is not accepted-for-review, whose mark is out of date or
    gives another disposition, or that cites a passage which is not verified. A withheld passage is not: trace with a sources record for people who
    may read it
  - a claim that it rests on has another content_sha256 now: read the claim again, then the entry, then record the digest
  - its definition or a difference names a claim that it does not rest on, or a limit names one that it neither rests on
    nor waits for. A claim is named by its id, when that id holds a letter and a digit. Words of the same form, such as
    C9 beside C1, name a claim that the report does not hold
  - a limit waits for a claim that is accepted by now, or that the report does not hold

The tool cannot tell whether a definition says what its claims say, and it approves nothing: both are for the reviewer.
It has no access to the sources record, so it does not screen your words for restricted material.

Exit codes: 0 every entry is in order; 1 the console lists what is not; 2 invalid input or an existing page: nothing is
written. A report may have 256 MiB. The page is written with exit 0 only. The console names entries and claims by id, and never repeats a text.
"""
import json
import os
import re
import sys

import trace_claim as tc
from trace_claim import Invalid

GLOSSARY_VERSION = "ontology-glossary/1"
ACCEPTED = "accepted-for-review"
REPORT_LIMIT = 256 << 20       # the traces of many claims, with every passage
REPORT_NEEDED = "the traces must be a report that trace_claim.py wrote with --claims"


def read_glossary(path):
    g = tc.fields(tc.read_toml(path, "glossary"), "the glossary", ("glossary", "title", "entry"))
    if g["glossary"] != GLOSSARY_VERSION:
        raise Invalid(f'the glossary must say glossary = "{GLOSSARY_VERSION}"')
    entries = [read_entry(e, f"entry {i}") for i, e in enumerate(tc.table_list(g["entry"], "entry"), 1)]
    for key, what in (("id", "id"), ("term", "term")):
        seen = {}
        for i, e in enumerate(entries, 1):
            if seen.setdefault(e[key].casefold(), i) != i:
                raise Invalid(f"entry {i} has the same {what} as entry {seen[e[key].casefold()]}")
    return {"title": tc.text(g["title"], "the glossary's title"), "entries": entries}


def read_entry(e, where):
    tc.fields(e, where, ("id", "term", "kind", "definition", "rests_on", "limits"), ("confused_with", "other_names"))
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
            claims[c["id"]] = {
                "disposition": c["disposition"], "digest": c["content_sha256"],
                "old_mark": "mark" in c and c["mark"]["current"] is not True,
                "other_mark": "mark" in c and c["mark"]["disposition"] != c["disposition"],
                "unverified": {item["status"] for _, item in tc.unverified(packet)}}
        return claims
    except (KeyError, TypeError, AttributeError):
        raise Invalid(REPORT_NEEDED) from None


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


def page(glossary):
    """The glossary as Markdown, one heading for each term, so that a claim can link its entry."""
    out = [f"# {glossary['title']}", "", "Proposed. Nothing here is approved: that is for the owner of the terms."]
    for e in glossary["entries"]:
        out += ["", f"## {e['term']}", "", f"{e['id']}. Kind: {e['kind']}."
                + (f" Other names: {', '.join(e['other_names'])}." if e["other_names"] else ""),
                "", f"**Proposed definition.** {e['definition']}", "", f"**Rests on.** {', '.join(e['rests_on'])}."]
        if e["limits"]:
            out += ["", "**Limits.**", ""]
            out += [f"- {t}" + (f" (Waits for {', '.join(waits)}.)" if waits else "") for t, waits in e["limits"]]
        if e["confused_with"]:
            out += ["", "**Often confused with.**", ""]
            out += [f"- {term}" + (f": {difference}" if difference else ": no claim states the difference yet.")
                    for term, difference in e["confused_with"]]
    return "\n".join(out) + "\n"


def run(glossary_path, traces_path, page_path=None):
    if page_path is not None and (not page_path or os.path.lexists(page_path)):
        raise Invalid("the page path is empty or already exists; nothing is replaced")
    glossary, claims = read_glossary(glossary_path), read_traces(traces_path)
    found = [(e["id"], problems(e, claims)) for e in glossary["entries"]]
    lines = [f"OUT OF ORDER {eid}: {why}" for eid, whys in found for why in whys]
    bad = sum(bool(whys) for _, whys in found)
    if page_path is not None and not bad:
        tc.write_file(page_path, page(glossary).encode("utf-8"), "page")
    lines.append(f"TOTAL {len(found)} entries: {len(found) - bad} in order, {bad} not. Whether a definition says what its "
                 "claims say is for the reviewer.")
    if page_path is not None and bad:
        lines.append("No page was written.")
    return int(bad > 0), "".join(tc.visible(line) + "\n" for line in lines)


class Arguments(tc.Arguments):
    needs = "--glossary and --traces, and optionally --write, each with one path"


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):     # the same bytes on every host
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    parser = Arguments(description=__doc__.splitlines()[0])
    parser.add_argument("--glossary", required=True)
    parser.add_argument("--traces", required=True)
    parser.add_argument("--write")
    args = parser.parse_args(argv)
    try:
        code, summary = run(args.glossary, args.traces, args.write)
    except Invalid as exc:
        print(f"ERROR {tc.visible(str(exc))}", file=sys.stderr)
        return 2
    sys.stdout.write(summary)
    return code


if __name__ == "__main__":
    sys.exit(main())
