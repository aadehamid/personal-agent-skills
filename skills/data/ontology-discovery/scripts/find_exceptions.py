#!/usr/bin/env python3
"""List every sentence of one permitted document, those that may state an exception to a rule first. Two open models on
this computer do the marking. No model finds every exception, so the sentences that none marked are listed too, and a
person reads those as well.

    uv run --no-project --python=">=3.11" --with spacy==3.8.21 --with gliner2==2.2.2 --with torch==2.9.1 --with transformers==4.57.6 --with protobuf==7.37.1 --with sentencepiece==0.2.3 --with tiktoken==0.14.0 python find_exceptions.py --sources SOURCES.toml --source ID --report NEW.json --gliner MODEL-FOLDER --decider http://127.0.0.1:PORT/v1/systemone

Give at least one of --gliner and --decider. Without --gliner, spaCy is the only package needed. Add
--with pypdf==7.4.2 for a PDF.

SOURCES is the record that trace_claim.py reads. The source must be a permitted original: UTF-8 text, or a file with a
format (documents.py). What is withheld from extract.py is withheld here, by the same code.

--gliner   a folder with a GLiNER2 model. The program loads it from the folder and never fetches one. It puts each
           sentence in one of three classes, and marks the sentences of the class "exception".
--decider  the address of a decision model that a program on this computer serves, llama.cpp for one. It gets a
           sentence with the heading and the sentence before it, and answers with a number from 0 to 1. From 0.3 on the
           sentence is marked. An address outside this computer is refused, so no text leaves it.

A sentence is marked when one of them marks it. Each alone misses more, so use both; the report names the one that was
not used. A sentence that a tool gave no usable answer for is listed as not judged by it, and never as unmarked.

The report (ontology-exceptions/1) has every sentence with its words, lines, places and character offsets, who marked it
and the decider's number. A mark is a candidate, not a finding. It proves nothing, and neither does a missing mark. Quote an
exception in a claim and check it with trace_claim.py.

Exit codes: 1 written, and a person has to read it; 2 invalid input: nothing is written; 3 a tool that was asked for is
not there: nothing is written. There is no exit 0, because no run of this program finishes the work.
"""
import contextlib
import hashlib
import http.client
import io
import ipaddress
import json
import os
import re
import sys
import unicodedata
import urllib.parse
from pathlib import Path

import documents
import extract as ex
import trace_claim as tc
from trace_claim import Invalid

REPORT = "ontology-exceptions/1"
LIMIT = 0.3
ANSWER_LIMIT = 1 << 20
SECONDS = 300                 # for one sentence; a computer without a graphics card needs many seconds
LABELS = {"exception": "states an exception, exemption or limit to a rule",
          "rule": "states a rule or a fact without an exception", "other": "a heading, question, plan or opinion"}
QUESTION = {"exception": {
    "type": "noul",
    "instructions": "Does the sentence state an exception to a rule? An exception takes some case, person, thing or "
                    "time out of a rule, or says when the rule does not hold. It can stand in the sentence of the rule "
                    "or in a sentence of its own, and it can use any words.",
    "criteria": {"true": "The sentence states an exception, an exemption or a limit to a rule",
                 "false": "The sentence is a plain rule, condition, fact, question, plan, opinion or heading, with no "
                          "exception"}}}
NOTE = ("A mark is a candidate and proves nothing. An unmarked sentence can state an exception all the same: read "
        "these too.")


class Absent(Exception):
    """A tool that was asked for is not there."""


# --- the sentences

def sentences(doc, parts):
    """Every sentence that may be read: its span, the heading above it and the sentence before it in its block."""
    try:
        import spacy
    except ImportError:
        raise Absent("spaCy is not installed; it splits the text into sentences") from None
    nlp = spacy.blank("en")
    nlp.add_pipe("sentencizer")
    out, heading, too_long = [], "", []
    for first, last in parts:
        text, original, _ = ex.mapped(doc, first, last)
        if len(text) > nlp.max_length:
            too_long.append(f"lines {first}-{last} were not read: the block is longer than spaCy reads at once")
            continue
        spans = [ex.trim(doc, *original(s.start_char, s.end_char)) for s in nlp(text).sents if s.text.strip()]
        before = ""
        for a, b in spans:
            words = unicodedata.normalize("NFC", " ".join(doc.text[a:b].split()))
            out.append({"span": (a, b), "words": words, "heading": heading, "before": before})
            before = words
        if len(spans) == 1 and is_heading(before) and not doc.table:
            heading = before.lstrip("# ")
    return out, too_long


def is_heading(text):
    """A block of one short line without a closing mark. A guess: it only gives the decider some context."""
    return len(text) <= 120 and text[-1:] not in ".!?:;,"


# --- the two tools: each gives, for each sentence, (marked, number or None), or None without a usable answer

def gliner(folder, found, hit):
    folder = Path(folder)
    if not (folder / "config.json").is_file() or not (folder / "model.safetensors").is_file():
        raise Invalid("--gliner must be a folder with config.json and model.safetensors")
    os.environ |= {"HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1", "HF_HUB_DISABLE_TELEMETRY": "1"}
    try:
        from importlib.metadata import version

        from gliner2 import GLiNER2
    except ImportError as exc:
        raise Absent(f"gliner2 cannot be loaded ({type(exc).__name__})") from None
    try:
        with contextlib.redirect_stdout(io.StringIO()):     # the loader prints about itself
            model = GLiNER2.from_pretrained(str(folder))
    except Exception as exc:      # whatever a damaged model raises
        raise Absent(f"the GLiNER2 model cannot be loaded ({type(exc).__name__})") from None
    answers = []
    for s in found:
        try:
            kind = model.classify_text(s["words"], {"kind": {"labels": LABELS}}, include_confidence=True)["kind"]
            # A model whose sums fail names a class all the same, with a confidence that is no number.
            answers.append((kind["label"] == "exception", None) if kind["label"] in LABELS and usable(kind["confidence"]) else None)
        except Exception:         # one sentence that the model cannot take must not hide the others
            answers.append(None)
    return {"tool": "gliner2", "version": version("gliner2"), "sha256": digest(folder / "model.safetensors")}, answers


def usable(value):
    """Whether this is a number from 0 to 1."""
    return type(value) in (int, float) and 0 <= value <= 1


def digest(path):
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def on_this_computer(address):
    """The parts of an address that is on this computer; anything else is refused."""
    try:
        parts = urllib.parse.urlsplit(address)
        host, port = parts.hostname or "", parts.port or 80
        here = ipaddress.ip_address(host).is_loopback
    except ValueError:
        here = False
    if not here or parts.scheme != "http" or parts.username is not None or parts.query or parts.fragment:
        raise Invalid("--decider must be http://127.0.0.1:PORT/PATH, an address on this computer")
    return host, port, parts.path or "/"


def once(pairs):
    """A JSON object, refused when it gives two values for one name."""
    if len(dict(pairs)) < len(pairs):
        raise ValueError("a name stands twice")
    return dict(pairs)


def ask(where, body):
    """The answer of the server as JSON, or None. It uses no proxy and follows no redirect."""
    host, port, path = where
    line = http.client.HTTPConnection(host, port, timeout=SECONDS)
    try:
        line.request("POST", path, json.dumps(body).encode("utf-8"), {"Content-Type": "application/json"})
        answer = line.getresponse()
        data = answer.read(ANSWER_LIMIT + 1)
        if answer.status != 200 or len(data) > ANSWER_LIMIT or answer.length:     # length: what never came
            return None
        return json.loads(data, object_pairs_hook=once)
    except ConnectionRefusedError:
        raise Absent("nothing answers at the address of --decider") from None
    except (OSError, http.client.HTTPException, ValueError, RecursionError):
        return None
    finally:
        line.close()


def number(answer):
    """The decider's number for the question, or None when the answer is not as expected."""
    try:
        value = answer["answers"]["exception"]["noul"]
    except (TypeError, KeyError, IndexError):
        return None
    return float(value) if usable(value) else None


def decider(address, found, hit):
    where, answers, models = on_this_computer(address), [], set()
    for s in found:
        state = {k: v for k, v in (("heading", s["heading"]), ("sentence before", s["before"])) if v}
        answer = ask(where, {"model": "decision", "state": state | {"sentence": s["words"]}, "questions": QUESTION})
        value = number(answer)
        answers.append(None if value is None else (value >= LIMIT, value))
        if value is not None and isinstance(answer.get("model"), str):
            name = re.split(r"[\\/]", answer["model"])[-1]     # llama.cpp gives the path on this computer
            models.add(name if name.isprintable() and not hit(name) else "a name that is not shown")
    return {"tool": "decider", "model": sorted(models), "limit": LIMIT}, answers


# --- the report

def run(sources_path, chosen, report_path, gliner_folder=None, decider_url=None):
    if not gliner_folder and not decider_url:
        raise Invalid("give --gliner, --decider or, better, both")
    if decider_url:
        on_this_computer(decider_url)
    sources = tc.read_sources(sources_path)
    source = ex.permitted_original(sources, chosen)
    if os.path.lexists(report_path):
        raise Invalid("the report path already exists; nothing is replaced")
    doc = ex.Text(source, "search it", "a search needs the whole file as text")
    parts, withheld, names, runs, elsewhere = ex.screened(doc, source, sources)
    skipped, to_review = ex.withheld_notes(source, sources, withheld, elsewhere, doc.broken)
    if doc.document and (left_out := documents.leftovers(doc.document.reading)):
        to_review.append(f"parts of the file were not read ({'; '.join(left_out)}); look at them in the file")
    found, too_long = sentences(doc, parts)
    hit = ex.screen(names, runs)
    clean = [s for s in found if not hit(s["words"])]
    if len(clean) < len(found):
        to_review.append(f"{len(found) - len(clean)} sentences were withheld: they repeat restricted material; a person "
                         "with access must check them")
    for s in clean:               # what goes along as context is held to the same rule
        s |= {k: "" for k in ("heading", "before") if hit(s[k])}
        # The parts stand apart in the file. Put together, they must not repeat restricted words either.
        for k in ("heading", "before"):
            if hit(f"{s['heading']} {s['before']} {s['words']}") or hit(f"{s['heading']} {s['words']}"):
                s[k] = ""
    if not clean:
        raise Invalid("there is no sentence that may be read")
    tools, answers = [], []
    for use, call in ((gliner_folder, gliner), (decider_url, decider)):
        if use:
            about, got = call(use, clean, hit)
            tools.append(about)
            answers.append(got)
    if len(tools) == 1:
        to_review.append(f"only {tools[0]['tool']} was used; it misses more alone than both do together")
    rows = []
    for k, s in enumerate(clean):
        a, b = s["span"]
        lines = [doc.line_of(a), doc.line_of(b - 1)]
        row = {"text": doc.text[a:b], "lines": lines, "chars": [a, b],
               "marked_by": [t["tool"] for t, got in zip(tools, answers) if got[k] and got[k][0]],
               "not_judged_by": [t["tool"] for t, got in zip(tools, answers) if got[k] is None],
               "numbers": {t["tool"]: got[k][1] for t, got in zip(tools, answers) if got[k] and got[k][1] is not None}}
        if doc.document:
            row["places"] = doc.document.places_of(*lines)
        rows.append(row)
    for t in tools:
        failed = sum(t["tool"] in r["not_judged_by"] for r in rows)
        if failed:
            to_review.append(f"{t['tool']} gave no usable answer for {failed} of {len(rows)} sentences")
    report = {"exceptions": REPORT,
              "source": {"id": source["id"], "title": source["title"], "version": source["version"],
                         "sha256": doc.sha256, "read_sha256": ex.read_sha256(doc, parts)},
              "tools": tools, "question": {"labels": LABELS, "decider": QUESTION}, "note": NOTE,
              "sentences": rows, "skipped": skipped, "to_review": to_review + too_long}
    if doc.document:
        report["source"] |= {"format": source["format"], "reading": source["reading"]}
    summary = console(report)
    tc.refuse_repeats("report", [*tc.strings(report), summary], names, runs)
    ex.write_report(report, report_path, "a reader of it takes", "search a shorter document")
    return 1, summary


def console(report):
    s, rows = report["source"], report["sentences"]
    groups = (("MARKED", [r for r in rows if r["marked_by"]]),
              ("NOT JUDGED", [r for r in rows if not r["marked_by"] and r["not_judged_by"]]),
              ("NOT MARKED", [r for r in rows if not r["marked_by"] and not r["not_judged_by"]]))
    lines = [f"Source {s['id']} ({s['title']}, {s['version']}): {len(rows)} sentences, "
             + ", ".join(f"{len(g)} {name.lower()}" for name, g in groups)]
    for name, group in groups:
        for r in group:
            by = f" by {', '.join(r['marked_by'])}" if r["marked_by"] else ""
            place = f" ({'; '.join(r['places'])})" if r.get("places") else ""
            lines.append(f"{name}{by} lines {r['lines'][0]}-{r['lines'][1]}{place}: \"{' '.join(r['text'].split())}\"")
    lines += [f"SKIPPED {x}" for x in report["skipped"]] + [f"TO REVIEW {x}" for x in report["to_review"]]
    return "".join(tc.visible(line) + "\n" for line in [*lines, report["note"]])


class Arguments(tc.Arguments):
    needs = "--sources, --source and --report with --gliner, --decider or both"


def main(argv=None):
    parser = Arguments(description=__doc__.splitlines()[0])
    for name in ("--sources", "--source", "--report"):
        parser.add_argument(name, required=True)
    parser.add_argument("--gliner", metavar="FOLDER")
    parser.add_argument("--decider", metavar="ADDRESS")
    for stream in (sys.stdout, sys.stderr):   # the same bytes on every host
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    args = parser.parse_args(argv)
    try:
        code, summary = run(args.sources, args.source, args.report, args.gliner, args.decider)
    except Invalid as exc:
        print(f"ERROR {tc.visible(str(exc))}", file=sys.stderr)
        return 2
    except Absent as exc:
        print(f"MISSING {tc.visible(str(exc))}; nothing was written", file=sys.stderr)
        return 3
    sys.stdout.write(summary)
    return code


if __name__ == "__main__":
    sys.exit(main())
