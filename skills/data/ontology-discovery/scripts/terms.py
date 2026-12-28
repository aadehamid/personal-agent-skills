#!/usr/bin/env python3
"""Build a matcher from approved vocabulary labels, and find candidate concepts in one permitted document with it.
Nothing here says that two things are the same, and nothing is approved.

    uv run --no-project --python=">=3.11" --with rdflib python terms.py build --profile TERMS.toml \\
        --authority AUTHORITY.toml --matcher MATCHER.json
    uv run --no-project --python=">=3.11" --with spacy==3.8.21 python terms.py match --profile TERMS.toml --matcher MATCHER.json \\
        --sources SOURCES.toml --source ID --report REPORT.json
    a PDF source also needs: --with pypdf==7.4.2

PROFILE (ontology-terms/1, templates/terms.toml) says which labels may be matched:
  version (of the matcher), language (a code such as en; labels tagged en or en-GB count, untagged ones do not) and
  approved_by, who must be able to grant approve in AUTHORITY, the roster of check_request.py, without a limit to
  named files.
  [[vocabulary]]    a SKOS file in Turtle: id, path (inside the profile's folder, at most 16 MiB), sha256 (of the
                    version approved), scheme (the IRI of the concept scheme read from it), scope (what the scheme
                    covers), approval, and optionally hidden = "permitted" to match its hidden labels. approval is
                    "each concept", when only a concept whose dcterms:dateAccepted is a valid xsd:date or xsd:dateTime
                    is approved, or "whole vocabulary".
  [[abbreviation]]  optional: text and concept (the IRI), an abbreviation the project uses for it.
  [[exclude]]       optional: concept, reason and, to leave out one label, label. Without label, or when the label is
                    the preferred one, the whole concept is left out.

build writes MATCHER (ontology-terms-matcher/1). Each entry keeps the concept's IRI, scheme, scope, language, label
predicate (prefLabel, altLabel, hiddenLabel or abbreviation), the text to match and the display name, which is always
the preferred label. What may not enter is decided from all the files together, whichever file or abbreviation brings
it. A concept stays out when any file marks it owl:deprecated (with anything but the boolean false), when it is
excluded, and in a vocabulary where it is not approved; a deprecated scheme is refused. An excluded label stays out, and
so does a hidden one when any vocabulary without permission hides it, however its words are spaced or their letters
encoded: a refusal compares the words that a match compares, more broadly. When an approved concept also has a hidden
label's text as a preferred or alternative label, it is matched as that label. A label without a letter or digit, or of
more than 1,000 characters, is not matched, though a preferred one is still the display name unless it is blank. The
matcher only counts what stays out, and build prints the counts. The profile's own words, such as a scope, and the IRIs
are shown as they are. A concept needs a full IRI: one without is refused, and so is a relative one unless the file has
an @base. The same input, tool and rdflib give the same bytes.

match checks first that the profile says the same (a comment aside) and that every vocabulary is the file the matcher
was built from. After any change, someone with authority updates the profile, and the matcher must be built again; so it
must after an update of this tool, whose rules may differ. It reads the document as extract.py does: the same
permissions, blocks, NFC form and offsets, and the same guarantee that spaCy never reads restricted lines. A label
matches as whole words, ignoring case (MASSE is Maße) and line breaks; an abbreviation only in the case written, so that
IT is not "it". The report (ontology-terms-report/1) gives:
  items            each matched text with its place in the original file and every concept it may name, with the kind
                   and language of each label that matched (an abbreviation has the profile's language). A text that
                   may name several is listed for review, and so are matches that overlap and may name different
                   concepts: nothing is merged.
  unmatched_lines  the lines read in which nothing matched, for a person to sample for new terms.
A match with a hidden label shows the document's own words and the preferred label, and says hiddenLabel.
An item is a candidate for review: a match does not show that the document means that concept, and no match does not
show that a term is absent.

Exit codes: 0 written, with nothing to settle beyond the candidates; 1 written, with what to settle in to_review;
2 invalid input, a changed vocabulary or an existing output: nothing is written (if the system refuses to remove a file
the run created, the error says that it was left); 3 rdflib (build: nothing is written) or spaCy (match: a report saying
so is written) is missing.
"""
import calendar
import contextlib
import hashlib
import json
import logging
import os
import re
import sys
import unicodedata
import warnings

import extract
import request
import reuse
import trace_claim as tc
from extract import Skipped
from trace_claim import Invalid

LOADED = sys._getframe().f_code
PROFILE_VERSION = "ontology-terms/1"
MATCHER_VERSION = "ontology-terms-matcher/1"
REPORT_VERSION = "ontology-terms-report/1"
APPROVALS = ("each concept", "whole vocabulary")
PREDICATES = ("prefLabel", "altLabel", "hiddenLabel", "abbreviation")
ENTRY = ("concept", "scheme", "scope", "predicate", "language", "text", "display")
MATCHER = ("matcher", "version", "language", "approved_by", "rdflib", "tool_sha256", "profile_sha256",
           "vocabularies", "left_out", "entries", "sha256")
IRI_CHAR = r"(?:%[0-9A-Fa-f]{2}|[^\x00-\x20\x7f-\x9f<>\"{}|\\^`%#\[\]\ud800-\udfff])"
IRI = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*:(?=[^#])"      # a scheme, and an address in brackets only as a host
                 rf"(?://(?:(?:(?![/?]){IRI_CHAR})*@)?\[[0-9A-Fa-f:.]+\](?=[:/?#]|\Z))?{IRI_CHAR}*(?:#{IRI_CHAR}*)?")
DATE = re.compile(r"(-?(?:[1-9]\d{3,}|0\d{3}))-(0[1-9]|1[0-2])-(\d\d)"
                  r"(T(([01]\d|2[0-3]):[0-5]\d:[0-5]\d(\.\d+)?|24:00:00(\.0+)?))?"
                  r"(Z|[+-](0\d|1[0-3]):[0-5]\d|[+-]14:00)?", re.ASCII)     # xsd:date and xsd:dateTime
TAG = re.compile(r"[a-z]+(-[a-z0-9]+)*")
LEFT_OUT = ("deprecated concepts", "concepts not approved", "excluded concepts", "excluded labels",
            "hidden labels not permitted", "labels not in the profile's language", "concepts without a preferred label",
            "members of a scheme that the file does not say are concepts", "labels that cannot be matched")
REBUILD = "after someone with authority approves the change in the profile, build the matcher again"
MANUAL = "compare the document with the approved vocabularies by hand"
NOTE = ("Each item is a candidate for review: a match does not show that the document means that concept, and no match "
        "does not show that a term is absent.")


def tool_sha256():
    """The digest of this script and of every script it loads: they decide who may approve a matcher, what enters it
    and how it is compared. None when a file no longer holds the code that was loaded from it."""
    digest = hashlib.sha256()
    for module in (sys.modules[__name__], extract, request, reuse, tc, tc.documents):
        try:
            with open(module.__file__, "rb") as f:
                source = f.read()
            if compile(source, module.__file__, "exec", dont_inherit=True) != getattr(module, "LOADED", None):
                return None
        except (OSError, SyntaxError, ValueError):       # an update that is half done
            return None
        digest.update(hashlib.sha256(source).digest())
    return digest.hexdigest()


TOOL_SHA256 = tool_sha256()     # as loaded: an update while this runs does not change the rules it runs with


def loaded_version():
    if TOOL_SHA256 is None:
        raise Invalid("this tool was updated while it started, so its version is not known; run it again")
    return TOOL_SHA256


def admitted(deprecated, accepted, needs_acceptance, excluded):
    """Why a concept stays out of the matcher, or None when it enters."""
    if deprecated:
        return "deprecated concepts"
    if needs_acceptance and not accepted:
        return "concepts not approved"
    return "excluded concepts" if excluded else None


def one_space(text):
    """The text as it is matched, and where each of its characters stands in the original: every run of white space is
    one space, with none in front."""
    places = []
    for i, ch in enumerate(text):
        if ch.isspace() and (not places or text[places[-1]].isspace()):
            continue
        places.append(i)
    return "".join(" " if text[i].isspace() else text[i] for i in places), places


def one_line(value):
    """A label as it is matched: on one line, single spaces, NFC."""
    return unicodedata.normalize("NFC", tc.spaced(value))


def words(text):
    """Where each word of the text starts and ends. A word is a run of letters, digits, underscores and joining
    characters; any other character, and each East Asian wide one, is a word of its own. A mark belongs to the character
    before it, so no word ends inside a letter. Neither case nor language changes where a word ends."""
    out, joins = [], False
    for i, ch in enumerate(text):
        kind = unicodedata.category(ch)
        if ch.isspace():
            joins = False
            continue
        if kind[0] == "M" and out and out[-1][1] == i:
            out[-1][1] = i + 1
            continue
        word = (ch.isalnum() or ch == "_" or kind[0] == "M" or kind == "Cf") and unicodedata.east_asian_width(ch) != "W"
        if word and joins:
            out[-1][1] = i + 1
        else:
            out.append([i, i + 1])
        joins = word
    return out


def compared(text):
    """What a match compares, except for an abbreviation, which is compared more strictly: the words, case-folded."""
    return tuple(text[a:b].casefold() for a, b in words(text))


def alike(text):
    """What a refusal compares: the words that a match compares, joined, without compatibility forms or characters that
    do not show. It is worked out from those words alone, so two texts that match the same words are always equal here,
    and no other spelling of a refused label can bring it back."""
    joined = tc.folded("".join(compared(text)))
    return unicodedata.normalize("NFKC", "".join(ch for ch in joined if not ch.isspace()
                                                 and unicodedata.category(ch) != "Cf"))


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
        if not IRI.fullmatch(entry["scheme"]):
            raise Invalid(f"{where}: scheme must be a full and valid IRI")
        profile["vocabulary"].append(entry)
    for i, a in tables(data, "abbreviation"):
        tc.fields(a, f"abbreviation {i}", ("text", "concept"))
        profile["abbreviation"].append({"text": phrase(a["text"], f"abbreviation {i} text"),
                                        "concept": tc.text(a["concept"], f"abbreviation {i} concept")})
    for i, e in tables(data, "exclude"):
        tc.fields(e, f"exclude {i}", ("concept", "reason"), ("label",))
        tc.text(e["reason"], f"exclude {i} reason")
        profile["exclude"].append({"concept": tc.text(e["concept"], f"exclude {i} concept"),
                                   "label": one_line(tc.text(e["label"], f"exclude {i} label")) if "label" in e
                                   else None})
    return {**profile, "sha256": sealed(data)}   # of what was read, so the file is read once


def read_vocabulary(entry, i):
    """The file's bytes, when they are the version the profile approves."""
    try:
        raw = tc.read_regular(entry["real"], tc.SOURCE_LIMIT)
    except OSError:
        raise Invalid(f"vocabulary {i} cannot be read: the file is missing or cannot be opened") from None
    except ValueError:
        raise Invalid(f"vocabulary {i} cannot be read: it is not a regular file of at most {tc.SOURCE_LIMIT} bytes") \
            from None
    if hashlib.sha256(raw).hexdigest() != entry["sha256"]:
        raise Invalid(f"vocabulary {i} is not the version the profile approves (sha256); {REBUILD}")
    return raw


# Building.

CONCEPTS_ONLY = ("semanticRelation", "broader", "narrower", "related", "broaderTransitive", "narrowerTransitive",
                 "mappingRelation", "broadMatch", "narrowMatch", "relatedMatch", "closeMatch", "exactMatch")
RELATIVE = "x-relative:"    # the base given to the parser, so that a relative IRI can be recognised


@contextlib.contextmanager
def quiet(rdflib):
    """rdflib without its warnings, which quote the file, and with each value as it is written."""
    disabled, normalize = logging.root.manager.disable, rdflib.NORMALIZE_LITERALS
    logging.disable(logging.CRITICAL)
    rdflib.NORMALIZE_LITERALS = False       # or a malformed boolean is read as false
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            yield
    finally:
        rdflib.NORMALIZE_LITERALS = normalize
        logging.disable(disabled)


def approved_on(values, rdflib, XSD):
    """Whether the values of dcterms:dateAccepted are dates; anything else approves nothing."""
    def date(o):
        m = isinstance(o, rdflib.Literal) and o.datatype in (XSD.date, XSD.dateTime) and DATE.fullmatch(str(o))
        if not m or bool(m[4]) != (o.datatype == XSD.dateTime):
            return False
        year = int(m[1][-4:]) * (-1 if m[1][0] == "-" else 1)       # the calendar repeats every 400 years
        return 1 <= int(m[3]) <= calendar.monthrange(2000 + year % 400, int(m[2]))[1]
    values = list(values)
    return bool(values) and all(date(o) for o in values)


def concepts(raw, entry, i, language):
    """What one vocabulary says. found: each concept of the scheme, with whether it is accepted, its labels and
    how many are not in the profile's language. others: the scheme's members that are not concepts. And, from every
    statement in the file, also about concepts of other schemes: retired, the IRIs it marks as deprecated; said, for
    each IRI and predicate its labels in any language, as a refusal compares them."""
    try:
        import rdflib
        from rdflib.namespace import DCTERMS, OWL, RDF, SKOS, XSD
    except ImportError:
        raise Skipped("rdflib is not installed") from None
    with quiet(rdflib):
        graph = rdflib.Graph()
        try:
            graph.parse(data=raw.removeprefix(b"\xef\xbb\xbf"), format="turtle", publicID=RELATIVE + "//base/")
        except Exception:   # the parser raises many types, and its message quotes the file
            raise Invalid(f"vocabulary {i} is not valid Turtle") from None
        scheme = rdflib.URIRef(entry["scheme"])
        members = set(graph.subjects(SKOS.inScheme, scheme)) | set(graph.subjects(SKOS.topConceptOf, scheme))
        members |= set(graph.objects(scheme, SKOS.hasTopConcept))
        # SKOS lets only a concept be a top concept or stand in one of its relations, so such a member is a concept too.
        typed = set(graph.subjects(SKOS.topConceptOf)) | set(graph.objects(None, SKOS.hasTopConcept))
        typed |= {c for relation in CONCEPTS_ONLY for pair in graph.subject_objects(SKOS[relation]) for c in pair}
        typed = typed & members | set(graph.subjects(RDF.type, SKOS.Concept))
        retired = {c for c, mark in graph.subject_objects(OWL.deprecated)
                   if not (isinstance(mark, rdflib.Literal) and mark.datatype == XSD.boolean
                           and str(mark) in ("false", "0"))}
        labels = {predicate: list(graph.subject_objects(SKOS[predicate])) for predicate in PREDICATES[:3]}
        # The file may label itself: <> with a preferred label is its title, not a concept.
        named = {c for pairs in labels.values() for c, _ in pairs} - {rdflib.URIRef(RELATIVE + "//base/")}
        for c in members | typed | retired | named:
            if str(c).startswith(RELATIVE):
                raise Invalid(f"vocabulary {i} gives a concept a relative IRI; write it in full or add @base to the "
                              "file")
            if isinstance(c, rdflib.URIRef) and not IRI.fullmatch(str(c)):
                raise Invalid(f"vocabulary {i} gives a concept an IRI that is not valid")
            if isinstance(c, rdflib.BNode) and c in members & typed:
                raise Invalid(f"vocabulary {i} has a concept without an IRI in its scheme; give it one")
        found = {str(c): {"accepted": approved_on(graph.objects(c, DCTERMS.dateAccepted), rdflib, XSD),
                          "labels": [], "elsewhere": 0}
                 for c in members & typed if isinstance(c, rdflib.URIRef)}
        said = {}
        for predicate, pairs in labels.items():
            for c, label in pairs:
                text, tag = one_line(str(label)), (getattr(label, "language", None) or "").lower()
                if any("\ud800" <= ch <= "\udfff" for ch in text):
                    raise Invalid(f"vocabulary {i} has a label that is not valid Unicode")
                said.setdefault(str(c), {}).setdefault(predicate, set()).add(alike(text))
                if str(c) not in found:
                    continue
                if tag == language or tag.startswith(language + "-"):
                    found[str(c)]["labels"].append((predicate, tag, text))      # two that differ in spaces are two
                else:
                    found[str(c)]["elsewhere"] += 1
    if not found:
        raise Invalid(f"vocabulary {i} holds no concept in its scheme")
    return {"rdflib": rdflib.__version__, "found": {iri: found[iri] for iri in sorted(found)},
            "others": len(members) - len(found), "retired": {str(c) for c in retired}, "said": said}


def refusals(profile, read):
    """What no vocabulary or abbreviation may bring in, decided from all the files together: the concepts left out
    whole, and for each concept the labels that are excluded and those hidden by a vocabulary without permission."""
    whole, excluded, concealed = set(), {}, {}
    for k, e in enumerate(profile["exclude"], 1):
        iri, label = e["concept"], None if e["label"] is None else alike(e["label"])
        labels = {(p, t) for r in read for p, texts in r["said"].get(iri, {}).items() for t in texts}
        if not any(iri in r["found"] for r in read) or label is not None and label not in {t for _, t in labels}:
            raise Invalid(f"exclude {k} names no concept or label in the vocabularies")
        if label is None or ("prefLabel", label) in labels:
            whole.add(iri)
        else:
            excluded.setdefault(iri, set()).add(label)
    for v, r in zip(profile["vocabulary"], read):
        if not v["hidden"]:
            for iri, texts in r["said"].items():
                concealed.setdefault(iri, set()).update(texts.get("hiddenLabel", ()))
    return whole, excluded, concealed


def preferred(labels, language, i):
    """The display name: the preferred label in the profile's language, or in its first regional form. A blank one is
    no name."""
    names = [(tag != language, tag, text) for predicate, tag, text in labels if predicate == "prefLabel"]
    if len({tag for _, tag, _ in names}) != len(names):
        raise Invalid(f"vocabulary {i}: a concept has two preferred labels in one language")
    return min((name for name in names if name[2]), default=(None,))[-1]


def vocabularies(profile):
    return [{k: v[k] for k in ("id", "scheme", "scope", "sha256")} for v in profile["vocabulary"]]


def compiled(profile):
    """The matcher for a profile."""
    entries, left_out, display, shown = [], dict.fromkeys(LEFT_OUT, 0), {}, set()
    read = [concepts(read_vocabulary(v, i), v, i, profile["language"]) for i, v in enumerate(profile["vocabulary"], 1)]
    retired = set().union(*(r["retired"] for r in read))
    whole, excluded, concealed = refusals(profile, read)
    for i, (v, r) in enumerate(zip(profile["vocabulary"], read), 1):
        if v["scheme"] in retired:
            raise Invalid(f"vocabulary {i} covers a scheme that is marked as deprecated")
        left_out["members of a scheme that the file does not say are concepts"] += r["others"]
        for iri, c in r["found"].items():
            why = admitted(iri in retired, c["accepted"], v["approval"] == "each concept", iri in whole)
            if why:
                left_out[why] += 1
                continue
            name = preferred(c["labels"], profile["language"], i)
            left_out["labels not in the profile's language"] += c["elsewhere"]
            if name is None:
                left_out["concepts without a preferred label"] += 1
                continue
            base = {"concept": iri, "scheme": v["scheme"], "scope": v["scope"], "display": name}
            display.setdefault(iri, []).append(base)
            for predicate, tag, text in sorted(c["labels"]):
                if alike(text) in excluded.get(iri, ()):
                    left_out["excluded labels"] += 1
                elif predicate == "hiddenLabel" and (not v["hidden"] or alike(text) in concealed.get(iri, ())):
                    left_out["hidden labels not permitted"] += 1
                elif not matchable(text):
                    left_out["labels that cannot be matched"] += 1
                else:
                    entries.append({**base, "predicate": predicate, "language": tag, "text": text})
                    shown.add((iri, compared(text)))
    for k, a in enumerate(profile["abbreviation"], 1):
        iri, text = a["concept"], a["text"]
        if iri not in display:
            raise Invalid(f"abbreviation {k} names no concept in the matcher")
        # An abbreviation may repeat the words of a label that entered, which match already, but bring back no other.
        hidden = alike(text) in concealed.get(iri, ()) and (iri, compared(text)) not in shown
        if hidden or alike(text) in excluded.get(iri, ()):
            raise Invalid(f"abbreviation {k} is a label of that concept that is excluded, or hidden without permission")
        entries += [{**base, "predicate": "abbreviation", "language": profile["language"], "text": text}
                    for base in display[iri]]
    if not entries:
        raise Invalid("no approved label is left to match; nothing was written")
    unique = {tuple(e[k] for k in ENTRY) for e in entries}
    matcher = {"matcher": MATCHER_VERSION, "version": profile["version"], "language": profile["language"],
               "approved_by": profile["approved_by"], "rdflib": read[0]["rdflib"], "tool_sha256": loaded_version(),
               "profile_sha256": profile["sha256"],
               "vocabularies": vocabularies(profile),
               "left_out": left_out, "entries": [dict(zip(ENTRY, e)) for e in sorted(unique)]}
    return {**matcher, "sha256": sealed(matcher)}


def build(profile_path, authority_path, matcher_path):
    profile = read_profile(profile_path)
    if profile["approved_by"] not in extract.approvers(authority_path):
        raise Invalid("the authority roster does not let the person in approved_by approve, or limits them to named files")
    matcher = compiled(profile)
    data = (json.dumps(matcher, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    if len(data) > extract.REPORT_LIMIT:
        raise Invalid(f"the matcher would be larger than match reads ({extract.REPORT_LIMIT} bytes)")
    extract.write_new(matcher_path, data, "matcher")
    out = [f"matcher {matcher['version']}: {extract.plural(len(matcher['entries']), 'label', 'labels')} to match"]
    out += [f"left out: {n} {what}" for what, n in matcher["left_out"].items() if n]
    return 0, "".join(tc.visible(line) + "\n" for line in out)


# Matching.

def well_formed(m, profile):
    """Whether the matcher has the shape that build writes for this profile, and nothing else."""
    home = {v["scheme"]: v for v in profile["vocabulary"]}
    abbreviations = {(a["text"], a["concept"]) for a in profile["abbreviation"]}

    def entry(e):
        if not (isinstance(e, dict) and set(e) == set(ENTRY) and all(isinstance(x, str) for x in e.values())):
            return False
        v = home.get(e["scheme"])
        return (v is not None and e["scope"] == v["scope"] and e["predicate"] in PREDICATES
                and (v["hidden"] or e["predicate"] != "hiddenLabel")
                and ((e["text"], e["concept"]) in abbreviations and e["language"] == profile["language"]
                     if e["predicate"] == "abbreviation" else TAG.fullmatch(e["language"])
                     and (e["language"] + "-").startswith(profile["language"] + "-"))
                and IRI.fullmatch(e["concept"]) and e["text"] == one_line(e["text"]) and matchable(e["text"])
                and e["display"] and e["display"] == one_line(e["display"]))
    entries, counts = m.get("entries"), m.get("left_out")
    return (set(m) == set(MATCHER) and isinstance(m["rdflib"], str)
            and all(m[k] == profile[k] for k in ("version", "language", "approved_by"))
            and m["vocabularies"] == vocabularies(profile)
            and isinstance(counts, dict) and set(counts) == set(LEFT_OUT)
            and all(type(n) is int and n >= 0 for n in counts.values())
            and isinstance(entries, list) and bool(entries) and all(entry(e) for e in entries))


def read_matcher(path, profile):
    _, m = extract.read_json(path, "matcher")
    try:
        written = isinstance(m, dict) and m.get("matcher") == MATCHER_VERSION and m.get("sha256") == sealed(m)
        encodable = written and not any("\ud800" <= ch <= "\udfff" for value in tc.strings(m) for ch in value)
    except RecursionError:
        raise Invalid("the matcher is nested too deeply to be one that build wrote; build the matcher again") from None
    if not written:
        raise Invalid("the matcher is not one that build wrote, or it has been edited; build the matcher again")
    if not encodable:
        raise Invalid("the matcher holds text that is not valid Unicode; build the matcher again")
    if m.get("tool_sha256") != loaded_version():
        raise Invalid("the matcher was built by another version of this tool; build the matcher again")
    if m.get("profile_sha256") != profile["sha256"]:
        raise Invalid(f"the matcher was built from another version of the profile; {REBUILD}")
    if not well_formed(m, profile):
        raise Invalid("the matcher does not have the shape that build writes; build the matcher again")
    for i, v in enumerate(profile["vocabulary"], 1):
        read_vocabulary(v, i)
    return m


def pipeline(matcher):
    """A blank spaCy pipeline that splits text with words(), and two phrase matchers: one compares case-folded words,
    the other, for abbreviations, the words as written."""
    try:
        import spacy
        from spacy.matcher import PhraseMatcher
        from spacy.tokens import Doc
    except ImportError:
        raise Skipped("spaCy is not installed; it is optional") from None
    nlp = spacy.blank("xx")
    nlp.max_length = sys.maxsize        # the limit protects trained components, and there are none

    def tokenize(text):
        spans = words(text)
        doc = Doc(nlp.vocab, words=[text[a:b] for a, b in spans], spaces=[text[b:b + 1] == " " for _, b in spans])
        for token in doc:
            token.norm_ = token.text.casefold()
        return doc

    nlp.tokenizer = tokenize
    pair = PhraseMatcher(nlp.vocab, attr="NORM"), PhraseMatcher(nlp.vocab, attr="ORTH")
    for n, e in enumerate(matcher["entries"]):
        pair[e["predicate"] == "abbreviation"].add(str(n), [nlp(e["text"])])
    return spacy.__version__, nlp, pair


def candidates(entries):
    """One candidate for each concept in each scheme, with the kind and language of every label that matched."""
    out = {}
    for e in entries:
        key = e["concept"], e["scheme"]
        c = out.setdefault(key, {k: e[k] for k in ("concept", "scheme", "scope", "display")} | {"matched_as": set()})
        c["matched_as"].add((PREDICATES.index(e["predicate"]), e["language"]))
    return [{**c, "matched_as": [{"predicate": PREDICATES[p], "language": tag} for p, tag in sorted(c["matched_as"])]}
            for _, c in sorted(out.items())]


def kinds(candidate):
    return ", ".join(dict.fromkeys(m["predicate"] for m in candidate["matched_as"]))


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
            if len(named | {c["concept"] for c in j["candidates"]}) > 1:
                out.append(f"items {i['n']} and {j['n']} overlap and may name different concepts; a person decides")
    return out


def console(report):
    s = report["source"]
    lines = [f"Source {s['id']} ({s['title']}, {s['version']})"]
    if report["matching"] == "skipped":
        lines.append("matching was SKIPPED")
    for i in report["items"]:
        named = "; ".join(f"{c['display']} [{c['scope']}] by {kinds(c)}" for c in i["candidates"])
        lines.append(f"{i['n']}. lines {i['lines'][0]}-{i['lines'][1]} \"{i['text']}\": {named}")
    lines += [f"SKIPPED {line}" for line in report["skipped"]]
    lines += [f"TO REVIEW {line}" for line in report["to_review"]] + [NOTE]
    return "".join(tc.visible(line) + "\n" for line in lines)


def match(profile_path, matcher_path, sources_path, chosen, report_path):
    profile = read_profile(profile_path)
    matcher = read_matcher(matcher_path, profile)
    sources = tc.read_sources(sources_path)
    source = extract.permitted_original(sources, chosen, "match")
    if os.path.lexists(report_path):
        raise Invalid("the report path already exists; nothing is replaced")
    doc = extract.Text(source, "match", f"matching needs the whole file as text, so {MANUAL}")
    parts, withheld_lines, names, runs, elsewhere = extract.screened(doc, source, sources)
    # Every value from the matcher or the record of the source is screened as the lines of the document are, before
    # spaCy or the report has it. The source's id is only compared whole: it may be S1-B beside a restricted S1. Its
    # title and version stand together on the console.
    hit = extract.screen(names, runs)
    own = [matcher["version"], matcher["approved_by"], f"{source['title']}, {source['version']}"]
    own += [value for part in matcher["entries"] + matcher["vocabularies"] for value in part.values()]
    if extract.named(source["id"], names) or any(hit(value) for value in dict.fromkeys(own)):
        raise Invalid("a label or another value in the matcher, or the source's id, title or version, repeats "
                      "restricted material; ask the steward to exclude the label or to reword the value; nothing was "
                      "written")
    skipped, to_review = extract.withheld_notes(source, sources, withheld_lines, elsewhere, doc.broken)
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
            line, places = one_space(text)   # a label may run over the end of a line
            if hit(line):
                to_review.append(f"lines {first}-{last} were withheld before matching: read as one line, they repeat "
                                 "restricted material; a person with access must check them")
                continue
            if fell_back:
                to_review.append(f"lines {first}-{last} were matched without NFC normalization: their NFC form cannot "
                                 "be mapped back to the original")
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
            if hit(entry["text"]):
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
    extract.write_report(report, report_path, "this tool writes", "match a shorter document")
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
    for stream, errors in ((sys.stdout, "backslashreplace"), (sys.stderr, "backslashreplace")):   # the same bytes on every host
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors=errors)
    args = parser.parse_args(argv)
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
