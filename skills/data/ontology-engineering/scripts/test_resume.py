"""Tests for resume.py: recover a project's baseline, next action and open decisions from its portable record.

Run from this folder: uv run --no-project --python=">=3.11" python -m unittest -q test_resume
"""
import contextlib
import hashlib
import io
import itertools
import json
import os
from pathlib import Path
import random
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import resume
from project_state import SKILL_STEPS, run_digest, stale_checks

HERE = Path(__file__).resolve().parent


def sha(data):
    return hashlib.sha256(data).hexdigest()


def toml_value(value):
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, str):
        return json.dumps(value)
    if isinstance(value, (list, tuple)):
        return "[" + ", ".join(toml_value(v) for v in value) + "]"
    if isinstance(value, dict):
        return "{" + ", ".join(f"{json.dumps(k)} = {toml_value(v)}" for k, v in value.items()) + "}"
    return str(value)


def toml_record(record):
    """The record as TOML: plain keys first, then [next], then each array of tables."""
    lines = [f"{k} = {toml_value(v)}" for k, v in record.items() if not isinstance(v, (dict, list))
             or (isinstance(v, list) and not all(isinstance(i, dict) for i in v))]
    if isinstance(record.get("next"), dict):
        lines += ["", "[next]"] + [f"{k} = {toml_value(v)}" for k, v in record["next"].items()]
    for section in ("artifact", "decision", "approval", "check", "step"):
        for table in record.get(section, []):
            if isinstance(table, dict):
                lines += ["", f"[[{section}]]"] + [f"{k} = {toml_value(v)}" for k, v in table.items()]
    return "\n".join(lines) + "\n"


def run(argv):
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        code = resume.main(argv)
    return code, out.getvalue()


class ProjectCase(unittest.TestCase):
    """A small project: a policy, approved definitions, instance data, a memory pointer, two checks, two
    decisions, two approvals and a next action that needs the second check, the first approval and decision."""

    FILES = {
        "sources/policy.md": b"Loans over 10 need a second signature.\n",
        "definitions/release.ttl": b"<urn:ex:Loan> a <http://www.w3.org/2002/07/owl#Class> .\n",
        "instances/loans.csv": b"id,amount\nL1,12\n",
    }

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.dir = self.root / "project"
        for name, data in self.FILES.items():
            self.write(name, data)
        self.sha = {name: sha(data) for name, data in self.FILES.items()}
        self.record = self.base_record()
        self.save()

    def write(self, name, data):
        path = self.dir / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data if isinstance(data, bytes) else data.encode())
        return path

    def base_record(self):
        s = self.sha
        return {
            "project": "ontology-project/1",
            "name": "Loan rules",
            "next": {"action": "Load the release into the test store and replay CQ1",
                     "needs": ["C2", "A1", "Q1"]},
            "artifact": [
                {"id": "policy", "role": "evidence", "path": "sources/policy.md",
                 "sha256": s["sources/policy.md"]},
                {"id": "release", "role": "definitions", "path": "definitions/release.ttl",
                 "sha256": s["definitions/release.ttl"]},
                {"id": "loans", "role": "instances", "path": "instances/loans.csv",
                 "sha256": s["instances/loans.csv"]},
                {"id": "notes", "role": "memory", "locator": "project memory, slot loans/notes"},
            ],
            "decision": [
                {"id": "Q1", "status": "accepted", "question": "Does a loan over 10 need two signatures?",
                 "answer": "Yes", "recorded_in": "decisions/q1.md",
                 "evidence": {"policy": s["sources/policy.md"]}},
                {"id": "Q2", "status": "open", "question": "Do refinanced loans count as new loans?",
                 "waiting_on": "credit policy owner"},
            ],
            "approval": [
                {"id": "A1", "subject": "release", "use": "loan review", "status": "granted",
                 "sha256": s["definitions/release.ttl"], "who": "domain owner",
                 "recorded_in": "approvals/a1.md"},
                {"id": "A2", "subject": "release", "use": "loan pricing", "status": "pending"},
            ],
            "check": self.ran_in_order([
                {"id": "C1", "result": "pass", "report": "reports/c1.json",
                 "inputs": {"release": s["definitions/release.ttl"], "policy": s["sources/policy.md"]}},
                {"id": "C2", "result": "pass", "after": {"C1": ""},
                 "inputs": {"loans": s["instances/loans.csv"], "release": s["definitions/release.ttl"]}}]),
        }

    @staticmethod
    def ran_in_order(checks):
        """The checks as if each was run in the order given: every after entry names the run its check ran
        after. Records how a careful agent fills in after: from the report of the check it ran after."""
        runs = {}
        for c in checks:
            if "after" in c:
                c["after"] = {up: runs[up] for up in c["after"]}
            runs[c["id"]] = run_digest({"id": c["id"], "inputs": c["inputs"], "result": c["result"],
                                        "after": c.get("after", {})})
        return checks

    def save(self, record=None, text=None):
        self.write("project.toml", text if text is not None else toml_record(record or self.record))

    def resume(self, *extra, directory=None):
        directory = directory or self.dir
        report = self.root / "report.json"
        if report.exists():
            report.unlink()
        code, out = run([str(directory / "project.toml"), "--report", str(report), *extra])
        return code, out, json.loads(report.read_text(encoding="utf-8")) if report.exists() else None

    def item(self, report, section, ident):
        return next(i for i in report[section] if i["id"] == ident)

    def refused(self, outcome, needle):
        code, out, report = outcome
        self.assertEqual(code, 2, out)
        self.assertIn(needle, out)
        self.assertIsNone(report)
        self.assertNotIn("Traceback", out)


class Resume(ProjectCase):
    def test_a_clean_record_gives_its_baseline_next_action_open_decisions_and_unresolved_approvals(self):
        code, out, report = self.resume()
        self.assertEqual(code, 0, out)
        approved = [["release", "loan review", self.sha["definitions/release.ttl"]]]
        expected = sha(json.dumps({"approved": approved}, sort_keys=True, separators=(",", ":")).encode())
        self.assertEqual(report["baseline"], {"sha256": expected, "approved": approved, "intact": True})
        self.assertEqual(report["next"], {"action": self.record["next"]["action"], "status": "ready",
                                          "reasons": []})
        self.assertEqual([d["id"] for d in report["decisions"] if d["status"] == "open"], ["Q2"])
        self.assertEqual(self.item(report, "decisions", "Q2")["waiting_on"], "credit policy owner")
        self.assertEqual([(a["id"], a["state"]) for a in report["approvals"]],
                         [("A1", "granted"), ("A2", "pending")])
        self.assertEqual({a["id"]: a["state"] for a in report["artifacts"]},
                         {"policy": "unchanged", "release": "unchanged", "loans": "unchanged",
                          "notes": "not checked"})
        self.assertEqual({c["id"]: c["state"] for c in report["checks"]}, {"C1": "current", "C2": "current"})
        self.assertEqual(report["record_sha256"], sha((self.dir / "project.toml").read_bytes()))
        self.assertIn("NEXT ready", out)
        self.assertIn("DECISION Q2 open, waiting on credit policy owner", out)

    def test_resume_on_another_host_needs_no_chat_memory_store_or_original_folder(self):
        _, _, here = self.resume()
        there = self.root / "elsewhere" / "copy"
        shutil.copytree(self.dir, there)
        shutil.rmtree(self.dir)   # the original folder is gone
        home, cwd = self.root / "home", self.root / "cwd"
        home.mkdir(); cwd.mkdir()
        bindir = self.root / "bin"
        bindir.mkdir()
        os.symlink(sys.executable, bindir / "python3")
        env = {"PATH": str(bindir), "HOME": str(home), "LANG": "C"}   # no relate, no memory store, no repo
        self.assertIsNone(shutil.which("relate", path=env["PATH"]))
        report = self.root / "there.json"
        run_ = subprocess.run(["python3", "-E", "-s", str(HERE / "resume.py"), str(there / "project.toml"),
                               "--report", str(report)], cwd=cwd, env=env, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(run_.returncode, 0, run_.stdout + run_.stderr)
        self.assertEqual(json.loads(report.read_text(encoding="utf-8")), here)   # the same baseline, next action and decisions
        for folder in (self.dir, there, self.root):
            self.assertNotIn(str(folder), report.read_text(encoding="utf-8"))

    def test_a_source_change_invalidates_every_result_that_depends_on_it(self):
        self.write("sources/policy.md", b"Loans over 20 need a second signature.\n")
        code, out, report = self.resume()
        self.assertEqual(code, 1, out)
        self.assertEqual(self.item(report, "artifacts", "policy")["state"], "changed")
        c1, c2 = self.item(report, "checks", "C1"), self.item(report, "checks", "C2")
        self.assertEqual((c1["state"], c2["state"]), ("stale", "stale"))
        self.assertIn("input policy changed", c1["reasons"][0])
        self.assertEqual(c2["reasons"], ["it runs after C1, which is stale"])
        self.assertEqual(self.item(report, "approvals", "A1")["state"], "granted")   # the release did not change
        self.assertTrue(report["baseline"]["intact"])
        self.assertEqual(report["next"]["status"], "blocked")
        self.assertIn("C2 is stale", report["next"]["reasons"])
        q1 = self.item(report, "decisions", "Q1")
        self.assertEqual((q1["status"], q1["evidence_changed"]), ("accepted", ["policy"]))   # flagged, not reopened
        self.assertIn("CHECK C1 pass STALE", out)

    def test_changing_the_approved_definitions_makes_the_approval_stale_and_the_baseline_not_intact(self):
        _, _, before = self.resume()
        self.write("definitions/release.ttl", b"<urn:ex:Loan> a <urn:ex:Other> .\n")
        code, out, report = self.resume()
        self.assertEqual(code, 1, out)
        self.assertEqual(self.item(report, "approvals", "A1")["state"], "stale")
        self.assertEqual(report["baseline"]["sha256"], before["baseline"]["sha256"])   # still identifiable
        self.assertFalse(report["baseline"]["intact"])
        self.assertEqual({c["id"]: c["state"] for c in report["checks"]}, {"C1": "stale", "C2": "stale"})
        self.assertIn("A1 is stale", report["next"]["reasons"])

    def test_a_file_missing_on_the_new_host_is_reported_never_trusted(self):
        (self.dir / "instances/loans.csv").unlink()
        code, out, report = self.resume()
        self.assertEqual(code, 1, out)
        self.assertEqual(self.item(report, "artifacts", "loans")["state"], "missing")
        self.assertEqual({c["id"]: c["state"] for c in report["checks"]}, {"C1": "current", "C2": "stale"})
        self.assertIn("input loans is missing", self.item(report, "checks", "C2")["reasons"])

    def test_an_instance_change_leaves_unrelated_results_current(self):
        self.write("instances/loans.csv", b"id,amount\nL1,12\nL2,3\n")
        code, out, report = self.resume()
        self.assertEqual(code, 1, out)
        self.assertEqual({c["id"]: c["state"] for c in report["checks"]}, {"C1": "current", "C2": "stale"})
        self.assertEqual(self.item(report, "approvals", "A1")["state"], "granted")

    def test_a_check_run_on_an_older_file_is_stale_even_when_the_file_matches_the_record(self):
        self.record["check"][0]["inputs"]["policy"] = "0" * 64   # the record moved on; C1 was not run again
        self.save()
        code, out, report = self.resume()
        self.assertEqual(code, 1, out)
        self.assertEqual(self.item(report, "artifacts", "policy")["state"], "unchanged")
        self.assertEqual({c["id"]: c["state"] for c in report["checks"]}, {"C1": "stale", "C2": "stale"})

    def test_an_approved_file_missing_on_the_new_host_makes_its_approval_stale(self):
        (self.dir / "definitions/release.ttl").unlink()
        code, out, report = self.resume()
        self.assertEqual(code, 1, out)
        a1 = self.item(report, "approvals", "A1")
        self.assertEqual((a1["state"], a1["reason"]), ("stale", "release is missing"))
        self.assertFalse(report["baseline"]["intact"])

    def test_an_approval_holds_only_for_the_digest_it_approved(self):
        new = b"<urn:ex:Loan> a <urn:ex:Revised> .\n"
        self.write("definitions/release.ttl", new)
        self.record["artifact"][1]["sha256"] = sha(new)   # the record moved on; the approval did not
        for check in self.record["check"]:   # both checks ran again on the new file, in order
            check["inputs"]["release"] = sha(new)
        self.ran_in_order(self.record["check"])
        self.save()
        code, out, report = self.resume()
        self.assertEqual(code, 1, out)
        self.assertEqual(self.item(report, "artifacts", "release")["state"], "unchanged")
        self.assertEqual(self.item(report, "approvals", "A1")["state"], "stale")
        self.assertEqual({c["id"]: c["state"] for c in report["checks"]}, {"C1": "current", "C2": "current"})

    def test_a_check_run_on_the_current_file_stays_current_when_the_record_lags(self):
        new = b"id,amount\nL1,12\nL3,9\n"
        self.write("instances/loans.csv", new)
        self.record["check"][1]["inputs"]["loans"] = sha(new)   # C2 ran again; the artifact entry was not updated
        self.save()
        code, out, report = self.resume()
        self.assertEqual(code, 1, out)   # the record's digest for loans is out of date
        self.assertEqual(self.item(report, "artifacts", "loans")["state"], "changed")
        self.assertEqual(report["changed_files"], ["loans"])
        self.assertEqual({c["id"]: c["state"] for c in report["checks"]}, {"C1": "current", "C2": "current"})

    def test_a_failed_check_or_a_pending_approval_blocks_the_next_action_without_invalidating_anything(self):
        self.record["check"][1]["result"] = "fail"
        self.record["next"]["needs"] = ["C2", "A2", "Q2"]
        self.save()
        code, out, report = self.resume()
        self.assertEqual(code, 0, out)
        self.assertEqual(report["next"]["status"], "blocked")
        self.assertEqual(report["next"]["reasons"],
                         ["C2 is fail", "A2 is pending", "Q2 is open, waiting on credit policy owner"])

    def steps(self, *rows):
        self.record["step"] = [dict(zip(("skill", "number", "status"), row[:3])) | (row[3] if len(row) > 3 else {}) for row in rows]
        self.save()
        code, out, report = self.resume()
        return code, [x for x in out.splitlines() if x.startswith("STEP")], report

    def test_a_record_without_steps_says_so(self):
        code, told, report = self.steps()
        self.assertEqual((code, told, report["steps"]), (0, [
            f"STEPS none recorded for {', '.join(SKILL_STEPS)}: right only for a skill that this project does not use"], []))

    def test_steps_that_are_open_skipped_or_not_listed_are_told_before_the_next_action(self):
        code, told, report = self.steps(
            ("rdf-store", 2, "not-applicable", {"reason": "no blank nodes"}), ("rdf-store", 1, "done", {"proof": ["Q1", "C2", "A1", "policy"]}),
            ("rdf-store", 4, "skipped", {"reason": "no store yet"}), ("rdf-store", 3, "open"), ("rdf-store", 5, "open", {"reason": "waits"}))
        self.assertEqual((code, told), (0, [
            "STEP rdf-store 3 open", "STEP rdf-store 4 skipped: no store yet", "STEP rdf-store 5 open: waits",
            "STEP rdf-store 6, 7 NOT LISTED",
            "STEPS rdf-store: 1 done, 2 open, 1 skipped, 1 not-applicable, 2 not listed",
            "STEPS none recorded for ontology, ontology-change, ontology-discovery, ontology-to-lpg, ontology-validation: "
            "right only for a skill that this project does not use"]))
        self.assertEqual(report["steps_not_listed"], {"rdf-store": [6, 7]})
        out = self.resume()[1].splitlines()
        self.assertLess(max(i for i, x in enumerate(out) if x.startswith("STEP")), next(i for i, x in enumerate(out) if x.startswith("NEXT")))

    def test_a_done_step_is_in_doubt_when_its_proof_does_not_hold(self):
        for proof, why in (("A2", "A2 is pending"), ("Q2", "Q2 is open, waiting on credit policy owner")):
            with self.subTest(proof):
                code, told, report = self.steps(("ontology", 1, "done", {"proof": ["Q1", proof]}))
                self.assertEqual((code, told[0]), (0, f"STEP ontology 1 done, PROOF IN DOUBT: {why}"))
                self.assertEqual(report["steps"][0]["state"], "in doubt")
        _, (told, *_), report = self.steps(("ontology", 1, "done", {"proof": ["A2", "Q2"]}))
        self.assertEqual((report["steps"][0]["state"], report["steps"][0]["reasons"]),
                         ("in doubt", ["A2 is pending", "Q2 is open, waiting on credit policy owner"]))
        self.assertEqual(told, "STEP ontology 1 done, PROOF IN DOUBT: A2 is pending; Q2 is open, waiting on credit policy owner")
        self.write("sources/policy.md", b"Changed.\n")
        for proof, why in (("policy", "policy is changed"), ("C1", "C1 is stale"), ("Q1", "Q1's evidence changed")):
            with self.subTest(proof):
                self.assertIn(why, self.steps(("ontology", 1, "done", {"proof": [proof]}))[1][0])
        self.write("definitions/release.ttl", b"changed")
        self.assertIn("A1 is stale", self.steps(("ontology", 1, "done", {"proof": ["A1"]}))[1][0])
        (self.dir / "sources/policy.md").unlink()
        self.assertIn("policy is missing", self.steps(("ontology", 1, "done", {"proof": ["policy"]}))[1][0])
        for name, data in self.FILES.items():
            self.write(name, data)
        for result in ("fail", "blocked"):
            self.record["check"][0]["result"] = result
            self.assertIn(f"C1 is {result}", self.steps(("ontology", 1, "done", {"proof": ["C1"]}))[1][0])

    def test_the_known_steps_are_those_of_each_skill(self):
        for skill, (low, high) in SKILL_STEPS.items():
            with self.subTest(skill):
                body = (HERE.parents[1] / skill / "SKILL.md").read_text(encoding="utf-8")
                section = re.search(r"^## The steps\n(.*?)(?=^## |\Z)", body, re.MULTILINE | re.DOTALL).group(1)
                self.assertEqual([int(n) for n in re.findall(r"^(\d+)\. ", section, re.MULTILINE)], list(range(low, high + 1)))
        # A skill whose steps stand in one list under "The steps" is known, so a new one or a lost one fails here.
        one_list = {p.parent.name for p in HERE.parents[1].glob("*/SKILL.md")
                    if re.search(r"^## The steps\n", p.read_text(encoding="utf-8"), re.MULTILINE)}
        self.assertEqual(set(SKILL_STEPS), one_list)
        template = (HERE.parent / "templates" / "project.toml").read_text(encoding="utf-8")
        self.assertIn("steps to record: " + ", ".join(SKILL_STEPS) + ".", " ".join(template.replace("\n# ", " ").split()))

    def test_the_template_is_a_valid_record(self):
        empty = self.root / "empty"
        empty.mkdir()
        shutil.copy(HERE.parent / "templates" / "project.toml", empty / "project.toml")
        code, out, report = self.resume(directory=empty)
        self.assertEqual(code, 1, out)   # it names files this folder does not hold
        self.assertEqual({a["state"] for a in report["artifacts"] if a["role"] != "memory"}, {"missing"})
        self.assertIn("policies is missing", report["steps"][0]["reasons"])

    def test_the_console_report_is_the_same_whichever_way_the_record_is_named(self):
        outputs = [subprocess.run([sys.executable, str(HERE / "resume.py"), name], cwd=self.dir,
                                  capture_output=True, text=True, encoding="utf-8").stdout
                   for name in ("project.toml", str(self.dir / "project.toml"))]
        self.assertEqual(outputs[0], outputs[1])
        self.assertNotIn(str(self.root), outputs[1])

    def test_the_console_report_is_the_same_bytes_whatever_the_console_encoding(self):
        self.record["next"]["action"] = "Évaluer 漢字"
        self.save()
        outputs = []
        for encoding in ("utf-8", "ascii", "latin-1"):
            run_ = subprocess.run([sys.executable, str(HERE / "resume.py"), str(self.dir / "project.toml")],
                                  env={**os.environ, "PYTHONIOENCODING": encoding}, capture_output=True)
            self.assertEqual(run_.returncode, 0, run_.stderr)
            outputs.append(run_.stdout)
        self.assertEqual(len(set(outputs)), 1)
        self.assertIn("NEXT ready: Évaluer 漢字", outputs[0].decode("utf-8"))

    def test_the_report_is_the_same_whatever_the_locale_encodes_file_names_as(self):
        (self.dir / "sources" / "policy.md").rename(self.dir / "sources" / "café.md")
        self.record["artifact"][0]["path"] = "sources/café.md"
        self.save()
        outputs = []
        for env in ({"LC_ALL": "C.UTF-8"}, {"LC_ALL": "C", "PYTHONUTF8": "0", "PYTHONCOERCECLOCALE": "0"}):
            run_ = subprocess.run([sys.executable, str(HERE / "resume.py"), str(self.dir / "project.toml")],
                                  env={**os.environ, **env}, capture_output=True)
            outputs.append((run_.returncode, run_.stdout))
        self.assertEqual(outputs[0], outputs[1])
        self.assertEqual(outputs[0][0], 0, outputs[0][1])
        self.assertIn("sources/café.md unchanged", outputs[0][1].decode("utf-8"))

    def test_quoted_values_print_the_same_on_every_python_version(self):
        self.record["approval"][0]["use"] = "loan review \u1c89"   # a letter older Pythons call unprintable
        self.save()
        code, out = run([str(self.dir / "project.toml")])
        self.assertIn('APPROVAL A1 release for "loan review \u1c89" granted', out)

    def test_resume_writes_no_bytecode_beside_its_scripts(self):
        copy = self.root / "scripts"
        copy.mkdir()
        for name in ("resume.py", "project_state.py", "portable.py"):
            shutil.copy(HERE / name, copy / name)
        env = {k: v for k, v in os.environ.items() if k != "PYTHONDONTWRITEBYTECODE"}
        subprocess.run([sys.executable, str(copy / "resume.py"), str(self.dir / "project.toml")], env=env,
                       capture_output=True, check=True)
        self.assertFalse((copy / "__pycache__").exists())

    @unittest.skipIf(os.name == "nt", "Windows has no such limit")
    def test_a_deep_folder_needs_few_open_files(self):
        path = "/".join(["d"] * 200) + "/policy.md"
        self.write(path, b"deep\n")
        self.record["artifact"][0] |= {"path": path, "sha256": hashlib.sha256(b"deep\n").hexdigest()}
        self.save()
        few = "import resource, runpy, sys; resource.setrlimit(resource.RLIMIT_NOFILE, (40, 40)); sys.argv = sys.argv[1:]; " \
              "sys.path.insert(0, sys.argv.pop()); runpy.run_path(sys.argv[0], run_name='__main__')"
        r = subprocess.run([sys.executable, "-c", few, str(HERE / "resume.py"), str(self.dir / "project.toml"), str(HERE)],
                           capture_output=True, text=True, encoding="utf-8")
        self.assertIn(f"{path} unchanged", r.stdout, r.stderr[-300:])

    def test_resume_changes_no_file(self):
        before = {p: p.read_bytes() for p in self.dir.rglob("*") if p.is_file()}
        self.write("sources/policy.md", b"changed\n")
        before[self.dir / "sources/policy.md"] = b"changed\n"
        self.resume()
        self.assertEqual({p: p.read_bytes() for p in self.dir.rglob("*") if p.is_file()}, before)


class Memory(ProjectCase):
    def summary(self):
        path = self.root / "summary.json"
        code, out = run([str(self.dir / "project.toml"), "--summary", str(path)])
        self.assertIn(code, (0, 1), out)
        return path

    def test_a_stale_memory_summary_is_reconciled_from_the_records(self):
        old = self.summary()
        self.record["decision"][1] = {"id": "Q2", "status": "accepted", "question": "Do refinanced loans count?",
                                      "answer": "No", "recorded_in": "decisions/q2.md"}
        self.record["next"] = {"action": "Publish the review packet", "needs": ["C2", "A2"]}
        self.save()
        _, _, without = self.resume()
        code, out, report = self.resume("--memory", str(old))
        self.assertEqual(code, 0, out)
        self.assertEqual({k: v for k, v in report.items() if k != "memory"},
                         {k: v for k, v in without.items() if k != "memory"})   # memory changes no result
        memory = report["memory"]
        self.assertEqual({d["field"] for d in memory["differences"]}, {"record_sha256", "next_action",
                                                                       "next_status", "open_decisions"})
        q = next(d for d in memory["differences"] if d["field"] == "open_decisions")
        self.assertEqual((q["memory"], q["records"]), (["Q2"], []))
        self.assertIn('MEMORY STALE open_decisions: memory says ["Q2"], the records give []', out)

    def test_memory_saying_ready_cannot_make_a_blocked_action_ready(self):
        old = self.summary()   # written while the next action was ready
        self.write("sources/policy.md", b"changed\n")
        code, out, report = self.resume("--memory", str(old))
        self.assertEqual((code, report["next"]["status"]), (1, "blocked"))
        self.assertIn("next_status", {d["field"] for d in report["memory"]["differences"]})

    def test_a_record_edited_only_in_a_comment_shows_its_old_and_new_digest(self):
        old = self.summary()
        self.write("project.toml", (self.dir / "project.toml").read_text(encoding="utf-8") + "\n# a comment\n")
        code, out, report = self.resume("--memory", str(old))
        self.assertEqual(code, 0, out)
        (difference,) = report["memory"]["differences"]
        self.assertEqual(difference["field"], "record_sha256")
        self.assertEqual(difference["memory"], json.loads(old.read_text(encoding="utf-8"))["record_sha256"])
        self.assertNotIn("MEMORY agrees", out)

    def test_the_summary_keeps_changed_files_apart_from_stale_results(self):
        record = self.base_record()
        record["artifact"].append({"id": "extra", "role": "evidence", "path": "sources/extra.md",
                                   "sha256": sha(b"old\n")})
        self.write("sources/extra.md", b"new\n")
        self.save(record)
        fields = json.loads(self.summary().read_text(encoding="utf-8"))
        self.assertEqual((fields["changed_files"], fields["stale_results"]), (["extra"], []))

    def test_a_current_memory_summary_agrees(self):
        code, out, report = self.resume("--memory", str(self.summary()))
        self.assertEqual(code, 0, out)
        self.assertEqual(report["memory"], {"differences": []})
        self.assertIn("MEMORY agrees with the records", out)

    def test_a_malformed_memory_summary_is_an_input_error(self):
        good = json.loads(self.summary().read_text(encoding="utf-8"))
        for name, body in (
                ("not JSON", "{"),
                ("a list", "[]"),
                ("a missing field", json.dumps({k: v for k, v in good.items() if k != "stale_results"})),
                ("an extra field", json.dumps({**good, "x": 1})),
                ("a wrong version", json.dumps({**good, "summary": "other/1"})),
                ("a wrong type", json.dumps({**good, "open_decisions": "Q2"})),
                ("a duplicate key", json.dumps(good)[:-1] + ', "stale_results": []}'),
                ("an unknown status", json.dumps({**good, "next_status": "unknown"})),
                ("an id twice", json.dumps({**good, "open_decisions": ["Q2", "Q2"]})),
                ("an invalid id", json.dumps({**good, "unresolved_approvals": [" ", "a/b"]})),
                ("a malformed digest", json.dumps({**good, "record_sha256": "abc"})),
                ("deep nesting", "[" * 100000 + "]" * 100000),
                ("a lone surrogate", json.dumps({**good, "next_action": "__X__"}).replace("__X__", "\\ud800")),
                ("bytes that are not UTF-8", b"\xff\xfe"),
        ):
            with self.subTest(name):
                path = self.root / "bad.json"
                path.write_bytes(body if isinstance(body, bytes) else body.encode())
                self.refused(self.resume("--memory", str(path)), "memory summary")


class Roles(ProjectCase):
    def test_memory_cannot_stand_as_evidence_input_or_approved_definition(self):
        cases = {
            "check input": lambda r: r["check"][0]["inputs"].update(notes="0" * 64),
            "decision evidence": lambda r: r["decision"][0]["evidence"].update(notes="0" * 64),
            "approval subject": lambda r: r["approval"][0].update(subject="notes"),
        }
        for name, change in cases.items():
            with self.subTest(name):
                record = self.base_record()
                change(record)
                self.save(record)
                self.refused(self.resume(), "memory")

    def test_approvals_bind_only_definitions(self):
        for subject in ("policy", "loans"):
            with self.subTest(subject):
                record = self.base_record()
                record["approval"][0]["subject"] = subject
                self.save(record)
                self.refused(self.resume(), "approves only definitions")

    def test_one_file_under_another_name_cannot_hold_a_second_role(self):
        os.link(self.dir / "sources" / "policy.md", self.dir / "sources" / "hard.md")
        record = self.base_record()
        record["artifact"].append({"id": "candidate", "role": "definitions", "path": "sources/hard.md",
                                   "sha256": self.sha["sources/policy.md"]})
        self.save(record)
        self.refused(self.resume(), "a file holds one role")

    def test_one_file_cannot_hold_two_roles(self):
        record = self.base_record()
        record["artifact"].append({"id": "policy-again", "role": "instances", "path": "sources/policy.md",
                                   "sha256": self.sha["sources/policy.md"]})
        self.save(record)
        self.refused(self.resume(), "artifact policy")

    def test_the_memory_summary_cannot_stand_as_evidence(self):
        memory = self.dir / "memory.json"
        self.assertEqual(run([str(self.dir / "project.toml"), "--summary", str(memory)])[0], 0)
        os.link(memory, self.root / "memory-link.json")
        record = self.base_record()
        record["artifact"].append({"id": "memfile", "role": "evidence", "path": "memory.json",
                                   "sha256": sha(memory.read_bytes())})
        record["check"][0]["inputs"]["memfile"] = sha(memory.read_bytes())
        self.save(record)
        for given in (memory, self.root / "memory-link.json"):
            with self.subTest(given.name):
                self.refused(self.resume("--memory", str(given)), "cannot stand as evidence")
        with self.subTest("without --memory"):
            self.refused(self.resume(), "cannot stand as evidence")
        with self.subTest("a summary over 1 MiB"):
            record = self.base_record()
            record["next"]["action"] = "x" * 1_100_000
            self.save(record)
            big = self.dir / "big.json"
            self.assertEqual(run([str(self.dir / "project.toml"), "--summary", str(big)])[0], 0)
            self.assertGreater(big.stat().st_size, 1 << 20)
            record = self.base_record()
            record["artifact"].append({"id": "derived", "role": "evidence", "path": "big.json",
                                       "sha256": sha(big.read_bytes())})
            record["decision"][0]["evidence"] = {"derived": sha(big.read_bytes())}
            self.save(record)
            self.refused(self.resume(), "cannot stand as evidence")
        with self.subTest("a summary re-serialized with its contract last"):
            small = self.dir / "small.json"
            data = json.loads(memory.read_text(encoding="utf-8"))
            small.write_text(json.dumps(dict(sorted(data.items(), key=lambda kv: kv[0] == "summary"))), encoding="utf-8", newline="\n")
            record = self.base_record()
            record["artifact"].append({"id": "copied", "role": "evidence", "path": "small.json",
                                       "sha256": sha(small.read_bytes())})
            self.save(record)
            self.refused(self.resume(), "cannot stand as evidence")
        with self.subTest("a summary re-serialized behind a byte order mark"):
            marked = self.dir / "marked.json"
            data = json.loads(memory.read_text(encoding="utf-8"))
            marked.write_bytes(b"\xef\xbb\xbf" + json.dumps(data, sort_keys=True).encode())
            record = self.base_record()
            record["artifact"].append({"id": "marked", "role": "evidence", "path": "marked.json",
                                       "sha256": sha(marked.read_bytes())})
            record["decision"][0]["evidence"] = {"marked": sha(marked.read_bytes())}
            self.save(record)
            self.refused(self.resume(), "cannot stand as evidence")
        with self.subTest("a report"):
            report = self.root / "old-report.json"
            self.assertEqual(run([str(self.dir / "project.toml"), "--report", str(report)])[0], 2)  # memfile
            record = self.base_record()
            self.save(record)
            self.assertEqual(run([str(self.dir / "project.toml"), "--report", str(report)])[0], 0)
            shutil.copy(report, self.dir / "old-report.json")
            record["artifact"].append({"id": "oldreport", "role": "evidence", "path": "old-report.json",
                                       "sha256": sha(report.read_bytes())})
            self.save(record)
            self.refused(self.resume(), "cannot stand as evidence")


class InvalidRecords(ProjectCase):
    def test_malformed_records_are_refused_cleanly(self):
        def artifact(i, **changes):
            return lambda r: r["artifact"][i].update(changes)

        def step(**changes):
            return {"skill": "ontology", "number": 1, "status": "open", **changes}

        def drop(section, i, key):
            return lambda r: r[section][i].pop(key)

        cases = [
            ("wrong version", "ontology-project/1", lambda r: r.update(project="ontology-project/2")),
            ("unknown key", "unknown", lambda r: r.update(colour="red")),
            ("unknown artifact key", "unknown", artifact(0, colour="red")),
            ("no artifacts", "artifact", lambda r: r.update(artifact=[])),
            ("no next", "next", lambda r: r.pop("next")),
            ("unknown role", "role", artifact(0, role="draft")),
            ("bad digest", "sha256", artifact(0, sha256="abc")),
            ("absolute path", "relative", artifact(0, path="/etc/hosts")),
            ("escaping path", "relative", artifact(0, path="../outside.md")),
            ("backslash path", "relative", artifact(0, path="sources\\policy.md")),
            ("directory path", "not a file", artifact(0, path="sources")),
            ("memory with a path", "memory", artifact(3, path="notes.md")),
            ("memory without a locator", "locator", drop("artifact", 3, "locator")),
            ("file without a digest", "sha256", drop("artifact", 0, "sha256")),
            ("duplicate id", "twice", artifact(1, id="policy")),
            ("bad id", "id", artifact(0, id="has space")),
            ("granted without a digest", "sha256", drop("approval", 0, "sha256")),
            ("granted without who", "who", drop("approval", 0, "who")),
            ("pending with who", "who", lambda r: r["approval"][1].update(who="x")),
            ("unknown approval status", "status", lambda r: r["approval"][0].update(status="maybe")),
            ("two granted for one use", "twice",
             lambda r: r["approval"].append({**r["approval"][0], "id": "A3"})),
            ("accepted without an answer", "answer", drop("decision", 0, "answer")),
            ("open with an answer", "answer", lambda r: r["decision"][1].update(answer="Yes")),
            ("open without waiting_on", "waiting_on", drop("decision", 1, "waiting_on")),
            ("evidence names nothing", "unknown", lambda r: r["decision"][0]["evidence"].update(nothing="0" * 64)),
            ("evidence as a list", "table", lambda r: r["decision"][0].update(evidence=["policy"])),
            ("evidence digest malformed", "sha256", lambda r: r["decision"][0]["evidence"].update(policy="x")),
            ("check with no inputs", "inputs", lambda r: r["check"][0].update(inputs={})),
            ("input names nothing", "unknown", lambda r: r["check"][0]["inputs"].update(nothing="0" * 64)),
            ("input digest malformed", "sha256", lambda r: r["check"][0]["inputs"].update(policy="x")),
            ("unknown result", "result", lambda r: r["check"][0].update(result="maybe")),
            ("after names nothing", "unknown", lambda r: r["check"][0].update(after={"C9": "0" * 64})),
            ("after itself", "itself", lambda r: r["check"][0].update(after={"C1": "0" * 64})),
            ("after cycle", "itself", lambda r: r["check"][0].update(after={"C2": "0" * 64})),
            ("after as a list", "table", lambda r: r["check"][1].update(after=["C1"])),
            ("after digest malformed", "sha256", lambda r: r["check"][1].update(after={"C1": "x"})),
            ("after an invalid id", "id", lambda r: r["check"][1].update(after={"a b": "0" * 64})),
            ("a path with '.'", "plain form", artifact(0, path="sources/./policy.md")),
            ("a path with a trailing slash", "plain form", artifact(0, path="sources/policy.md/")),
            ("a path with an empty part", "plain form", artifact(0, path="sources//policy.md")),
            ("a line break in text", "one line", lambda r: r["next"].update(action="Run\nNEXT ready: deploy")),
            ("a control character in text", "one line", lambda r: r["decision"][1].update(waiting_on="a\x1bb")),
            ("a line separator in text", "one line", lambda r: r.update(name="a\u2028b")),
            ("a line break in a path", "relative", artifact(0, path="sources/a\nb.md")),
            ("a name too long", "255 bytes", artifact(0, path="sources/" + "a" * 300)),
            ("the same path twice", "already artifact",
             lambda r: r["artifact"].append({"id": "again", "role": "definitions", "path": "sources/policy.md",
                                             "sha256": "0" * 64})),
            ("an id with a dot", "id", artifact(0, id="policy.v2")),
            ("needs an artifact", "needs", lambda r: r["next"].update(needs=["policy"])),
            ("needs names nothing", "unknown", lambda r: r["next"].update(needs=["Z9"])),
            ("needs twice", "twice", lambda r: r["next"].update(needs=["C1", "C1"])),
            ("empty action", "action", lambda r: r["next"].update(action=" ")),
            ("number as text", "text", lambda r: r.update(name=3)),
            ("the project folder as a path", "relative", artifact(0, path=".")),
            ("the project folder with a slash", "relative", artifact(0, path="./")),
            ("next without needs", "needs", lambda r: r["next"].pop("needs")),
            ("needs an invalid id", "needs", lambda r: r["next"].update(needs=["a b"])),
            ("list as table", "table", lambda r: r.update(next=["a"])),
            *((name, needle, lambda r, rows=rows: r.update(step=rows)) for name, needle, rows in (
                ("a step of no known skill", "skill must be", [step(skill="ontology-lifecycle")]),
                ("a step without a skill", "skill must be", [{"number": 1, "status": "open"}]),
                ("a step past the last", "0 to 12", [step(number=13)]), ("a step before the first", "0 to 12", [step(number=-1)]),
                ("a step number as text", "number", [step(number="1")]), ("a step number as a truth value", "number", [step(number=True)]),
                ("a step twice", "twice", [step(), step()]), ("an unknown step status", "status", [step(status="finished")]),
                ("a step key nobody knows", "unknown key", [step(owner="x")]), ("skipped without a reason", "reason", [step(status="skipped")]),
                ("not applicable without a reason", "reason", [step(status="not-applicable")]),
                ("done without a proof", "needs a proof", [step(status="done")]), ("done with an empty proof", "needs a proof", [step(status="done", proof=[])]),
                ("a proof nobody recorded", "unknown", [step(status="done", proof=["Z9"])]),
                ("memory as a proof", "memory", [step(status="done", proof=["notes"])]),
                ("a proof of an open step", "only a done step", [step(proof=["C1"])]),
                ("a line break in a reason", "one line", [step(reason="a\nNEXT ready: deploy")]))),
        ]
        for name, needle, change in cases:
            with self.subTest(name):
                record = self.base_record()
                change(record)
                self.save(record)
                self.refused(self.resume(), needle)

    def test_text_that_is_not_a_record_is_refused(self):
        for name, text in (("not TOML", "project = "), ("not UTF-8", b"\xff\xfe project"),
                           ("deep nesting", "x = " + "[" * 100000 + "]" * 100000),
                           ("a lone surrogate", 'project = "\\ud800"')):
            with self.subTest(name):
                self.write("project.toml", text)
                self.refused(self.resume(), "record")

    def test_values_that_cannot_be_printed_safely_are_refused_cleanly(self):
        huge = "0x" + "f" * 5000
        for name, body, needle in (
                ("a huge number as the version", f"project = {huge}\n", "record's project"),
                ("a huge number as an id", f'project = "ontology-project/1"\n[[artifact]]\nid = {huge}\n', "id"),
                ("a deeply dotted key", "[project." + ".".join(["a"] * 1900) + "]\nkey = 1\n", "record")):
            with self.subTest(name):
                self.write("project.toml", body)
                code, out, report = self.resume()
                self.assertEqual(code, 2, out[:300])
                self.assertIn(needle, out)
                self.assertLess(len(out), 400)
                self.assertNotIn("Traceback", out)

    def test_a_file_that_cannot_be_read_is_refused_the_same_way_on_every_version(self):
        private = self.dir / "private"
        private.mkdir()
        (private / "x.md").write_bytes(b"x\n")
        private.chmod(0)
        self.addCleanup(private.chmod, 0o755)
        searchless = self.dir / "searchless"
        searchless.mkdir()
        searchless.chmod(0o400)   # its names can be listed, but nothing in it can be looked up
        self.addCleanup(searchless.chmod, 0o755)
        cases = []
        if hasattr(os, "geteuid") and os.geteuid() != 0:   # root, and Windows, read a folder whatever its mode
            cases += [("a file in a folder that cannot be read", "private/x.md"),
                      ("a missing file in a folder that cannot be searched", "searchless/x.md")]
        for name, path in cases:
            with self.subTest(name):
                record = self.base_record()
                record["artifact"][0]["path"] = path
                self.save(record)
                self.refused(self.resume(), "artifact policy")

    @unittest.skipUnless(hasattr(os, "mkfifo"), "Windows has no named pipe among its files")
    def test_a_named_pipe_is_refused_rather_than_waited_on(self):
        fifo = self.root / "fifo"
        os.mkfifo(fifo)
        for argv in ([str(fifo)], [str(self.dir / "project.toml"), "--memory", str(fifo)]):
            with self.subTest(argv[-1]):
                run_ = subprocess.run([sys.executable, str(HERE / "resume.py"), *argv], capture_output=True,
                                      text=True, timeout=20, encoding="utf-8")
                self.assertEqual(run_.returncode, 2, run_.stderr)
                self.assertIn("not a regular file", run_.stderr)

    def test_an_empty_argument_is_refused(self):
        for flag in ("--memory", "--report", "--summary"):
            with self.subTest(flag):
                code, out = run([str(self.dir / "project.toml"), flag, ""])
                self.assertEqual(code, 2, out)

    def test_a_link_anywhere_on_an_artifact_path_is_refused(self):
        outside = self.root / "outside.md"
        outside.write_bytes(b"x\n")
        (self.dir / "folder-link").symlink_to("sources")
        cases = [("an absolute target", "sources/link.md", str(outside)),
                 ("a target that climbs out", "sources/link.md", "../../outside.md"),
                 ("a target inside the project", "sources/link.md", "policy.md"),
                 ("a missing target", "sources/link.md", "gone.md"),
                 ("a link to itself", "sources/link.md", "link.md"),
                 ("a link to a folder", "folder-link/policy.md", None)]
        for name, path, target in cases:
            with self.subTest(name):
                link = self.dir / "sources" / "link.md"
                link.unlink(missing_ok=True)
                if target is not None:
                    link.symlink_to(target)
                record = self.base_record()
                record["artifact"][0]["path"] = path
                self.save(record)
                self.refused(self.resume(), "goes through a link")
    def test_the_report_cannot_overwrite_an_input(self):
        before = (self.dir / "project.toml").read_bytes()
        for target in ("project.toml", "sources/policy.md"):
            with self.subTest(target):
                code, out = run([str(self.dir / "project.toml"), "--report", str(self.dir / target)])
                self.assertEqual(code, 2, out)
                self.assertIn("would overwrite", out)
        memory = self.root / "summary.json"
        run([str(self.dir / "project.toml"), "--summary", str(memory)])
        code, out = run([str(self.dir / "project.toml"), "--memory", str(memory), "--report", str(memory)])
        self.assertEqual(code, 2, out)
        os.link(self.dir / "sources" / "policy.md", self.root / "hard.json")
        code, out = run([str(self.dir / "project.toml"), "--report", str(self.root / "hard.json")])
        self.assertEqual(code, 2, out)
        if (self.dir / "PROJECT.TOML").exists():   # a folder whose names ignore case
            code, out = run([str(self.dir / "project.toml"), "--report", str(self.dir / "PROJECT.TOML")])
            self.assertEqual(code, 2, out)
        self.assertEqual((self.dir / "project.toml").read_bytes(), before)

    def test_a_refused_output_leaves_no_other_output_behind(self):
        report = self.root / "report.json"
        for summary_path in (self.dir / "project.toml", report):   # case pairs: the filesystem-aware test
            with self.subTest(summary_path.name):
                code, out = run([str(self.dir / "project.toml"), "--report", str(report),
                                 "--summary", str(summary_path)])
                self.assertEqual(code, 2, out)
                self.assertFalse(report.exists())

    def test_an_output_path_through_a_missing_folder_cannot_reach_an_input(self):
        before = (self.dir / "project.toml").read_bytes()
        code, out = run([str(self.dir / "project.toml"), "--report", str(self.dir / "absent" / ".." / "project.toml")])
        self.assertEqual(code, 2, out)
        self.assertEqual((self.dir / "project.toml").read_bytes(), before)

    def test_an_output_cannot_create_a_missing_input(self):
        self.record["artifact"][0]["path"] = "sources/gone.md"
        self.save()
        missing = self.dir / "sources" / "gone.md"
        code, out = run([str(self.dir / "project.toml"), "--report", str(missing)])
        self.assertEqual(code, 2, out)
        self.assertFalse(missing.exists())
        # another spelling is another name: written, and the artifact still reads as missing on every host
        code, out = run([str(self.dir / "project.toml"), "--report", str(self.dir / "sources" / "GONE.md")])
        self.assertEqual(code, 1, out)
        code, out, report = self.resume()
        self.assertEqual(self.item(report, "artifacts", "policy")["state"], "missing")

    def test_two_output_names_the_folder_treats_as_one_file_never_overwrite_each_other(self):
        pairs = [("caf\u00e9", "cafe\u0301"), ("\u1c89", "\u1c8a"), ("report", "REPORT")]
        for first, second in pairs:
            with self.subTest(first):
                probe = self.root / f"probe-{first}"
                probe.write_text("x", encoding="utf-8", newline="\n")
                one_file = (self.root / f"probe-{second}").exists()
                probe.unlink()
                a, b = self.root / f"{first}.json", self.root / f"{second}.json"
                code, out = run([str(self.dir / "project.toml"), "--report", str(a), "--summary", str(b)])
                if one_file:   # the folder treats the names as one file: refused, nothing written
                    self.assertEqual(code, 2, out)
                    self.assertFalse(a.exists())
                else:
                    self.assertEqual(code, 0, out)
                    self.assertEqual(json.loads(a.read_text(encoding="utf-8"))["report"], "ontology-project-resume/1")
                    self.assertEqual(json.loads(b.read_text(encoding="utf-8"))["summary"], "ontology-project-summary/1")
                    a.unlink()
                    b.unlink()

    def test_an_output_path_keeps_its_meaning_as_the_operating_system_reads_it(self):
        existing = self.root / "existing.json"
        existing.write_text("keep\n", encoding="utf-8", newline="\n")
        code, out = run([str(self.dir / "project.toml"), "--report", str(existing) + "/"])
        self.assertEqual(code, 2, out)
        self.assertEqual(existing.read_text(encoding="utf-8"), "keep\n")
        (self.root / "b" / "child").mkdir(parents=True)
        (self.root / "a").mkdir()
        (self.root / "a" / "link").symlink_to("../b/child")
        (self.root / "a").chmod(0o500)
        self.addCleanup((self.root / "a").chmod, 0o755)
        code, out = run([str(self.dir / "project.toml"), "--report", str(self.root / "a" / "link" / ".." / "r.json")])
        self.assertEqual(code, 0, out)
        # '..' after the link, as the system reads it: Windows takes it away together with the name before it
        self.assertTrue((self.root / ("a" if sys.platform == "win32" else "b") / "r.json").exists())

    def test_an_output_folder_changed_after_the_check_cannot_redirect_the_write(self):
        safe = self.root / "safe"
        safe.mkdir()
        alias = self.root / "out"
        alias.symlink_to(safe)
        before = (self.dir / "sources" / "policy.md").read_bytes()
        real = resume.write_outputs

        def redirect(outputs, files):
            alias.unlink()
            alias.symlink_to(self.dir / "sources")
            return real(outputs, files)

        with mock.patch.object(resume, "write_outputs", redirect):
            code, out = run([str(self.dir / "project.toml"), "--report", str(alias / "policy.md")])
        self.assertEqual(code, 0, out)
        self.assertEqual((self.dir / "sources" / "policy.md").read_bytes(), before)
        self.assertEqual(json.loads((safe / "policy.md").read_text(encoding="utf-8"))["report"], "ontology-project-resume/1")

    def test_a_write_that_fails_part_way_leaves_every_output_as_it_was(self):
        report, summary_path = self.root / "report.json", self.root / "summary.json"
        summary_path.write_text("old summary\n", encoding="utf-8", newline="\n")
        real_link, installs = os.link, []

        def failing_second_install(source, target, **kwargs):
            if Path(source).name.startswith(".resume-") and not str(source).endswith(".old"):
                installs.append(target)
                if len(installs) == 2:
                    raise PermissionError(1, "Operation not permitted", str(target))
            return real_link(source, target, **kwargs)

        with mock.patch.object(resume.os, "link", failing_second_install):
            code, out = run([str(self.dir / "project.toml"), "--report", str(report), "--summary",
                             str(summary_path)])
        self.assertEqual(code, 2, out)
        self.assertIn("no output was written", out)
        self.assertFalse(report.exists())
        self.assertEqual(summary_path.read_text(encoding="utf-8"), "old summary\n")
        self.assertEqual(sorted(p.name for p in self.root.iterdir()), ["project", "summary.json"])

    def test_a_rollback_that_fails_keeps_the_earlier_content_and_says_where(self):
        report, summary_path = self.root / "report.json", self.root / "summary.json"
        report.write_text("old report\n", encoding="utf-8", newline="\n")
        summary_path.write_text("old summary\n", encoding="utf-8", newline="\n")
        real_link, calls = os.link, []

        def only_the_first_link(source, target, **kwargs):
            calls.append(target)
            if len(calls) >= 2:
                raise PermissionError(1, "Operation not permitted", str(target))
            return real_link(source, target, **kwargs)

        with mock.patch.object(resume.os, "link", only_the_first_link):
            code, out = run([str(self.dir / "project.toml"), "--report", str(report), "--summary",
                             str(summary_path)])
        self.assertEqual(code, 2, out)
        self.assertIn("could not undo every output", out)
        kept = {Path(part.split()[0].rstrip(";,")).read_text(encoding="utf-8")
                for part in out.split("is kept in ")[1:]}
        self.assertEqual(kept, {"old report\n", "old summary\n"})   # nothing lost: each named where it is

    def stopped_write(self, during_undo):
        """Write a report and a summary over earlier ones, fail the second install, and run during_undo's
        patch while the write is undone. Returns the exit code and the console."""
        report, summary_path = self.root / "report.json", self.root / "summary.json"
        report.write_text("old report\n", encoding="utf-8", newline="\n")
        summary_path.write_text("old summary\n", encoding="utf-8", newline="\n")
        real_link, failed = os.link, []

        def failing_second_install(source, target, **kwargs):
            if Path(source).name.startswith(".resume-") and not str(source).endswith(".old") and Path(target).name == "summary.json":
                failed.append(target)
                raise PermissionError(1, "Operation not permitted", str(target))
            return real_link(source, target, **kwargs)

        with mock.patch.object(resume.os, "link", failing_second_install), during_undo(failed):
            return run([str(self.dir / "project.toml"), "--report", str(report), "--summary", str(summary_path)])

    def test_an_output_the_undo_cannot_remove_is_named_never_called_unwritten(self):
        real_unlink = os.unlink

        @contextlib.contextmanager
        def unlink_fails(failed):
            def unlink(name, **kwargs):
                if failed and Path(name).name == "report.json":
                    raise PermissionError(1, "Operation not permitted", name)
                return real_unlink(name, **kwargs)
            with mock.patch.object(resume.os, "unlink", unlink):
                yield

        code, out = self.stopped_write(unlink_fails)
        self.assertEqual(code, 2, out)
        self.assertNotIn("no output was written", out)
        self.assertIn("the new", out)
        self.assertIn("report.json is still in place", out)
        kept = [part.split()[0].rstrip(";,") for part in out.split("is kept in ")[1:]]
        self.assertEqual([Path(k).read_text(encoding="utf-8") for k in kept], ["old report\n"])
        self.assertNotIn("\\", kept[0])       # one way to name a file on every system
        self.assertEqual((self.root / "summary.json").read_text(encoding="utf-8"), "old summary\n")

    def test_an_undo_that_cannot_look_at_an_output_keeps_its_earlier_content(self):
        real_kind_at = resume.kind_at

        @contextlib.contextmanager
        def lookups_fail(failed):
            def kind_at(out, name):
                if failed and name == "report.json":
                    raise PermissionError(1, "Permission denied", name)
                return real_kind_at(out, name)
            with mock.patch.object(resume, "kind_at", kind_at):
                yield

        code, out = self.stopped_write(lookups_fail)
        self.assertEqual(code, 2, out)
        self.assertIn("could not undo every output", out)
        kept = [part.split()[0].rstrip(";,") for part in out.split("is kept in ")[1:]]
        self.assertEqual([Path(k).read_text(encoding="utf-8") for k in kept], ["old report\n"])
        self.assertEqual((self.root / "summary.json").read_text(encoding="utf-8"), "old summary\n")

    def test_an_input_moved_onto_an_output_name_is_never_overwritten(self):
        policy = self.dir / "sources" / "policy.md"
        content = policy.read_bytes()
        dest = self.root / "report.json"
        real_link = os.link

        def move_input_first(source, target, **kwargs):
            if Path(target).name == dest.name and policy.exists():
                policy.rename(dest)   # another process moves an input onto the name just before the install
            return real_link(source, target, **kwargs)

        with mock.patch.object(resume.os, "link", move_input_first):
            code, out = run([str(self.dir / "project.toml"), "--report", str(dest)])
        self.assertEqual(code, 2, out)
        self.assertEqual(dest.read_bytes(), content)

    def test_an_input_moved_onto_an_existing_output_is_put_back(self):
        policy = self.dir / "sources" / "policy.md"
        content = policy.read_bytes()
        dest = self.root / "report.json"
        dest.write_text("old report\n", encoding="utf-8", newline="\n")
        real_rename = os.rename

        def move_input_first(source, target, **kwargs):
            if Path(source).name == dest.name and policy.exists():
                policy.replace(dest)   # the input replaces the old output just before it is moved aside
            return real_rename(source, target, **kwargs)

        with mock.patch.object(resume.os, "rename", move_input_first):
            code, out = run([str(self.dir / "project.toml"), "--report", str(dest)])
        self.assertEqual(code, 2, out)
        self.assertIn("is an input", out)
        self.assertEqual(dest.read_bytes(), content)

class Races(ProjectCase):
    """Something else changes the project while resume.py walks it. Nothing swapped in is followed."""

    def test_a_project_folder_replaced_after_the_record_is_read_is_not_followed(self):
        outside = self.root / "outside"
        shutil.copytree(self.dir, outside)
        (outside / "sources" / "policy.md").write_bytes(b"another project\n")
        real = resume.hash_files

        def swap_folder(root_fd, artifacts):
            try:
                self.dir.rename(self.root / "old")
                self.dir.symlink_to(outside)
            except PermissionError:   # Windows refuses it while the folder is held
                if sys.platform != "win32":
                    raise
            return real(root_fd, artifacts)

        with mock.patch.object(resume, "hash_files", swap_folder):
            code, out = run([str(self.dir / "project.toml")])
        self.assertEqual(code, 0, out)   # the record and its files came from the one folder opened first
        self.assertIn("ARTIFACT policy evidence sources/policy.md unchanged", out)

    def test_a_file_replaced_by_a_link_before_it_is_opened_is_refused(self):
        outside = self.root / "outside.md"
        outside.write_bytes((self.dir / "sources" / "policy.md").read_bytes())
        policy, real_open = self.dir / "sources" / "policy.md", resume.Folder.open

        def swap_first(folder, name, *args, **kwargs):
            if name == "policy.md" and policy.is_file() and not policy.is_symlink():
                policy.unlink()
                policy.symlink_to(outside)
            return real_open(folder, name, *args, **kwargs)

        with mock.patch.object(resume.Folder, "open", swap_first):
            self.refused(self.resume(), "artifact policy")

    def test_a_folder_replaced_by_a_link_after_it_is_listed_is_refused(self):
        moved = self.root / "moved-sources"
        sources, real_listdir = self.dir / "sources", os.listdir

        def swap_after_listing(path="."):
            names = real_listdir(path)
            if "sources" in names and not sources.is_symlink():
                sources.rename(moved)
                sources.symlink_to(moved)
            return names

        with mock.patch.object(resume.os, "listdir", swap_after_listing):
            self.refused(self.resume(), "artifact policy")

    def test_a_folder_replaced_by_a_link_just_before_it_is_opened_is_refused(self):
        moved = self.root / "moved-sources"
        sources, real_init = self.dir / "sources", resume.Folder.__init__

        def swap_first(folder, path, **kwargs):
            if path == "sources" and not sources.is_symlink():
                sources.rename(moved)
                sources.symlink_to(moved)
            return real_init(folder, path, **kwargs)

        with mock.patch.object(resume.Folder, "__init__", swap_first):
            self.refused(self.resume(), "artifact policy")

class Provenance(ProjectCase):
    def test_rerunning_an_upstream_check_leaves_the_checks_after_it_stale_until_they_run_again(self):
        new = b"Loans over 10 need two signatures and a review.\n"
        self.write("sources/policy.md", new)
        self.record["artifact"][0]["sha256"] = sha(new)
        self.record["check"][0]["inputs"]["policy"] = sha(new)   # C1 ran again; C2 has not
        self.save()
        code, out, report = self.resume()
        self.assertEqual(code, 1, out)
        c1, c2 = (self.item(report, "checks", c) for c in ("C1", "C2"))
        self.assertEqual((c1["state"], c2["state"]), ("current", "stale"))
        self.assertIn(f"which is now run {c1['run'][:12]}", c2["reasons"][0])
        self.assertIn("C2 is stale", report["next"]["reasons"])
        self.ran_in_order(self.record["check"])   # C2 ran again, after the new run of C1
        self.save()
        code, out, report = self.resume()
        self.assertEqual({c["id"]: c["state"] for c in report["checks"]}, {"C1": "current", "C2": "current"})

    def test_a_decision_stays_flagged_until_its_decider_records_the_evidence_it_now_rests_on(self):
        new = b"Loans over 10 need two signatures and a review.\n"
        self.write("sources/policy.md", new)
        self.record["artifact"][0]["sha256"] = sha(new)
        self.record["check"][0]["inputs"]["policy"] = sha(new)
        self.ran_in_order(self.record["check"])
        self.save()
        code, out, report = self.resume()
        self.assertEqual(code, 1, out)   # every file and check is current; the decision still needs review
        self.assertEqual((report["changed_files"], report["stale_results"]), ([], []))
        self.assertEqual(self.item(report, "decisions", "Q1")["evidence_changed"], ["policy"])
        self.assertEqual(report["decisions_to_review"], ["Q1"])
        self.assertEqual(report["next"]["status"], "blocked")
        self.record["decision"][0]["evidence"]["policy"] = sha(new)   # the decider reviewed it
        self.save()
        code, out, report = self.resume()
        self.assertEqual((code, report["next"]["status"]), (0, "ready"), out)

    def test_an_identical_rerun_keeps_the_checks_after_it_current_and_a_new_result_does_not(self):
        self.ran_in_order(self.record["check"])   # C1 ran again: same inputs, same result, same run
        self.save()
        self.assertEqual(self.resume()[0], 0)
        self.record["check"][0]["result"] = "fail"   # C1 ran again and failed
        self.save()
        code, out, report = self.resume()
        self.assertEqual(code, 1, out)
        self.assertEqual(self.item(report, "checks", "C2")["state"], "stale")

    def test_a_name_that_matches_only_in_another_case_or_unicode_form_reads_as_missing(self):
        self.write("sources/caf\u00e9.md", b"x\n")
        cases = [("another case", "sources/Policy.md", "policy.md"),
                 ("another Unicode form", "sources/cafe\u0301.md", "caf\u00e9.md")]
        for name, path, real in cases:
            with self.subTest(name):
                record = self.base_record()
                record["artifact"][0].update(path=path, sha256=sha((self.dir / "sources" / real).read_bytes()))
                self.save(record)
                code, out, report = self.resume()
                self.assertEqual(code, 1, out)
                self.assertEqual(self.item(report, "artifacts", "policy")["state"], "missing")

    def test_a_misspelled_name_is_missing_before_any_link_in_it_is_followed(self):
        (self.dir / "sources" / "escape").symlink_to(self.root)
        self.record["artifact"][0]["path"] = "sources/ESCAPE/not-there"
        self.save()
        code, out, report = self.resume()
        self.assertEqual(code, 1, out)
        self.assertEqual(self.item(report, "artifacts", "policy")["state"], "missing")

    def test_a_misspelled_link_cannot_collide_with_another_artifact(self):
        (self.dir / "sources" / "alias").symlink_to("../definitions/release.ttl")
        self.record["artifact"][0]["path"] = "sources/ALIAS"
        self.save()
        code, out, report = self.resume()
        self.assertEqual(code, 1, out)
        self.assertEqual(self.item(report, "artifacts", "policy")["state"], "missing")

    def test_a_misspelled_link_does_not_guard_its_target_as_an_input(self):
        (self.dir / "sources" / "alias").symlink_to("fresh.json")
        self.record["artifact"][0]["path"] = "sources/ALIAS"
        self.save()
        output = self.dir / "sources" / "fresh.json"
        code, out = run([str(self.dir / "project.toml"), "--report", str(output)])
        self.assertEqual(code, 1, out)   # the same on every host: the artifact is missing, the output is written
        self.assertTrue(output.exists())

    def test_the_report_is_the_same_whichever_name_reaches_the_record(self):
        (self.dir / "alias.toml").symlink_to("project.toml")
        names = [self.dir / "project.toml", self.dir / "alias.toml"]
        if (self.root / "PROJECT").exists():   # a folder whose names ignore case
            names.append(self.root / "PROJECT" / "project.toml")
        outputs = []
        for name in names:
            code, out = run([str(name)])
            self.assertEqual(code, 0, out)
            outputs.append(out)
        self.assertEqual(len(set(outputs)), 1)


class Invalidation(unittest.TestCase):
    """stale_checks against its definition: a check is stale when it is directly stale or runs after one."""

    def reference(self, direct, after):
        stale = set()
        changed = True
        while changed:
            changed = False
            for c in direct:
                if c not in stale and (direct[c] or any(u in stale for u in after[c])):
                    stale.add(c)
                    changed = True
        return stale

    def test_every_graph_of_four_checks(self):
        names = ["c0", "c1", "c2", "c3"]
        edges = [(i, j) for i in range(4) for j in range(i)]   # after only an earlier check: no cycle
        count = 0
        for flags in itertools.product([False, True], repeat=4):
            for chosen in itertools.product([False, True], repeat=len(edges)):
                after = {n: [] for n in names}
                for (i, j), on in zip(edges, chosen):
                    if on:
                        after[names[i]].append(names[j])
                direct = {n: (["changed"] if f else []) for n, f in zip(names, flags)}
                self.assertEqual(set(stale_checks(direct, after)), self.reference(direct, after))
                count += 1
        self.assertEqual(count, 1024)

    def test_the_result_does_not_depend_on_listing_order(self):
        rng = random.Random(4)
        for _ in range(300):
            n = rng.randint(1, 9)
            names = [f"c{i}" for i in range(n)]
            after = {c: [names[j] for j in range(i) if rng.random() < 0.3] for i, c in enumerate(names)}
            direct = {c: (["changed"] if rng.random() < 0.2 else []) for c in names}
            shuffled = names[:]
            rng.shuffle(shuffled)
            reordered = {c: list(reversed(after[c])) for c in shuffled}
            self.assertEqual(stale_checks(direct, after), stale_checks({c: direct[c] for c in shuffled}, reordered))

    def test_a_long_chain_does_not_hit_the_recursion_limit(self):
        n = 5000
        after = {f"c{i}": ([f"c{i - 1}"] if i else []) for i in range(n)}
        direct = {c: [] for c in after}
        direct["c0"] = ["changed"]
        self.assertEqual(len(stale_checks(direct, after)), n)


def stale_up_to_three(d0: bool, d1: bool, d2: bool, e10: bool, e20: bool, e21: bool) -> int:
    """Bounded symbolic check of stale_checks: three checks, every set of directly stale checks and every
    'after' edge to an earlier check. Bit i of the result is set when check i is stale. The unit test
    test_every_graph_of_four_checks covers 1,024 cases by enumeration: every set of directly stale checks on
    each of the 64 graphs of four checks whose 'after' edges point to an earlier check.

    post: bool(__return__ & 1) == d0
    post: bool(__return__ & 2) == (d1 or (e10 and d0))
    post: bool(__return__ & 4) == (d2 or (e20 and bool(__return__ & 1)) or (e21 and bool(__return__ & 2)))
    """
    after = {"c0": [], "c1": ["c0"] if e10 else [], "c2": [c for c, e in (("c0", e20), ("c1", e21)) if e]}
    direct = {c: (["changed"] if d else []) for c, d in zip(("c0", "c1", "c2"), (d0, d1, d2))}
    stale = stale_checks(direct, after)
    return sum(1 << i for i, c in enumerate(("c0", "c1", "c2")) if c in stale)


if __name__ == "__main__":
    unittest.main()
