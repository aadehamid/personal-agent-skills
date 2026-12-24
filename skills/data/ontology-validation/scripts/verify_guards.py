"""Show that the readiness proofs can fail: remove each guard in a scratch copy and expect a counterexample.

Run from this folder with CrossHair and rdflib installed, as scripts/check.sh does:

    uv run --no-project --python=">=3.11" --with crosshair-tool==0.0.118 --with z3-solver==5.5.0.0 --with rdflib python verify_guards.py

Each guard below is a check in readiness.py or check_readiness.py that keeps a use from reading as ready on evidence
that should not count. For each one, the script copies this skill and the ontology skill beside it (which
check_answer.py needs) to a temporary folder, replaces the guard in the copy, and runs the proof that covers it.
The proof must fail with a counterexample: a postcondition CrossHair shows false, or a failed assertion. A timeout,
a crash or a syntax error in the copy is UNCLEAR and fails the run. Then it runs every proof on the code as it is,
which must confirm. The working tree is never changed. A guard whose text is not found
exactly once also fails the run, so a change to the guarded code shows here until this list is updated with it.

Exit 0 when every removal is caught and every proof holds on the real code, 1 otherwise.
"""
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import contract_report

HERE = Path(__file__).resolve().parent
SKILL = HERE.parent   # the proofs import check_answer.py, which needs the ontology skill beside this one
COPIED = (SKILL, SKILL.parent / "ontology")
LEFT_OUT = shutil.ignore_patterns("__pycache__", ".venv", "upstream")

PART_1 = ("crosshair", "test_readiness.one_check_counts_only_an_exact_pass")
PART_2 = ("crosshair", "test_readiness.exception_valid_only_in_scope")
PART_3 = ("crosshair", "test_readiness.authorization_valid_only_when_exact")
PART_4 = ("unittest", "test_readiness.FormalVerdict")
# Not a proof: the test that a pass the recorded observations do not give is refused, before any proof part reads
# the evidence (the parts take parsed evidence as given).
REPORTS = ("unittest", "test_readiness.InvalidInputs.test_a_failed_run_edited_to_pass_is_refused_and_a_stale_edit_is_ignored")
FIELDS = ("unittest", "test_readiness.InvalidInputs.test_a_pass_its_recorded_observations_do_not_give_is_refused")
PROOFS = (PART_1, PART_2, PART_3, PART_4, ("crosshair", "test_readiness.judge_up_to_two"), REPORTS, FIELDS)

GUARDS = (
    ("evidence from an older contract or query is stale", "readiness.py",
     '    current = [r for r in results if r.get("contract_sha256") == contract_sha256\n'
     '               and r.get("query_sha256") == query_sha256]\n',
     "    current = list(results)\n", PART_1),
    ("evidence from other candidate content does not count", "readiness.py",
     " and same_digests(found, identities)]", "]", PART_1),
    ("the base IRI a candidate was read against is part of its identity", "readiness.py",
     "    return sha256, rdf_format, base_iri\n", "    return sha256, rdf_format, None\n", PART_1),
    ("the format a candidate was read as is part of its identity", "readiness.py",
     "    return sha256, rdf_format, base_iri\n", "    return sha256, None, base_iri\n", PART_1),
    ("evidence from a run whose candidate changed does not count", "readiness.py",
     ' or c.get("sha256_before") != c.get("sha256_after")', "", PART_1),
    ("an exception holds only through its expiry date", "readiness.py",
     '    if expires < as_of:\n        return "expired"\n', "", PART_2),
    ("an exception holds only for the content it names", "readiness.py",
     '    if not same_digests(bound, digests):\n        return "changed-digest"\n', "", PART_2),
    ("only a noncritical check can be excused", "readiness.py",
     '    if role != "noncritical":\n        return "not-eligible"\n', "", PART_2),
    ("an authorization holds only for the content it names", "check_readiness.py",
     '    if not same_digests(auth["candidate_sha256"], digests):\n        return "changed-digest"\n', "", PART_3),
    ("an authorization holds only for the baseline it names", "check_readiness.py",
     '    if auth["baseline_sha256"] != baseline_sha256:\n        return "baseline-changed"\n', "", PART_3),
    ("an exception applies only to the use it names", "check_readiness.py",
     ' for exc in exceptions if exc["use"] == use["id"]]', " for exc in exceptions]", PART_4),
    ("every outcome but a pass blocks a required check", "readiness.py",
     '    reasons += [f"{q} {outcome}" for q, outcome in required if outcome != "pass"]\n',
     '    reasons += [f"{q} {outcome}" for q, outcome in required if outcome == "fail"]\n', PART_4),
    ("every outcome but a pass needs an exception on a noncritical check", "readiness.py",
     'for q, outcome, excused in noncritical if outcome != "pass" and not excused]',
     'for q, outcome, excused in noncritical if outcome == "fail" and not excused]', PART_4),
    ("assess weighs each check through check_outcome", "check_readiness.py",
     '            outcome, diagnostic = check_outcome(evidence.get(c["question"], []), c["contract_sha256"],\n'
     '                                                c["query_sha256"], identities)\n',
     '            found = evidence.get(c["question"], [])\n'
     '            outcome, diagnostic = (found[0]["status"], None) if found else ("missing-evidence", None)\n', PART_4),
    ("a current result is read back before it counts", "check_readiness.py",
     "        refuse_impossible_results(evidence, contracts)\n", "", REPORTS),
    ("a pass must be what the recorded observations give", "check_answer.py",
     '    if status != "pass":\n        return f"claims a pass, but its recorded observations give',
     '    if False:\n        return f"claims a pass, but its recorded observations give', REPORTS),
    ("a current result carries its contract's fields", "check_answer.py",
     '        if name != "query" and result.get(name, ABSENT) != written.get(name, ABSENT):',
     '        if False:', FIELDS),
)


TIME_LIMIT = contract_report.TIME_LIMIT


def classify_unittest(returncode, output):
    """Accept a clean summary or a failed assertion alone. A crash after the summary invalidates it."""
    lines = output.splitlines()
    # Each named proof runs one test. Ignore neither an empty suite nor a
    # second summary after a failure.
    summaries = [line for line in lines if line.startswith("Ran ")]
    if len(summaries) != 1 or not re.fullmatch(r"Ran 1 test in [0-9]+(?:\.[0-9]+)?s", summaries[0]):
        return "unclear", output
    if lines[-3:-1] != [summaries[0], ""]:
        return "unclear", output
    found = [line for line in lines if line.startswith("AssertionError")]
    if returncode == 0 and lines[-1] == "OK" and not found:
        return "holds", output
    # A single proof can fail in several subtests. Account for each assertion.
    if returncode == 1 and found and lines[-1] == f"FAILED (failures={len(found)})":
        return "counterexample", found[0]
    return "unclear", output


def run(proof, folder):
    """Run one proof in folder: 'holds', 'counterexample' with its first line, or 'unclear' with the output.

    Only a postcondition that CrossHair shows false, or a unittest assertion that fails, is a counterexample. A
    run past TIME_LIMIT, a crash or a syntax error in the copy proves nothing, so it is 'unclear' and fails the run.
    """
    kind, target = proof
    try:
        if kind == "crosshair":
            folder = Path(folder).resolve()
            inventory = list(contract_report.targets(folder, folder / "readiness-contracts.toml"))
            expected = [(folder / "test_readiness.py", name) for tool, name in PROOFS if tool == "crosshair"]
            if sorted((item.source, item.name) for item in inventory) != sorted(expected):
                return "unclear", "readiness proofs differ from the reviewed inventory"
            reviewed, = [item for item in inventory if item.name == target]
            argv = [sys.executable, *contract_report.CHECK_ARGS, target]
            result = contract_report.run_command(argv, folder, TIME_LIMIT)
            return contract_report.classify(reviewed, *result)
        argv = [sys.executable, "-m", "unittest", "-q", target]
        code, stdout, stderr = contract_report.run_command(argv, folder, TIME_LIMIT)
        return classify_unittest(code, (stdout + stderr).strip())
    except subprocess.TimeoutExpired:
        return "unclear", f"{target} ran past {TIME_LIMIT} seconds"
    except (OSError, SyntaxError, ValueError) as error:
        return "unclear", f"{target}: {error}"


def main():
    failures = 0
    for rule, name, guard, replacement, proof in GUARDS:
        source = (HERE / name).read_text(encoding="utf-8")
        if source.count(guard) != 1:
            print(f"STALE {rule}: the guard in {name} is not found exactly once; update verify_guards.py")
            failures += 1
            continue
        with tempfile.TemporaryDirectory() as scratch:
            for folder in COPIED:
                shutil.copytree(folder, Path(scratch) / folder.name, symlinks=True, ignore=LEFT_OUT)
            copy = Path(scratch) / SKILL.name / HERE.name
            (copy / name).write_text(source.replace(guard, replacement), encoding="utf-8", newline="\n")
            verdict, detail = run(proof, copy)
        if verdict == "counterexample":
            print(f"CAUGHT {rule}: {proof[1]} fails without it: {detail}")
        else:
            print(f"{'MISSED' if verdict == 'holds' else 'UNCLEAR'} {rule}: {proof[1]} gave no counterexample "
                  f"with the guard removed")
            if verdict == "unclear":
                print(detail)
            failures += 1
    for proof in PROOFS:
        verdict, detail = run(proof, HERE)
        label = {"holds": "HOLDS", "counterexample": "BROKEN", "unclear": "UNCLEAR"}[verdict]
        print(f"{label} {proof[1]} on the code as it is")
        if verdict != "holds":
            print(detail)
            failures += 1
    return 1 if failures else 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):   # the same bytes on every computer
        stream.reconfigure(encoding="utf-8", errors=stream.errors)
    sys.exit(main())
