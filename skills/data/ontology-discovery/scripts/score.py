"""Measure an extraction against a frozen answer key: what it found, what it missed, and what it added.

    uv run --no-project --python=">=3.11" python score.py CANDIDATES.json --sources SOURCES.toml --key KEY.toml \
        --report SCORE.json [--route ID --cost N --seconds N --reviewer-minutes N]
    a PDF source also needs: --with pypdf==7.4.2

CANDIDATES is a report of extract.py, or of any other route that writes ontology-candidates/1. It is replayed first,
as extract.py --replay does: a report whose items are not in the file, or lie in lines that may not be read, gets no
score. KEY (ontology-key/1, templates/key.toml) is the answer that a person or another tool wrote for one held-out
document before they saw any result: every term, claim and exception, each by its line and its exact text.
`item = []` says that there is none.

  exact    a candidate with the same label has exactly the characters of the answer.
  covered  a candidate with the same label holds all of the answer, exactly or with more around it. Each candidate
           counts for one answer, so a candidate as long as the document cannot stand for everything in it. A
           candidate that stops short of the answer does not cover it: the words it lost may be the limit. A
           candidate that the report lists twice counts as two, and still covers one answer.
  missed   an answer that is not covered.
  added    a candidate that touches no answer with its label. An added claim is an unsupported claim.
  withheld an answer that touches lines that are restricted, or that repeat restricted material. It counts neither as
           covered nor as missed, and only its number is given, because a person with access has to read those lines.

For each label the report gives these counts, precision (candidates with exactly an answer's characters, of all
candidates) and recall (answers covered, of all that could be read) in whole percent rounded down, and the missed
answers with their lines, critical ones first. No percentage is given of nothing.

With --route, it also prints one [[attempt]] for the metering file of ontology-engineering's compare_routes.py. The
cost, the seconds and the reviewer's minutes are yours to measure. The outcome is "failed" when the report says that
extraction was skipped, and "rejected" when a critical exception was missed; otherwise "accepted", which a reviewer may
still turn into "rejected".

The key has to come from somebody other than the person who approved the patterns. The key, the candidates and the
sources record have to name the same version of the document. Otherwise nothing is scored, nor when the score would
repeat restricted material. This tool cannot see when a key was written: record its digest, which the report repeats,
before the first run. A score speaks for the documents in the key and for no others.

Exit codes: 0 no exception was missed; other misses are in the report. 1 an exception was missed, or extraction was
skipped, whatever the key holds. Extraction that ran and found nothing was not skipped. 2 an input is not valid, the
candidates do not replay, or the output exists: nothing is written.
"""
import argparse
import hashlib
import re
import sys

import extract
import trace_claim as tc
from trace_claim import Invalid

KEY_VERSION = "ontology-key/1"
SCORE_VERSION = "ontology-score/1"
DIGEST = re.compile(r"[0-9a-f]{64}")


def covers(a, b, start, end):
    """Whether the characters a..b hold all of start..end."""
    return a <= start and end <= b


def touches(a, b, start, end):
    """Whether the characters a..b and start..end share one."""
    return a < end and start < b


def read_key(path):
    """The key and the digest of the bytes it was read from."""
    try:
        sha256 = hashlib.sha256(tc.read_regular(path, tc.INPUT_LIMIT)).hexdigest()
    except (OSError, ValueError):
        tc.read_toml(path, "key")   # says what is wrong
        raise Invalid("the key was not there at first; run this again") from None
    data = tc.read_toml(path, "key", sha256)
    tc.fields(data, "the key", ("key", "task", "domain", "source", "sha256", "written_by", "item"))
    if data["key"] != KEY_VERSION:
        raise Invalid(f"the key must say key = \"{KEY_VERSION}\"")
    for name in ("task", "domain", "source"):
        tc.ident(data[name], name)
    tc.text(data["written_by"], "written_by")
    if not isinstance(data["sha256"], str) or not DIGEST.fullmatch(data["sha256"]):
        raise Invalid("sha256 must be the document's 64 lowercase hex digits")
    for n, item in enumerate(tc.table_list(data["item"], "item", nonempty=False), 1):
        where = f"item {n}"
        tc.fields(item, where, ("label", "line", "text"), ("nth", "critical"))
        if item["label"] not in extract.LABELS:
            raise Invalid(f"{where}: the label must be one of {', '.join(extract.LABELS)}")
        if not isinstance(item["text"], str) or not item["text"].strip():
            raise Invalid(f"{where}: text must be the exact characters of the answer")
        for name in ("line", "nth"):
            if type(item.setdefault(name, 1)) is not int or not 1 <= item[name] <= 10**9:
                raise Invalid(f"{where}: {name} must be a whole number from 1")
        if type(item.setdefault("critical", False)) is not bool or (item["critical"] and item["label"] != "exception"):
            raise Invalid(f"{where}: critical is true or false, and only an exception can be critical")
    return data, sha256


def place(doc, item, where):
    """Where the answer stands in the document, as (start, end)."""
    if item["line"] > len(doc.starts):
        raise Invalid(f"{where}: the document has no such line")
    end_of_line, at = doc.ends[item["line"] - 1], doc.first(item["line"]) - 1
    for _ in range(item["nth"]):
        at = doc.text.find(item["text"], at + 1)
        if not 0 <= at < end_of_line:
            raise Invalid(f"{where}: its text does not start on that line, that often")
    return at, at + len(item["text"])


def covering(answers, candidates):
    """The answers that a candidate covers, each candidate counted for one answer, for as many answers as can be."""
    free, held = set(candidates), set()
    # By start, the longer one first: whatever covers an answer also starts early enough for every later answer, so
    # each takes the one that ends first. An answer with a candidate of its own is always covered.
    for start, end in sorted(answers, key=lambda span: (span[0], -span[1])):
        fits = [c for c in free if covers(*c, start, end)]
        if fits:
            free.remove(min(fits, key=lambda c: (c[1], -c[0])))
            held.add((start, end))
    return held


def percent(part, whole):
    return part * 100 // whole if whole else None


def same_person(a, b):
    """Whether two names are the same, however their letters, case and spaces are written."""
    return isinstance(a, str) and tc.spaced(tc.folded(a)) == tc.spaced(tc.folded(b))


def score(candidates_path, sources_path, key_path, said=()):
    """The score, from one reading of each file, so that its digests are those of what was scored. said is what else
    will be printed, which may repeat restricted material no more than the score may."""
    sources = tc.read_sources(sources_path)
    key, key_sha256 = read_key(key_path)
    raw, report = extract.read_json(candidates_path, "report")
    source, sha256, items = extract.candidates_in(report, sources)
    if not key["source"] == source["id"] or not key["sha256"] == source["sha256"] == sha256:
        raise Invalid("the key, the candidates and the sources record do not name the same version of one document")
    profile = report.get("profile") if isinstance(report.get("profile"), dict) else {}
    patterns = profile.get("patterns") if isinstance(profile.get("patterns"), dict) else {}
    if patterns.get("approval") == "none":
        raise Invalid("nobody has approved the patterns, so there is nothing to measure yet; have a person sign them, "
                      "and extract again")
    if same_person(patterns.get("approved_by"), key["written_by"]):
        raise Invalid("the person who approved the patterns also wrote the key; somebody else has to write it")
    done = report.get("extraction") == "done"
    # A skipped extraction is replayed too: what it could have read may be restricted by now.
    code, lines = extract.replay_data(report, sources)
    if code:
        raise Invalid("the candidates do not replay, so they get no score: "
                      + next(line for line in lines if not line.startswith("OK ")))
    if any(entry.get("label") not in extract.LABELS for entry in items):
        raise Invalid("a candidate has a label that the key cannot have")
    doc = extract.Text(source, "score")
    _, repeating, names, runs, _ = extract.screened(doc, source, sources)
    answers, critical, withheld = {}, set(), 0
    for n, item in enumerate(key["item"], 1):
        span = place(doc, item, f"item {n}")
        if (item["label"], *span) in answers:
            raise Invalid(f"item {n} repeats an earlier item")
        first, last = doc.line_of(span[0]), doc.line_of(span[1] - 1)
        # Only a restriction withholds an answer. One that extraction could not find whole, because it runs over two
        # paragraphs, was missed.
        readable = not (any(tc.overlap(first, last, a, b) for a, b in source["ranges"])
                        or any(first <= n <= last for n in repeating))
        answers[(item["label"], *span)] = readable
        withheld += not readable
        if item["critical"] and readable:
            critical.add(span)
    labels, missed = {}, []
    for label in extract.LABELS:
        expected = [k[1:] for k, readable in answers.items() if k[0] == label and readable]
        found = [tuple(e["chars"]) for e in items if e["label"] == label] if done else []
        held = covering(expected, found)
        exact = sum(span in found for span in expected)
        labels[label] = {"answers": len(expected), "candidates": len(found), "exact": exact, "covered": len(held),
                         "missed": len(expected) - len(held),
                         "added": sum(not any(k[0] == label and touches(*c, *k[1:]) for k in answers) for c in found),
                         "precision_percent": percent(exact, len(found)),
                         "recall_percent": percent(len(held), len(expected))}
        missed += [{"label": label, "line": doc.line_of(start), "critical": label == "exception"
                    and (start, end) in critical, "touched": any(touches(*c, start, end) for c in found),
                    "text": doc.text[start:end]} for start, end in expected if (start, end) not in held]
    missed.sort(key=lambda m: (not m["critical"], extract.LABELS.index(m["label"]), m["line"]))
    result = {"score": SCORE_VERSION, "task": key["task"], "domain": key["domain"], "extraction": "done" if done else
            "skipped", "source": {"id": source["id"], "sha256": source["sha256"]},
            "key_sha256": key_sha256,
            "candidates_sha256": hashlib.sha256(raw).hexdigest(), "patterns_sha256": patterns.get("sha256"),
            "labels": labels, "critical_answers": len(critical),
            "critical_missed": sum(m["critical"] for m in missed), "withheld_answers": withheld, "missed": missed}
    tc.refuse_repeats("score", [*tc.strings(result), *console(result), *said], names, runs)
    return result


def attempt(result, route, cost, seconds, minutes):
    """The [[attempt]] table of ontology-metering/1 for this run."""
    outcome = ("failed" if result["extraction"] != "done" else "rejected" if result["critical_missed"] else "accepted")
    exact = all(row["exact"] == row["answers"] == row["candidates"] for row in result["labels"].values())
    return "\n".join(["[[attempt]]", f"route = '{route}'", f"task = '{result['task']}'",
                      f"domain = '{result['domain']}'", f"outcome = '{outcome}'", f"cost = {cost}",
                      f"elapsed_seconds = {seconds}", f"reviewer_minutes = {minutes}", f"exact = {str(exact).lower()}",
                      f"unsupported_claims = {result['labels']['claim']['added']}",
                      f"missed_exceptions = {result['labels']['exception']['missed']}", ""])


def console(result):
    lines = [f"SCORE {result['task']} ({result['domain']}), extraction {result['extraction']}, key "
             f"{result['key_sha256'][:12]}"]
    for label, row in result["labels"].items():
        shown = ["none" if row[k] is None else f"{row[k]}%" for k in ("precision_percent", "recall_percent")]
        lines.append(f"{label}: {row['answers']} answers, {row['candidates']} candidates, {row['exact']} exact, "
                     f"{row['covered']} covered, {row['missed']} missed, {row['added']} added; precision {shown[0]}, "
                     f"recall {shown[1]}")
    lines += [f"MISSED{' CRITICAL' if m['critical'] else ''} {m['label']}, line {m['line']}"
              + (", a candidate touches it" if m["touched"] else "") for m in result["missed"]]
    if result["withheld_answers"]:
        lines.append(f"WITHHELD {result['withheld_answers']} answers in lines that extraction may not read; a person "
                     "with access must read them")
    return lines


def whole(value):
    if not re.fullmatch(r"\d{1,9}", value):
        raise argparse.ArgumentTypeError("a whole number from 0")
    return int(value)


class Arguments(tc.Arguments):
    needs = "CANDIDATES --sources --key --report, and --cost, --seconds and --reviewer-minutes with --route"


def main(argv=None):
    parser = Arguments(description=__doc__.splitlines()[0])
    parser.add_argument("candidates")
    for name in ("--sources", "--key", "--report"):
        parser.add_argument(name, required=True)
    parser.add_argument("--route")
    for name in ("--cost", "--seconds", "--reviewer-minutes"):
        parser.add_argument(name, type=whole)
    for stream, errors in ((sys.stdout, "backslashreplace"), (sys.stderr, "backslashreplace")):   # the same bytes on every host
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors=errors)
    args = parser.parse_args(argv)
    measured = (args.cost, args.seconds, args.reviewer_minutes)
    try:
        if args.route is not None:
            tc.ident(args.route, "--route")
        if (args.route is None) != (measured == (None,) * 3) or (args.route is not None and None in measured):
            raise Invalid("--route, --cost, --seconds and --reviewer-minutes belong together")
        result = score(args.candidates, args.sources, args.key, () if args.route is None else (args.route,))
        extract.write_report(result, args.report, "this tool writes", "score a shorter document")
    except Invalid as exc:
        print(f"ERROR {tc.visible(str(exc))}", file=sys.stderr)
        return 2
    lines = [tc.visible(line) for line in console(result)]
    if args.route is not None:
        lines += ["", attempt(result, args.route, *measured)]
    print("\n".join(lines))
    return 1 if result["extraction"] != "done" or result["labels"]["exception"]["missed"] else 0


if __name__ == "__main__":
    sys.exit(main())
