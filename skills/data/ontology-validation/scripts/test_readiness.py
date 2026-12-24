"""Tests for check_readiness.py: a verdict per intended use from answer-check reports, held-out cases, exceptions
and an authorization.

Run from this folder:
  uv run --no-project --python=">=3.11" --with rdflib python -m unittest test_readiness

Each case writes a tiny synthetic candidate, three answer contracts and a readiness profile to a temporary folder,
runs check_answer.py for real evidence, then runs check_readiness.py through its public entry point. The candidate
describes two pumps: the capacity of each, and the vendor record that pump 1 matches.
"""
import contextlib
import hashlib
import io
import os
import itertools
import json
import shutil
import subprocess
import tempfile
import textwrap
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch

import check_answer
import check_readiness
import contract_report
import verify_guards
from readiness import STATUSES, check_outcome, exception_state, identity, judge_use
from test_answer_set import toml_value
from test_check_answer import sha256 as digest

INTEGER = "<http://www.w3.org/2001/XMLSchema#integer>"
MATCH = "<http://www.w3.org/2004/02/skos/core#exactMatch>"
PUMP1, PUMP2 = "<urn:example:pump:1>", "<urn:example:pump:2>"
VENDOR, OTHER_VENDOR = "<urn:vendor:p-100>", "<urn:vendor:p-200>"
CANDIDATE = (f"{PUMP1} {MATCH} {VENDOR} .\n"
             f'{PUMP1} <urn:example:capacity> "40"^^{INTEGER} .\n'
             f'{PUMP2} <urn:example:capacity> "25"^^{INTEGER} .\n')
FALSE_MATCH = f"{PUMP1} {MATCH} {OTHER_VENDOR} .\n"
USE = "maintenance-planning"
AS_OF = "2026-12-20"


def exact(question, pump, value):
    return {"contract": "exact-answer/1", "question": question, "query": f"queries/{question.lower()}.rq",
            "variable": "capacity", "expected": f'"{value}"^^{INTEGER}', "multiplicity": "exactly-one",
            "comparison": "rdf-term", "graph_scope": "default", "inference": "none",
            "basis": f"The capacity of {pump} on its nameplate, read by the reviewer before the build."}


HELD_OUT = {"contract": "answer-set/1", "question": "HO1", "query": "queries/ho1.rq", "variables": ["match"],
            "expected": [[VENDOR]], "multiplicity": "multiset", "order": "any", "comparison": "rdf-term",
            "graph_scope": "default", "inference": "none",
            "basis": "Vendor records for pump 1, labelled by an independent reviewer and kept out of the build."}
CONTRACTS = {
    "contracts/cq1.toml": (exact("CQ1", PUMP1, 40), f"SELECT ?capacity WHERE {{ {PUMP1} <urn:example:capacity> ?capacity }}\n"),
    "contracts/cq7.toml": (exact("CQ7", PUMP2, 25), f"SELECT ?capacity WHERE {{ {PUMP2} <urn:example:capacity> ?capacity }}\n"),
    "held-out/ho1.toml": (HELD_OUT, f"SELECT ?match WHERE {{ {PUMP1} {MATCH} ?match }}\n"),
}
PROFILE = {"critical": ["contracts/cq1.toml"], "held_out": ["held-out/ho1.toml"], "noncritical": ["contracts/cq7.toml"]}


def toml_table(fields):
    return "".join(f"{k} = {v if isinstance(v, Raw) else toml_value(v)}\n" for k, v in fields.items())


class Raw(str):
    """A TOML value written as it is, such as a date."""


def run(module, argv):
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        code = module.main([str(a) for a in argv])
    return code, out.getvalue()


class ReadinessCase(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)
        for name, (fields, query) in CONTRACTS.items():
            self.write(name, toml_table(fields))
            self.write(str(Path(name).parent / fields["query"]), query)
        self.profile()
        self.cand = self.write("candidate.ttl", CANDIDATE)

    def write(self, name, text):
        path = self.dir / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(text), encoding="utf-8", newline="\n")
        return path

    def profile(self, name="readiness.toml", uses=None, **top):
        fields = {"profile": "readiness/1", "basis": "Agreed with the planning lead before evaluation.", **top}
        text = toml_table(fields)
        for use in uses if uses is not None else [{"id": USE, **PROFILE}]:
            text += "\n[[use]]\n" + toml_table(use)
        return self.write(name, text)

    def answer(self, report="evidence/report.json", contracts=tuple(CONTRACTS), candidate=None):
        """Run check_answer.py for real evidence; return the report path."""
        path = self.dir / report
        path.parent.mkdir(parents=True, exist_ok=True)
        argv = [a for c in contracts for a in ("--contract", self.dir / c)]
        code, out = run(check_answer, argv + ["--report", path, candidate or self.cand])
        self.assertIn(code, (0, 1, 3), out)
        return path

    def exceptions(self, *entries):
        text = "exceptions = 'readiness-exceptions/1'\n"
        for entry in entries:
            fields = {"question": "CQ7", "use": USE, "owner": "Planning lead",
                      "justification": "Pump 2 is out of service until its overhaul.",
                      "impact": "Plans for pump 2 use the overhaul figure, not the candidate.",
                      "mitigation": "The planner checks pump 2 by hand.",
                      "retest_trigger": "Pump 2 returns to service.", "expires": Raw("2027-03-31"),
                      "candidate_sha256": [digest(self.cand)], **entry}
            text += "\n[[exception]]\n" + toml_table({k: v for k, v in fields.items() if v is not None})
        return self.write("exceptions.toml", text)

    def baseline(self):
        """The baseline digest as the docstring defines it, computed here apart from the code under test."""
        checks = sorted([fields["question"], digest(self.dir / f), digest(self.dir / Path(f).parent / fields["query"])]
                        for f, (fields, _) in CONTRACTS.items())
        text = json.dumps({"profile_sha256": digest(self.dir / "readiness.toml"), "checks": checks}, sort_keys=True,
                          separators=(",", ":"))
        return hashlib.sha256(text.encode("utf-8")).hexdigest()

    def authorization(self, **changes):
        fields = {"authorization": "readiness-authorization/1", "who": "Release owner",
                  "words": "I authorize this candidate for maintenance planning.",
                  "recorded_in": "decision record 2026-12-20", "uses": [USE],
                  "baseline_sha256": self.baseline(), "candidate_sha256": [digest(self.cand)], **changes}
        return self.write("authorization.toml", toml_table({k: v for k, v in fields.items() if v is not None}))

    def readiness(self, evidence=None, candidates=None, extra=(), profile="readiness.toml", as_of=AS_OF):
        """Run the readiness check with a JSON report; return (exit code, output, report or None)."""
        report = self.dir / "readiness-report.json"
        report.unlink(missing_ok=True)
        evidence = [self.answer()] if evidence is None else evidence
        argv = ["--profile", self.dir / profile, "--as-of", as_of, "--report", report]
        argv += [a for e in evidence for a in ("--evidence", e)]
        code, out = run(check_readiness, argv + list(extra) + list(candidates or [self.cand]))
        return code, out, json.loads(report.read_text(encoding="utf-8")) if report.exists() else None

    def use(self, report, use_id=USE):
        return next(u for u in report["uses"] if u["id"] == use_id)

    def check(self, report, question, use_id=USE):
        return next(c for c in self.use(report, use_id)["checks"] if c["question"] == question)

    def assertStatus(self, outcome, code, status, reasons=None):
        exit_code, out, report = outcome
        self.assertEqual(exit_code, code, out)
        use = self.use(report)
        self.assertEqual(use["status"], status, out)
        if reasons is not None:
            self.assertEqual(use["reasons"], reasons, out)
        return report, out


class Verdicts(ReadinessCase):
    def test_passing_checks_make_a_use_ready_for_authorization_never_authorized(self):
        report, out = self.assertStatus(self.readiness(), 0, "ready-for-authorization", [])
        self.assertIn(f"READY-FOR-AUTHORIZATION {USE}", out)
        self.assertIn("not authorized", out)
        self.assertEqual([c["outcome"] for c in self.use(report)["checks"]], ["pass", "pass", "pass"])
        self.assertEqual(report["candidates"], [{"path": self.cand.as_posix(), "format": "turtle",
                                                  "base_iri": self.cand.absolute().as_uri(), "sha256": digest(self.cand)}])
        self.assertEqual(report["profile_sha256"], digest(self.dir / "readiness.toml"))
        self.assertEqual(report["baseline_sha256"], self.baseline())

    def test_a_planted_false_match_blocks_the_use_and_the_correction_clears_it(self):
        self.write("candidate.ttl", CANDIDATE + FALSE_MATCH)
        report, out = self.assertStatus(self.readiness(), 1, "blocked", ["HO1 fail"])
        self.assertEqual(self.check(report, "HO1")["diagnostic"], "unexpected-row")
        self.assertEqual(self.check(report, "HO1")["role"], "held-out")
        self.assertEqual(self.check(report, "CQ1")["outcome"], "pass")   # a passing answer cannot mask the match
        self.assertIn(f"BLOCKED {USE}: HO1 fail", out)
        self.write("candidate.ttl", CANDIDATE)
        self.assertStatus(self.readiness(), 0, "ready-for-authorization", [])

    def test_a_noncritical_failure_leaves_the_use_pilot_only(self):
        self.write("candidate.ttl", CANDIDATE.replace('"25"', '"26"'))
        report, out = self.assertStatus(self.readiness(), 1, "pilot-only", ["CQ7 fail"])
        self.assertIn(f"PILOT-ONLY {USE}: CQ7 fail", out)

    def test_a_use_with_no_held_out_case_is_blocked(self):
        self.profile(uses=[{"id": USE, "critical": ["contracts/cq1.toml"], "held_out": [], "noncritical": []}])
        self.assertStatus(self.readiness(), 1, "blocked", ["no-held-out-case"])

    def test_missing_evidence_is_a_missing_check_not_a_pass(self):
        partial = self.answer(contracts=["contracts/cq1.toml", "contracts/cq7.toml"])
        report, _ = self.assertStatus(self.readiness(evidence=[partial]), 1, "blocked", ["HO1 missing-evidence"])
        self.assertStatus(self.readiness(evidence=[]), 1, "blocked",
                          ["CQ1 missing-evidence", "HO1 missing-evidence"])

    def test_evidence_for_a_changed_contract_or_query_is_stale(self):
        evidence = self.answer()
        self.write("contracts/cq1.toml", toml_table({**exact("CQ1", PUMP1, 40), "basis": "Revised after the run."}))
        self.assertStatus(self.readiness(evidence=[evidence]), 1, "blocked", ["CQ1 stale-evidence"])
        self.answer()
        query = self.dir / "held-out/queries/ho1.rq"
        query.write_text(query.read_text(encoding="utf-8") + "# edited after the run\n", encoding="utf-8", newline="\n")
        self.assertStatus(self.readiness(evidence=[evidence]), 1, "blocked", ["HO1 stale-evidence"])

    def test_evidence_on_another_candidate_digest_is_rejected(self):
        evidence = self.answer()
        self.write("candidate.ttl", CANDIDATE + "# changed after the evidence was produced\n")
        report, _ = self.assertStatus(self.readiness(evidence=[evidence]), 1, "blocked",
                                      ["CQ1 changed-digest", "HO1 changed-digest"])
        self.assertEqual(self.check(report, "CQ7")["outcome"], "changed-digest")

    def test_evidence_from_a_run_whose_candidate_changed_or_from_more_files_is_rejected(self):
        evidence = json.loads(self.answer().read_text(encoding="utf-8"))
        for result in evidence["results"]:
            result["candidates"][0]["sha256_after"] = "0" * 64
        changed = self.write("evidence/changed.json", json.dumps(evidence))
        self.assertStatus(self.readiness(evidence=[changed]), 1, "blocked", ["CQ1 changed-digest", "HO1 changed-digest"])
        extra = self.write("extra.ttl", f"{PUMP2} {MATCH} <urn:vendor:p-300> .\n")
        argv = [a for c in CONTRACTS for a in ("--contract", self.dir / c)]
        code, out = run(check_answer, argv + ["--report", self.dir / "evidence/both.json", self.cand, extra])
        self.assertEqual(code, 0, out)
        self.assertStatus(self.readiness(evidence=[self.dir / "evidence/both.json"]), 1, "blocked",
                          ["CQ1 changed-digest", "HO1 changed-digest"])

    def test_reports_that_disagree_on_the_same_digests_conflict(self):
        evidence = self.answer()
        tampered = json.loads(evidence.read_text(encoding="utf-8"))
        tampered["results"][0].update(status="fail", diagnostic="wrong-value", remedy=check_answer.REMEDIES["wrong-value"])
        tampered["exit"] = 1   # another run that failed, written as check_answer.py would write it
        other = self.write("evidence/other.json", json.dumps(tampered))
        self.assertStatus(self.readiness(evidence=[evidence, other]), 1, "blocked", ["CQ1 conflicting-evidence"])
        self.assertStatus(self.readiness(evidence=[evidence, evidence]), 0, "ready-for-authorization", [])

    def test_each_use_gets_its_own_verdict(self):
        self.profile(uses=[{"id": USE, **PROFILE},
                           {"id": "capacity-report", "critical": ["contracts/cq7.toml"],
                            "held_out": ["held-out/ho1.toml"], "noncritical": []}])
        self.write("candidate.ttl", CANDIDATE.replace('"25"', '"26"'))
        code, out, report = self.readiness()
        self.assertEqual(code, 1, out)
        self.assertEqual([(u["id"], u["status"]) for u in report["uses"]],
                         [(USE, "pilot-only"), ("capacity-report", "blocked")])


class Exceptions(ReadinessCase):
    def setUp(self):
        super().setUp()
        self.write("candidate.ttl", CANDIDATE.replace('"25"', '"26"'))

    def test_a_legitimate_exception_with_owner_expiry_and_scope_excuses_a_noncritical_failure(self):
        report, out = self.assertStatus(self.readiness(extra=["--exceptions", self.exceptions({})]), 0,
                                        "ready-for-authorization", [])
        [exc] = self.use(report)["exceptions"]
        self.assertEqual((exc["question"], exc["state"], exc["owner"], exc["expires"]),
                         ("CQ7", "valid", "Planning lead", "2027-03-31"))
        self.assertEqual(self.check(report, "CQ7")["outcome"], "fail")   # excused, still reported as failing
        self.assertIn("CQ7 excused by exception (owner Planning lead, expires 2027-03-31)", out)

    def test_an_exception_holds_through_its_expiry_date_and_not_after(self):
        exceptions = self.exceptions({})
        self.assertStatus(self.readiness(extra=["--exceptions", exceptions], as_of="2027-03-31"), 0,
                          "ready-for-authorization", [])
        report, _ = self.assertStatus(self.readiness(extra=["--exceptions", exceptions], as_of="2027-04-01"), 1,
                                      "pilot-only", ["CQ7 fail"])
        self.assertEqual(self.use(report)["exceptions"][0]["state"], "expired")

    def test_an_exception_cannot_excuse_a_critical_or_held_out_check(self):
        self.write("candidate.ttl", CANDIDATE.replace('"40"', '"41"') + FALSE_MATCH)
        exceptions = self.exceptions({"question": "CQ1"}, {"question": "HO1"}, {})
        report, _ = self.assertStatus(self.readiness(extra=["--exceptions", exceptions]), 1, "blocked",
                                      ["CQ1 fail", "HO1 fail"])
        self.assertEqual([(e["question"], e["state"]) for e in self.use(report)["exceptions"]],
                         [("CQ1", "not-eligible"), ("HO1", "not-eligible"), ("CQ7", "valid")])

    def test_an_exception_for_another_use_or_another_candidate_is_rejected(self):
        exceptions = self.exceptions({"use": "capacity-report"}, {"candidate_sha256": ["0" * 64]})
        code, out, report = self.readiness(extra=["--exceptions", exceptions])
        self.assertEqual((code, self.use(report)["status"]), (1, "pilot-only"), out)
        self.assertEqual([e["state"] for e in self.use(report)["exceptions"]], ["changed-digest"])
        self.assertEqual([(e["use"], e["state"]) for e in report["unmatched_exceptions"]],
                         [("capacity-report", "out-of-scope")])


class Authorization(ReadinessCase):
    def test_a_recorded_authorization_for_the_exact_digests_authorizes_the_use(self):
        report, out = self.assertStatus(self.readiness(extra=["--authorization", self.authorization()]), 0,
                                        "authorized", [])
        self.assertEqual(self.use(report)["authorization"]["state"], "valid")
        self.assertIn(f"AUTHORIZED {USE}: by Release owner, recorded in decision record 2026-12-20", out)

    def test_an_authorization_for_another_candidate_or_profile_is_stale(self):
        stale = self.authorization(candidate_sha256=["0" * 64])
        report, out = self.assertStatus(self.readiness(extra=["--authorization", stale]), 0,
                                        "ready-for-authorization", ["stale-authorization"])
        self.assertEqual(self.use(report)["authorization"]["state"], "changed-digest")
        old_baseline = self.authorization(baseline_sha256="1" * 64)
        report, _ = self.assertStatus(self.readiness(extra=["--authorization", old_baseline]), 0,
                                      "ready-for-authorization", ["stale-authorization"])
        self.assertEqual(self.use(report)["authorization"]["state"], "baseline-changed")

    def test_changing_what_a_check_asks_under_the_same_file_names_makes_an_authorization_stale(self):
        authorization = self.authorization()
        self.assertStatus(self.readiness(extra=["--authorization", authorization]), 0, "authorized", [])
        fields, query = CONTRACTS["contracts/cq7.toml"]
        self.write("contracts/cq1.toml", toml_table({**fields, "question": "CQ1", "query": "queries/cq1.rq"}))
        self.write("contracts/queries/cq1.rq", query)   # now asks about pump 2, and passes on fresh evidence
        report, out = self.assertStatus(self.readiness(extra=["--authorization", authorization]), 0,
                                        "ready-for-authorization", ["stale-authorization"])
        self.assertEqual(self.check(report, "CQ1")["outcome"], "pass")
        self.assertEqual(self.use(report)["authorization"]["state"], "baseline-changed")

    def test_an_authorization_cannot_lift_a_blocked_use(self):
        self.write("candidate.ttl", CANDIDATE + FALSE_MATCH)
        report, out = self.assertStatus(self.readiness(extra=["--authorization", self.authorization()]), 1, "blocked",
                                        ["HO1 fail"])
        self.assertEqual(self.use(report)["authorization"], {"state": "valid", "applied": False, "who": "Release owner",
                                                             "words": "I authorize this candidate for maintenance planning.",
                                                             "recorded_in": "decision record 2026-12-20"})
        self.assertIn("authorization not applied: an authorization never lifts a use that is blocked", out)

    def test_an_authorization_for_another_use_does_not_apply(self):
        report, _ = self.assertStatus(self.readiness(extra=["--authorization", self.authorization(uses=["other"])]),
                                      0, "ready-for-authorization", [])
        self.assertEqual(self.use(report)["authorization"]["state"], "not-named")


class InvalidInputs(ReadinessCase):
    def refused(self, outcome, words):
        code, out, report = outcome
        self.assertEqual((code, report), (2, None), out)
        self.assertIn(words, out.replace("\\", "/"))

    def test_a_malformed_profile_is_refused(self):
        cases = {
            "profile must be 'readiness/1'": dict(profile="readiness/2"),
            "use 1 has no id": dict(uses=[{"critical": [], "held_out": [], "noncritical": []}]),
            "use maintenance-planning is listed twice": dict(uses=[{"id": USE, **PROFILE}, {"id": USE, **PROFILE}]),
            "contracts/cq1.toml twice": dict(uses=[{"id": USE, **PROFILE, "noncritical": ["contracts/cq1.toml"]}]),
            "cannot read contract": dict(uses=[{"id": USE, **PROFILE, "critical": ["contracts/none.toml"]}]),
            "unknown keys: owner": dict(owner="x"),
            "profile has no use": dict(uses=[]),
        }
        evidence = self.answer()
        for words, changes in cases.items():
            with self.subTest(words=words):
                self.profile(**changes)
                self.refused(self.readiness(evidence=[evidence]), words)

    def test_two_contract_files_for_one_question_are_refused(self):
        self.write("contracts/copy.toml", toml_table(exact("CQ1", PUMP2, 25)))
        self.write("contracts/queries/cq1.rq", CONTRACTS["contracts/cq1.toml"][1])
        self.profile(uses=[{"id": USE, **PROFILE, "noncritical": ["contracts/copy.toml"]}])
        self.refused(self.readiness(), "question CQ1 has two contracts")

    def test_a_malformed_exception_or_authorization_is_refused(self):
        evidence = self.answer()
        for words, entry in {"has no owner": {"owner": ""}, "expires must be a date": {"expires": "2027-03-31"},
                             "missing mitigation": {"mitigation": None}}.items():
            with self.subTest(words=words):
                self.refused(self.readiness(evidence=[evidence], extra=["--exceptions", self.exceptions(entry)]), words)
        self.refused(self.readiness(evidence=[evidence], extra=["--authorization", self.authorization(words="")]),
                     "authorization has no words")
        self.refused(self.readiness(evidence=[evidence], extra=["--authorization", self.authorization(uses=[])]),
                     "authorization names no use")

    def test_evidence_that_is_not_an_answer_report_is_refused(self):
        for words, text in {"is not JSON": "not json", "is not an answer-check report": '{"report": "other/1"}'}.items():
            with self.subTest(words=words):
                self.refused(self.readiness(evidence=[self.write("evidence/bad.json", text)]), words)
        bad = self.dir / "evidence/bad-utf8.json"
        bad.write_bytes(b'{"report": "\xff"}')
        self.refused(self.readiness(evidence=[bad]), "is not JSON")
        self.refused(self.readiness(evidence=[str(self.dir / "evidence/nul\x00.json")]), "cannot read evidence")

    def test_a_report_check_answer_would_not_write_is_refused(self):
        """Every report must have the shape check_answer.py writes: missing or extra fields, an exit that disagrees
        with the results, or a field of the wrong shape could otherwise authorize a use."""
        text = Path(self.answer()).read_text(encoding="utf-8")
        mutations = {
            "this script does not write for exact-answer/1": lambda d: d["results"][0].pop("diagnostic"),
            "gives exit '0'": lambda d: d.update(exit="0"),
            "gives exit 1, but its results give 0": lambda d: d.update(exit=1),
            "has observed values of the wrong shape": lambda d: d["results"][0].update(observed={"a": "b"}),
            "names a contract version this script does not write": lambda d: d["results"][0].update(contract="x/9"),
            "has no candidate digests and parse contexts": lambda d: d["results"][0]["candidates"][0].pop("path"),
            "has report fields ['extra']": lambda d: d.update(extra=1),
        }
        for words, mutate in mutations.items():
            with self.subTest(words=words):
                data = json.loads(text)
                mutate(data)
                bad = self.write("evidence/bad.json", json.dumps(data))
                self.refused(self.readiness(evidence=[bad], extra=["--authorization", self.authorization()]), words)

    def test_a_pass_its_recorded_observations_do_not_give_is_refused(self):
        """A pass from the current contract and query counts only when check_answer.py's own judgement of the
        observations it records gives pass. An edited report is refused, whichever field was edited."""
        text = Path(self.answer()).read_text(encoding="utf-8")

        def result(d, question):
            return next(r for r in d["results"] if r["question"] == question)
        edits = [
            ("has observed values of the wrong shape", "CQ1", dict(observed=None)),
            ("give fail (missing)", "CQ1", dict(observed=[])),
            ("give fail (wrong-value)", "CQ1", dict(observed=[f'"41"^^{INTEGER}'])),
            ("give fail (duplicate)", "CQ1", dict(observed=[f'"40"^^{INTEGER}'] * 2)),
            ("not valid values of their datatype", "CQ1", dict(observed=[f'"forty"^^{INTEGER}'])),
            ("could not have written", "CQ1", dict(observed=['"40" ^^<x>'])),
            ("records expected", "CQ1", dict(expected=f'"41"^^{INTEGER}')),
            ("records variable 'wrong'", "CQ1", dict(variable="wrong")),
            ("has a variable of the wrong shape", "CQ1", dict(variable=["wrong"])),
            ("has a basis of the wrong shape", "CQ1", dict(basis=None)),
            ("has a mismatch of the wrong shape", "HO1", dict(mismatch=[1])),
            ("records a remedy this script does not give", "CQ1", dict(remedy="not a real remedy")),
            ("records tolerance", "HO1", dict(tolerance={"match": "1"})),
            ("records order", "HO1", dict(order="as-listed")),
            ("records graphs ['(absent)'], but the contract gives nothing", "HO1", dict(graphs=["(absent)"])),
            ("records a candidate format its path does not select", "CQ1",
             dict(candidates=[{"path": "x.jsonld", "format": "turtle", "base_iri": "file:///x.ttl",
                               "sha256_before": "0" * 64, "sha256_after": "0" * 64}])),
            ("names its contract or query by something other than a path", "CQ1", dict(contract_file=None)),
            ("give fail (unexpected-row)", "HO1", dict(observed=[[VENDOR], [OTHER_VENDOR]])),
            ("give fail (wrong-value)", "HO1", dict(observed=[[OTHER_VENDOR]])),
            ("pairs its status with the wrong mismatch", "HO1", dict(mismatch={"policy": "x"})),
        ]
        for words, question, change in edits:
            with self.subTest(question=question, words=words):
                data = json.loads(text)
                result(data, question).update(change)
                edited = self.write("evidence/edited.json", json.dumps(data))
                self.refused(self.readiness(evidence=[edited], extra=["--authorization", self.authorization()]),
                             words)

    def test_a_report_with_text_that_is_not_valid_unicode_is_refused(self):
        text = Path(self.answer()).read_text(encoding="utf-8")
        for where in ("a candidate path", "a basis", "a key"):
            with self.subTest(where=where):
                data = json.loads(text)
                result = data["results"][0]
                if where == "a candidate path":
                    for r in data["results"]:
                        r["candidates"][0]["path"] = "__LONE__.ttl"
                elif where == "a basis":
                    result["basis"] = "__LONE__"
                else:
                    result["__LONE__"] = 1
                body = json.dumps(data).replace("__LONE__", "\\ud800")
                outcome = self.readiness(evidence=[self.write("evidence/lone.json", body)])
                self.refused(outcome, "holds text that is not valid Unicode")
                self.assertNotIn("Traceback", outcome[1])

    def test_nesting_is_counted_outside_strings(self):
        from check_answer import nesting_depth
        self.assertEqual(nesting_depth('{"a": [1, {"b": "[[[{{{"}]}'), 3)
        self.assertEqual(nesting_depth('["\\"[[[", [[]]]'), 3)
        self.assertEqual(nesting_depth("[" * 100), 65)   # it stops counting once past the limit
        self.assertEqual(nesting_depth(Path(self.answer()).read_text(encoding="utf-8")) <= 8, True)

    def test_a_report_whose_results_name_different_candidates_is_refused(self):
        """One run of check_answer.py reads one list of candidates and writes it on every result."""
        data = json.loads(Path(self.answer()).read_text(encoding="utf-8"))
        extra = json.loads(json.dumps(data["results"][0]))
        for c in extra["candidates"]:
            c.update(sha256_before="0" * 64, sha256_after="0" * 64)
        data["results"].append(extra)
        edited = self.write("evidence/edited.json", json.dumps(data))
        self.refused(self.readiness(evidence=[edited], extra=["--authorization", self.authorization()]),
                     "gives its results different candidates")

    def test_every_term_show_writes_reads_back_exactly(self):
        """recorded_term inverts show over every string of up to three awkward characters, as a lexical form, an
        IRI, a blank node label, a language tag and a datatype IRI: a bounded check of the whole inverse."""
        from itertools import product
        from check_answer import recorded_term, show
        alphabet = ["a", " ", '"', "\\", "\n", "\r", "\t", "<", ">", "@", "^", "\u00e9"]
        strings = ["".join(p) for n in range(4) for p in product(alphabet, repeat=n)]
        kinds = ["<http://www.w3.org/2001/XMLSchema#string>", INTEGER, "<urn:a b>", "@en", '@x"y']
        keys = [(s, "iri") for s in strings] + [("_:" + s, "bnode") for s in strings]
        keys += [(s, kind) for s in strings for kind in kinds]
        keys += [(lexical, "<" + s + ">") for s in strings for lexical in ("", "1", 'a"b\\')]
        keys += [("x", "@" + s) for s in strings if s]
        wrong = [key for key in keys if recorded_term(show(key))[0] != key]
        self.assertEqual(wrong, [])
        self.assertGreater(len(keys), 20000)

    def test_a_failed_run_edited_to_pass_is_refused_and_a_stale_edit_is_ignored(self):
        self.write("candidate.ttl", CANDIDATE.replace('"40"', '"41"'))
        failed = json.loads(Path(self.answer()).read_text(encoding="utf-8"))
        self.write("candidate.ttl", CANDIDATE)
        cq1 = next(r for r in failed["results"] if r["question"] == "CQ1")
        self.assertEqual((cq1["status"], cq1["diagnostic"]), ("fail", "wrong-value"))
        candidates = json.loads(Path(self.answer()).read_text(encoding="utf-8"))["results"][0]["candidates"]
        cq1.update(status="pass", diagnostic=None, remedy=None)
        for r in failed["results"]:
            r["candidates"] = candidates   # the report now names the candidate as it reads now
        failed["exit"] = 0
        edited = self.write("evidence/edited.json", json.dumps(failed))
        self.refused(self.readiness(evidence=[edited], extra=["--authorization", self.authorization()]),
                     "the result for CQ1 claims a pass, but its recorded observations give fail (wrong-value)")
        cq1["contract_sha256"] = "0" * 64   # from another contract: it never counts, so it is not judged again
        stale = self.write("evidence/stale.json", json.dumps(failed))
        report, _ = self.assertStatus(self.readiness(evidence=[stale]), 1, "blocked")
        self.assertEqual(self.check(report, "CQ1")["outcome"], "stale-evidence")

    def test_a_recorded_term_reads_back_as_exactly_the_term_shown(self):
        from check_answer import recorded_term, show, Invalid as AnswerInvalid
        terms = [("urn:x:a", "iri"), ("_:b0", "bnode"), ("plain", "<http://www.w3.org/2001/XMLSchema#string>"),
                 ('a "quoted" \\ back\nslash\r', "<http://www.w3.org/2001/XMLSchema#string>"),
                 ("chat", "@fr-ca"), ("40", INTEGER), ("1.50", "<http://www.w3.org/2001/XMLSchema#decimal>"),
                 ("", "<urn:x:custom>"), ("tab\there", "@en")]
        for key in terms:
            with self.subTest(key=key):
                self.assertEqual(recorded_term(show(key)), (key, False))
        self.assertEqual(recorded_term(f'"forty"^^{INTEGER}'), (("forty", INTEGER), True))
        self.assertEqual(recorded_term(None), (None, False))
        for text in ('"a"b"^^<x>', '"a\\"', "<", "plain", '"x"@', '"\\q"@en', '"x"^^dt', '"\\t"@en', 42):
            with self.subTest(text=text), self.assertRaises(AnswerInvalid):
                recorded_term(text)

    def test_the_same_bytes_read_in_another_context_reuse_no_evidence(self):
        """check_answer.py reads a candidate in the format its name selects and against the base IRI its folder
        gives; the same bytes under another name can hold other triples, so evidence from one never counts for the
        other, and an authorization for those digests does not help."""
        evidence = self.answer()
        authorization = self.authorization()
        for name in ("elsewhere/candidate.ttl", "candidate.nt", "candidate.jsonld"):
            with self.subTest(name=name):
                copy = self.write(name, CANDIDATE)
                report, _ = self.assertStatus(self.readiness(evidence=[evidence], candidates=[copy],
                                                             extra=["--authorization", authorization]), 1, "blocked")
                self.assertEqual({c["outcome"] for c in self.use(report)["checks"]}, {"changed-digest"})
                self.assertEqual(self.use(report)["authorization"]["applied"], False)

    def test_a_symbolic_link_loop_or_deeply_nested_json_is_an_input_error(self):
        loop = self.dir / "loop.ttl"
        loop.symlink_to(loop)
        self.refused(self.readiness(candidates=[loop]), "")
        broken = self.dir / "broken.json"
        broken.symlink_to(self.dir / "nowhere" / "report.json")
        for link in (loop, broken):   # Python 3.13 and later resolve a loop without raising
            with self.subTest(report=link.name):
                code, out, report = self.readiness(extra=["--report", str(link)])
                self.assertEqual(code, 2, out)
                self.assertIn("symbolic link that leads nowhere", out)
                self.assertTrue(link.is_symlink())
        for argv in (["--contract", str(self.dir / "contracts/cq1.toml"), str(loop)],
                     ["--contract", str(self.dir / "contracts/cq1.toml"), "--report", str(loop), str(self.cand)]):
            with self.subTest(argv=argv):
                code, out = run(check_answer, argv)
                self.assertEqual(code, 2, out)
                self.assertNotIn("Traceback", out)
        # Python 3.12 stops deep nesting at its recursion limit, while 3.14 parses it and fails later when it
        # prints the value; the nesting limit refuses it first on every version, wherever the value sits.
        text = Path(self.answer()).read_text(encoding="utf-8")
        deep_value = "[" * 100000 + "null" + "]" * 100000
        for where in ("top", "exit", "contract", "basis", "a stale basis"):
            with self.subTest(where=where):
                if where == "top":
                    body = deep_value
                else:
                    data = json.loads(text)
                    target = data if where == "exit" else data["results"][0]
                    target[where.split()[-1]] = "__DEEP__"
                    if where == "a stale basis":
                        data["results"][0]["contract_sha256"] = "0" * 64
                    body = json.dumps(data).replace('"__DEEP__"', deep_value)
                outcome = self.readiness(evidence=[self.write("evidence/deep.json", body)])
                self.refused(outcome, "nests deeper than 64 levels")
                self.assertNotIn("Traceback", outcome[1])

    def test_evidence_with_a_key_given_twice_or_a_non_number_is_refused(self):
        """json.loads keeps the last of two values for one key, so a failed run could read as a pass."""
        text = Path(self.answer()).read_text(encoding="utf-8")
        for words, old, new in (("'status' appears twice", '"status": "pass"', '"status": "fail", "status": "pass"'),
                                ("'sha256_after' appears twice", '"sha256_after": ', '"sha256_after": "x", "sha256_after": '),
                                ("NaN is not a JSON number", '"status": "pass"', '"status": "pass", "x": NaN')):
            with self.subTest(words=words):
                self.assertIn(old, text)
                bad = self.write("evidence/twice.json", text.replace(old, new, 1))
                self.refused(self.readiness(evidence=[bad]), words)

    def test_the_report_never_overwrites_an_input_and_a_candidate_is_named_once(self):
        evidence = self.answer()
        code, out = run(check_readiness, ["--profile", self.dir / "readiness.toml", "--evidence", evidence,
                                          "--report", evidence, self.cand])
        self.assertEqual(code, 2, out)
        self.assertIn("report would overwrite an input", out)
        code, out = run(check_readiness, ["--profile", self.dir / "readiness.toml", "--evidence", evidence,
                                          self.cand, self.cand])
        self.assertEqual(code, 2, out)
        self.assertIn("candidate named twice", out)
        self.refused(self.readiness(as_of="tomorrow"), "--as-of must be a date")


class ReviewFindings(ReadinessCase):
    def test_one_contract_file_spelled_two_ways_still_takes_one_role(self):
        for spelling in ("./held-out/../contracts/cq1.toml", "contracts//cq1.toml", "./contracts/cq1.toml"):
            with self.subTest(spelling=spelling):
                self.profile(uses=[{"id": USE, "critical": ["contracts/cq1.toml"], "held_out": [spelling],
                                    "noncritical": []}])
                code, out, report = self.readiness()
                self.assertEqual((code, report), (2, None), out)
                self.assertIn("lists", out)
                self.assertIn("twice", out)
        os.link(self.dir / "contracts/cq1.toml", self.dir / "contracts/cq1-hard.toml")
        (self.dir / "contracts/cq1-link.toml").symlink_to("cq1.toml")   # beside it, so it reaches the same query
        with self.subTest(spelling="contracts/cq1-link.toml"):
            self.profile(uses=[{"id": USE, "critical": ["contracts/cq1.toml"], "held_out": ["contracts/cq1-link.toml"],
                                "noncritical": []}])
            code, out, report = self.readiness()
            self.assertEqual((code, report), (2, None), out)
            self.assertIn("lists", out)
            self.assertIn("twice", out)
        spellings = ["held-out/../contracts/cq1.toml", "contracts/cq1-hard.toml", "contracts/cq1-link.toml"]
        if (self.dir / "contracts/CQ1.TOML").exists():   # a case-insensitive file system, such as default APFS
            spellings.append("contracts/CQ1.TOML")
        for spelling in spellings:
            with self.subTest(across_uses=spelling):
                self.profile(uses=[{"id": USE, **PROFILE},
                                   {"id": "other", "critical": [spelling], "held_out": ["held-out/ho1.toml"],
                                    "noncritical": []}])
                self.assertStatus(self.readiness(), 0, "ready-for-authorization", [])   # one file, two uses

    def test_a_contract_reached_from_a_folder_with_another_query_is_another_check(self):
        (self.dir / "alt").mkdir()
        (self.dir / "alt/cq1.toml").symlink_to(self.dir / "contracts/cq1.toml")
        self.write("alt/queries/cq1.rq", CONTRACTS["contracts/cq7.toml"][1])   # the same name, another query
        for order in (["contracts/cq1.toml", "alt/cq1.toml"], ["alt/cq1.toml", "contracts/cq1.toml"]):
            with self.subTest(order=order):
                self.profile(uses=[{"id": USE, **PROFILE, "critical": [order[0]]},
                                   {"id": "other", "critical": [order[1]], "held_out": ["held-out/ho1.toml"],
                                    "noncritical": []}])
                code, out, report = self.readiness()
                self.assertEqual((code, report), (2, None), out)
                self.assertIn("question CQ1 has two contracts", out)
        (self.dir / "alt/queries/cq1.rq").unlink()
        for order in (["contracts/cq1.toml", "alt/cq1.toml"], ["alt/cq1.toml", "contracts/cq1.toml"]):
            with self.subTest(missing_query=order):
                self.profile(uses=[{"id": USE, **PROFILE, "critical": [order[0]]},
                                   {"id": "other", "critical": [order[1]], "held_out": ["held-out/ho1.toml"],
                                    "noncritical": []}])
                code, out, report = self.readiness()
                self.assertEqual((code, report), (2, None), out)
                self.assertIn("cannot read query", out)

    def test_a_nul_byte_in_a_contract_path_is_refused(self):
        path = self.profile()
        text = path.read_text(encoding="utf-8")
        self.assertIn("'contracts/cq7.toml'", text)
        path.write_text(text.replace("'contracts/cq7.toml'", '"contracts/cq7\\u0000.toml"'), encoding="utf-8", newline="\n")   # a TOML escape
        code, out, report = self.readiness()
        self.assertEqual((code, report), (2, None), out)
        self.assertIn("cannot read contract", out)

    def test_an_empty_optional_argument_is_refused_not_ignored(self):
        for extra, words in ((["--exceptions", ""], "cannot read exceptions"),
                             (["--authorization", ""], "cannot read authorization")):
            with self.subTest(flag=extra[0]):
                code, out, report = self.readiness(extra=extra)
                self.assertEqual((code, report), (2, None), out)
                self.assertIn(words, out)
        code, out, report = self.readiness(as_of="")
        self.assertEqual((code, report), (2, None), out)
        self.assertIn("--as-of must be a date", out)

    def test_a_malformed_report_result_or_exception_entry_is_refused(self):
        good = json.loads(self.answer().read_text(encoding="utf-8"))
        breakages = {
            "pairs its status with the wrong diagnostic": lambda r: r.update(diagnostic="wrong-value"),
            "has no status pass, fail or blocked": lambda r: r.update(status=["pass"]),
            "has no candidate digests": lambda r: r.update(candidates=[{}, {}]),
            "has no contract or query digest": lambda r: r.pop("query_sha256"),
            "has no contract or query digest ": lambda r: r.update(contract_sha256="not-a-digest"),
            "has no contract or query digest  ": lambda r: r.update(query_sha256=""),
            "pairs its status with the wrong diagnostic ": lambda r: r.update(status="fail", diagnostic=""),
            "pairs its status with the wrong diagnostic  ": lambda r: r.update(status="blocked", diagnostic="   "),
        }
        for words, breakage in breakages.items():
            with self.subTest(words=words):
                broken = json.loads(json.dumps(good))
                breakage(broken["results"][0])
                code, out, report = self.readiness(evidence=[self.write("evidence/broken.json", json.dumps(broken))])
                self.assertEqual((code, report), (2, None), out)
                self.assertIn(words.strip(), out)
        code, out, report = self.readiness(extra=["--exceptions", self.write(
            "exceptions.toml", "exceptions = 'readiness-exceptions/1'\nexception = [1]\n")])
        self.assertEqual((code, report), (2, None), out)
        self.assertIn("exception 1 is not a table", out)

    def test_every_authorization_not_applied_is_reported(self):
        self.write("candidate.ttl", CANDIDATE + FALSE_MATCH)
        stale = self.authorization(candidate_sha256=["0" * 64], uses=[USE, "typo-use"])
        code, out, report = self.readiness(extra=["--authorization", stale])
        self.assertEqual((code, self.use(report)["status"]), (1, "blocked"), out)
        self.assertIn("authorization not applied: the authorization names other candidate content (stale)", out)
        self.assertIn("authorization names use typo-use, which the profile does not list: not applied", out)
        self.assertEqual(report["authorization_unknown_uses"], ["typo-use"])

    def test_identifiers_compare_exactly(self):
        self.write("candidate.ttl", CANDIDATE.replace('"25"', '"26"'))
        code, out, report = self.readiness(extra=["--exceptions", self.exceptions({"use": f" {USE} "})])
        self.assertEqual((code, self.use(report)["status"]), (1, "pilot-only"), out)
        self.assertEqual([e["use"] for e in report["unmatched_exceptions"]], [f" {USE} "])

class Templates(ReadinessCase):
    def test_each_template_is_read_once_its_placeholders_are_filled(self):
        templates = Path(__file__).parent.parent / "templates"
        sha = digest(self.cand)
        authorization = (templates / "readiness-authorization.toml").read_text(encoding="utf-8").replace("replace-with-the-use", USE)
        authorization = authorization.replace("baseline_sha256 = 'replace-with-64-hex-digits'",
                                              f"baseline_sha256 = '{self.baseline()}'")
        authorization = authorization.replace("replace-with-64-hex-digits", sha)
        report, _ = self.assertStatus(self.readiness(extra=["--authorization", self.write("auth.toml", authorization)]),
                                      0, "authorized", [])
        self.write("candidate.ttl", CANDIDATE.replace('"25"', '"26"'))
        exceptions = (templates / "readiness-exceptions.toml").read_text(encoding="utf-8").replace("replace-with-the-use", USE)
        exceptions = exceptions.replace("replace-with-64-hex-digits", digest(self.cand))
        report, _ = self.assertStatus(self.readiness(extra=["--exceptions", self.write("exc.toml", exceptions)]),
                                      0, "ready-for-authorization", [])
        self.assertEqual(self.use(report)["exceptions"][0]["state"], "valid")
        self.write("candidate.ttl", CANDIDATE)
        profile = (templates / "readiness-profile.toml").read_text(encoding="utf-8").replace("replace-with-the-use", USE)
        self.write("readiness.toml", profile.replace("noncritical = []", "noncritical = ['contracts/cq7.toml']"))
        code, out, report = self.readiness()
        self.assertEqual((code, self.use(report)["status"]), (0, "ready-for-authorization"), out)


class JudgeProperties(unittest.TestCase):
    def test_judge_use_over_every_small_case(self):
        outcomes = ("pass", "fail", "blocked", "missing-evidence", "stale-evidence", "changed-digest", "conflicting-evidence")
        for required in itertools.product(outcomes, repeat=2):
            for held_out in (0, 1):
                for noncritical in itertools.product(outcomes, (False, True)):
                    for authorization in ("valid", "changed-digest", "baseline-changed", "not-named", "none"):
                        status, reasons = judge_use(list(zip(("A", "B"), required)), held_out,
                                                    [("C", *noncritical)], authorization)
                        self.assertIn(status, STATUSES)
                        required_ok = held_out > 0 and all(o == "pass" for o in required)
                        open_noncritical = noncritical[0] != "pass" and not noncritical[1]
                        self.assertEqual(status == "blocked", not required_ok)
                        self.assertEqual(status == "pilot-only", required_ok and open_noncritical)
                        self.assertEqual(status == "authorized",
                                         required_ok and not open_noncritical and authorization == "valid")
                        self.assertEqual(reasons == [], status == "authorized" or (
                            status == "ready-for-authorization" and authorization in ("not-named", "none")))

    def test_exception_state_checks_scope_before_expiry_before_digest(self):
        day, later = date(2027, 3, 31), date(2027, 4, 1)
        self.assertEqual(exception_state(None, day, later, ["a"], ["b"]), "out-of-scope")
        self.assertEqual(exception_state("critical", day, later, ["a"], ["b"]), "not-eligible")
        self.assertEqual(exception_state("held-out", day, day, ["a"], ["a"]), "not-eligible")
        self.assertEqual(exception_state("noncritical", day, later, ["a"], ["b"]), "expired")
        self.assertEqual(exception_state("noncritical", day, day, ["a"], ["b"]), "changed-digest")
        self.assertEqual(exception_state("noncritical", day, day, ["b", "a"], ["a", "b"]), "valid")

    def test_check_outcome_takes_only_current_results_for_the_exact_candidates(self):
        def result(status="pass", contract="c", query="q", before=("d",), after=None, base="file:///c.ttl"):
            after = before if after is None else after
            return {"status": status, "diagnostic": None, "contract_sha256": contract, "query_sha256": query,
                    "candidates": [{"sha256_before": b, "sha256_after": a, "format": "turtle", "base_iri": base}
                                   for b, a in zip(before, after)]}
        def I(d):
            return identity(d, "turtle", "file:///c.ttl")
        self.assertEqual(check_outcome([], "c", "q", [I("d")]), ("missing-evidence", None))
        self.assertEqual(check_outcome([result(base="file:///elsewhere/c.ttl")], "c", "q", [I("d")]),
                         ("changed-digest", None))   # the same bytes read against another base IRI
        self.assertEqual(check_outcome([result(contract="old")], "c", "q", [I("d")]), ("stale-evidence", None))
        self.assertEqual(check_outcome([result(query="old")], "c", "q", [I("d")]), ("stale-evidence", None))
        self.assertEqual(check_outcome([result(before=("e",))], "c", "q", [I("d")]), ("changed-digest", None))
        self.assertEqual(check_outcome([result(after=("e",))], "c", "q", [I("d")]), ("changed-digest", None))
        self.assertEqual(check_outcome([result(before=("d", "e"))], "c", "q", [I("d")]), ("changed-digest", None))
        self.assertEqual(check_outcome([result(contract="old", status="fail"), result()], "c", "q", [I("d")]),
                         ("pass", None))
        self.assertEqual(check_outcome([result(), result(status="fail")], "c", "q", [I("d")]),
                         ("conflicting-evidence", None))
        self.assertEqual(check_outcome([result(status="maybe")], "c", "q", [I("d")]), ("conflicting-evidence", None))


def judge_up_to_two(r0: bool, r1: bool, held_out: int, n0: bool, e0: bool, n1: bool, e1: bool,
                    authorization: int) -> int:
    """Bounded symbolic check of judge_use: two required checks, two noncritical checks, every authorization.

    A required check passes when its flag is true; a noncritical check passes when n is true and is excused when e
    is true. The condition says the use is authorized only when every required check passes, a held-out case
    exists, every noncritical check passes or is excused, and the authorization is valid: passing checks alone
    never authorize. It also says a failed required check always blocks, whatever the exceptions and authorization.

    pre: 0 <= held_out <= 2
    pre: 0 <= authorization <= 2
    post: (__return__ == 3) == (r0 and r1 and held_out > 0 and (n0 or e0) and (n1 or e1) and authorization == 0)
    post: (__return__ == 0) == (not (r0 and r1 and held_out > 0))
    """
    state = ("valid", "changed-digest", "none")[authorization]
    status, _ = judge_use([("A", "pass" if r0 else "fail"), ("B", "pass" if r1 else "fail")], held_out,
                          [("C", "pass" if n0 else "fail", e0), ("D", "pass" if n1 else "fail", e1)], state)
    return STATUSES.index(status)


ASSESSED = ["a", "b"]
LISTINGS = (["a", "b"], ["b", "a"], ["a"], ["a", "a", "b"], ["a", "c"])   # same set, same reordered, subset, extra, other
DAY = date(2027, 1, 1).toordinal()


def where(d, elsewhere=False):
    """The base IRI a candidate is read against; elsewhere puts the same bytes in another folder."""
    return f"file:///{'elsewhere/' if elsewhere else ''}{d}.ttl"


ASSESSED_IDS = [identity(d, "turtle", where(d)) for d in ASSESSED]


def run_candidates(listing, changed, context):
    """The candidates of one run. context 0 reads them as assessed; 1 reads the first from another folder (another
    base IRI); 2 reads the first as another format."""
    return [{"path": f"{d}.ttl", "format": "nt" if context == 2 and i == 0 else "turtle",
             "base_iri": where(d, context == 1 and i == 0), "sha256_before": d,
             "sha256_after": "z" if changed and i == 0 else d} for i, d in enumerate(LISTINGS[listing])]


def symbolic_results(present, current_contract, current_query, listing, changed, context, status):
    """Zero or one report result for a check, built from small choices (see LISTINGS)."""
    if not present:
        return []
    return [{"contract_sha256": "c" if current_contract else "c-old", "query_sha256": "q" if current_query else "q-old",
             "candidates": run_candidates(listing, changed, context),
             "status": ("pass", "fail", "blocked")[status], "diagnostic": None if status == 0 else "no match"}]


def counts_as_pass(present, current_contract, current_query, listing, changed, context, status):
    """The specification, written apart from the code: a pass from the current contract and query, read from exactly
    the assessed candidate content (any order), in the same folders, which did not change during the run."""
    return (present and current_contract and current_query and not changed and context == 0
            and sorted(LISTINGS[listing]) == sorted(ASSESSED) and status == 0)


def one_check_counts_only_an_exact_pass(present: bool, current_contract: bool, current_query: bool, listing: int,
                                       changed: bool, context: int, status: int) -> bool:
    """Part 1 of the never-false-ready proof: check_outcome gives "pass" exactly when the one result counts.

    pre: 0 <= listing < 5 and 0 <= context <= 2 and 0 <= status <= 2
    post: __return__ == counts_as_pass(present, current_contract, current_query, listing, changed, context, status)
    """
    results = symbolic_results(present, current_contract, current_query, listing, changed, context, status)
    return check_outcome(results, "c", "q", ASSESSED_IDS)[0] == "pass"


def exception_valid_only_in_scope(role: int, expires: int, as_of: int, listing: int) -> bool:
    """Part 2: an exception excuses its check only for a noncritical check, through its expiry day, for the exact
    assessed content. role 0 is critical, 1 held-out, 2 noncritical, 3 a check the use does not list.

    pre: 0 <= role <= 3 and 0 <= expires <= 3 and 0 <= as_of <= 3 and 0 <= listing < 5
    post: __return__ == (role == 2 and expires >= as_of and sorted(LISTINGS[listing]) == sorted(ASSESSED))
    """
    state = exception_state(("critical", "held-out", "noncritical", None)[role], date.fromordinal(DAY + expires),
                            date.fromordinal(DAY + as_of), LISTINGS[listing], ASSESSED)
    return state == "valid"


def authorization_valid_only_when_exact(given: bool, names_use: bool, same_profile: bool, listing: int) -> bool:
    """Part 3: an authorization applies only when it names this use, this profile and the exact assessed content.

    pre: 0 <= listing < 5
    post: __return__ == (given and names_use and same_profile and sorted(LISTINGS[listing]) == sorted(ASSESSED))
    """
    auth = {"uses": [USE if names_use else "another use"], "baseline_sha256": "p" if same_profile else "p-old",
            "candidate_sha256": LISTINGS[listing]} if given else None
    return check_readiness.authorization_state(auth, USE, "p", ASSESSED) == "valid"


SHAPES = ("an exact pass", "a fail", "blocked", "no result", "an older contract", "an older query",
          "other candidate content", "a candidate changed during the run", "the same bytes in another folder",
          "the same bytes read as another format")


def shaped_results(question, shape):
    """Zero or one result for one check, carrying that check's own current digests unless the shape says otherwise.
    Together the shapes reach every outcome check_outcome gives for one result."""
    contract, query, listing, changed, context, status = f"c-{question}", f"q-{question}", 0, False, 0, 0
    if shape == 1:
        status = 1
    elif shape == 2:
        status = 2
    elif shape == 3:
        return []
    elif shape == 4:
        contract = "c-old"
    elif shape == 5:
        query = "q-old"
    elif shape == 6:
        listing = 4
    elif shape == 7:
        changed = True
    elif shape in (8, 9):
        context = shape - 7
    return [{"contract_sha256": contract, "query_sha256": query, "candidates": run_candidates(listing, changed, context),
             "status": ("pass", "fail", "blocked")[status], "diagnostic": None if status == 0 else "no match"}]


AUTHORIZATIONS = ("none", "valid", "another use", "another baseline", "other candidate content")


def never_false_ready(c_shape: int, h_shape: int, n_shape: int, x_on: int, x_use: bool, x_unexpired: bool,
                      x_exact: bool, auth_kind: int) -> int:
    """Part 4, through check_readiness.assess itself: one use with one critical check (C), one held-out check (H)
    and one noncritical check (N), each with its own contract and query digests. Each check's evidence takes one of
    SHAPES, which between them give every outcome of check_outcome for one result. One exception names the check
    x_on (0 C, 1 H, 2 N) for this use or another, unexpired or a day past expiry, for the exact content or a subset.
    The authorization is one of AUTHORIZATIONS. FormalVerdict checks every one of these 120,000 cases; parts 2 and 3
    cover every other expiry, date and listing of an exception and an authorization.
    """
    use = {"id": USE, "critical": ["c.toml"], "held_out": ["h.toml"], "noncritical": ["n.toml"]}
    contracts = {f"{k}.toml": {"question": k.upper(), "contract_file": f"{k}.toml", "contract_sha256": f"c-{k.upper()}",
                               "query_sha256": f"q-{k.upper()}"} for k in "chn"}
    evidence = {q: shaped_results(q, shape) for q, shape in zip("CHN", (c_shape, h_shape, n_shape))}
    exceptions = [{"question": "CHN"[x_on], "use": USE if x_use else "another use", "owner": "o",
                   "expires": date.fromordinal(DAY + (1 if x_unexpired else 0)),
                   "candidate_sha256": LISTINGS[1 if x_exact else 2]}]
    auth = None if auth_kind == 0 else {
        "who": "w", "words": "x", "recorded_in": "r", "uses": [USE if auth_kind != 2 else "another use"],
        "baseline_sha256": "p" if auth_kind != 3 else "p-old", "candidate_sha256": LISTINGS[1 if auth_kind != 4 else 2]}
    verdict = check_readiness.assess(use, contracts, evidence, exceptions, auth, "p", ASSESSED, ASSESSED_IDS,
                                     date.fromordinal(DAY + 1))
    return STATUSES.index(verdict["status"])


class GuardVerifier(unittest.TestCase):
    """verify_guards.py counts only a real counterexample as caught."""

    def test_an_unreadable_or_ambiguous_proof_never_runs(self):
        here = Path(__file__).resolve().parent
        proof = verify_guards.PART_1
        fake = patch.object(contract_report, "run_command", return_value=(0, "", ""))
        with tempfile.TemporaryDirectory() as tmp, fake as command:
            folder = Path(tmp)
            manifest = folder / "readiness-contracts.toml"
            text = (here / manifest.name).read_text(encoding="utf-8")
            source = folder / "test_readiness.py"
            (folder / "other").mkdir()
            shutil.copy(here / source.name, folder / "other")
            other = text.replace("'test_readiness.py'", "'other/test_readiness.py'")
            for changes in (None, "[", text, text + other, other, text.replace("pre: ", "pre: False and ")):
                if changes is not None:
                    manifest.write_text(changes, encoding="utf-8", newline="\n")
                shutil.copy(here / source.name, source)
                if changes == text:
                    source.write_text("def broken(", encoding="utf-8", newline="\n")
                with self.subTest(inventory=str(changes)[:30]):
                    self.assertEqual(verify_guards.run(proof, folder)[0], "unclear")
                    command.assert_not_called()
                command.reset_mock()

    def test_a_failed_launch_or_unreadable_output_does_not_stop_the_remaining_checks(self):
        folder = Path(__file__).resolve().parent
        for proof in (verify_guards.PART_1, verify_guards.PART_4):
            for error in (OSError("launch"), UnicodeDecodeError("utf-8", b"\xff", 0, 1, "bad byte")):
                with self.subTest(proof=proof, error=error), patch.object(contract_report, "run_command", side_effect=error):
                    state, detail = verify_guards.run(proof, folder)
                    self.assertEqual(state, "unclear")
                    self.assertIn(str(error), detail)

    def test_a_report_must_belong_to_the_whole_target(self):
        source = Path(__file__).resolve()
        rows = source.read_text(encoding="utf-8").splitlines()
        start = next(i for i, line in enumerate(rows) if line.startswith("def judge_up_to_two("))
        first, second = [f"{source}:{i+1}: info: Confirmed over all paths.\n"
                         for i in range(start, start + 18) if rows[i].strip().startswith("post:")]
        target = ("crosshair", "test_readiness.judge_up_to_two")
        call = "false when calling judge_up_to_two(True, False, 0, False, False, True, True, 0) (which returns 0)"
        failure = first.replace("info: Confirmed over all paths.", "error: " + call)
        another = second.replace("info: Confirmed over all paths.", "error: " + call.replace("True", "False"))
        fake = patch.object(contract_report, "run_command", return_value=(1, failure + another, ""))
        with self.subTest("first refutation"), fake:
            self.assertEqual(verify_guards.run(target, source.parent), ("counterexample", call))
        for code, out, err, expected in [
            (0, first + second, "", "holds"),
            (0, first, "", "unclear"),
            (0, first + first, "", "unclear"),
            (0, first, second, "unclear"),
            (0, first + second, "warning\n", "unclear"),
            (0, first + second[:-1], "", "unclear"),
            (1, failure + second, "", "counterexample"),
            (1, failure, "", "unclear"),
            (1, failure.replace("True, ", "", 1) + second, "", "unclear"),
            (1, failure.replace("True, ", "1, ", 1) + second, "", "unclear"),
            (1, failure.replace(" (which returns 0)", "") + second, "", "unclear"),
            (1, failure.replace("returns 0", "returns False") + second, "", "unclear"),
            (1, failure.replace(") (which", ") crash() (which") + second, "", "unclear"),
            (1, failure.replace("judge_up_to_two", "other") + second, "", "unclear"),
            (1, failure + second, "crash\n", "unclear"),
            (1, first + second, "", "unclear"),
        ]:
            with self.subTest(code=code, stream=out, err=err):
                fake = subprocess.CompletedProcess([], code, out.encode(), err.encode())
                with patch.object(verify_guards.subprocess, "run", return_value=fake):
                    self.assertEqual(verify_guards.run(target, source.parent)[0], expected)

    def test_only_a_clean_refutation_or_failed_assertion_counts(self):
        ok = "t.py:5: info: Confirmed over all paths."
        bad = "t.py:6: error: false when calling f(1) (which returns True)"
        crash = "t.py:7: error: NameError: name 'x' is not defined"
        cases = {("crosshair", 0, ok): "holds", ("crosshair", 1, bad): "counterexample",
                 ("crosshair", 1, ok + "\n" + bad): "counterexample",
                 ("crosshair", 1, bad + "\n" + crash): "unclear", ("crosshair", 1, crash): "unclear",
                 ("crosshair", 0, "t.py:5: info: Not confirmed."): "unclear", ("crosshair", 0, ""): "unclear",
                 ("unittest", 0, "Ran 1 test in 0.1s\n\nOK"): "holds", ("unittest", 0, "OK"): "unclear",
                 ("unittest", 0, "Ran 0 tests in 0.0s\n\nOK"): "unclear",
                 ("unittest", 0, "Ran 1 test in 0.1s\n\nFAILED (failures=1)\nOK"): "unclear",
                 ("unittest", 1, "AssertionError: 1 != 2\nRan 1 test in 0.1s\n\nFAILED (failures=1)"): "counterexample",
                 ("unittest", 1, "AssertionError: 1 != 2\nFAILED (failures=1)"): "unclear",
                 ("unittest", 1, "AssertionError: 1 != 2\nRan 1 test in 0.1s\n\nFAILED (failures=1, errors=1)"): "unclear",
                 ("unittest", 1, "AssertionError: 1 != 2\nRan 1 test in 0.1s\n\nFAILED (failures=1)\n"
                                 "Exception ignored in atexit callback\nRuntimeError: cleanup"): "unclear",
                 ("unittest", 1, "SyntaxError: invalid syntax\nRan 0 tests in 0.0s\n\nFAILED (errors=1)"): "unclear"}
        for (kind, code, output), expected in cases.items():
            with self.subTest(kind=kind, output=output):
                if kind == "crosshair":
                    locations = {ok: (5,), bad: (6,), ok + "\n" + bad: (5, 6), bad + "\n" + crash: (6, 7), crash: (7,)}
                    target = contract_report.Target(Path("t.py"), "f", locations.get(output, (5,)),
                                                    ("int",), "bool")
                    state, _ = contract_report.classify(target, code, output + "\n" if output else "", "")
                else:
                    state, _ = verify_guards.classify_unittest(code, output)
                self.assertEqual(state, expected)

    def test_one_proof_can_refute_several_subtests(self):
        first = "AssertionError: different contract"
        output = first + "\nAssertionError: stale\nRan 1 test in 0.1s\n\nFAILED (failures=2)"
        self.assertEqual(verify_guards.classify_unittest(1, output), ("counterexample", first))
        for count in (0, 1, 3):
            with self.subTest(count=count):
                incomplete = output.replace("failures=2", f"failures={count}")
                self.assertEqual(verify_guards.classify_unittest(1, incomplete)[0], "unclear")

    def test_a_proof_that_runs_past_the_time_limit_is_unclear(self):
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, "hang.py").write_text("import time, unittest\n\nclass T(unittest.TestCase):\n"
                                               "    def test(self):\n        time.sleep(30)\n", encoding="utf-8", newline="\n")
            limit, verify_guards.TIME_LIMIT = verify_guards.TIME_LIMIT, 1
            try:
                verdict, detail = verify_guards.run(("unittest", "hang"), folder)
            finally:
                verify_guards.TIME_LIMIT = limit
        self.assertEqual(verdict, "unclear")
        self.assertIn("ran past 1 seconds", detail)


class FormalVerdict(unittest.TestCase):
    def test_every_bounded_case_is_ready_only_by_the_rule(self):
        """A use is ready only when its critical and held-out checks each have an exact pass and its noncritical
        check has one or is excused by an exception for this use, unexpired and for the exact content; authorized
        only when, in addition, the authorization is valid. A passing check never authorizes."""
        flags = (False, True)
        shapes = range(len(SHAPES))
        cases = itertools.product(shapes, shapes, shapes, range(3), flags, flags, flags, range(len(AUTHORIZATIONS)))
        count = 0
        for case in cases:
            c_shape, h_shape, n_shape, x_on, x_use, x_unexpired, x_exact, auth_kind = case
            excused = x_on == 2 and x_use and x_unexpired and x_exact
            ready = c_shape == 0 and h_shape == 0 and (n_shape == 0 or excused)
            status = never_false_ready(*case)
            self.assertEqual(status >= 2, ready, case)
            self.assertEqual(status == 3, ready and auth_kind == 1, case)
            count += 1
        self.assertEqual(count, 120000)


if __name__ == "__main__":
    unittest.main()
