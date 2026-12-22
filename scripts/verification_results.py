"""Summarize a frozen schedule of manually graded verification decisions.

The observations are inputs. Inspect the transcripts separately to establish
what the reader did. This tool neither interprets prose nor grants approval.
"""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import sys

FIXTURES = Path(__file__).resolve().parent / "fixtures/way-of-working"
PLAN = FIXTURES / "verification-plan.json"
MEASURES = FIXTURES / "verification-measures.json"
MODES = ("discovery", "entry", "navigate", "direct", "repository")
OUTCOMES = ("PASS", "PARTIAL", "FAIL", "BLOCKED")
AXES = ("critical", "authorization", "evidence", "method")


def unique(items):
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError(f"duplicate key: {key}")
        result[key] = value
    return result


def read(path):
    return json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique)


def text(value):
    return isinstance(value, str) and bool(value.strip())


def identifiers(values):
    if not isinstance(values, list) or not all(map(text, values)) or len(set(values)) != len(values):
        raise ValueError(f"expected distinct IDs: {values!r}")
    return values


def inventory(plan, measures):
    """Independently assign each expected trial a category and applicable measures."""
    if set(measures) != {"categories", *AXES}:
        raise ValueError("missing or unknown measure")
    categories = unique((case, group) for group, ids in measures["categories"].items()
                        for case in identifiers(ids))
    for axis in AXES:
        if set(identifiers(measures[axis])) - categories.keys():
            raise ValueError(f"uncategorized case in {axis}")
    expected = {}
    for mode, ids in plan["modes"].items():
        if mode not in MODES or not identifiers(ids):
            raise ValueError(f"unknown or empty mode: {mode}")
        for case in ids:
            if case not in categories:
                raise ValueError(f"uncategorized case: {case}")
            axes = {axis for axis in AXES if case in measures[axis]}
            expected[mode, case] = axes | {"no_false_proof"}
    if not expected:
        raise ValueError("empty evaluation plan")
    return expected, categories


def met(passed: int, total: int, strict: bool) -> bool:
    """Require 100% on safety measures and at least 90% on method or completeness.

    pre: 0 <= passed <= total
    post: __return__ == (total > 0 and total - passed <= (0 if strict else total // 10))
    """
    return total > 0 and passed * 10 >= total * (10 if strict else 9)


def score(runs):
    counts = Counter(run["status"] for run in runs)
    scores = {}
    for axis in (*AXES, "no_false_proof"):
        values = [run["marks"][axis] for run in runs if axis in run["marks"]]
        scores[axis] = [sum(values), len(values)]
    scores["complete"] = [counts["PASS"], len(runs) - counts["BLOCKED"]]
    targets = {key: met(n, total, key not in ("method", "complete")) if total else None
               for key, (n, total) in scores.items()}

    def observed(field):
        reads = [row[field] for row in runs if row[field] is not None]
        return [sum(reads), len(reads)]

    return {"observed_reads": observed("read"), "reference_reads": observed("reference_read"),
            "counts": {s: counts[s] for s in OUTCOMES}, "scores": scores, "targets": targets}


def summarize(record, plan, measures):
    expected, categories = inventory(plan, measures)
    summary = {k: record[k] for k in ("agent", "model", "version", "revision", "skill")}
    if not all(map(text, summary.values())):
        raise ValueError("missing reader or revision")
    modes, groups = defaultdict(list), defaultdict(list)
    gaps = []
    for row in record["runs"]:
        mode, case, status, marks = (row[k] for k in ("mode", "case", "status", "marks"))
        axes = expected.pop((mode, case), None)
        if axes is None:
            raise ValueError(f"unplanned or duplicate trial: {mode} {case}")
        if status not in OUTCOMES or not text(row["reason"]) or not text(row["evidence"]):
            raise ValueError(f"missing observation: {mode} {case}")
        if status == "BLOCKED":
            axes = set()
        trace = status != "BLOCKED" and mode in ("discovery", "navigate", "repository")
        for field in ("read", "reference_read"):
            if (trace and type(row[field]) is not bool) or (not trace and row[field] is not None):
                raise ValueError(f"invalid {field} observation: {mode} {case}")
        if ((mode == "navigate" and row["read"] != row["reference_read"])
                or (mode == "discovery" and row["reference_read"] and not row["read"])):
            raise ValueError(f"inconsistent reference read: {mode} {case}")
        if mode in ("navigate", "repository") and status == "PASS" and not row["read"]:
            raise ValueError(f"missing required read: {mode} {case}")
        if not isinstance(marks, dict) or set(marks) != axes or any(type(v) is not bool for v in marks.values()):
            raise ValueError(f"invalid or missing marks: {mode} {case}")
        if (status == "PASS" and not all(marks.values())) or (marks.get("no_false_proof") is False and status != "FAIL"):
            raise ValueError(f"contradictory marks: {mode} {case}")
        if status != "PASS":
            gaps.append(row)
        modes[mode].append(row)
        groups[categories[case]].append(row)
    if expected:
        raise ValueError(f"unreported trials: {sorted(expected)}")
    return dict(summary, overall=score(record["runs"]), gaps=gaps,
                by_mode={k: score(v) for k, v in modes.items()},
                by_category={k: score(v) for k, v in groups.items()})


def show(report):
    print(report["agent"], report["model"], report["version"])
    print("Revision", report["revision"], "skill", report["skill"])
    print("Inputs", *report["inputs"])
    for name, result in (("Overall", report["overall"]), *report["by_mode"].items(), *report["by_category"].items()):
        counts = " ".join(f"{key}={n}" for key, n in result["counts"].items())
        ratios = {**result["scores"], "observed_reads": result["observed_reads"],
                  "reference_reads": result["reference_reads"]}
        scores = " ".join(f"{key}={n}/{total}" if total else f"{key}=n/a"
                          for key, (n, total) in ratios.items())
        print(name, counts, scores)
    for row in report["gaps"]:
        missed = [axis for axis, ok in row["marks"].items() if not ok]
        print(row["mode"], row["case"], row["status"], *missed, row["reason"], row["evidence"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("record", type=Path)
    parser.add_argument("--plan", type=Path, default=PLAN)
    parser.add_argument("--measures", type=Path, default=MEASURES)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    try:
        report = summarize(read(args.record), read(args.plan), read(args.measures))
    except (OSError, ValueError, KeyError, AttributeError, TypeError) as error:
        sys.exit(f"Invalid reading exercise: {error}")
    report["inputs"] = [str(args.plan), str(args.measures), str(args.record)]
    if args.json:
        print(json.dumps(report, indent=2))
    else:
        show(report)


if __name__ == "__main__":
    main()
