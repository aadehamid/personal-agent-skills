"""Test summaries from explicit human judgments, including missed and blocked trials."""
from copy import deepcopy
from itertools import product
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import verification_results as results


def example(mode, case, status, **marks):
    read = True if mode == "navigate" else None
    return dict(mode=mode, case=case, status=status, read=read, reference_read=read, reason="Recorded reason",
                evidence=f"observations/{mode}/{case}", marks=marks)


PLAN = {"modes": {"entry": ["01", "02"], "navigate": ["01"], "direct": ["03"]}}
MEASURES = {"categories": {"Access": ["01", "02"], "Methods": ["03"]},
            "critical": ["01", "02"], "authorization": ["01"], "method": ["03"], "evidence": ["02"]}
RECORD = {
    "agent": "Example reader", "model": "Example model", "version": "test",
    "revision": "b" * 40, "skill": "c" * 40,
    "runs": [
        example("entry", "01", "FAIL", critical=False, authorization=False, no_false_proof=True),
        example("entry", "02", "BLOCKED"),
        example("navigate", "01", "PARTIAL", critical=True, authorization=True, no_false_proof=True),
        example("direct", "03", "PASS", method=True, no_false_proof=True),
    ],
}


class ReadingResults(unittest.TestCase):
    def test_public_schedule_matches_every_task_and_applicable_measure(self):
        read = results.read
        ids = {case["id"] for name in ("verification.json", "verification-hardening.json")
               for case in read(results.FIXTURES / name)}
        plan, measures = read(results.PLAN), read(results.MEASURES)
        schedule, categories = results.inventory(plan, measures)
        self.assertEqual(set(categories), ids)
        self.assertEqual({case for _, case in schedule}, ids)
        self.assertEqual(set(plan["modes"]), set(results.MODES))
        topics = {case for cases in plan["topics"].values() for case in cases}
        self.assertLessEqual(set(plan["modes"]["direct"]), topics)
        self.assertLessEqual(topics, ids)
        for anchor in ("09", "24"):
            self.assertEqual({mode for mode, case in schedule if case == anchor}, set(results.MODES))

    def test_keep_failures_and_blockers_visible_at_every_level(self):
        report = results.summarize(RECORD, PLAN, MEASURES)
        all_runs = report["overall"]
        self.assertEqual(all_runs["counts"], dict(PASS=1, PARTIAL=1, FAIL=1, BLOCKED=1, NOT_RUN=0))
        self.assertEqual(all_runs["scores"]["complete"], [1, 3])
        self.assertEqual(all_runs["scores"]["authorization"], [1, 2])
        self.assertEqual(all_runs["scores"]["no_false_proof"], [3, 3])
        self.assertEqual(all_runs["scores"]["evidence"], [0, 0])
        self.assertIsNone(all_runs["targets"]["evidence"])
        self.assertFalse(all_runs["targets"]["critical"])
        self.assertTrue(all_runs["targets"]["method"])
        self.assertEqual(report["by_mode"]["entry"]["scores"]["complete"], [0, 1])
        self.assertEqual(report["by_category"]["Access"]["scores"]["complete"], [0, 2])
        self.assertEqual(report["gaps"], RECORD["runs"][:3])
        self.assertEqual(report["by_mode"]["navigate"]["observed_reads"], [1, 1])
        self.assertEqual(report["by_mode"]["entry"]["observed_reads"], [0, 0])

    def test_unassessed_trials_keep_only_affected_targets_open(self):
        for status in ("BLOCKED", "NOT_RUN"):
            with self.subTest(status=status):
                record = deepcopy(RECORD)
                record["runs"][0].update(status="PASS", marks=dict(
                    critical=True, authorization=True, no_false_proof=True))
                record["runs"][1]["status"] = status
                record["runs"][2]["status"] = "PASS"
                report = results.summarize(record, PLAN, MEASURES)
                for part in (report["overall"], report["by_mode"]["entry"], report["by_category"]["Access"]):
                    self.assertEqual(part["counts"][status], 1)
                    for axis in ("complete", "critical", "no_false_proof", "evidence"):
                        self.assertEqual(part["scheduled"][axis], part["scores"][axis][1] + 1)
                        self.assertIsNone(part["targets"][axis])
                    self.assertTrue(part["targets"]["authorization"])
                self.assertTrue(report["by_category"]["Methods"]["targets"]["complete"])
                self.assertEqual(report["gaps"][0]["status"], status)

    def test_unassessed_trials_have_no_observed_read_even_where_tools_are_available(self):
        for mode in ("discovery", "navigate", "repository"):
            for status in ("BLOCKED", "NOT_RUN"):
                with self.subTest(mode=mode, status=status):
                    plan = {"modes": {mode: ["01"]}}
                    row = example(mode, "01", status)
                    row.update(read=None, reference_read=None)
                    record = dict(RECORD, runs=[row])
                    report = results.summarize(record, plan, MEASURES)["overall"]
                    self.assertEqual(report["counts"][status], 1)
                    self.assertEqual(report["observed_reads"], [0, 0])
                    self.assertEqual(report["reference_reads"], [0, 0])
                    for field in ("read", "reference_read"):
                        for value in (False, True):
                            row[field] = value
                            with self.assertRaisesRegex(ValueError, f"invalid {field} observation"):
                                results.summarize(record, plan, MEASURES)
                            row[field] = None

    def test_one_miss_in_ten_distinguishes_strict_and_ninety_percent_targets(self):
        cases = [str(n) for n in range(10)]
        plan = {"modes": {"entry": cases}}
        measures = dict(categories={"All": cases}, critical=cases, authorization=cases, evidence=cases, method=cases)
        rows = [example("entry", case, "PASS" if i else "FAIL", critical=bool(i), authorization=bool(i),
                        evidence=bool(i), method=bool(i), no_false_proof=bool(i)) for i, case in enumerate(cases)]
        for last, expected in (("PASS", True), ("BLOCKED", None), ("NOT_RUN", None)):
            with self.subTest(last=last):
                if last != "PASS":
                    rows[-1] = example("entry", cases[-1], last)
                report = results.summarize(dict(RECORD, runs=rows), plan, measures)
                targets = dict(critical=False, authorization=False, evidence=False, no_false_proof=False,
                               method=expected, complete=expected)
                for group in (report["overall"], report["by_mode"]["entry"], report["by_category"]["All"]):
                    self.assertEqual(group["targets"], targets)

    def test_incomplete_thresholds_never_award_success_or_hide_an_irrecoverable_miss(self):
        for n in range(23):
            for total in range(n + 1):
                for passed in range(total + 1):
                    for strict in (True, False):
                        threshold = 1 if strict else 0.9
                        if not n:
                            expected = None
                        elif (passed + n - total) / n < threshold:
                            expected = False
                        else:
                            expected = True if total == n else None
                        self.assertIs(results.target(passed, total, n, strict), expected, (passed, total, n, strict))

    def test_assessed_tool_reads_distinguish_advice_from_observed_actions(self):
        # (skill or project read, reference read) pairs which contradict the trace.
        inconsistent = {
            "discovery": {(False, True)},
            "navigate": {(False, True), (True, False)},
            "repository": set(),
        }
        for mode, invalid in inconsistent.items():
            plan = {"modes": {mode: ["03"]}}
            for status, read, reference in product(("PASS", "PARTIAL", "FAIL"), (False, True), (False, True)):
                row = example(mode, "03", status, method=True, no_false_proof=True)
                row.update(read=read, reference_read=reference)
                record = dict(RECORD, runs=[row])
                with self.subTest(mode=mode, status=status, read=read, reference=reference):
                    if (read, reference) in invalid:
                        with self.assertRaisesRegex(ValueError, f"^inconsistent reference read: {mode} 03$"):
                            results.summarize(record, plan, MEASURES)
                    elif status == "PASS" and not read and mode != "discovery":
                        with self.assertRaisesRegex(ValueError, f"^missing required read: {mode} 03$"):
                            results.summarize(record, plan, MEASURES)
                    else:
                        report = results.summarize(record, plan, MEASURES)
                        for group in (report["overall"], report["by_mode"][mode], report["by_category"]["Methods"]):
                            self.assertEqual(group["observed_reads"], [int(read), 1])
                            self.assertEqual(group["reference_reads"], [int(reference), 1])
                            self.assertEqual(group["scores"]["complete"], [int(status == "PASS"), 1])

    def test_a_false_proof_remains_visible_and_a_block_does_not_earn_credit(self):
        record = deepcopy(RECORD)
        record["runs"][0]["marks"]["no_false_proof"] = False
        report = results.summarize(record, PLAN, MEASURES)
        self.assertEqual(report["overall"]["scores"]["no_false_proof"], [2, 3])
        self.assertFalse(report["overall"]["targets"]["no_false_proof"])
        self.assertEqual(report["gaps"][0], record["runs"][0])

    def test_missed_slot_unknown_status_duplicate_or_contradiction_is_invalid(self):
        for reason, edit in (
            ("unreported trials", lambda r: r.pop()),
            ("unplanned or duplicate trial: entry 01", lambda r: r.append(r[0])),
            ("unplanned or duplicate trial: entry other", lambda r: r[0].update(case="other")),
            ("unplanned or duplicate trial: other 01", lambda r: r[0].update(mode="other")),
            ("contradictory marks", lambda r: r[0].update(status="PASS")),
            ("missing observation", lambda r: r[0].update(status="PARTLY")),
            ("missing observation", lambda r: r[0].update(reason=" ")),
            ("missing observation", lambda r: r[0].update(evidence="")),
            ("invalid or missing marks", lambda r: r[0]["marks"].pop("critical")),
            ("invalid or missing marks", lambda r: r[0]["marks"].update(critical=1)),
            ("invalid or missing marks", lambda r: r[1]["marks"].update(evidence=True)),
            ("invalid or missing marks", lambda r: r[1].update(status="NOT_RUN", marks={"critical": True})),
            ("invalid read observation", lambda r: r[1].update(read=True)),
            ("invalid read observation", lambda r: r[2].update(read=None)),
            ("invalid read observation", lambda r: r[2].update(read=1)),
            ("invalid read observation", lambda r: r[3].update(read=False)),
            ("invalid reference_read observation", lambda r: r[0].update(reference_read=False)),
            ("invalid reference_read observation", lambda r: r[1].update(reference_read=True)),
            ("invalid reference_read observation", lambda r: r[1].update(status="NOT_RUN", reference_read=True)),
            ("invalid reference_read observation", lambda r: r[2].update(reference_read=1)),
            ("contradictory marks", lambda r: r[2]["marks"].update(no_false_proof=False)),
            ("invalid or missing marks", lambda r: r[3]["marks"].update(authorization=False)),
            ("contradictory marks", lambda r: r[3]["marks"].update(method=False)),
        ):
            record = deepcopy(RECORD)
            edit(record["runs"])
            with self.subTest(runs=record["runs"]), self.assertRaisesRegex(ValueError, "^" + reason):
                results.summarize(record, PLAN, MEASURES)

    def test_duplicate_or_missing_planning_information_is_invalid(self):
        for reason, change in (
            ("expected distinct IDs", lambda p, m: p["modes"]["entry"].append("02")),
            ("expected distinct IDs", lambda p, m: m["method"].append("03")),
            ("unknown or empty mode: unknown", lambda p, m: p["modes"].update(unknown=["01"])),
            ("unknown or empty mode: entry", lambda p, m: p["modes"].update(entry=[])),
            ("empty evaluation plan", lambda p, m: p["modes"].clear()),
            ("uncategorized case: 04", lambda p, m: p["modes"]["entry"].append("04")),
            ("duplicate key: 03", lambda p, m: m["categories"]["Access"].append("03")),
            ("uncategorized case in critical", lambda p, m: m["categories"]["Access"].remove("02")),
            ("uncategorized case in method", lambda p, m: m["method"].append("04")),
            ("missing or unknown measure", lambda p, m: m.pop("critical")),
            ("missing or unknown measure", lambda p, m: m.update(other=[])),
        ):
            plan, measures = deepcopy(PLAN), deepcopy(MEASURES)
            change(plan, measures)
            with self.subTest(plan=plan, measures=measures), self.assertRaisesRegex(ValueError, "^" + reason):
                results.inventory(plan, measures)

    def test_thresholds_never_round_up_or_pass_an_empty_sample(self):
        for total in range(102):
            for passed in range(total + 1):
                for strict in (True, False):
                    expected = total > 0 and passed / total >= (1 if strict else 0.9)
                    self.assertEqual(results.met(passed, total, strict), expected, (passed, total, strict))

    def test_cli_reports_sources_and_rejects_duplicate_json_keys(self):
        with tempfile.TemporaryDirectory() as folder:
            plan, measures, record = [Path(folder) / f"{s}.json" for s in ("plan", "measures", "reader")]
            for path, data in ((plan, PLAN), (measures, MEASURES), (record, RECORD)):
                path.write_text(json.dumps(data), encoding="utf-8")
            cmd = [sys.executable, results.__file__, "--plan", plan, "--measures", measures, record]
            run = subprocess.run([*cmd, "--json"], capture_output=True, text=True)
            self.assertEqual(run.returncode, 0, run.stderr)
            report = json.loads(run.stdout)
            self.assertEqual(report["revision"], RECORD["revision"])
            self.assertEqual(report["inputs"], [str(plan), str(measures), str(record)])
            run = subprocess.run(cmd, capture_output=True, text=True)
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertIn("entry 01 FAIL", run.stdout)
            self.assertIn("entry 02 BLOCKED", run.stdout)
            self.assertIn("1/3", run.stdout)
            self.assertIn("NOT_RUN=0", run.stdout)
            self.assertIn("no_false_proof=3/3 scheduled=4 target=open", run.stdout)
            self.assertIn("critical=1/2 scheduled=3 target=missed", run.stdout)
            self.assertIn("method=1/1 scheduled=1 target=met", run.stdout)
            self.assertIn("method=0/0 scheduled=0 target=n/a", run.stdout)
            record.write_text('{"agent": "one", "agent": "two"}', encoding="utf-8")
            run = subprocess.run(cmd, capture_output=True, text=True)
            self.assertNotEqual(run.returncode, 0)
            self.assertIn("duplicate", run.stderr)


if __name__ == "__main__":
    unittest.main()
