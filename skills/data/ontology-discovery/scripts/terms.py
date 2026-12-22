#!/usr/bin/env python3
"""Build a matcher from approved vocabulary labels, and find candidate concepts in one permitted document with it.
Nothing here says that two things are the same, and nothing is approved.

    uv run --no-project --with rdflib python terms.py build --profile TERMS.toml \\
        --authority AUTHORITY.toml --matcher MATCHER.json
    uv run --no-project --with spacy==3.8.21 python terms.py match --profile TERMS.toml --matcher MATCHER.json \\
        --sources SOURCES.toml --source ID --report REPORT.json

PROFILE (ontology-terms/1, templates/terms.toml) says which labels may be matched:
  version (of the matcher), language (a code such as en; labels tagged en or en-GB count, untagged ones do not) and
  approved_by, who must be able to grant approve in AUTHORITY, the roster of check_request.py.
  [[vocabulary]]    a SKOS file in Turtle: id, path (inside the profile's folder), sha256 (of the version approved),
                    scheme (the IRI of the concept scheme read from it), scope (what the scheme covers), approval, and
                    optionally hidden = "permitted" to match its hidden labels. approval is "each concept", when only a
                    concept with dcterms:dateAccepted is approved, or "whole vocabulary".
  [[abbreviation]]  optional: text and concept (the IRI), an abbreviation the project uses for it.
  [[exclude]]       optional: concept, reason and, to leave out one label, label. Without label, or when the label is
                    the preferred one, the whole concept is left out.

build writes MATCHER (ontology-terms-matcher/1). Each entry keeps the concept's IRI, scheme, scope, language, label
predicate (prefLabel, altLabel, hiddenLabel or abbreviation), the text to match and the display name, which is always
the preferred label. A concept that any of the vocabularies marks owl:deprecated (with anything but false), or that is
not approved or excluded, never enters. Nor does an excluded label, a hidden one without permission, or one without a
letter or digit. The file only counts them. The same input and rdflib give the same bytes.

match checks first that the profile and every vocabulary are the ones the matcher was built from. After any change,
someone with authority updates the profile, and the matcher must be built again. It reads the document as extract.py
does: the same permissions, blocks, NFC form and offsets, and the same guarantee that spaCy never reads restricted
lines. A label matches as words, ignoring case and line breaks; an abbreviation only in the case written, so that IT
is not "it". The report (ontology-terms-report/1) gives:
  items            each matched text with its place in the original file and every concept it may name. A text that
                   may name several is listed for review, and so are matches that overlap: nothing is merged.
  unmatched_lines  the lines read in which nothing matched, for a person to sample for new terms.
A match with a hidden label shows the document's own words and the preferred label, and says hiddenLabel.
An item is a candidate for review: a match does not show that the document means that concept, and no match does not
show that a term is absent.

Exit codes: 0 written, with nothing to settle beyond the candidates; 1 written, with what to settle in to_review;
2 invalid input, a changed vocabulary or an existing output: nothing is written; 3 rdflib (build: nothing is written)
or spaCy (match: a report saying so is written) is missing.
"""
import hashlib
import json
import os
import sys
import unicodedata

import extract
import reuse
import trace_claim as tc
from extract import Skipped
from trace_claim import Invalid

PROFILE_VERSION = "ontology-terms/1"
MATCHER_VERSION = "ontology-terms-matcher/1"
REPORT_VERSION = "ontology-terms-report/1"
APPROVALS = ("each concept", "whole vocabulary")
PREDICATES = ("prefLabel", "altLabel", "hiddenLabel", "abbreviation")
ENTRY = ("concept", "scheme", "scope", "predicate", "language", "text", "display")
LEFT_OUT = ("deprecated concepts", "concepts not approved", "excluded concepts", "excluded labels",
            "hidden labels not permitted", "labels in another language", "concepts without a preferred label",
            "members of a scheme that are not concepts", "labels that cannot be matched")
REBUILD = "after someone with authority approves the change in the profile, build the matcher again"
MANUAL = "compare the document with the approved vocabularies by hand"
NOTE = ("Each item is a candidate for review: a match does not show that the document means that concept, and no match "
        "does not show that a term is absent.")


def admitted(deprecated, accepted, needs_acceptance, excluded):
    """Why a concept stays out of the matcher, or None when it enters."""
    if deprecated:
        return "deprecated concepts"
    if needs_acceptance and not accepted:
        return "concepts not approved"
    return "excluded concepts" if excluded else None


def one_space(text):
    """The text with each run of white space as one space, and where each of its characters stands in the original."""
    places = [i for i, ch in enumerate(text) if not (ch.isspace() and i and text[i - 1].isspace())]
    return "".join(" " if text[i].isspace() else text[i] for i in places), places


def one_line(value):
    """A label as it is matched: on one line, single spaces, NFC."""
    return unicodedata.normalize("NFC", tc.spaced(value))


def matchable(value):
    return any(ch.isalnum() for ch in value) and len(value) <= extract.PHRASE_LIMIT


def phrase(value, where):
    value = one_line(tc.text(value, where))
    if not matchable(value):
        raise Invalid(f"{where} must hold a letter or digit and at most {extract.PHRASE_LIMIT} characters")
    return value


def sealed(record):
    """The digest of a record without its own sha256 field."""
    body = {k: v for k, v in record.items() if k != "sha256"}
    return hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=True).encode()).hexdigest()


# Reading the profile and the vocabularies.

def tables(data, key):
    return enumerate(tc.table_list(data.get(key, []), key, nonempty=key == "vocabulary"), 1)


def read_profile(path):
    data = tc.read_toml(path, "terms profile")
    tc.fields(data, "the terms profile", ("terms", "version", "language", "approved_by", "vocabulary"),
              ("abbreviation", "exclude"))
    if data["terms"] != PROFILE_VERSION:
        raise Invalid(f"the terms profile must say terms = \"{PROFILE_VERSION}\"")
    if not isinstance(data["language"], str) or not extract.LANGUAGE.fullmatch(data["language"]):
        raise Invalid("the terms profile's language must be a two- or three-letter language code, such as en")
    profile = {"version": tc.text(data["version"], "the terms profile's version"), "language": data["language"],
               "approved_by": tc.text(data["approved_by"], "the terms profile's approved_by"),
               "vocabulary": [], "abbreviation": [], "exclude": []}
    base = os.path.realpath(os.path.dirname(os.path.abspath(path)))
    for i, v in tables(data, "vocabulary"):
        where = f"vocabulary {i}"
        tc.fields(v, where, ("id", "path", "sha256", "scheme", "scope", "approval"), ("hidden",))
        if v["approval"] not in APPROVALS:
            raise Invalid(f"{where}: approval must be one of {', '.join(APPROVALS)}")
        if v.get("hidden", "permitted") != "permitted":
            raise Invalid(f"{where}: hidden may only say \"permitted\"; leave it out otherwise")
        if not isinstance(v["sha256"], str) or not tc.SHA256.fullmatch(v["sha256"]):
            raise Invalid(f"{where}: sha256 must be 64 lowercase hex digits")
        entry = {"id": tc.ident(v["id"], f"{where} id"), "sha256": v["sha256"], "approval": v["approval"],
                 "scheme": tc.text(v["scheme"], f"{where} scheme"), "scope": tc.text(v["scope"], f"{where} scope"),
                 "hidden": "hidden" in v, "real": tc.inside(base, v["path"], f"{where} path")}
        if any(entry["id"] == o["id"] or entry["scheme"] == o["scheme"] for o in profile["vocabulary"]):
            raise Invalid(f"{where}: its id or scheme is given to an earlier vocabulary too")
        profile["vocabulary"].append(entry)
    for i, a in tables(data, "abbreviation"):
        tc.fields(a, f"abbreviation {i}", ("text", "concept"))
        profile["abbreviation"].append({"text": phrase(a["text"], f"abbreviation {i} text"),
                                        "concept": tc.text(a["concept"], f"abbreviation {i} concept")})
    for i, e in tables(data, "exclude"):
        tc.fields(e, f"exclude {i}", ("concept", "reason"), ("label",))
        tc.text(e["reason"], f"exclude {i} reason")
        profile["exclude"].append({"concept": tc.text(e["concept"], f"exclude {i} concept"),
                                   "label": phrase(e["label"], f"exclude {i} label") if "label" in e else None})
    return {**profile, "sha256": sealed(data)}   # of what was read, so the file is read once


def read_vocabulary(entry, i):
    """The file's bytes, when they are the version the profile approves."""
    try:
        raw = tc.read_regular(entry["real"], tc.SOURCE_LIMIT)
    except (OSError, ValueError):
        raise Invalid(f"vocabulary {i} cannot be read") from None
    if hashlib.sha256(raw).hexdigest() != entry["sha256"]:
        raise Invalid(f"vocabulary {i} is not the version the profile approves (sha256); {REBUILD}")
    return raw


# Building.

def concepts(raw, entry, i, language):
    """rdflib's version; each concept of the scheme, with whether it is deprecated or accepted and its labels by
    predicate; and how many members of the scheme are not concepts."""
    try:
        import rdflib
        from rdflib.namespace import DCTERMS, OWL, RDF, SKOS
    except ImportError:
        raise Skipped("rdflib is not installed") from None
    graph = rdflib.Graph()
    try:
        graph.parse(data=raw, format="turtle")
    except Exception:   # the parser raises many types, and its message quotes the file
        raise Invalid(f"vocabulary {i} is not valid Turtle") from None
    scheme = rdflib.URIRef(entry["scheme"])
    members = set(graph.subjects(SKOS.inScheme, scheme)) | set(graph.subjects(SKOS.topConceptOf, scheme))
    members |= set(graph.objects(scheme, SKOS.hasTopConcept))
    out = {}
    for c in sorted(m for m in members if isinstance(m, rdflib.URIRef) and (m, RDF.type, SKOS.Concept) in graph):
        labels, elsewhere = [], 0
        for predicate in PREDICATES[:3]:
            for label in graph.objects(c, SKOS[predicate]):
                tag = (getattr(label, "language", None) or "").lower()
                if tag == language or tag.startswith(language + "-"):
                    labels.append((predicate, tag, one_line(str(label))))
                else:
                    elsewhere += 1
        out[str(c)] = {"deprecated": any(not isinstance(o, rdflib.Literal) or o.toPython() is not False
                                         for o in graph.objects(c, OWL.deprecated)),
                       "accepted": (c, DCTERMS.dateAccepted, None) in graph,
                       "labels": sorted(set(labels)), "elsewhere": elsewhere}
    if not out:
        raise Invalid(f"vocabulary {i} holds no concept in its scheme")
    return rdflib.__version__, out, len(members) - len(out)


def preferred(labels, language, i):
    """The display name: the preferred label in the profile's language, or in its first regional form."""
    names = [(tag != language, tag, text) for predicate, tag, text in labels if predicate == "prefLabel"]
    if len({tag for _, tag, _ in names}) != len(names):
        raise Invalid(f"vocabulary {i}: a concept has two preferred labels in one language")
    return min(names)[2] if names else None


def vocabularies(profile):
    return [{k: v[k] for k in ("id", "scheme", "scope", "sha256")} for v in profile["vocabulary"]]


def compiled(profile):
    """The matcher for a profile."""
    entries, left_out, display, version = [], dict.fromkeys(LEFT_OUT, 0), {}, None
    used, shut = set(), {}
    read = [concepts(read_vocabulary(v, i), v, i, profile["language"]) for i, v in enumerate(profile["vocabulary"], 1)]
    retired = {iri for _, found, _ in read for iri, c in found.items() if c["deprecated"]}
    for i, (v, (version, found, others)) in enumerate(zip(profile["vocabulary"], read), 1):
        left_out["members of a scheme that are not concepts"] += others
        for iri, c in found.items():
            whole, barred = False, set()
            for k, e in enumerate(profile["exclude"]):
                if e["concept"] != iri:
                    continue
                folded = e["label"] and tc.folded(e["label"])
                hits = [p for p, _, t in c["labels"] if folded in (None, tc.folded(t))]
                if folded is None or hits:
                    used.add(k)
                whole = whole or folded is None or "prefLabel" in hits
                barred.add(folded)
            shut.setdefault(iri, set()).update(barred)
            why = admitted(iri in retired, c["accepted"], v["approval"] == "each concept", whole)
            if why:
                left_out[why] += 1
                continue
            name = preferred(c["labels"], profile["language"], i)
            left_out["labels in another language"] += c["elsewhere"]
            if name is None:
                left_out["concepts without a preferred label"] += 1
                continue
            base = {"concept": iri, "scheme": v["scheme"], "scope": v["scope"], "display": name}
            display.setdefault(iri, []).append(base)
            for predicate, tag, text in c["labels"]:
                if tc.folded(text) in barred:
                    left_out["excluded labels"] += 1
                elif predicate == "hiddenLabel" and not v["hidden"]:
                    left_out["hidden labels not permitted"] += 1
                elif not matchable(text):
                    left_out["labels that cannot be matched"] += 1
                else:
                    entries.append({**base, "predicate": predicate, "language": tag, "text": text})
    for k in range(len(profile["exclude"])):
        if k not in used:
            raise Invalid(f"exclude {k + 1} names no concept or label in the vocabularies")
    for k, a in enumerate(profile["abbreviation"], 1):
        if a["concept"] not in display:
            raise Invalid(f"abbreviation {k} names no concept in the matcher")
        if tc.folded(a["text"]) in shut[a["concept"]]:
            raise Invalid(f"abbreviation {k} is a label the profile excludes for that concept")
        entries += [{**base, "predicate": "abbreviation", "language": profile["language"], "text": a["text"]}
                    for base in display[a["concept"]]]
    if not entries:
        raise Invalid("no approved label is left to match; nothing was written")
    unique = {tuple(e[k] for k in ENTRY) for e in entries}
    matcher = {"matcher": MATCHER_VERSION, "version": profile["version"], "language": profile["language"],
               "approved_by": profile["approved_by"], "rdflib": version, "profile_sha256": profile["sha256"],
               "vocabularies": vocabularies(profile),
               "left_out": left_out, "entries": [dict(zip(ENTRY, e)) for e in sorted(unique)]}
    return {**matcher, "sha256": sealed(matcher)}


def build(profile_path, authority_path, matcher_path):
    profile = read_profile(profile_path)
    if "approve" not in reuse.read_roster(authority_path).get(profile["approved_by"], ()):
        raise Invalid("the authority roster does not let the person in approved_by approve")
    matcher = compiled(profile)
    data = (json.dumps(matcher, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    if len(data) > extract.REPORT_LIMIT:
        raise Invalid(f"the matcher would be larger than match reads ({extract.REPORT_LIMIT} bytes)")
    extract.write_new(matcher_path, data, "matcher")
    out = [f"matcher {matcher['version']}: {extract.plural(len(matcher['entries']), 'label', 'labels')} to match"]
    out += [f"left out: {n} {what}" for what, n in matcher["left_out"].items() if n]
    return 0, "".join(tc.visible(line) + "\n" for line in out)


# Matching.

def read_matcher(path, profile):
    _, m = extract.read_json(path, "matcher")
    if not isinstance(m, dict) or m.get("matcher") != MATCHER_VERSION or m.get("sha256") != sealed(m):
        raise Invalid("the matcher is not one that build wrote, or it has been edited; build the matcher again")
    if m.get("profile_sha256") != profile["sha256"]:
        raise Invalid(f"the matcher was built from another version of the profile; {REBUILD}")
    entries = m.get("entries")
    if not (isinstance(entries, list) and entries and all(
            isinstance(e, dict) and set(e) == set(ENTRY) and all(isinstance(x, str) for x in e.values())
            and e["predicate"] in PREDICATES for e in entries)) \
            or [m.get(k) for k in ("version", "language", "approved_by", "vocabularies")] != [
                profile["version"], profile["language"], profile["approved_by"], vocabularies(profile)]:
        raise Invalid("the matcher does not have the shape that build writes; build the matcher again")
    for i, v in enumerate(profile["vocabulary"], 1):
        read_vocabulary(v, i)
    return m


def pipeline(matcher):
    """spaCy's tokenizer with one phrase matcher that ignores case and one, for abbreviations, that does not."""
    try:
        import spacy
        from spacy.matcher import PhraseMatcher
    except ImportError:
        raise Skipped("spaCy is not installed; it is optional") from None
    try:
        nlp = spacy.blank(matcher["language"])
    except (ImportError, KeyError, ValueError, OSError):
        raise Skipped("spaCy has no language data for the matcher's language") from None
    pair = PhraseMatcher(nlp.vocab, attr="LOWER"), PhraseMatcher(nlp.vocab, attr="ORTH")
    for n, e in enumerate(matcher["entries"]):
        pair[e["predicate"] == "abbreviation"].add(str(n), [nlp(e["text"])])
    return spacy.__version__, nlp, pair


def candidates(entries):
    """One candidate for each concept in each scheme, with every predicate that matched."""
    out = {}
    for e in entries:
        key = e["concept"], e["scheme"]
        c = out.setdefault(key, {k: e[k] for k in ("concept", "scheme", "scope", "display")} | {"predicates": set()})
        c["predicates"].add(e["predicate"])
    return [{**c, "predicates": sorted(c["predicates"], key=PREDICATES.index)} for _, c in sorted(out.items())]


def line_runs(numbers):
    """Line numbers as [first, last] runs."""
    out = []
    for n in sorted(numbers):
        if out and out[-1][1] == n - 1:
            out[-1][1] = n
        else:
            out.append([n, n])
    return out


def settle(items):
    """What the matches leave for a person: a text with several concepts, and overlaps between different ones."""
    out = []
    for k, i in enumerate(items):
        named = {c["concept"] for c in i["candidates"]}
        if len(named) > 1:
            out.append(f"item {i['n']}: \"{tc.spaced(i['text'])}\" may name {len(named)} concepts; a person "
                       "decides from the context, nothing is merged")
        for j in items[k + 1:]:
            if j["chars"][0] >= i["chars"][1]:
                break
            if named != {c["concept"] for c in j["candidates"]}:
                out.append(f"items {i['n']} and {j['n']} overlap and name different concepts; a person decides")
    return out


def console(report):
    s = report["source"]
    lines = [f"Source {s['id']} ({s['title']}, {s['version']})"]
    if report["matching"] == "skipped":
        lines.append("matching was SKIPPED")
    for i in report["items"]:
        named = "; ".join(f"{c['display']} [{c['scope']}] by {', '.join(c['predicates'])}" for c in i["candidates"])
        lines.append(f"{i['n']}. lines {i['lines'][0]}-{i['lines'][1]} \"{i['text']}\": {named}")
    lines += [f"SKIPPED {line}" for line in report["skipped"]]
    lines += [f"TO REVIEW {line}" for line in report["to_review"]] + [NOTE]
    return "".join(tc.visible(line) + "\n" for line in lines)


def match(profile_path, matcher_path, sources_path, chosen, report_path):
    profile = read_profile(profile_path)
    matcher = read_matcher(matcher_path, profile)
    sources = tc.read_sources(sources_path)
    source = extract.permitted_original(sources, chosen)
    if os.path.lexists(report_path):
        raise Invalid("the report path already exists; nothing is replaced")
    doc = extract.Text(source)
    parts, withheld_lines, names, runs, elsewhere = extract.screened(doc, source, sources)
    # spaCy reads every label, so one that repeats restricted material is refused before it does.
    for value in {v for e in matcher["entries"] for v in e.values()}:
        if tc.repeated(value, names, runs):
            raise Invalid("a label or name in the matcher repeats restricted material; ask the steward to exclude it; "
                          "nothing was written")
    skipped, to_review = extract.withheld_notes(source, sources, withheld_lines, elsewhere)
    report = {"terms": REPORT_VERSION,
              "source": {"id": source["id"], "title": source["title"], "version": source["version"],
                         "sha256": doc.sha256},
              "matcher": {k: matcher[k] for k in ("version", "language", "approved_by", "sha256", "vocabularies")}}
    items, unmatched, version = [], [], None
    try:
        version, nlp, pair = pipeline(matcher)
    except Skipped as exc:
        to_review.insert(0, f"matching was skipped ({exc}): {MANUAL}")
    else:
        found, quiet = {}, set()
        for first, last in parts:
            text, original, fell_back = extract.mapped(doc, first, last)
            if len(text) > nlp.max_length:
                to_review.append(f"lines {first}-{last} were not read: the block is longer than spaCy reads at once; "
                                 "a person must check them")
                continue
            if fell_back:
                to_review.append(f"lines {first}-{last} were matched without NFC normalization: their NFC form cannot "
                                 "be mapped back to the original")
            line, places = one_space(text)   # a label may run over the end of a line
            spacy_doc = nlp(line)
            quiet |= set(range(first, last + 1))
            for one in pair:
                for key, a, b in one(spacy_doc):
                    span = spacy_doc[a:b]
                    place = original(places[span.start_char], places[span.end_char - 1] + 1)
                    found.setdefault(place, []).append(matcher["entries"][int(nlp.vocab.strings[key])])
        dropped = 0
        for (a, b), entries in sorted(found.items()):
            entry = extract.item(doc, "term", a, b, ())
            quiet -= set(range(entry["lines"][0], entry["lines"][1] + 1))
            if tc.repeated(entry["text"], names, runs):
                dropped += 1
                continue
            entry = {k: v for k, v in entry.items() if k not in ("label", "patterns")}
            items.append({"n": len(items) + 1, **entry, "candidates": candidates(entries)})
        if dropped:
            to_review.append(f"{dropped} matched texts were withheld: they repeat restricted material; a person with "
                             "access must check them")
        unmatched = line_runs(quiet)
        to_review += settle(items)
        if unmatched:
            to_review.append(f"{len(quiet)} of the lines read have no match (unmatched_lines); sample them for terms "
                             "the vocabularies lack")
    report.update({"matching": "done" if version else "skipped", "spacy": version, "note": NOTE, "skipped": skipped,
                   "items": items, "unmatched_lines": unmatched, "to_review": to_review})
    summary = console(report)
    tc.refuse_repeats("report", [*tc.strings(report), summary], names, runs)
    extract.write_report(report, report_path)
    return 3 if version is None else 1 if to_review else 0, summary


class Arguments(tc.Arguments):
    needs = ("build with --profile, --authority and --matcher, or match with --profile, --matcher, --sources, --source "
             "and --report")


def main(argv=None):
    parser = Arguments(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True, parser_class=Arguments)
    for name, options in (("build", ("authority",)), ("match", ("sources", "source", "report"))):
        command = commands.add_parser(name)
        for option in ("profile", "matcher") + options:
            command.add_argument(f"--{option}", required=True)
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
    try:
        if args.command == "build":
            code, summary = build(args.profile, args.authority, args.matcher)
        else:
            code, summary = match(args.profile, args.matcher, args.sources, args.source, args.report)
    except Skipped as exc:
        print(f"SKIPPED {exc}: the matcher was not built; {MANUAL}", file=sys.stderr)
        return 3
    except Invalid as exc:
        print(f"ERROR {tc.visible(str(exc))}", file=sys.stderr)
        return 2
    sys.stdout.write(summary)
    return code


if __name__ == "__main__":
    sys.exit(main())
