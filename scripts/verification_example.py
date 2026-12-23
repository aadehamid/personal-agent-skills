"""Capture a small example from actual checks. Never creates an independent review.

Use the documented environment and a new output directory outside this checkout.
An incomplete run leaves only diagnostics. Only a complete run writes results.json.
"""
import argparse
from dataclasses import replace
from importlib.metadata import version
import io
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import unittest
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
FORMAL = ROOT / "skills/data/ontology-engineering/formal"
PLAN = ROOT / "scripts/fixtures/way-of-working/evidence/plan.json"
sys.path[:0] = [str(ROOT / path) for path in (
    "skills/engineering/way-of-working/scripts", "skills/data/ontology-engineering/scripts",
    "skills/data/ontology-validation/scripts",
)]
import contract_report
import verification_evidence as evidence


def require(condition, message):
    if not condition:
        raise SystemExit(message)


def save(folder, name, output):
    data = output.encode("utf-8")
    (folder / name).write_bytes(data)
    return {"path": name, "sha256": evidence.digest(data)}


def checked_settings(plan, solver):
    """Bind the actual options and both model configurations to the example plan."""
    symbolic_options = f"z3-solver {solver}, {shlex.join(contract_report.CHECK_ARGS)}"
    require(symbolic_options == plan["properties"]["REPLY"]["checks"]["symbolic"]["configuration"],
            "Review the symbolic configuration before running the example.")

    def settings(name):
        lines = (FORMAL / name).read_text(encoding="utf-8").splitlines()
        return " ".join(line.strip() for line in lines if line.strip() and not line.lstrip().startswith(r"\*"))

    atomic = settings("Budget.cfg")
    model_options = f"TLC, one worker, deadlock checking disabled, Budget.cfg: {atomic}"
    require(model_options == plan["properties"]["BUDGET"]["checks"]["state"]["configuration"],
            "Review the model configuration and stated bounds.")
    require(atomic.count("Atomic = TRUE") == 1
            and settings("BudgetBroken.cfg") == atomic.replace("Atomic = TRUE", "Atomic = FALSE"),
            "The BudgetBroken.cfg configuration must change only the atomic reservation.")
    return symbolic_options, model_options


def symbolic(folder):
    manifest = ROOT / "scripts/crosshair.toml"
    target = next(t for t in contract_report.targets(ROOT, manifest) if t.name == "grade.shorter_reply")
    command = [sys.executable, *contract_report.CHECK_ARGS, target.name]

    def run(case, name, expected):
        code, stdout, stderr = contract_report.run_command(command, case.source.parent)
        artifact = save(folder, name, f"exit {code}\n{stdout}{stderr}")
        actual, detail = contract_report.classify(case, code, stdout, stderr)
        require(actual == expected, f"{name}: {actual} {detail}")
        return artifact

    original = run(target, "reply.log", "holds")
    with tempfile.TemporaryDirectory() as temp:
        path = Path(temp).resolve() / target.source.name
        data = target.source.read_bytes()
        old = b"0 < words < ORIGINAL_REPITCH_WORDS"
        require(data.count(old) == 1, "Update the boundary control before proceeding.")
        path.write_bytes(data.replace(old, old.replace(b"< ORIGINAL", b"<= ORIGINAL")))
        negative = run(replace(target, source=path), "reply-breaking.log", "counterexample")
    require(target.source.read_bytes() == data, "The source changed during the run.")
    restored = run(target, "reply-restored.log", "holds")
    return shlex.join(command), original, {"fault": "Accept the original length in a disposable copy.",
                                         "detected": True, "restored": True, "failure": negative, "rerun": restored}


def state_machine(folder):
    import test_budget

    require(test_budget.FORMAL == FORMAL, "Check the model configuration directory.")
    model = test_budget.Model()
    try:
        def run(config, name, broken=False):
            code, output = model.tlc(config)
            artifact = save(folder, name, f"exit {code}\n{output}")
            if broken:
                require(code != 0 and "Invariant WithinLimit is violated" in output, name)
            else:
                require(code == 0 and "No error has been found" in output, name)
            return artifact

        before = run("Budget.cfg", "model.log")
        failure = run("BudgetBroken.cfg", "model-breaking.log", True)
        restored = run("Budget.cfg", "model-restored.log")
    finally:
        model.doCleanups()
    return "test_budget.Model.tlc('Budget.cfg')", before, {
        "fault": "Split the reservation into read and write with BudgetBroken.cfg.",
        "detected": True, "restored": True, "failure": failure, "rerun": restored,
    }


def examples(folder, name, tests):
    suite = unittest.defaultTestLoader.loadTestsFromNames(tests)
    output = io.StringIO()
    result = unittest.TextTestRunner(stream=output, verbosity=2).run(suite)
    artifact = save(folder, name, output.getvalue())
    require(result.wasSuccessful() and result.testsRun == len(tests) and not result.skipped
            and not result.expectedFailures, f"Inspect {name} for missing or failed tests.")
    return f"unittest.defaultTestLoader.loadTestsFromNames({tests!r})", artifact, None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    folder = parser.parse_args().folder.resolve()
    require(not folder.is_relative_to(ROOT), "Keep evidence outside the checkout.")
    require(sys.version_info[:2] == (3, 12) and not sys.flags.optimize, "Use unoptimized Python 3.12.")
    java = subprocess.check_output([os.environ.get("JAVA", "java"), "--version"], text=True)
    require(java.split()[1].split(".")[0] == "21", "Use Java 21.")
    jar = os.environ.get("TLA2TOOLS")
    require(jar and Path(jar).is_absolute(), "Set TLA2TOOLS to the absolute path of the approved jar.")
    with ZipFile(jar) as archive:
        require(b"X-Git-Tag: v1.7.4" in archive.read("META-INF/MANIFEST.MF").splitlines(), "Check the TLC version.")
    raw_plan = PLAN.read_bytes()
    plan = evidence.parse("plan", raw_plan)
    symbolic_options, model_options = checked_settings(plan, version("z3-solver"))
    identity = evidence.fingerprints(ROOT, plan)
    folder.mkdir(mode=0o700)
    runs = {}

    def capture(key, tool, tool_version, configuration, outcome, detail, observation):
        command, artifact, control = observation
        row = {"revision": identity["revision"], "fingerprint": identity["checks"][key],
               "outcome": outcome, "detail": detail, "execution": {
                   "tool": tool, "version": tool_version, "configuration": configuration,
                   "runtime": "Java 21" if tool == "tla2tools" else "Python 3.12",
                   "command": command, "fresh": True, "artifacts": [artifact],
               }}
        if control:
            row["control"] = control
        runs[key] = row

    capture("REPLY/symbolic", "CrossHair", version("crosshair-tool"),
            symbolic_options, "VERIFIED_WITHIN_BOUNDS",
            "The declared integer boundary held on analyzed paths.", symbolic(folder))
    capture("REPLY/boundary", "Python", "3.12",
            "unittest, word counts from the source conversation and grader assertions", "TESTED",
            "The grader matched the supplied evaluation labels and the sampled reply lengths.",
            examples(folder, "boundary.log", [
                "test_repitch.Repitch.test_grader_matches_eval_assertions",
                "test_repitch.Repitch.test_reply_must_be_shorter",
            ]))
    capture("BUDGET/state", "tla2tools", "1.7.4",
            model_options, "VERIFIED_WITHIN_BOUNDS",
            "TLC completed the configured finite safety check. Deadlock checking was disabled.", state_machine(folder))
    capture("BUDGET/process", "Python", "3.12",
            "unittest, subprocesses sharing a temporary local ledger", "TESTED",
            "The selected local ledger checks passed, including a replay of the lost update.",
            examples(folder, "race.log", [
                "test_budget.Race.test_two_workers_racing_for_the_last_allowance_never_both_win",
                "test_budget.Race.test_a_worker_waits_for_the_lock_and_decides_on_what_the_holder_wrote",
                "test_budget.Race.test_the_failing_interleaving_from_the_model_overspends_without_the_lock",
            ]))
    capture("ANSWER/terms", "rdflib", version("rdflib"),
            "unittest, exactly-one RDF term comparison", "TESTED",
            "The exact answer checker distinguished integer ten, eleven and string ten.",
            examples(folder, "terms.log", [
                "test_check_answer.ExactInteger.test_ten_passes_existence_and_exact_ten",
                "test_check_answer.ExactInteger.test_eleven_passes_existence_and_fails_exact_ten",
                "test_check_answer.ExactInteger.test_string_ten_fails_the_strict_datatype_comparison",
            ]))
    data = (json.dumps({"format": "verification-results/1", "runs": runs}, indent=2) + "\n").encode()
    # This local consistency check supplies no external trust or release decision.
    report = evidence.evaluate(ROOT, folder, raw_plan, evidence.digest(raw_plan), data)
    require(PLAN.read_bytes() == raw_plan and report["revision"] == identity["revision"],
            "The checkout or plan changed during the run.")
    require(report["requirements_met"], f"Evidence does not satisfy the example plan: {report}")
    (folder / "results.json").write_bytes(data)
    print(f"Captured {len(runs)} runs at {identity['revision']}. Review still required.")


if __name__ == "__main__":
    main()
