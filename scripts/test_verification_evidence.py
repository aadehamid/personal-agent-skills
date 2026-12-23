"""Exercise the evidence checks with actual Git revisions, runs and artifact bytes.

The review records in these tests are test inputs only. They confer no approval.
"""
from copy import deepcopy
import hashlib
from itertools import product
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

HOME = Path(__file__).resolve().parents[1]
SCRIPT = HOME / "skills/engineering/way-of-working/scripts/verification_evidence.py"
sys.path.insert(0, str(SCRIPT.parent))

import verification_evidence as evidence


def digest(data):
    return hashlib.sha256(data).hexdigest()


def encode(record):
    return (json.dumps(record, indent=2) + "\n").encode()


def git(repo, *args):
    # Fixture commits and tags must never request a developer's signing key.
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
    return subprocess.check_output(
        ["git", "-C", repo, "-c", "user.name=Test", "-c", "user.email=test@example.invalid", *args],
        env=env, text=True,
    ).strip()


class Evidence(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name).resolve()
        self.repo = base / "source tree"
        self.folder = base / "reports"
        self.folder.mkdir()
        self.repo.mkdir()
        git(self.repo, "init", "-q")
        self.program = self.repo / "rule.py"
        self.good = b"def admit(n): return n >= 18\n"
        self.program.write_bytes(self.good)
        (self.repo / "test.py").write_text("from rule import admit\nassert not admit(17) and admit(18)\nprint('OK')\n")
        (self.repo / "policy").write_text("At least 18")
        self.first = self.commit()
        python = ".".join(map(str, sys.version_info[:3]))
        check = {
            "method": "test", "required": True, "tool": "Python", "version": python,
            "inputs": {"implementation": ["rule.py"], "harness": ["test.py"], "requirements": ["policy"]},
            "scope": "17 and 18 only", "assumptions": ["Integer inputs"], "configuration": "plain interpreter", "runtime": sys.platform,
            "control_required": True,
        }
        self.plan = {"format": "verification-plan/1", "properties": {
            "AGE": {"requirement": "Inclusive threshold of 18", "criticality": "high", "checks": {"examples": check}}
        }}
        self.approved = digest(encode(self.plan))
        self.key = "AGE/examples"
        self.check = check
        self.fingerprint = self.describe()[self.key]
        original = self.execute("before.txt", 0)
        try:
            self.program.write_bytes(self.good.replace(b">=", b">"))
            broken = self.execute("broken.txt", 1)
            self.assertIn("AssertionError", (self.folder / broken["path"]).read_text())
        finally:
            self.program.write_bytes(self.good)
        restored = self.execute("after.txt", 0)
        self.run_record = {
            "revision": self.first, "fingerprint": self.fingerprint,
            "outcome": "TESTED", "detail": "Rejected 17 and accepted 18",
            "execution": {"tool": "Python", "version": python, "command": "python -E -B test.py", "fresh": True,
                          "runtime": sys.platform, "configuration": "plain interpreter",
                          "artifacts": [original]},
            "control": {"fault": "Exclude equality", "detected": True, "restored": True,
                        "failure": broken, "rerun": restored},
        }
        self.results = {"format": "verification-results/1", "runs": {self.key: self.run_record}}
        self.review = {
            "format": "verification-review/1", "decision": "ACCEPT", "reviewer": "TEST FIXTURE ONLY",
            "revision": self.first, "plan_sha256": self.approved, "results_sha256": digest(encode(self.results)),
            "correspondence": True, "carried": [], "unresolved": [],
            "report": self.artifact("review.txt", b"Test input for a verifier. No approval.\n"),
        }

    def commit(self):
        git(self.repo, "add", "--", ".")
        git(self.repo, "commit", "-qm", "Fixture")
        return git(self.repo, "rev-parse", "HEAD")

    def artifact(self, name, data):
        (self.folder / name).write_bytes(data)
        return {"path": name, "sha256": digest(data)}

    def execute(self, name, code):
        # A developer's PYTHONOPTIMIZE can remove the assertion under test.
        proc = subprocess.run([sys.executable, "-E", "-B", "test.py"], cwd=self.repo, capture_output=True)
        self.assertEqual(proc.returncode, code, proc)
        return self.artifact(name, proc.stdout + proc.stderr)

    def describe(self):
        return evidence.fingerprints(self.repo, self.plan)["checks"]

    def evaluate(self, review=True, trusted=True):
        return evidence.evaluate(self.repo, self.folder, encode(self.plan), self.approved, encode(self.results),
                                 encode(self.review) if review else None,
                                 digest(encode(self.review)) if review and trusted else None)

    def with_current_results(self):
        """Bind the test review to the exact mutant so an old digest cannot cause rejection."""
        self.review["results_sha256"] = digest(encode(self.results))
        return self.evaluate()

    def test_only_current_review_with_trusted_binding_can_finish_the_evidence_check(self):
        no_review = self.evaluate(review=False)
        self.assertTrue(no_review["schema_valid"] and no_review["complete"] and no_review["requirements_met"])
        self.assertFalse(no_review["eligible"])
        self.assertFalse(self.evaluate(trusted=False)["eligible"])
        self.assertTrue(self.evaluate()["eligible"])
        original = deepcopy(self.review)
        for key, value in (("decision", "HOLD"), ("plan_sha256", "0" * 64), ("results_sha256", "1" * 64),
                           ("correspondence", False), ("revision", "1" * 40),
                           ("unresolved", ["A consumer remains unchecked"]), ("carried", ["NA/test"])):
            with self.subTest(field=key):
                self.review = {**original, key: value}
                result = self.evaluate()
                self.assertFalse(result["eligible"])
                self.assertTrue(result["requirements_met"])
        self.review = original
        (self.folder / "review.txt").write_bytes(b"wrong review")
        self.assertFalse(self.evaluate()["eligible"])

    def test_a_changed_plan_cannot_lower_the_gate(self):
        self.plan["properties"]["MORE"] = deepcopy(self.plan["properties"]["AGE"])
        two = self.plan["properties"]
        self.approved = digest(encode(self.plan))
        self.review["plan_sha256"] = self.approved
        self.assertFalse(self.evaluate()["complete"])
        del two["MORE"]
        self.assertFalse(self.evaluate()["eligible"])
        self.approved = digest(encode(self.plan))
        self.review["plan_sha256"] = self.approved
        self.assertTrue(self.evaluate()["eligible"])
        self.check["required"] = False
        with self.assertRaisesRegex(ValueError, "required"):
            self.evaluate()

    def test_unrelated_changes_need_current_explicit_review_while_dependencies_invalidate_results(self):
        (self.repo / "notes").write_text("Unrelated")
        self.review["revision"] = self.commit()
        self.assertEqual(self.describe()[self.key], self.fingerprint)
        self.assertFalse(self.evaluate()["eligible"])
        self.review["carried"] = [self.key]
        self.assertTrue(self.evaluate()["eligible"])
        for path in ("rule.py", "test.py", "policy"):
            target = self.repo / path
            initial = target.read_bytes()
            target.write_bytes(initial + b"\n")
            with self.subTest(path=path):
                self.assertFalse(self.evaluate()["eligible"])
                self.review["revision"] = self.commit()
                result = self.evaluate()
                self.assertNotEqual(self.describe()[self.key], self.fingerprint)
                self.assertFalse(result["complete"] or result["eligible"])
                self.assertIn(self.key, result["stale"])
            target.write_bytes(initial)
            self.review["revision"] = self.commit()
            self.assertTrue(self.evaluate()["eligible"])

    def test_old_evidence_requires_an_ancestor_even_if_the_inputs_match(self):
        tree = git(self.repo, "rev-parse", "HEAD^{tree}")
        unrelated = git(self.repo, "commit-tree", tree, "-m", "Different history")
        self.assertNotEqual(self.first, unrelated)
        self.run_record["revision"] = unrelated
        self.review["carried"] = [self.key]
        report = self.with_current_results()
        self.assertEqual(report["stale"], [self.key])
        self.assertIn("merge-base", report["problems"][0])
        self.assertFalse(report["eligible"])

    def test_declared_inputs_all_affect_the_check_but_other_checks_do_not(self):
        for field, value in (("scope", "All integers"), ("configuration", "other"),
                             ("assumptions", ["Decimals"]), ("version", "3.11"), ("tool", "Other")):
            with self.subTest(field=field):
                saved = self.check[field]
                self.check[field] = value
                self.assertNotEqual(self.describe()[self.key], self.fingerprint)
                self.check[field] = saved
        prop = self.plan["properties"]["AGE"]
        prop["checks"]["extra"] = dict(self.check, required=False)
        self.assertEqual(self.describe()[self.key], self.fingerprint)
        for field, value in (("requirement", "Over 18"), ("criticality", "low")):
            with self.subTest(field=field), patch.dict(prop, {field: value}):
                self.assertNotEqual(self.describe()[self.key], self.fingerprint)
            self.assertEqual(self.describe()[self.key], self.fingerprint)

    def test_duplicated_partial_missing_stale_or_mislabeled_success_never_clears(self):
        base = deepcopy(self.run_record)
        for change in (
            lambda r: r.update(revision="e" * 40), lambda r: r.update(fingerprint="a" * 64),
            lambda r: r.update(outcome="PROVED"), lambda r: r.update(outcome="VERIFIED_WITHIN_BOUNDS"),
            lambda r: r.pop("execution"), lambda r: r.pop("control"),
            lambda r: r["execution"].update(version="3.8"), lambda r: r["execution"].update(tool="TLC"),
            lambda r: r["execution"].update(fresh=False), lambda r: r["control"].update(detected=False),
            lambda r: r["control"].update(restored=False), lambda r: r["control"].update(rerun=r["control"]["failure"]),
            lambda r: r["execution"]["artifacts"].append(r["execution"]["artifacts"][0]),
            lambda r: r["execution"]["artifacts"][0].update(path="absent"),
            lambda r: r["execution"]["artifacts"][0].update(sha256="0" * 64),
        ):
            row = deepcopy(base)
            change(row)
            self.results["runs"][self.key] = row
            self.review["results_sha256"] = digest(encode(self.results))
            with self.subTest(run=row):
                self.assertFalse(self.evaluate()["eligible"])
        runs = self.results["runs"]
        runs.clear()
        missing = self.with_current_results()
        self.assertFalse(missing["complete"])
        self.assertEqual(missing["unmet"], [self.key])
        runs[self.key] = base
        self.assertTrue(self.with_current_results()["eligible"])
        runs["OTHER/check"] = deepcopy(base)
        extra = self.with_current_results()
        self.assertIsNone(extra["review_error"])
        self.assertFalse(extra["complete"] or extra["eligible"])
        self.assertEqual(extra["problems"], ["OTHER/check: unplanned result"])

    def test_an_unavailable_optional_check_is_distinct_from_counterevidence(self):
        checks = self.plan["properties"]["AGE"]["checks"]
        checks["extra"] = dict(self.check, required=False)
        self.approved = self.review["plan_sha256"] = digest(encode(self.plan))
        self.assertTrue(self.evaluate()["eligible"])
        row = self.results["runs"]["AGE/extra"] = {
            "revision": self.first, "fingerprint": self.describe()["AGE/extra"],
            "outcome": "BLOCKED", "detail": "Optional tool unavailable",
        }
        self.review["results_sha256"] = digest(encode(self.results))
        self.assertTrue(self.evaluate()["eligible"])
        for outcome in ("FAILED", "COUNTEREXAMPLE_FOUND"):
            row.update(outcome=outcome, execution=self.run_record["execution"])
            self.review["results_sha256"] = digest(encode(self.results))
            result = self.evaluate()
            self.assertFalse(result["eligible"] or result["requirements_met"])
            self.assertTrue(result["schema_valid"])
        del self.results["runs"]["AGE/extra"]
        self.review["results_sha256"] = digest(encode(self.results))
        self.assertTrue(self.evaluate()["eligible"])

    def test_execution_is_neither_review_nor_evidence_of_a_broken_control(self):
        original = self.run_record["execution"]["artifacts"][0]
        control = self.run_record["control"]
        report = self.review["report"]
        for item in (original, control["failure"], control["rerun"]):
            self.review["report"] = item
            result = self.evaluate()
            self.assertFalse(result["eligible"])
            self.assertTrue(result["requirements_met"])
            self.assertIn("independent", result["review_error"])
        self.review["report"] = report
        self.assertTrue(self.evaluate()["eligible"])
        failure = control["failure"]
        control["rerun"] = self.artifact("rerun.txt", b"OK again\n")
        control["failure"] = self.artifact("copy.txt", (self.folder / original["path"]).read_bytes())
        self.review["results_sha256"] = digest(encode(self.results))
        self.assertFalse(self.evaluate()["eligible"])
        control["failure"] = failure
        self.review["results_sha256"] = digest(encode(self.results))
        self.assertTrue(self.evaluate()["eligible"])

    def test_plan_or_results_cannot_double_as_an_independent_report(self):
        original = self.review["report"]
        for name, record in (("plan", self.plan), ("results", self.results)):
            with self.subTest(name=name):
                self.review["report"] = self.artifact(name + ".json", encode(record))
                report = self.evaluate()
                self.assertTrue(report["requirements_met"])
                self.assertFalse(report["eligible"])
                self.assertIn("independent", report["review_error"])
        self.review["report"] = original
        self.assertTrue(self.evaluate()["eligible"])

    def test_plan_is_not_an_observed_result_or_control(self):
        plan = self.artifact("plan.json", encode(self.plan))
        control = self.run_record["control"]
        for slot, key in ((self.run_record["execution"]["artifacts"], 0), (control, "failure"), (control, "rerun")):
            with self.subTest(part=key):
                original = slot[key]
                slot[key] = plan
                self.review["results_sha256"] = digest(encode(self.results))
                report = self.evaluate()
                slot[key] = original
                self.assertFalse(report["eligible"] or report["complete"])
                self.assertIn("plan", report["problems"][0])
        self.review["results_sha256"] = digest(encode(self.results))
        self.assertTrue(self.evaluate()["eligible"])

    def test_substituted_files_and_aliases_are_refused(self):
        file = self.folder / "before.txt"
        content = file.read_bytes()
        item = self.run_record["execution"]["artifacts"][0]
        for data, pin in ((b"", digest(b"")), (b"modified", digest(content))):
            with self.subTest(data=data):
                file.write_bytes(data)
                item["sha256"] = pin
                report = self.with_current_results()
                self.assertIsNone(report["review_error"])
                self.assertFalse(report["complete"] or report["eligible"])
                self.assertIn("empty or changed artifact", report["problems"][0])
        file.write_bytes(content)
        item["sha256"] = digest(content)
        self.assertTrue(self.with_current_results()["eligible"])
        link = self.folder / "link"
        link.symlink_to(file)
        for value in ("./before.txt", "a/../before.txt", "../reports/before.txt", str(file), "link", "a\\before.txt"):
            item["path"] = value
            self.review["results_sha256"] = digest(encode(self.results))
            self.assertFalse(self.evaluate()["eligible"], value)
        item["path"] = "before.txt"
        self.review["results_sha256"] = digest(encode(self.results))
        self.assertTrue(self.evaluate()["eligible"])
        self.program.unlink()
        self.program.symlink_to(self.folder / "same.py")
        (self.folder / "same.py").write_bytes(self.good)
        report = self.evaluate()
        self.assertFalse(report["eligible"])
        self.assertIn("link at", report["problems"][0])

    def test_schema_rejects_partial_unsupported_and_unknown_inputs(self):
        plan = deepcopy(self.plan)
        for key, wrong in (("method", "review"), ("required", 1), ("version", " "), ("scope", ""),
                           ("assumptions", []), ("inputs", {}), ("extra", "unknown")):
            self.check[key] = wrong
            with self.subTest(field=key), self.assertRaisesRegex(evidence.InvalidDocument, "^plan "):
                self.evaluate()
            self.plan = deepcopy(plan)
            self.check = self.plan["properties"]["AGE"]["checks"]["examples"]
        for key in ("revision", "detail", "outcome", "fingerprint"):
            value = self.run_record.pop(key)
            with self.subTest(field=key), self.assertRaisesRegex(evidence.InvalidDocument, "^results "):
                self.evaluate()
            self.run_record[key] = value
        self.run_record["outcome"] = "UNKNOWN"
        with self.assertRaisesRegex(evidence.InvalidDocument, "^results "):
            self.evaluate()

    def test_no_unsupported_or_ambiguous_success(self):
        runs = self.results["runs"]
        for outcome in ("UNSUPPORTED", "INCONCLUSIVE", "TIMEOUT", "COUNTEREXAMPLE_FOUND", "FAILED"):
            with self.subTest(outcome=outcome):
                runs[self.key] = dict(self.run_record, outcome=outcome)
                result = self.with_current_results()
                self.assertTrue(result["schema_valid"] and result["complete"])
                self.assertIsNone(result["review_error"])
                self.assertEqual(result["unmet"], [self.key])
                self.assertFalse(result["requirements_met"] or result["eligible"])
                runs[self.key]["control"] = dict(self.run_record["control"], restored=False)
                broken = self.with_current_results()
                self.assertFalse(broken["complete"])
                self.assertIn(self.key + ": negative control or restoration failed", broken["problems"])
        for outcome in ("BLOCKED", "NOT_APPLICABLE", "NOT_RUN"):
            with self.subTest(outcome=outcome):
                row = runs[self.key] = dict(self.run_record, outcome=outcome)
                del row["execution"], row["control"]
                result = self.with_current_results()
                self.assertTrue(result["schema_valid"])
                self.assertFalse(result["complete"] or result["eligible"])
                self.assertEqual(result["unmet"], [self.key])
                self.assertEqual(result["problems"], [self.key + ": no execution"])
                for field in ("execution", "control"):
                    row[field] = self.run_record[field]
                    report = self.with_current_results()
                    self.assertIn(self.key + ": unattempted check claims an execution", report["problems"])
                    del row[field]

    def test_model_and_external_dependencies_must_be_in_the_reviewed_scope(self):
        self.check.update(method="model")
        with self.assertRaisesRegex(ValueError, "model"):
            self.evaluate()
        inputs = self.check["inputs"]
        for role in ("model", "contracts", "configuration", "domain", "dependencies", "environment", "generated"):
            path = self.repo / role
            path.write_text("pinned")
            inputs[role] = [role]
        self.commit()
        fingerprint = self.describe()[self.key]
        for role in inputs.keys() - {"implementation", "requirements", "harness"}:
            with self.subTest(role=role):
                path = self.repo / role
                path.write_text("changed")
                self.commit()
                self.assertNotEqual(self.describe()[self.key], fingerprint)
                path.write_text("pinned")
                self.commit()
                self.assertEqual(self.describe()[self.key], fingerprint)
        for method in ("model", "symbolic", "proof"):
            with self.subTest(method=method), patch.dict(self.check, method=method):
                self.describe()
                self.check["control_required"] = False
                with self.assertRaisesRegex(ValueError, "needs a negative control"):
                    self.describe()

    def test_each_check_keeps_its_own_fingerprint_and_result(self):
        first = self.plan["properties"]["AGE"]
        # Only the ID differs. A label or method change could mask a missing ID in the fingerprint.
        self.plan["properties"]["SECOND"] = deepcopy(first)
        first["checks"]["also"] = deepcopy(self.check)
        extra = self.artifact("second.txt", b"Test inputs for binding checks only.\n")
        fingerprints = self.describe()
        self.assertEqual(len(set(fingerprints.values())), 3)
        self.approved = self.review["plan_sha256"] = digest(encode(self.plan))
        for name, fingerprint in fingerprints.items():
            if name != self.key:
                row = self.results["runs"][name] = deepcopy(self.run_record)
                row["fingerprint"] = fingerprint
                row["execution"]["artifacts"].append(extra)
        self.review["results_sha256"] = digest(encode(self.results))
        self.assertTrue(self.evaluate()["eligible"])
        self.results["runs"]["SECOND/examples"]["fingerprint"] = self.fingerprint
        self.review["results_sha256"] = digest(encode(self.results))
        report = self.evaluate()
        self.assertEqual(report["stale"], ["SECOND/examples"])
        self.assertFalse(report["eligible"])

    def test_a_tag_object_is_not_a_run_revision(self):
        home = self.repo.parent
        (home / ".gitconfig").write_text("[tag]\n    gpgSign = true\n[gpg]\n    program = missing-test-signer\n")
        with patch.dict(os.environ, HOME=str(home)):
            git(self.repo, "tag", "-a", "-m", "Fixture", "alias", self.first)
        self.run_record["revision"] = git(self.repo, "rev-parse", "refs/tags/alias")
        self.assertNotEqual(self.first, self.run_record["revision"])
        self.review["results_sha256"] = digest(encode(self.results))
        self.review["carried"] = [self.key]
        self.assertFalse(self.evaluate()["eligible"])

    def test_the_schema_and_the_method_table_cover_the_same_vocabulary(self):
        from jsonschema import Draft202012Validator
        schema = json.loads(evidence.SCHEMA.read_bytes())
        Draft202012Validator.check_schema(schema)
        validator = Draft202012Validator(schema)
        for record in (self.plan, self.review, self.results):
            validator.validate(record)
        definitions = schema["$defs"]
        successes = {"test", "behavior", "semantic", "model", "symbolic", "proof"}
        self.assertEqual(set(definitions["check"]["properties"]["method"]["enum"]), successes)
        self.assertEqual(set(definitions["result"]["properties"]["outcome"]["enum"]),
                         {"FAILED", "COUNTEREXAMPLE_FOUND", "TESTED", "VERIFIED_WITHIN_BOUNDS", "PROVED",
                          "INCONCLUSIVE", "TIMEOUT", "UNSUPPORTED", "BLOCKED", "NOT_RUN", "NOT_APPLICABLE"})

    def test_contradictory_control_and_claim_or_unwitnessed_restoration_fail(self):
        control = self.run_record["control"]
        (self.folder / "after.txt").write_bytes((self.folder / "broken.txt").read_bytes())
        control["rerun"]["sha256"] = control["failure"]["sha256"]
        self.review["results_sha256"] = digest(encode(self.results))
        self.assertFalse(self.evaluate()["eligible"])

    def test_uncommitted_change_and_then_repair_in_a_declared_input(self):
        self.program.write_bytes(self.good + b"# new\n")
        self.assertEqual(self.evaluate()["stale"], [self.key])
        self.program.write_bytes(self.good)
        self.assertTrue(self.evaluate()["eligible"])
        if os.name != "nt":
            mode = self.program.stat().st_mode
            self.program.chmod(mode ^ 0o100)
            changed = self.evaluate()
            self.assertEqual(changed["stale"], [self.key])
            self.assertIn("uncommitted mode", changed["problems"][0])
            self.program.chmod(mode)
            self.assertTrue(self.evaluate()["eligible"])

    def test_substituting_the_runtime_or_configuration_blocks_the_result(self):
        execution = self.run_record["execution"]
        for key in ("runtime", "configuration"):
            with self.subTest(key=key):
                value = execution.get(key)
                execution[key] = "changed"
                self.review["results_sha256"] = digest(encode(self.results))
                self.assertFalse(self.evaluate()["eligible"])
                execution[key] = value

    def test_empty_or_duplicate_identifiers_and_inexact_pins_are_invalid(self):
        raw = encode(self.plan)
        for bad in (b'""', b'"AGE/part"', b'"AGE\\n"', b'"AGE": {}, "AGE"'):
            with self.subTest(key=bad), self.assertRaises(evidence.InvalidDocument):
                evidence.parse("plan", raw.replace(b'"AGE"', bad))
        for record, kind, field in ((self.review, "review", "plan_sha256"), (self.run_record, "results", "revision"),
                                    (self.run_record, "results", "fingerprint")):
            with self.subTest(field=field):
                record[field] += "\n"
                with self.assertRaisesRegex(evidence.InvalidDocument, "^" + kind):
                    self.evaluate()
                record[field] = record[field].strip()
        self.assertTrue(self.evaluate()["eligible"])

    def test_cli_distinguishes_schema_errors_from_missing_review_and_checks_artifact_bytes(self):
        for name, data in (("plan", self.plan), ("runs", self.results), ("review", self.review)):
            (self.folder / name).write_bytes(encode(data))
        command = [sys.executable, SCRIPT, "check", "--repo", self.repo, "--plan", "plan",
                   "--approved-plan", self.approved, "--results", "runs"]

        def run(expected, *args):
            proc = subprocess.run([*command, *args], cwd=self.folder, capture_output=True, text=True)
            self.assertEqual(proc.returncode, expected, proc)
            self.assertEqual(proc.stderr, "")
            return json.loads(proc.stdout)

        self.assertTrue(run(1)["complete"])
        command.extend(["--review", "review", "--trusted-review", digest(encode(self.review))])
        self.assertTrue(run(0)["eligible"])
        source = self.folder / "plan"
        raw = source.read_bytes()
        source.write_bytes(raw.replace(b'"AGE":', b'"AGE": {}, "AGE":'))
        self.assertFalse(run(2)["schema_valid"])
        source.write_bytes(raw)
        self.assertTrue(run(0)["eligible"])
        source.write_bytes(raw.replace(b'"required": true', b'"required": false'))
        invalid_plan = run(2)
        self.assertTrue(invalid_plan["schema_valid"])
        self.assertFalse(invalid_plan["eligible"])
        source.write_bytes(raw)
        self.assertTrue(run(0)["eligible"])
        (self.folder / "broken.txt").unlink()
        self.assertFalse(run(1)["complete"])


class Decision(unittest.TestCase):
    def test_example_checks_both_model_configurations_and_actual_symbolic_options(self):
        with patch.object(sys, "path", [str(HOME / "scripts"), *sys.path]):
            import verification_example as example

        plan = evidence.parse("plan", example.PLAN.read_bytes())
        command = example.contract_report.CHECK_ARGS
        expected = example.checked_settings(plan, "5.5.0.0")
        self.assertIn("--per_condition_timeout=10", expected[0])
        self.assertIn("INVARIANTS TypeOK WithinLimit NoBlindRetry", expected[1])
        for solver, args in (("other", command), ("5.5.0.0", (*command, "--verbose"))):
            with patch.object(example.contract_report, "CHECK_ARGS", args), self.assertRaisesRegex(
                    SystemExit, "symbolic configuration"):
                example.checked_settings(plan, solver)
        source = example.FORMAL
        files = {"Budget.cfg": "model configuration", "BudgetBroken.cfg": "BudgetBroken.cfg configuration"}
        with tempfile.TemporaryDirectory() as tmp, patch.object(example, "FORMAL", Path(tmp)):
            for name in files:
                (example.FORMAL / name).write_bytes((source / name).read_bytes())
            for name, diagnosis in files.items():
                file = example.FORMAL / name
                data = file.read_bytes()
                file.write_bytes(data.replace(b" WithinLimit ", b" "))
                with self.subTest(name=name), self.assertRaisesRegex(SystemExit, diagnosis):
                    example.checked_settings(plan, "5.5.0.0")
                file.write_bytes(data)
                self.assertEqual(example.checked_settings(plan, "5.5.0.0"), expected)

    def test_example_distinguishes_an_empty_record_from_an_invalid_one(self):
        cases = HOME / "scripts/fixtures/way-of-working/evidence"
        plan = evidence.parse("plan", (cases / "plan.json").read_bytes())
        methods = {key: check["method"] for key, _, check in evidence.obligations(plan)}
        self.assertEqual(methods, {"REPLY/symbolic": "symbolic", "REPLY/boundary": "test",
                                   "BUDGET/state": "model", "BUDGET/process": "behavior", "ANSWER/terms": "semantic"})
        for check in plan["properties"]["REPLY"]["checks"].values():
            self.assertEqual(set(check["inputs"]["requirements"]), {
                "skills/writing/clear-writing/evals/inputs/repitch_context.md",
                "skills/writing/clear-writing/evals/evals.json",
            })
        for _, _, check in evidence.obligations(plan):
            for group in check["inputs"].values():
                for name in group:
                    self.assertTrue((HOME / name).is_file(), name)
        self.assertEqual(evidence.parse("results", (cases / "incomplete.json").read_bytes())["runs"], {})
        with self.assertRaises(evidence.InvalidDocument):
            evidence.parse("results", (cases / "invalid.json").read_bytes())

    def test_every_method_and_disposition_against_an_explicit_oracle(self):
        successes = {"test": "TESTED", "semantic": "TESTED", "behavior": "TESTED", "symbolic": "VERIFIED_WITHIN_BOUNDS",
                     "model": "VERIFIED_WITHIN_BOUNDS", "proof": "PROVED"}
        optional = {"INCONCLUSIVE", "TIMEOUT", "UNSUPPORTED", "BLOCKED", "NOT_RUN", "NOT_APPLICABLE"}
        for method, required, outcome in product(successes, (True, False),
                                                  optional | {"COUNTEREXAMPLE_FOUND", "FAILED"} | set(successes.values())):
            self.assertEqual(evidence.acceptable(method, required, outcome),
                             successes[method] == outcome or (not required and outcome in optional))


if __name__ == "__main__":
    unittest.main()
