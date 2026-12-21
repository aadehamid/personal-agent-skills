"""Show that the readiness proofs can fail: remove each guard in a scratch copy and expect a counterexample.

Run from this folder with CrossHair and rdflib installed, as scripts/check.sh does:

    uv run --no-project --with crosshair-tool==0.0.118 --with z3-solver==5.5.0.0 --with rdflib python verify_guards.py

Each guard below is a check in readiness.py or check_readiness.py that keeps a use from reading as ready on evidence
that should not count. For each one, the script copies the skills folder to a temporary folder, deletes the guard
from the copy, and runs the proof that covers it. The proof must fail with a counterexample. Then it runs every
proof on the code as it is, which must confirm. The working tree is never changed. A guard whose text is not found
exactly once also fails the run, so a change to the guarded code shows here until this list is updated with it.

Exit 0 when every removal is caught and every proof holds on the real code, 1 otherwise.
"""
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKILLS = HERE.parents[2]   # scripts -> ontology-validation -> data -> skills
RELATIVE = HERE.relative_to(SKILLS)

PART_1 = ("crosshair", "test_readiness.one_check_counts_only_an_exact_pass")
PART_2 = ("crosshair", "test_readiness.exception_valid_only_in_scope")
PART_3 = ("crosshair", "test_readiness.authorization_valid_only_when_exact")
PART_4 = ("unittest", "test_readiness.FormalVerdict")
PROOFS = (PART_1, PART_2, PART_3, PART_4, ("crosshair", "test_readiness.judge_up_to_two"))

GUARDS = (
    ("evidence from an older contract or query is stale", "readiness.py",
     '    current = [r for r in results if r.get("contract_sha256") == contract_sha256\n'
     '               and r.get("query_sha256") == query_sha256]\n',
     "    current = list(results)\n", PART_1),
    ("evidence from other candidate content does not count", "readiness.py",
     " and same_digests(found, digests)]", "]", PART_1),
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
    ("an authorization holds only for the profile it names", "check_readiness.py",
     '    if auth["profile_sha256"] != profile_sha256:\n        return "profile-changed"\n', "", PART_3),
    ("an exception applies only to the use it names", "check_readiness.py",
     ' for exc in exceptions if exc["use"] == use["id"]]', " for exc in exceptions]", PART_4),
)


def run(proof, folder):
    kind, target = proof
    if kind == "crosshair":
        argv = [sys.executable, "-m", "crosshair", "check", "--per_condition_timeout=10", "--report_all", target]
    else:
        argv = [sys.executable, "-m", "unittest", "-q", target]
    done = subprocess.run(argv, cwd=folder, capture_output=True, text=True,
                          env={"PYTHONDONTWRITEBYTECODE": "1", "PATH": "/usr/bin:/bin"})
    output = (done.stdout + done.stderr).strip()
    if kind == "crosshair":
        lines = output.splitlines()
        holds = done.returncode == 0 and lines and all(l.endswith("info: Confirmed over all paths.") for l in lines)
    else:
        holds = done.returncode == 0
    return holds, output


def first_counterexample(output):
    for line in output.splitlines():
        if "error:" in line or line.startswith("AssertionError"):
            return line.split("error:", 1)[-1].strip()
    return output.splitlines()[-1] if output else "(no output)"


def main():
    failures = 0
    for rule, name, guard, replacement, proof in GUARDS:
        source = (HERE / name).read_text()
        if source.count(guard) != 1:
            print(f"STALE {rule}: the guard in {name} is not found exactly once; update verify_guards.py")
            failures += 1
            continue
        with tempfile.TemporaryDirectory() as scratch:
            copy = Path(scratch) / "skills"
            shutil.copytree(SKILLS, copy, ignore=shutil.ignore_patterns("__pycache__", ".venv"))
            (copy / RELATIVE / name).write_text(source.replace(guard, replacement))
            holds, output = run(proof, copy / RELATIVE)
        if holds:
            print(f"MISSED {rule}: {proof[1]} still holds with the guard removed")
            failures += 1
        else:
            print(f"CAUGHT {rule}: {proof[1]} fails without it: {first_counterexample(output)}")
    for proof in PROOFS:
        holds, output = run(proof, HERE)
        print(f"{'HOLDS' if holds else 'BROKEN'} {proof[1]} on the code as it is")
        if not holds:
            print(output)
            failures += 1
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
