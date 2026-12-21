"""Tests for resume.py: recover a project's baseline, next action and open decisions from its portable record.

Run from this folder: uv run --no-project python -m unittest -q test_resume
"""
import contextlib
import hashlib
import io
import itertools
import json
import os
from pathlib import Path
import random
import shutil
import subprocess
import sys
import tempfile
import unittest

import resume
from project_state import stale_checks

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
    for section in ("artifact", "decision", "approval", "check"):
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
                 "answer": "Yes", "recorded_in": "decisions/q1.md", "evidence": ["policy"]},
                {"id": "Q2", "status": "open", "question": "Do refinanced loans count as new loans?",
                 "waiting_on": "credit policy owner"},
            ],
            "approval": [
                {"id": "A1", "subject": "release", "use": "loan review", "status": "granted",
                 "sha256": s["definitions/release.ttl"], "who": "domain owner",
                 "recorded_in": "approvals/a1.md"},
                {"id": "A2", "subject": "release", "use": "loan pricing", "status": "pending"},
            ],
            "check": [
                {"id": "C1", "result": "pass", "report": "reports/c1.json",
                 "inputs": {"release": s["definitions/release.ttl"], "policy": s["sources/policy.md"]}},
                {"id": "C2", "result": "pass", "after": ["C1"],
                 "inputs": {"loans": s["instances/loans.csv"], "release": s["definitions/release.ttl"]}},
            ],
        }

    def save(self, record=None, text=None):
        self.write("project.toml", text if text is not None else toml_record(record or self.record))

    def resume(self, *extra, directory=None):
        directory = directory or self.dir
        report = self.root / "report.json"
        if report.exists():
            report.unlink()
        code, out = run([str(directory / "project.toml"), "--report", str(report), *extra])
        return code, out, json.loads(report.read_text()) if report.exists() else None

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
                               "--report", str(report)], cwd=cwd, env=env, capture_output=True, text=True)
        self.assertEqual(run_.returncode, 0, run_.stdout + run_.stderr)
        self.assertEqual(json.loads(report.read_text()), here)   # the same baseline, next action and decisions
        for folder in (self.dir, there, self.root):
            self.assertNotIn(str(folder), report.read_text())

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
        for check in self.record["check"]:
            check["inputs"]["release"] = sha(new)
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

    def test_the_template_is_a_valid_record(self):
        empty = self.root / "empty"
        empty.mkdir()
        shutil.copy(HERE.parent / "templates" / "project.toml", empty / "project.toml")
        code, out, report = self.resume(directory=empty)
        self.assertEqual(code, 1, out)   # it names files this folder does not hold
        self.assertEqual({a["state"] for a in report["artifacts"] if a["role"] != "memory"}, {"missing"})

    def test_the_console_report_is_the_same_whichever_way_the_record_is_named(self):
        outputs = [subprocess.run([sys.executable, str(HERE / "resume.py"), name], cwd=self.dir,
                                  capture_output=True, text=True).stdout
                   for name in ("project.toml", str(self.dir / "project.toml"))]
        self.assertEqual(outputs[0], outputs[1])
        self.assertNotIn(str(self.root), outputs[1])

    def test_a_console_that_cannot_show_a_character_still_gets_the_whole_report(self):
        self.record["next"]["action"] = "Évaluer 漢字"
        self.save()
        run_ = subprocess.run([sys.executable, str(HERE / "resume.py"), str(self.dir / "project.toml")],
                              env={**os.environ, "PYTHONIOENCODING": "ascii"}, capture_output=True, text=True)
        self.assertEqual(run_.returncode, 0, run_.stderr)
        self.assertNotIn("Traceback", run_.stderr)
        self.assertIn("NEXT ready", run_.stdout)

    def test_resume_writes_no_bytecode_beside_its_scripts(self):
        copy = self.root / "scripts"
        copy.mkdir()
        for name in ("resume.py", "project_state.py"):
            shutil.copy(HERE / name, copy / name)
        env = {k: v for k, v in os.environ.items() if k != "PYTHONDONTWRITEBYTECODE"}
        subprocess.run([sys.executable, str(copy / "resume.py"), str(self.dir / "project.toml")], env=env,
                       capture_output=True, check=True)
        self.assertFalse((copy / "__pycache__").exists())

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
        self.assertIn("MEMORY STALE open_decisions: memory says ['Q2'], the records give []", out)

    def test_memory_saying_ready_cannot_make_a_blocked_action_ready(self):
        old = self.summary()   # written while the next action was ready
        self.write("sources/policy.md", b"changed\n")
        code, out, report = self.resume("--memory", str(old))
        self.assertEqual((code, report["next"]["status"]), (1, "blocked"))
        self.assertIn("next_status", {d["field"] for d in report["memory"]["differences"]})

    def test_a_record_edited_only_in_a_comment_shows_its_old_and_new_digest(self):
        old = self.summary()
        self.write("project.toml", (self.dir / "project.toml").read_text() + "\n# a comment\n")
        code, out, report = self.resume("--memory", str(old))
        self.assertEqual(code, 0, out)
        (difference,) = report["memory"]["differences"]
        self.assertEqual(difference["field"], "record_sha256")
        self.assertEqual(difference["memory"], json.loads(old.read_text())["record_sha256"])
        self.assertNotIn("MEMORY agrees", out)

    def test_the_summary_keeps_changed_files_apart_from_stale_results(self):
        record = self.base_record()
        record["artifact"].append({"id": "extra", "role": "evidence", "path": "sources/extra.md",
                                   "sha256": sha(b"old\n")})
        self.write("sources/extra.md", b"new\n")
        self.save(record)
        fields = json.loads(self.summary().read_text())
        self.assertEqual((fields["changed_files"], fields["stale_results"]), (["extra"], []))

    def test_a_current_memory_summary_agrees(self):
        code, out, report = self.resume("--memory", str(self.summary()))
        self.assertEqual(code, 0, out)
        self.assertEqual(report["memory"], {"differences": []})
        self.assertIn("MEMORY agrees with the records", out)

    def test_a_malformed_memory_summary_is_an_input_error(self):
        good = json.loads(self.summary().read_text())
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
            "decision evidence": lambda r: r["decision"][0]["evidence"].append("notes"),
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
        os.symlink("policy.md", self.dir / "sources" / "alias.md")
        os.link(self.dir / "sources" / "policy.md", self.dir / "sources" / "hard.md")
        for alias in ("sources/alias.md", "sources/hard.md"):
            with self.subTest(alias):
                record = self.base_record()
                record["artifact"].append({"id": "candidate", "role": "definitions", "path": alias,
                                           "sha256": self.sha["sources/policy.md"]})
                self.save(record)
                self.refused(self.resume(), "a file holds one role")

    def test_one_file_cannot_hold_two_roles(self):
        record = self.base_record()
        record["artifact"].append({"id": "policy-again", "role": "instances", "path": "sources/./policy.md",
                                   "sha256": self.sha["sources/policy.md"]})
        self.save(record)
        self.refused(self.resume(), "sources/policy.md")


class InvalidRecords(ProjectCase):
    def test_malformed_records_are_refused_cleanly(self):
        def artifact(i, **changes):
            return lambda r: r["artifact"][i].update(changes)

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
            ("evidence names nothing", "unknown", lambda r: r["decision"][0].update(evidence=["nothing"])),
            ("check with no inputs", "inputs", lambda r: r["check"][0].update(inputs={})),
            ("input names nothing", "unknown", lambda r: r["check"][0]["inputs"].update(nothing="0" * 64)),
            ("input digest malformed", "sha256", lambda r: r["check"][0]["inputs"].update(policy="x")),
            ("unknown result", "result", lambda r: r["check"][0].update(result="maybe")),
            ("after names nothing", "unknown", lambda r: r["check"][0].update(after=["C9"])),
            ("after itself", "itself", lambda r: r["check"][0].update(after=["C1"])),
            ("after cycle", "itself", lambda r: r["check"][0].update(after=["C2"])),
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

    def test_a_file_that_cannot_be_read_is_refused_the_same_way_on_every_version(self):
        os.symlink("loop.md", self.dir / "sources" / "loop.md")
        private = self.dir / "private"
        private.mkdir()
        (private / "x.md").write_bytes(b"x\n")
        private.chmod(0)
        self.addCleanup(private.chmod, 0o755)
        cases = [("a link to itself", "sources/loop.md"), ("a name too long", "sources/" + "a" * 300)]
        if os.geteuid() != 0:   # root reads a folder whatever its mode
            cases.append(("a file in a folder that cannot be read", "private/x.md"))
        for name, path in cases:
            with self.subTest(name):
                record = self.base_record()
                record["artifact"][0]["path"] = path
                self.save(record)
                self.refused(self.resume(), "artifact policy")

    def test_a_named_pipe_is_refused_rather_than_waited_on(self):
        fifo = self.root / "fifo"
        os.mkfifo(fifo)
        for argv in ([str(fifo)], [str(self.dir / "project.toml"), "--memory", str(fifo)]):
            with self.subTest(argv[-1]):
                run_ = subprocess.run([sys.executable, str(HERE / "resume.py"), *argv], capture_output=True,
                                      text=True, timeout=20)
                self.assertEqual(run_.returncode, 2, run_.stderr)
                self.assertIn("not a regular file", run_.stderr)

    def test_an_empty_argument_is_refused(self):
        for flag in ("--memory", "--report", "--summary"):
            with self.subTest(flag):
                code, out = run([str(self.dir / "project.toml"), flag, ""])
                self.assertEqual(code, 2, out)

    def test_a_path_that_leads_outside_the_project_folder_is_refused(self):
        outside = self.root / "outside.md"
        outside.write_bytes(b"x\n")
        os.symlink(outside, self.dir / "sources" / "link.md")
        record = self.base_record()
        record["artifact"][0].update(path="sources/link.md", sha256=sha(b"x\n"))
        self.save(record)
        self.refused(self.resume(), "outside the project folder")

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
        for summary_path in (self.dir / "project.toml", self.root / "REPORT.json", report):
            with self.subTest(summary_path.name):
                code, out = run([str(self.dir / "project.toml"), "--report", str(report),
                                 "--summary", str(summary_path)])
                self.assertEqual(code, 2, out)
                self.assertFalse(report.exists())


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
    test_every_graph_of_four_checks covers all 1,024 graphs of four checks by enumeration.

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
