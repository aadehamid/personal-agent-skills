"""Tests for conclusions.py through its command line, and for its rule for an answer over every combination.

Run: uv run --no-project --python=">=3.11" python -m unittest test_conclusions
"""
import copy
import itertools
import json
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path

import conclusions
from test_identities import toml

HERE = Path(__file__).resolve().parent
TOOL, TEMPLATE = HERE / "conclusions.py", HERE.parent / "templates/conclusions.toml"
LARGE = {"predicate": "has-size", "subject": "?loan", "object": "large"}
SECURED = {"predicate": "secured-by", "subject": "?loan", "object": "city"}
NEEDS = {"predicate": "needs", "subject": "?loan", "object": "two"}
CITY = {"id": "city", "statement": "a loan to a city needs one approval", "if": [SECURED]}


def predicate(name, start, end, **more):
    return {"id": name, "meaning": "m", "from": [start], "to": [end], "one_way": True, "says": "fact",
            "evidence": ["source statement", "observed event"], "example": ["loan-1", "large"],
            "counterexample": ["large", "loan-1"], **more}


class Ledger:
    """Two sources each give a rule that a large loan needs two approvals, unless a city secures it. loan-1 is large."""

    def __init__(self, case):
        folder = tempfile.TemporaryDirectory()
        case.addCleanup(folder.cleanup)
        self.case, self.dir = case, Path(folder.name)
        self.data = {
            "conclusions": "ontology-conclusions/1", "id": "L1",
            "source": [{"id": s, "title": f"Secret {s}", "recorded": "2026-02-01"}
                       for s in ("policy", "audit", "system")],
            "predicate": [
                predicate("has-size", "loan", "size"),
                predicate("secured-by", "loan", "body", example=["loan-1", "city"], counterexample=["city", "loan-1"]),
                predicate("needs", "loan", "approval", says="obligation", evidence=["source statement"],
                          example=["loan-1", "two"], counterexample=["two", "loan-1"]),
                predicate("reports-to", "person", "person", example=["bea", "ana"], counterexample=["ana", "bea"]),
                predicate("knows", "person", "person", one_way=False, example=["bea", "ana"],
                          counterexample=["ana", "ana"])],
            "thing": [{"id": i, "kind": k} for i, k in (
                ("loan-1", "loan"), ("loan-2", "loan"), ("large", "size"), ("city", "body"), ("two", "approval"),
                ("ana", "person"), ("bea", "person"), ("cy", "person"))],
            "statement": [], "rule": [], "completeness": [], "withdrawal": [], "question": []}
        self.state("S1", "has-size", "loan-1", "large")
        self.rule("policy-two@1", source="policy").rule("audit-two@1", source="audit")

    def add(self, table, **fields):
        self.data[table].append(fields)
        return self

    def state(self, name, predicate, subject, thing, **more):
        return self.add("statement", **{
            "id": name, "predicate": predicate, "subject": subject, "object": thing, "origin": "source statement",
            "method": "read", "verdict": "APPROVE", "source": "system", "where": "row 1", "from": "2026-01-01",
            "recorded": "2026-02-01", **more})

    def rule(self, name, **more):
        rule = {"id": name, "if": [LARGE], "then": NEEDS, "source": "policy", "where": "p. 1", "approved_by": "steward",
                "decision": "D1", "from": "2026-01-01", "recorded": "2026-02-01", "exception": [CITY], **more}
        return self.add("rule", **{k: v for k, v in rule.items() if v is not None})

    def withdraw(self, name, day="2026-03-01"):
        return self.add("withdrawal", id=name, recorded=day, by="steward", why="a mistake")

    def complete(self, predicate="secured-by", **more):
        return self.add("completeness", **{
            "id": "C1", "predicate": predicate, "source": "system", "where": "every row", "approved_by": "owner",
            "from": "2026-01-01", "recorded": "2026-02-01", **more})

    def ask(self, *about, on="2026-02-10", known="2026-02-10", **more):
        about = about or ("needs", "loan-1", "two")
        return self.add("question", id=f"Q{len(self.data['question']) + 1}",
                        **dict(zip(("predicate", "subject", "object"), about)), on=on, known=known, **more)

    def report(self, name=None, previous=None):
        name = name or f"report-{len(list(self.dir.iterdir()))}.json"
        (self.dir / "ledger.toml").write_text("\n".join(f"{k} = {toml(v)}" for k, v in self.data.items()),
                                              encoding="utf-8", newline="\n")
        r = subprocess.run([sys.executable, str(TOOL), "--ledger", "ledger.toml", "--report", name,
                            *(["--previous", previous] if previous else [])], cwd=self.dir, capture_output=True,
                           text=True, encoding="utf-8")
        self.case.assertNotIn("Traceback", r.stderr)
        path = self.dir / name
        self.case.assertEqual(path.exists(), r.returncode != 2, r.stdout)
        return r.returncode, r.stdout, json.loads(path.read_text(encoding="utf-8")) if r.returncode != 2 else None


class Base(unittest.TestCase):
    def setUp(self):
        self.book = Ledger(self)

    def answers(self, book=None):
        """For each question, the answer as known then and the answer now."""
        _, out, report = (book or self.book).report()
        self.assertIsNotNone(report, out)
        return [(a["as_known"]["answer"], a["now"]["answer"]) for a in report["answers"]]

    def first(self):
        code, out, report = self.book.report()
        self.assertIsNotNone(report, out)
        return report["answers"][0], report["to_review"], out

    def refused(self, *words, book=None):
        code, out, _ = (book or self.book).report()
        self.assertEqual(code, 2, out)
        self.assertEqual(len(out.strip().splitlines()), 1, out)
        for w in words:
            self.assertIn(w, out)
        self.assertNotIn("Secret", out)


class TwoSources(Base):
    def test_a_conclusion_outlives_one_of_its_two_sources_and_its_history_stays(self):
        self.book.complete().withdraw("policy").ask()
        answer, review, out = self.first()
        then, now = answer["as_known"], answer["now"]
        self.assertEqual((then["answer"], now["answer"], review), ("supported", "supported", []))
        self.assertEqual([[s["rule"] for s in a["steps"][0]["for"]] for a in (then, now)],
                         [["policy-two@1", "audit-two@1"], ["audit-two@1"]])
        self.assertEqual((then["needs"], now["needs"]), (["system"], ["audit", "system"]))
        self.assertEqual(now["steps"][0]["not_counted"], [
            {"id": "policy-two@1", "source": "policy", "why": "its source policy was withdrawn on 2026-03-01"}])
        self.assertIn("not counted: policy-two@1, from policy: its source policy was withdrawn on 2026-03-01", out)

    def test_a_conclusion_goes_with_its_last_source(self):
        self.book.complete().withdraw("policy").withdraw("audit", "2026-03-02").ask().ask(known="2026-03-01")
        self.assertEqual(self.answers(), [("supported", "unknown")] * 2)
        self.assertIn("Q1: known on 2026-02-10 it was supported; by all that is recorded now it is unknown",
                      self.first()[1])

    def test_a_copy_is_no_second_source(self):
        self.book.data["source"].append({"id": "copy", "title": "t", "recorded": "2026-02-01", "copy_of": "policy"})
        self.book.data["rule"][1]["source"] = "copy"
        self.book.complete().withdraw("policy").ask()
        answer, _, out = self.first()
        self.assertEqual(answer["as_known"]["needs"], ["policy", "system"])
        self.assertEqual((answer["as_known"]["copies"], answer["now"]["answer"]), ({"copy": "policy"}, "unknown"))
        self.assertIn("inferred by audit-two@1, from copy, a copy of policy, because", out)
        self.book.withdraw("audit-two@1").data["rule"].pop(0)
        self.book.data["withdrawal"].pop()
        self.assertEqual(self.first()[0]["as_known"]["needs"], ["policy", "system"])   # the original, not its copy
        self.assertIn("its source copy: its original policy was withdrawn", out)

    def test_a_copy_of_a_copy_is_traced_to_its_original(self):
        for name, of in (("copy", "policy"), ("intranet", "copy"), ("wiki", "copy")):
            self.book.data["source"].append({"id": name, "title": "t", "recorded": "2026-02-01", "copy_of": of})
        self.book.data["rule"][0]["source"] = "intranet"
        self.book.rule("waiver@1", source="wiki", then={**NEEDS, "holds": False}, overrides=["policy-two@1"],
                       exception=None, no_exceptions="n").withdraw("audit-two@1").complete().ask()
        answer, _, out = self.first()
        self.assertEqual(answer["now"]["copies"], {"intranet": "copy", "wiki": "copy", "copy": "policy"})
        self.assertIn("not counted: policy-two@1, from intranet, a copy of copy, a copy of policy: waiver@1 (from "
                      "wiki, a copy of copy, a copy of policy) goes before it", out)

    def test_a_rule_that_one_exception_blocks_still_shows_an_open_one(self):
        self.book.data["rule"].pop()
        self.book.data["rule"][0]["exception"].append({"id": "other", "statement": "s", "if": [
            {"predicate": "knows", "subject": "ana", "object": "bea"}]})
        self.book.state("S2", "secured-by", "loan-1", "city").ask()
        out = self.first()[2]
        self.assertRegex(out, "not counted: policy-two@1, from policy: its exception [^ ]+ applies: .*; its exception "
                              "other is open")

    def test_two_statements_of_two_sources_stand_apart(self):
        self.book.state("S2", "has-size", "loan-1", "large", source="audit").ask("has-size", "loan-1", "large")
        answer, _, out = self.first()
        self.assertEqual((answer["as_known"]["answer"], answer["as_known"]["needs"]), ("supported", []))
        self.assertIn("no single source decides it", out)

    def test_a_statement_or_a_rule_can_be_withdrawn_alone(self):
        for name, left in (("policy-two@1", "supported"), ("S1", "unknown")):
            with self.subTest(name):
                self.assertEqual(self.answers(Ledger(self).withdraw(name).ask()), [("supported", left)])


class Kinds(Base):
    def test_what_a_source_says_and_what_a_rule_infers_are_told_apart(self):
        self.book.data["statement"][0]["origin"] = "observed event"
        self.book.ask()
        steps = self.first()[0]["as_known"]["steps"]
        self.assertEqual([s["about"] for s in steps[:2]], [["needs", "loan-1", "two"], ["has-size", "loan-1", "large"]])
        self.assertEqual(steps[0]["for"][0]["premises"], [["has-size", "loan-1", "large", True]])
        self.assertNotIn("origin", steps[0]["for"][0])
        self.assertEqual(steps[1]["for"], [{"evidence": "S1", "origin": "observed event", "source": "system"}])

    def test_an_obligation_is_no_evidence_that_it_was_met(self):
        self.book.data["predicate"].append(predicate("has", "loan", "approval", example=["loan-1", "two"],
                                                     counterexample=["two", "loan-1"]))
        self.book.ask("has", "loan-1", "two")
        self.assertEqual(self.answers(), [("unknown", "unknown")])
        self.book.rule("done@1", **{"if": [NEEDS], "then": {**NEEDS, "predicate": "has"}})
        self.refused("rule table 3", "infers a fact or a cause from an obligation")
        self.book.data["rule"][2].update({"if": [LARGE], "exception": [{**CITY, "if": [{**NEEDS, "holds": False}]}]})
        self.refused("rule table 3", "from an obligation, or from its absence")

    def test_frequency_and_sequence_show_no_obligation_and_no_cause(self):
        needs = self.book.data["predicate"][2]
        needs["evidence"] = ["observed pattern"]
        self.refused("predicate table 3", "shows no obligation and no cause")
        needs.update(says="cause", evidence=["source statement"])
        self.refused("rule table 1", "infers a cause from facts alone")
        self.book.data["rule"][0]["if"].append({**NEEDS, "holds": False})
        self.refused("rule table 1", "infers a cause from facts alone")

    def test_an_obligation_reaches_no_fact_through_a_cause(self):
        self.book.data["predicate"].append(predicate("leads-to", "loan", "approval", says="cause", evidence=[
            "source statement"], example=["loan-1", "two"], counterexample=["two", "loan-1"]))
        leads = {"predicate": "leads-to", "subject": "?loan", "object": "two"}
        self.book.ask().rule("r@1", **{"if": [NEEDS, leads]}, then=leads)
        self.refused("rule table 3", "from an obligation")

    def test_an_obligation_that_rests_on_a_pattern_is_listed(self):
        self.book.data["predicate"][0]["evidence"].append("observed pattern")
        self.book.data["statement"][0]["origin"] = "observed pattern"
        self.book.ask().ask("has-size", "loan-1", "large")
        answer, review, _ = self.first()
        self.assertEqual(answer["as_known"]["answer"], "supported")
        self.assertEqual([x[:58] for x in review if "pattern" in x],
                         ["Q1: S1 is an observed pattern behind the obligation loan-1"])

    def test_a_pattern_that_only_stops_an_obligation_is_shown_and_not_listed(self):
        self.book.data["predicate"][1]["evidence"].append("observed pattern")
        self.book.state("S2", "secured-by", "loan-1", "city", origin="observed pattern").ask()
        answer, review, out = self.first()
        self.assertEqual((answer["as_known"]["answer"], review), ("unknown", []))
        self.assertIn("loan-1 secured-by city: observed pattern S2, from system", out)

    def test_a_pattern_behind_a_no_that_an_obligation_rests_on_is_listed(self):
        self.book.data["predicate"][1]["evidence"].append("observed pattern")
        self.book.data["predicate"].append(predicate("small", "loan", "size"))
        bare = {"exception": None, "no_exceptions": "n"}
        self.book.data["rule"] = []
        small = {**LARGE, "predicate": "small"}
        self.book.rule("s@1", then=small).rule("n@1", **{"if": [LARGE, {**small, "holds": False}]}, **bare)
        self.book.complete("small").state("S2", "secured-by", "loan-1", "city", source="audit",
                                          origin="observed pattern").withdraw("S2").ask()
        answer, review, _ = self.first()
        self.assertEqual((answer["as_known"]["answer"], answer["now"]["answer"]), ("supported", "unknown"))
        self.assertEqual([x for x in review if "pattern" in x], [
            "Q1: S2 is an observed pattern behind the obligation loan-1 needs two, which is supported; check that no "
            "rule on the way comes from how often it happens"])

    def test_a_cause_that_rests_on_a_pattern_is_listed_when_the_question_is_about_a_fact(self):
        ends = {"example": ["loan-1", "two"], "counterexample": ["two", "loan-1"]}
        self.book.data["predicate"][0]["evidence"].append("observed pattern")
        self.book.data["statement"][0]["origin"] = "observed pattern"
        self.book.data["predicate"] += [
            predicate("leads-to", "loan", "approval", says="cause", evidence=["source statement"], **ends),
            predicate("brings", "loan", "approval", says="cause", evidence=["source statement"], **ends),
            predicate("has", "loan", "approval", **ends)]
        leads, brings, has = ({**NEEDS, "predicate": p} for p in ("leads-to", "brings", "has"))
        bare = {"exception": None, "no_exceptions": "n"}
        self.book.state("S2", "leads-to", "loan-1", "two").rule("b@1", **{"if": [LARGE, leads]}, then=brings, **bare)
        self.book.rule("h@1", **{"if": [brings]}, then=has, **bare).ask("has", "loan-1", "two")
        answer, review, _ = self.first()
        self.assertEqual(answer["as_known"]["answer"], "supported")
        self.assertEqual([x[:69] for x in review], [
            "Q1: S1 is an observed pattern behind the cause loan-1 brings two, whi"])

    def test_a_predicate_says_which_evidence_it_accepts(self):
        self.book.ask().state("S2", "has-size", "loan-2", "large", origin="model suggestion")
        self.refused("statement table 2", "does not accept as evidence")

    def test_only_a_reviewed_statement_counts(self):
        for verdict, answer in (("APPROVE", "supported"), ("STAND", "supported"), ("HOLD", "unknown")):
            with self.subTest(verdict):
                self.book.data["question"], self.book.data["statement"][0]["verdict"] = [], verdict
                self.book.ask("has-size", "loan-1", "large")
                self.assertEqual(self.answers()[0][0], answer)
        self.assertIn("Q1: S1 is not counted: it waits for a verdict", self.first()[1])


class Direction(Base):
    def test_a_statement_written_backwards_is_refused(self):
        self.book.ask().state("S2", "has-size", "large", "loan-2")
        self.refused("statement table 2", "is written backwards")

    def test_a_rule_and_a_question_written_backwards_are_refused(self):
        self.book.ask("needs", "two", "loan-1")
        self.refused("question table 1", "is written backwards")
        self.book.data["question"] = []
        self.book.ask().data["rule"][0]["then"] = {"predicate": "needs", "subject": "two", "object": "?loan"}
        self.refused("rule table 1 then 1", "is written backwards")

    def test_an_end_of_another_kind_is_refused(self):
        self.book.ask().state("S2", "has-size", "ana", "large")
        self.refused("statement table 2", "has an end of a kind")

    def test_a_reversal_between_two_of_one_kind_is_caught_by_the_counterexample(self):
        self.book.ask().state("S2", "reports-to", "ana", "bea")
        self.refused("statement table 2", "gives the counterexample")

    def test_both_directions_of_a_one_way_predicate_are_unresolved(self):
        self.book.state("S2", "reports-to", "cy", "ana").state("S3", "reports-to", "ana", "cy", source="audit")
        self.book.ask("reports-to", "cy", "ana").ask("reports-to", "ana", "cy")
        self.assertEqual(self.answers(), [("unresolved", "unresolved")] * 2)
        self.assertIn("against: cy reports-to ana: source statement S3, from audit (it states the opposite direction)",
                      self.first()[2])

    def test_one_direction_rules_out_the_other_only_for_a_one_way_predicate(self):
        for name, answer in (("reports-to", "contradicted"), ("knows", "unknown")):
            with self.subTest(name):
                book = Ledger(self).state("S2", name, "cy", "ana").ask(name, "ana", "cy")
                self.assertEqual(self.answers(book), [(answer, answer)])
                steps = book.report()[2]["answers"][0]["as_known"]["steps"]
                self.assertEqual(len(steps), 2 if name == "reports-to" else 1)

    def test_a_statement_that_waits_in_the_opposite_direction_is_shown(self):
        self.book.state("S2", "reports-to", "cy", "ana").ask("reports-to", "cy", "ana")
        self.book.state("S3", "reports-to", "ana", "cy", verdict="HOLD")
        answer, review, out = self.first()
        self.assertEqual(answer["as_known"]["answer"], "supported")
        self.assertIn("ana reports-to cy: not counted: S3, from system: it waits for a verdict", out)
        self.assertEqual(review, ["Q1: S3 is not counted: it waits for a verdict"])

    def test_a_reversed_statement_fails_the_answer_agreed_before(self):
        self.book.state("S2", "reports-to", "ana", "cy").ask("reports-to", "cy", "ana", expect="supported")
        code, _, report = self.book.report()
        self.assertEqual((code, report["to_review"]), (1, [
            "Q1: the answer is contradicted, and supported was expected"]))

    def test_the_counterexample_is_refused_wherever_it_is_written(self):
        self.book.ask("reports-to", "ana", "bea")
        self.refused("question table 1", "gives the counterexample")
        self.book.data["question"] = []
        pair = {"predicate": "reports-to", "subject": "ana", "object": "bea"}
        for change in ({"then": pair}, {"if": [LARGE, pair]}):
            book = Ledger(self).ask()
            book.data["rule"][0].update(change)
            self.refused("rule table 1", "gives the counterexample", book=book)
        book = Ledger(self).ask()
        book.data["rule"][0]["then"] = {**pair, "holds": False}
        self.assertEqual(self.answers(book)[0][0], "supported")

    def test_a_rule_is_backwards_when_the_kinds_of_its_names_show_it(self):
        for change, words in (
                ({"if": [{"predicate": "reports-to", "subject": "?a", "object": "?loan"}]}, "rule table 1 then"),
                ({"if": [LARGE, {"predicate": "needs", "subject": "?x", "object": "?loan"}]}, "rule table 1 if"),
                ({"if": [LARGE, {"predicate": "reports-to", "subject": "?loan", "object": "ana", "holds": False}]},
                 "rule table 1 if"),
                ({"exception": [{**CITY, "if": [{"predicate": "reports-to", "subject": "?loan", "object": "ana"}]}]},
                 "rule table 1 exception 1")):
            with self.subTest(words):
                book = Ledger(self).ask()
                book.data["rule"][0].update(change)
                self.refused(words, "check the direction", book=book)

    def test_an_inferred_counterexample_counts_for_nothing_and_is_listed(self):
        self.book.state("S2", "knows", "ana", "bea").rule("r@1", exception=None, no_exceptions="n", **{
            "if": [{"predicate": "knows", "subject": "?a", "object": "?b"}],
            "then": {"predicate": "reports-to", "subject": "?a", "object": "?b"}}).ask("reports-to", "bea", "ana")
        answer, review, _ = self.first()
        self.assertEqual(answer["as_known"]["answer"], "unknown")   # not contradicted by a pair that never holds
        self.assertEqual(review, ["r@1 is not counted: ana reports-to bea gives a pair that its predicate rules "
                                  "out; check the rule"])

    def test_a_rejected_conclusion_is_listed_whatever_the_question(self):
        self.book.data["rule"] = []
        self.book.state("S2", "knows", "cy", "cy").state("S3", "knows", "bea", "cy").ask("reports-to", "bea", "cy")
        self.book.rule("r@1", exception=None, no_exceptions="n", then={
            "predicate": "reports-to", "subject": "?a", "object": "?b"}, **{
            "if": [{"predicate": "knows", "subject": "?a", "object": "?b"}]}).ask("reports-to", "bea", "cy")
        answer, review, _ = self.first()
        self.assertEqual((answer["as_known"]["answer"], review), ("supported", [
            "r@1 is not counted: cy reports-to cy gives a pair that its predicate rules out; check the rule"]))

    def test_a_rule_may_say_that_the_counterexample_is_not_so(self):
        never = {"predicate": "reports-to", "subject": "ana", "object": "bea", "holds": False}
        bare = {"exception": None, "no_exceptions": "n"}
        self.book.data["rule"] = []
        self.book.rule("n@1", then=never, **bare).rule("d@1", **{"if": [LARGE, never]}, **bare).ask()
        self.assertEqual(self.answers()[0][0], "supported")

    def test_a_rule_can_relate_a_thing_to_itself_when_both_directions_hold(self):
        know = {"predicate": "knows", "subject": "?a", "object": "?b"}
        self.book.data["rule"] = []
        self.book.data["predicate"].append(predicate("met", "person", "person", one_way=False, example=["bea", "ana"],
                                                     counterexample=["ana", "ana"]))
        self.book.state("S2", "met", "cy", "cy").ask("knows", "cy", "cy")
        self.book.rule("r@1", exception=None, no_exceptions="n", then=know, **{"if": [{**know, "predicate": "met"}]})
        self.assertEqual(self.answers()[0][0], "supported")

    def test_a_rule_relates_nothing_to_itself_by_a_one_way_predicate(self):
        def pair(p, a, b, **more):
            return {"predicate": p, "subject": a, "object": b, **more}
        bare = {"exception": None, "no_exceptions": "n"}
        self.book.data["rule"] = []
        self.book.state("S2", "knows", "cy", "cy").ask("knows", "cy", "ana")
        self.book.rule("r@1", then=pair("reports-to", "?a", "?b"), **{"if": [pair("knows", "?a", "?b")]}, **bare)
        self.book.rule("k@1", then=pair("knows", "cy", "ana"), **{
            "if": [pair("knows", "?a", "?b"), pair("reports-to", "?a", "?b")]}, **bare)
        self.refused("form a circle")
        self.book.data["predicate"].append(predicate("met", "person", "person", one_way=False, example=["bea", "ana"],
                                                     counterexample=["ana", "ana"]))
        self.book.data["rule"][1]["then"] = pair("met", "cy", "ana")
        self.book.data["question"] = []
        self.book.ask("met", "cy", "ana")
        self.assertEqual(self.answers()[0][0], "unknown")   # and not unresolved, as evidence on both sides would be

    def test_a_one_way_predicate_relates_nothing_to_itself(self):
        self.book.ask().state("S2", "reports-to", "cy", "cy")
        self.refused("statement table 2", "relates a thing to itself")


class Exceptions(Base):
    def test_an_exception_with_evidence_blocks_the_rule(self):
        self.book.state("S2", "secured-by", "loan-1", "city").ask()
        answer, _, out = self.first()
        self.assertEqual(answer["as_known"]["answer"], "unknown")
        self.assertIn("not counted: policy-two@1, from policy: its exception city applies: loan-1 secured-by city", out)

    def test_each_exception_that_applies_is_shown(self):
        self.book.data["rule"] = []
        old = {"id": "old", "statement": "s", "if": [{"predicate": "knows", "subject": "ana", "object": "cy"}]}
        self.book.rule("two@1", exception=[CITY, old]).state("S2", "secured-by", "loan-1", "city")
        self.book.state("S3", "knows", "ana", "cy", source="audit").ask()
        out = self.first()[2]
        self.assertIn("two@1, from policy: its exception city applies: loan-1 secured-by city", out)
        self.assertIn("two@1, from policy: its exception old applies: ana knows cy", out)

    def test_a_rule_that_fails_shows_each_part_of_its_if(self):
        def pair(p, a, b, **more):
            return {"predicate": p, "subject": a, "object": b, **more}
        self.book.data["rule"] = []
        self.book.complete("secured-by", source="audit").ask()
        self.book.rule("three@1", exception=None, no_exceptions="n", **{"if": [
            LARGE, {**SECURED, "holds": False}, pair("knows", "ana", "cy"), pair("knows", "cy", "ana")]})
        out = self.first()[2]
        self.assertIn("three@1, from policy: nothing shows that ana knows cy, or that cy knows ana", out)
        self.assertIn("loan-1 secured-by city: no evidence counts as no, by C1, from audit", out)
        self.assertIn("loan-1 has-size large: source statement S1, from system", out)

    def test_a_rule_that_fails_shows_each_statement_that_would_have_fitted(self):
        self.book.data["rule"] = []
        self.book.state("S2", "knows", "bea", "ana", verdict="HOLD", source="audit").ask()
        self.book.rule("r@1", exception=None, no_exceptions="n", then={**NEEDS, "subject": "loan-1"}, **{
            "if": [{"predicate": "knows", "subject": "?who", "object": "ana"}]})
        self.assertIn("bea knows ana: not counted: S2, from audit: it waits for a verdict", self.first()[2])
        self.book.data["statement"][1].update(verdict="APPROVE", until="2026-01-31")
        self.assertIn("bea knows ana: not counted: S2, from audit: it ended on 2026-01-31", self.first()[2])

    def test_an_exception_that_nobody_ruled_out_is_listed(self):
        self.book.ask()
        answer, review, _ = self.first()
        self.assertEqual(answer["as_known"]["answer"], "supported")
        self.assertIn("Q1: policy-two@1 counts although nobody has ruled out its exception city: "
                      "a loan to a city needs one approval", review)
        self.book.state("S2", "secured-by", "loan-1", "city", holds=False)
        self.assertEqual(self.first()[1], [])

    def test_a_rule_waits_while_its_exception_is_unresolved(self):
        self.book.state("S2", "secured-by", "loan-1", "city")
        self.book.state("S3", "secured-by", "loan-1", "city", holds=False, source="audit").ask()
        answer, review, out = self.first()
        self.assertEqual(answer["as_known"]["answer"], "unresolved")
        self.assertIn("Q1: loan-1 secured-by city is unresolved; a person must decide", review)
        self.assertIn("inferred by policy-two@1, from policy, because loan-1 has-size large; it waits for loan-1 "
                      "secured-by city", out)
        self.assertIn("against: loan-1 secured-by city: source statement S3, from audit", out)

    def test_an_exception_needs_all_of_its_parts(self):
        both = {**CITY, "if": [SECURED, {**LARGE, "holds": False}]}
        for r in self.book.data["rule"]:
            r["exception"] = [both]
        self.book.state("S2", "secured-by", "loan-1", "city").ask()
        self.assertEqual((self.answers()[0][0], self.first()[1]), ("supported", []))

    def test_the_explanation_names_what_settled_each_exception(self):
        self.book.state("S2", "secured-by", "loan-1", "city", holds=False).ask()
        answer, _, out = self.first()
        self.assertIn("against: loan-1 secured-by city: source statement S2, from system", out)
        self.assertIn("its exception city is ruled out", out)
        self.book.data["statement"].pop()
        self.book.state("S3", "knows", "ana", "bea", source="audit")
        self.book.rule("z@1", then={**SECURED, "subject": "loan-1"}, exception=None, no_exceptions="n", **{
            "if": [{"predicate": "knows", "subject": "ana", "object": "bea"}]})
        answer, _, out = self.first()
        self.assertEqual((answer["as_known"]["answer"], answer["as_known"]["needs"]), ("unknown", ["policy", "audit"]))
        self.assertIn("loan-1 secured-by city: inferred by z@1, from policy, because ana knows bea", out)
        self.assertIn("ana knows bea: source statement S3, from audit", out)

    def test_a_disagreement_in_an_exception_that_nothing_else_supports_is_shown(self):
        both = {**CITY, "if": [SECURED, {"predicate": "knows", "subject": "ana", "object": "bea"}]}
        for r in self.book.data["rule"]:
            r["exception"] = [both]
        self.book.state("S2", "secured-by", "loan-1", "city")
        self.book.state("S3", "secured-by", "loan-1", "city", holds=False, source="audit").ask()
        answer, review, _ = self.first()
        self.assertEqual(answer["as_known"]["answer"], "supported")   # settling it either way changes nothing
        self.assertIn("Q1: loan-1 secured-by city is unresolved; a person must decide", review)

    def test_a_version_names_each_earlier_exception_that_it_leaves_out(self):
        bare = {"exception": None, "no_exceptions": "n"}
        self.book.ask().rule("policy-two@2", context={"branch": "north"}, drops=["city"], **bare)
        self.book.rule("policy-two@3", **bare)
        self.refused("rule table 4", "must name in drops each exception of any earlier version")
        self.book.data["rule"][3]["drops"] = ["city"]
        self.assertEqual(self.answers()[0][0], "supported")
        self.book.data["rule"][3].pop("no_exceptions")
        self.book.data["rule"][3].update(drops=[], exception=[CITY])
        self.assertEqual(self.answers()[0][0], "supported")

    def test_each_part_of_a_rule_is_judged_by_itself(self):
        """Two parts that could never hold together still wait: the answer claims less than it could, never more."""
        bare = {"exception": None, "no_exceptions": "n"}
        self.book.state("S2", "secured-by", "loan-1", "city").state("S3", "secured-by", "loan-1", "city", holds=False)
        knows = [{"predicate": "knows", "subject": a, "object": b} for a, b in (("ana", "bea"), ("ana", "cy"))]
        fixed = {**SECURED, "subject": "loan-1"}
        self.book.rule("p@1", **{"if": [fixed]}, then=knows[0], **bare)
        self.book.rule("q@1", **{"if": [{**fixed, "holds": False}]}, then=knows[1], **bare)
        self.book.rule("r@1", **{"if": knows}, then={**knows[0], "predicate": "reports-to", "subject": "bea",
                                                     "object": "ana"}, **bare).ask("reports-to", "bea", "ana")
        answer, review, _ = self.first()
        self.assertEqual(answer["as_known"]["answer"], "unresolved")
        self.assertIn("Q1: loan-1 secured-by city is unresolved; a person must decide", review)

    def test_nothing_is_absent_of_a_kind_that_the_predicate_is_not_about(self):
        for name, kinds in (("rated", ["loan", "person"]), ("has", ["loan", "person"]), ("licensed", ["person"])):
            self.book.data["predicate"].append({**predicate(name, "", "size", example=["ana", "large"],
                                                            counterexample=["bea", "large"]), "from": kinds})
        who = {"predicate": "rated", "subject": "?who", "object": "large"}
        self.book.data["rule"] = []
        self.book.rule("l@1", **{"if": [who, {**who, "predicate": "licensed", "holds": False}]}, exception=None,
                       no_exceptions="n", then={**who, "predicate": "has"}).complete("licensed")
        self.book.state("S2", "rated", "cy", "large").state("S3", "rated", "loan-1", "large")
        self.book.ask("has", "loan-1", "large").ask("has", "cy", "large")
        self.assertEqual([a[0] for a in self.answers()], ["unknown", "supported"])

    def test_a_no_about_another_kind_meets_no_condition_and_no_exception(self):
        """The opposite direction of a one-way predicate says nothing about a kind that it does not name."""
        self.book.data["predicate"][1].update({"from": ["loan", "person"], "to": ["body", "loan"]})   # secured-by
        self.book.data["predicate"].append({**predicate("holds", "", "loan", example=["city", "loan-1"],
                                                        counterexample=["city", "loan-2"]), "from": ["body", "person"]})
        near = {"predicate": "holds", "subject": "?b", "object": "?loan"}
        turned = {**SECURED, "subject": "?b", "object": "?loan", "holds": False}
        self.book.data["rule"] = []
        self.book.state("S2", "holds", "city", "loan-1").state("S3", "secured-by", "loan-1", "city")
        self.book.rule("r@1", exception=None, no_exceptions="n", then=NEEDS, **{"if": [near, turned]}).ask()
        self.book.complete("secured-by")
        self.assertEqual(self.answers()[0][0], "unknown")
        self.book.data["rule"] = []
        self.book.rule("r@2", then=NEEDS, exception=[{**CITY, "if": [turned]}], **{"if": [near]})
        answer, review, out = self.first()
        self.assertEqual((answer["as_known"]["answer"], review), ("supported", []))
        self.assertIn("not counted: secured-by: the predicate is not about things of these kinds", out)
        step = next(s for s in answer["as_known"]["steps"] if s["about"] == ["secured-by", "city", "loan-1"])
        self.assertEqual((step["answer"], step["against"], step["complete_by"]), ("unknown", [], []))

    def test_an_exception_that_keeps_a_waiting_rule_from_mattering_is_shown(self):
        self.book.data["rule"] = []
        self.book.state("S2", "secured-by", "loan-1", "city", source="audit")
        self.book.data["statement"][0]["verdict"] = "HOLD"
        self.book.rule("n@1").complete("needs", source="system").ask()
        answer, _, out = self.first()
        self.assertEqual((answer["as_known"]["answer"], answer["as_known"]["needs"]), ("absent", ["audit", "system"]))
        self.assertIn("not counted: n@1, from policy: once what waits is accepted, its exception city "
                      "applies: loan-1 secured-by city", out)
        self.assertIn("loan-1 secured-by city: source statement S2, from audit", out)

    def test_a_rule_that_waits_to_speak_against_a_settled_answer_is_shown(self):
        self.book.data["rule"] = []
        self.book.state("S2", "reports-to", "cy", "ana").state("S3", "knows", "ana", "cy", verdict="HOLD")
        self.book.rule("o@1", exception=None, no_exceptions="n", then={
            "predicate": "reports-to", "subject": "?a", "object": "?b"}, **{
            "if": [{"predicate": "knows", "subject": "?a", "object": "?b"}]}).ask("reports-to", "cy", "ana")
        answer, review, out = self.first()
        self.assertEqual(answer["as_known"]["answer"], "supported")
        self.assertEqual(review, ["Q1: S3 is not counted: it waits for a verdict"])
        self.assertIn("ana reports-to cy: not counted: o@1, from policy: nothing shows that ana knows cy", out)

    def test_what_keeps_the_opposite_direction_from_counting_is_shown(self):
        def pair(p, a, b, **more):
            return {"predicate": p, "subject": a, "object": b, **more}
        self.book.data["rule"] = []
        self.book.state("S2", "reports-to", "cy", "ana").state("S3", "knows", "cy", "bea", source="audit")
        self.book.rule("o@1", exception=None, no_exceptions="n", then=pair("reports-to", "ana", "cy"), **{
            "if": [pair("knows", "cy", "bea", holds=False)]}).complete("knows").ask("reports-to", "cy", "ana")
        answer, _, out = self.first()
        got = answer["as_known"]
        self.assertEqual((got["answer"], got["needs"]), ("supported", ["audit", "system"]))
        self.assertIn("ana reports-to cy: not counted: o@1, from policy: nothing shows that cy knows bea is not", out)
        self.assertIn("cy knows bea: source statement S3, from audit", out)
        self.assertEqual(got["steps"][0]["looks_at"], [["reports-to", "ana", "cy"]])

    def test_a_waiting_statement_behind_the_opposite_direction_is_shown(self):
        self.book.data["rule"] = []
        self.book.state("S2", "knows", "ana", "bea", verdict="HOLD", source="audit").complete("reports-to")
        self.book.rule("o@1", exception=None, no_exceptions="n", then={
            "predicate": "reports-to", "subject": "ana", "object": "cy"}, **{
            "if": [{"predicate": "knows", "subject": "ana", "object": "bea"}]}).ask("reports-to", "cy", "ana")
        answer, review, out = self.first()
        self.assertEqual((answer["as_known"]["answer"], answer["as_known"]["needs"]), ("unknown", ["policy", "audit"]))
        self.assertIn("Q1: S2 is not counted: it waits for a verdict", review)
        self.assertIn("ana reports-to cy: not counted: o@1, from policy: nothing shows that ana knows bea", out)
        self.assertIn("cy reports-to ana: no evidence would count as no, by C1, from system", out)

    def test_a_completeness_entry_that_no_longer_counts_is_shown(self):
        self.book.complete(source="audit").withdraw("audit").ask("secured-by", "loan-1", "city")
        self.assertEqual(self.answers(), [("absent", "unknown")])
        self.assertIn("not counted: C1, from audit: its source audit was withdrawn on 2026-03-01",
                      self.first()[2])
        self.book.state("S2", "secured-by", "loan-1", "city")
        self.assertNotIn("C1", self.first()[2])   # it no longer matters

    def test_versions_are_recorded_in_order(self):
        self.book.ask().rule("policy-two@2", recorded="2026-01-31")
        self.refused("recorded before an earlier version of the same rule")

    def test_a_rule_says_that_it_has_no_exception_or_names_it(self):
        self.book.ask().data["rule"][1].pop("exception")
        self.refused("rule table 2", "needs its exceptions, or no_exceptions")
        self.book.data["rule"][1]["no_exceptions"] = "the steward read page 9"
        self.assertEqual(self.answers()[0][0], "supported")
        self.book.data["rule"][1]["exception"] = [CITY]
        self.refused("rule table 2", "not both")

    def test_a_new_version_cannot_lose_an_exception_unseen(self):
        bare = {"exception": None, "no_exceptions": "n", "recorded": "2026-02-02"}
        self.book.ask().rule("policy-two@2", **bare)
        self.refused("rule table 3", "must name in drops each exception")
        self.book.data["rule"][2]["drops"] = ["city"]
        self.assertEqual(self.answers()[0][0], "supported")
        self.book.data["rule"][2]["drops"] = ["city", "town"]
        self.refused("rule table 3", "and no other")

    def test_a_removed_exception_fails_the_answer_agreed_before(self):
        self.book.state("S2", "secured-by", "loan-1", "city").ask(expect="unknown")
        self.assertEqual(self.first()[1], [])
        self.book.data["rule"][0].pop("exception")
        self.book.data["rule"][0]["no_exceptions"] = "n"
        self.assertIn("Q1: the answer is supported, and unknown was expected", self.first()[1])


class Time(Base):
    def test_from_and_until_include_their_day(self):
        self.book.data["statement"][0].update({"from": "2026-02-05", "until": "2026-02-07"})
        for on in ("2026-02-04", "2026-02-05", "2026-02-07", "2026-02-08"):
            self.book.ask("has-size", "loan-1", "large", on=on)
        self.assertEqual([a for a, _ in self.answers()], ["unknown", "supported", "supported", "unknown"])
        out = self.first()[2]
        self.assertIn("S1, from system: it starts on 2026-02-05", out)
        self.assertIn("S1, from system: it ended on 2026-02-07", out)

    def test_what_was_recorded_later_was_not_known(self):
        self.book.data["statement"][0]["recorded"] = "2026-02-11"
        self.book.ask("has-size", "loan-1", "large").ask("has-size", "loan-1", "large", known="2026-02-11")
        self.assertEqual(self.answers(), [("unknown", "supported"), ("supported", "supported")])
        self.assertIn("S1, from system: recorded only on 2026-02-11", self.first()[2])

    def test_a_withdrawal_counts_from_its_day(self):
        self.book.withdraw("S1", "2026-02-10").ask("has-size", "loan-1", "large", known="2026-02-09")
        self.book.ask("has-size", "loan-1", "large")
        self.assertEqual([a for a, _ in self.answers()], ["supported", "unknown"])

    def test_an_unknown_start_supports_nothing(self):
        self.book.data["statement"][0]["from"] = "unknown"
        self.book.ask("has-size", "loan-1", "large").complete("has-size")
        self.assertEqual(self.answers()[0][0], "unknown")
        self.assertIn("Q1: S1 is not counted: the day it starts is not known", self.first()[1])
        self.book.data["rule"][0]["from"] = "unknown"
        self.refused("rule table 1 from", "must be a date")

    def test_a_new_version_of_a_rule_replaces_the_old_one_from_its_day(self):
        small = {"if": [{**LARGE, "holds": True}, {**SECURED, "holds": True}], "exception": None, "no_exceptions": "n",
                 "drops": ["city"]}
        self.book.data["rule"].pop()
        self.book.rule("policy-two@2", **{**small, "from": "2026-02-06", "until": "2026-02-20",
                                          "recorded": "2026-02-08"})
        for on, known in (("2026-02-05", "2026-02-10"), ("2026-02-06", "2026-02-10"), ("2026-02-06", "2026-02-07"),
                          ("2026-02-21", "2026-02-10")):
            self.book.ask(on=on, known=known)
        self.assertEqual([a for a, _ in self.answers()], ["supported", "unknown", "supported", "unknown"])
        self.assertIn("policy-two@1, from policy: policy-two@2 (from policy) replaces it from 2026-02-06",
                      self.first()[2])
        self.book.withdraw("policy-two@2", "2026-02-09")
        self.assertEqual([a for a, _ in self.answers()], ["supported"] * 4)

    def test_the_source_of_each_new_version_is_shown(self):
        self.book.data["source"].append({"id": "register", "title": "t", "recorded": "2026-02-01"})
        other = {**LARGE, "object": "?size"}
        for name, source in (("policy-two@2", "audit"), ("audit-two@2", "register")):
            self.book.rule(name, source=source, then={**NEEDS, "subject": "loan-2"}, **{"if": [other]})
        self.book.ask()
        answer, _, out = self.first()
        got = answer["as_known"]
        self.assertEqual((got["answer"], got["needs"]), ("unknown", ["audit", "register"]))
        self.assertIn("policy-two@1, from policy: policy-two@2 (from audit) replaces it from 2026-01-01", out)
        self.assertIn("audit-two@1, from audit: audit-two@2 (from register) replaces it from 2026-01-01", out)

    def test_a_new_version_for_one_context_leaves_the_others(self):
        self.book.data["rule"].pop()
        self.book.rule("policy-two@2", context={"branch": "north"}, exception=None, no_exceptions="n", drops=["city"],
                       **{"if": [SECURED]})
        self.book.state("S2", "has-size", "loan-1", "large", context={"branch": "north"})
        self.book.ask().ask(context={"branch": "north"})
        self.assertEqual([a for a, _ in self.answers()], ["supported", "unknown"])


class Context(Base):
    def test_a_statement_holds_only_in_the_context_it_gives(self):
        self.book.data["statement"][0]["context"] = {"branch": "north"}
        for context in ({"branch": "north"}, {"branch": "south"}, {}, {"branch": "north", "role": "lender"}):
            self.book.ask("has-size", "loan-1", "large", context=context)
        self.assertEqual([a for a, _ in self.answers()], ["supported", "unknown", "unknown", "unknown"])
        self.assertIn("S1, from system: it holds in another context", self.first()[2] + self.book.report()[1])

    def test_a_rule_without_a_context_holds_in_each_one(self):
        north = {"branch": "north"}
        self.book.data["statement"][0]["context"] = north
        self.book.ask(context=north)
        self.assertEqual(self.answers()[0][0], "supported")
        for r in self.book.data["rule"]:
            r["context"] = {"branch": "south"}
        self.assertEqual(self.answers()[0][0], "unknown")


class Precedence(Base):
    def two(self, **more):
        self.book.data["rule"].pop()
        return self.book.rule("waiver@1", then={**NEEDS, "holds": False}, source="audit", **more).complete().ask()

    def test_two_rules_that_disagree_are_unresolved(self):
        self.two()
        self.assertEqual(self.answers()[0][0], "unresolved")
        self.assertIn("Q1: loan-1 needs two is unresolved; a person must decide", self.first()[1])

    def test_a_later_rule_does_not_win_by_its_date(self):
        self.two(**{"from": "2026-02-01"})
        self.assertEqual(self.answers()[0][0], "unresolved")

    def test_a_rule_goes_before_another_only_when_it_says_so(self):
        self.two(overrides=["policy-two@1"])
        answer, review, out = self.first()
        self.assertEqual((answer["as_known"]["answer"], review), ("contradicted", []))
        self.assertIn("policy-two@1, from policy: waiver@1 (from audit) goes before it", out)

    def test_a_rule_that_goes_before_must_apply_itself(self):
        self.two(overrides=["policy-two@1"], **{"if": [LARGE, SECURED]})
        self.assertEqual(self.answers()[0][0], "supported")

    def test_a_rule_that_waits_does_not_go_before(self):
        self.two(overrides=["policy-two@1"], exception=None, no_exceptions="n", **{"if": [LARGE, {
            "predicate": "knows", "subject": "ana", "object": "bea"}]})
        self.book.state("S2", "knows", "ana", "bea").state("S3", "knows", "ana", "bea", holds=False)
        steps = self.first()[0]["as_known"]["steps"]
        self.assertEqual((steps[0]["answer"], [x["rule"] for x in steps[0]["for"]]), ("unresolved", ["policy-two@1"]))

    def test_while_a_rule_that_goes_before_waits_the_other_one_waits_too(self):
        def pair(p, a, b, **more):
            return {"predicate": p, "subject": a, "object": b, **more}

        def rule(name, then, *when, **more):
            self.book.rule(name, then=then, exception=None, no_exceptions="n", **{"if": list(when)}, **more)
        self.book.data["rule"] = []
        self.book.data["source"].append({"id": "memo", "title": "t", "recorded": "2026-01-01"})
        self.book.state("S2", "knows", "ana", "cy").state("S3", "knows", "cy", "bea", source="memo")
        self.book.state("S4", "knows", "cy", "bea", holds=False, source="audit")
        rule("first@1", pair("reports-to", "ana", "cy"), pair("knows", "ana", "cy"))
        rule("turned@1", pair("reports-to", "cy", "ana"), pair("knows", "ana", "cy"), overrides=["first@1"])
        rule("waiver@1", pair("reports-to", "cy", "ana", holds=False), pair("knows", "cy", "bea"),
             overrides=["turned@1"])
        rule("then@1", {**NEEDS, "subject": "loan-1"}, pair("knows", "ana", "cy"),
             pair("reports-to", "ana", "cy", holds=False))
        self.book.ask("reports-to", "ana", "cy").ask()
        self.assertEqual([a for a, _ in self.answers()], ["unresolved", "unresolved"])
        self.book.withdraw("audit", "2026-02-02")   # the dispute is settled: the waiver applies
        self.assertEqual([a for a, _ in self.answers()], ["supported", "unknown"])
        out = self.first()[2]
        self.assertIn("cy reports-to ana: not counted: turned@1, from policy: waiver@1 (from policy) goes before", out)
        self.assertIn("cy knows bea: source statement S3, from memo", out)

    def test_a_rule_never_goes_before_evidence(self):
        self.two(overrides=["policy-two@1"]).state("S2", "needs", "loan-1", "two", source="policy")
        self.assertEqual(self.answers()[0][0], "unresolved")

    def test_only_an_earlier_rule_can_be_overridden(self):
        self.book.ask().data["rule"][0]["overrides"] = ["audit-two@1"]
        self.refused("rule table 1", "none in front of it")

    def test_precedence_holds_between_the_two_directions_of_a_one_way_predicate(self):
        knows = {"predicate": "knows", "subject": "?a", "object": "?b"}
        bare = {"if": [knows], "exception": None, "no_exceptions": "n"}
        self.book.rule("r@1", then={**knows, "predicate": "reports-to"}, **bare)
        self.book.rule("q@1", then={"predicate": "reports-to", "subject": "?b", "object": "?a"}, overrides=["r@1"],
                       **bare)
        self.book.state("S2", "knows", "ana", "cy").ask("reports-to", "cy", "ana").ask("reports-to", "ana", "cy")
        self.assertEqual([a for a, _ in self.answers()], ["supported", "contradicted"])


class Missing(Base):
    def test_no_evidence_is_unknown_without_a_completeness_table(self):
        self.book.ask("secured-by", "loan-1", "city")
        self.assertEqual(self.answers(), [("unknown", "unknown")])
        self.book.complete()
        answer, _, out = self.first()
        self.assertEqual((answer["as_known"]["answer"], answer["as_known"]["needs"]), ("absent", ["system"]))
        self.assertIn("no evidence counts as no, by C1, from system", out)

    def test_completeness_has_a_scope_a_period_and_a_source(self):
        for name, more in {"subject": {"subject": "loan-2"}, "ended": {"until": "2026-02-09"},
                           "context": {"context": {"branch": "north"}}, "later": {"recorded": "2026-02-11"},
                           "predicate": {"predicate": "has-size"}}.items():
            with self.subTest(name):
                book = Ledger(self).complete(**more).ask("secured-by", "loan-1", "city")
                self.assertEqual(self.answers(book)[0][0], "unknown")
        self.assertEqual(self.answers(Ledger(self).complete().withdraw("system").ask("secured-by", "loan-1", "city")),
                         [("absent", "unknown")])

    def test_a_statement_that_waits_is_not_nothing(self):
        self.book.complete().state("S2", "secured-by", "loan-1", "city", verdict="HOLD")
        self.book.ask("secured-by", "loan-1", "city")
        self.assertEqual(self.answers()[0][0], "unknown")
        self.book.data["statement"][1]["until"] = "2026-02-09"
        self.assertEqual(self.answers()[0][0], "absent")

    def test_nothing_is_absent_while_a_waiting_statement_could_change_it(self):
        held = {"verdict": "HOLD"}
        self.book.complete("reports-to").state("S2", "reports-to", "ana", "cy", **held).ask("reports-to", "cy", "ana")
        self.assertEqual(self.answers()[0][0], "unknown")   # it would rule the other direction out
        self.book.data["statement"][1]["holds"] = False
        self.assertEqual(self.answers()[0][0], "absent")
        self.book.data["question"], self.book.data["completeness"] = [], []
        self.book.data["statement"][0].update(held)
        self.book.complete("needs").ask()
        self.assertEqual(self.answers()[0][0], "unknown")   # a rule would conclude it
        self.assertIn("Q1: S1 is not counted: it waits for a verdict", self.first()[1])
        self.book.withdraw("S1")
        self.assertEqual(self.answers()[0], ("unknown", "absent"))

    def test_an_unknown_answer_shows_what_is_missing_and_what_decides_it(self):
        self.book.withdraw("system", "2026-02-02").ask()
        answer, _, out = self.first()
        self.assertEqual((answer["as_known"]["answer"], answer["as_known"]["needs"]), ("unknown", []))
        self.assertIn("not counted: S1, from system: its source system was withdrawn on 2026-02-02", out)
        self.book.state("S2", "has-size", "loan-2", "large", source="policy", holds=True)
        self.book.state("S3", "has-size", "loan-2", "large", source="audit", holds=False)
        self.book.ask("has-size", "loan-2", "large")
        got = self.book.report()[2]["answers"][1]["as_known"]
        self.assertEqual((got["answer"], got["needs"]), ("unresolved", ["policy", "audit"]))

    def test_an_unknown_answer_shows_the_rule_that_would_have_led_to_it(self):
        self.book.data["rule"] = []
        self.book.state("S2", "knows", "ana", "bea").rule("a@1", then={**SECURED, "subject": "loan-1"}, **{
            "if": [{"predicate": "knows", "subject": "ana", "object": "bea"}]}, exception=None, no_exceptions="n")
        self.book.rule("b@1", **{"if": [LARGE, SECURED]}, exception=None, no_exceptions="n").ask()
        self.assertEqual(self.answers()[0][0], "supported")
        self.book.withdraw("a@1", "2026-02-02")
        self.assertIn("loan-1 secured-by city: not counted: a@1, from policy: withdrawn on 2026-02-02", self.first()[2])

    def test_a_no_behind_a_premise_names_its_completeness_entry(self):
        self.book.data["rule"] = []
        self.book.rule("r@1", **{"if": [LARGE, {**SECURED, "holds": False}]}, exception=None, no_exceptions="n").ask()
        self.assertIn("loan-1 secured-by city: no evidence counts as no, by C1, from system",
                      self.book.complete().report()[1])

    def test_a_no_can_be_a_premise_only_with_evidence_or_completeness(self):
        self.book.data["rule"] = []
        self.book.rule("r@1", **{"if": [LARGE, {**SECURED, "holds": False}]}, exception=None, no_exceptions="n").ask()
        answer, _, out = self.first()
        self.assertEqual(answer["as_known"]["answer"], "unknown")
        self.assertIn("r@1, from policy: nothing shows that loan-1 secured-by city is not so", out)
        self.book.complete()
        self.assertEqual(self.answers()[0][0], "supported")

    def test_a_source_that_says_no_contradicts(self):
        self.book.state("S2", "has-size", "loan-2", "large", holds=False).ask("has-size", "loan-2", "large")
        self.assertEqual(self.answers()[0][0], "contradicted")


class Rules(Base):
    def test_conclusions_can_rest_on_conclusions(self):
        manages = {"predicate": "reports-to", "subject": "?a", "object": "?b"}
        self.book.state("S2", "knows", "cy", "ana").state("S3", "has-size", "loan-2", "large")
        self.book.rule("a@1", then=manages, exception=None, no_exceptions="n", **{
            "if": [{"predicate": "knows", "subject": "?a", "object": "?b"}]})
        self.book.rule("b@1", then={**NEEDS, "subject": "?l"}, exception=None, no_exceptions="n", **{
            "if": [manages, {"predicate": "has-size", "subject": "?l", "object": "large"}]})
        self.book.data["rule"] = self.book.data["rule"][2:]
        self.book.ask("needs", "loan-2", "two")
        steps = self.first()[0]["as_known"]["steps"]
        self.assertEqual([s["about"] for s in steps], [
            ["needs", "loan-2", "two"], ["reports-to", "cy", "ana"], ["has-size", "loan-2", "large"],
            ["knows", "cy", "ana"], ["reports-to", "ana", "cy"], ["knows", "ana", "cy"]])

    def test_a_rule_waits_only_when_settling_a_point_could_make_it_apply(self):
        def pair(p, a, b):
            return {"predicate": p, "subject": a, "object": b}
        bare = {"exception": None, "no_exceptions": "n"}
        self.book.state("S2", "knows", "ana", "cy").state("S3", "knows", "ana", "cy", holds=False)
        self.book.rule("a@1", then=pair("reports-to", "?a", "?b"), **{"if": [pair("knows", "?a", "?b")]}, **bare)
        self.book.data["rule"] = self.book.data["rule"][2:]
        self.book.rule("b@1", then=NEEDS, **{"if": [LARGE, pair("reports-to", "cy", "ana")]}, **bare).ask()
        self.assertEqual(self.answers()[0][0], "unknown")   # it can only be ruled out, by the opposite direction
        self.book.data["rule"][-1]["if"][1]["holds"] = False
        self.assertEqual(self.answers()[0][0], "unresolved")
        self.book.data["rule"][-1].update({"if": [LARGE]}, exception=[
            {**CITY, "if": [pair("reports-to", "cy", "ana")]}])
        self.book.data["rule"][-1].pop("no_exceptions")
        self.assertEqual(self.answers()[0][0], "supported")   # the exception can never apply either

    def test_an_exception_can_rest_on_a_rule_that_comes_later(self):
        self.book.state("S2", "knows", "ana", "bea").ask()
        self.book.rule("z@1", then={**SECURED, "subject": "loan-1"}, exception=None, no_exceptions="n", **{
            "if": [{"predicate": "knows", "subject": "ana", "object": "bea"}]})
        self.assertEqual(self.answers()[0][0], "unknown")

    def test_rules_that_rest_on_each_other_are_refused(self):
        a, b = ({"predicate": p, "subject": "?a", "object": "?b"} for p in ("knows", "reports-to"))
        bare = {"exception": None, "no_exceptions": "n"}
        self.book.ask().rule("a@1", then=b, **{"if": [a]}, **bare).rule("b@1", then=a, **{"if": [b]}, **bare)
        self.refused("form a circle")
        self.book.data["rule"][3]["from"] = "2026-06-01"   # after the day that the question names
        self.refused("form a circle")
        self.book.data["rule"][2]["until"] = "2026-05-31"   # they are never in force together
        self.assertEqual(self.answers()[0][0], "supported")
        self.book.data["rule"][2].pop("until")
        self.book.data["rule"][2]["context"], self.book.data["rule"][3]["context"] = {"site": "a"}, {"site": "b"}
        self.assertEqual(self.answers()[0][0], "supported")
        self.book.data["rule"][3].pop("context")
        self.refused("form a circle")
        self.book.data["rule"][2].pop("context")
        self.book.withdraw("b@1")
        self.book.data["rule"][3]["recorded"] = "2026-02-20"
        self.assertEqual(self.answers()[0][0], "supported")
        self.book.data["withdrawal"].pop()
        self.book.data["rule"][3]["recorded"] = self.book.data["rule"][2]["recorded"]
        self.book.data["rule"][3].update({"from": "2026-01-01", "if": [a]})
        self.refused("form a circle")

    def test_every_name_in_a_rule_is_fixed_by_its_if(self):
        for change in ({"then": {**NEEDS, "subject": "?other"}},
                       {"if": [LARGE, {**SECURED, "subject": "?x", "holds": False}]},
                       {"exception": [{**CITY, "if": [{**SECURED, "subject": "?x"}]}]}):
            with self.subTest(change):
                book = Ledger(self).ask()
                book.data["rule"][0].update(change)
                self.refused("rule table 1", "no positive part", book=book)


class LaterRuns(Base):
    def setUp(self):
        super().setUp()
        self.book.complete().ask().report("first.json")

    def again(self):
        return self.book.report(previous="first.json")

    def test_later_entries_change_no_earlier_answer(self):
        self.book.withdraw("policy").withdraw("audit")
        self.book.state("S2", "secured-by", "loan-1", "city", recorded="2026-03-01")
        code, out, report = self.again()
        self.assertEqual((code, report["answers"][0]["as_known"]["answer"], report["answers"][0]["now"]["answer"]),
                         (1, "supported", "unknown"), out)

    def test_an_entry_is_neither_changed_nor_removed_nor_dated_back(self):
        def refuse(change, *words):
            saved = copy.deepcopy(self.book.data)
            change(self.book.data)
            code, out, _ = self.again()
            self.assertEqual(code, 2, out)
            for w in words:
                self.assertIn(w, out)
            self.book.data = saved
        refuse(lambda d: d["statement"].pop(), "statement", "changed or gone")
        refuse(lambda d: d["rule"][0].update(where="p. 2"), "rule", "changed or gone")
        refuse(lambda d: d["predicate"][3].update(one_way=False), "predicate", "changed or gone")
        refuse(lambda d: d["question"][0].update(on="2026-02-09"), "question", "changed or gone")
        refuse(lambda d: d.update(id="L2"), "another ledger")
        refuse(lambda d: d["rule"].reverse(), "in another order")
        refuse(lambda d: self.book.rule("new@1", recorded="2026-03-01") and d["rule"].insert(0, d["rule"].pop()),
               "in another order")
        refuse(lambda d: self.book.withdraw("policy", "2026-02-09"), "withdrawal", "dated before the last day")
        self.assertEqual(self.again()[0], 0)

    def test_an_edited_report_is_refused(self):
        good = json.loads((self.book.dir / "first.json").read_text(encoding="utf-8"))
        body = {k: v for k, v in good.items() if k != "digest"}
        rules = dict(reversed(good["tables"]["rule"].items()))   # the digest does not see the order of these
        (self.book.dir / "first.json").write_text(json.dumps({**good, "tables": {**good["tables"], "rule": rules}}),
                                                  encoding="utf-8", newline="\n")
        self.assertEqual(self.again()[0], 0)
        self.book.data["rule"].reverse()
        self.assertEqual(self.again()[0], 2)
        self.book.data["rule"].reverse()
        twice = json.dumps(good)[:-1] + ', "last": "2026-01-01", "last": ' + json.dumps(good["last"]) + "}"
        (self.book.dir / "first.json").write_text(twice, encoding="utf-8", newline="\n")
        self.assertEqual(self.again()[0], 2)
        order = [*reversed(good["rule_order"])]
        (self.book.dir / "first.json").write_text(json.dumps({**good, "rule_order": order}), encoding="utf-8", newline="\n")
        self.assertEqual(self.again()[0], 2)

        def sealed(d):
            return {**d, "digest": conclusions.digest(d)}
        for bad in ({**good, "last": "2026-01-01"}, body, [], sealed({"conclusions": good["conclusions"]}),
                    sealed({**body, "last": 5}), sealed({**body, "last": "2026-2-1"}), sealed({**body, "tables": {}}),
                    sealed({**body, "ledger": 5}), sealed({**body, "conclusions": "x"}),
                    sealed({**body, "rule_order": good["rule_order"][1:]})):
            with self.subTest(str(bad)[:60]):
                (self.book.dir / "first.json").write_text(json.dumps(bad), encoding="utf-8", newline="\n")
                code, out, _ = self.again()
                self.assertEqual((code, "was edited" in out), (2, True), out)


class Input(Base):
    def test_values_that_do_not_fit_are_refused(self):
        cases = {
            "no contract": lambda d: d.update(conclusions="x"), "extra": lambda d: d.update(more=1),
            "no question": lambda d: d.pop("question"), "twice": lambda d: d["thing"].append({"id": "S1", "kind": "x"}),
            "variable id": lambda d: d["thing"].append({"id": "?x", "kind": "x"}),
            "origin": lambda d: d["statement"][0].update(origin="guess"),
            "verdict": lambda d: d["statement"][0].update(verdict="YES"),
            "holds": lambda d: d["statement"][0].update(holds="no"),
            "context": lambda d: d["statement"][0].update(context=["x"]),
            "source": lambda d: d["statement"][0].update(source="other"),
            "source type": lambda d: d["statement"][0].update(source=["policy"]),
            "date": lambda d: d["statement"][0].update({"from": "soon"}),
            "ends first": lambda d: d["statement"][0].update(until="2025-01-01"),
            "unknown thing": lambda d: d["statement"][0].update(subject="loan-9"),
            "variable in a statement": lambda d: d["statement"][0].update(subject="?loan"),
            "says": lambda d: d["predicate"][0].update(says="maybe"),
            "no evidence": lambda d: d["predicate"][0].update(evidence=[]),
            "one_way": lambda d: d["predicate"][0].update(one_way=1),
            "example": lambda d: d["predicate"][0].update(example=["loan-1"]),
            "example turned": lambda d: d["predicate"][0].update(example=["large", "loan-1"],
                                                                 counterexample=["ana", "ana"]),
            "example unknown": lambda d: d["predicate"][0].update(counterexample=["loan-1", "huge"]),
            "example twice": lambda d: d["predicate"][0].update(counterexample=["loan-1", "large"]),
            "version": lambda d: d["rule"][0].update(id="two"), "empty if": lambda d: d["rule"][0].update({"if": []}),
            "then": lambda d: d["rule"][0].update(then=[NEEDS]),
            "exception twice": lambda d: d["rule"][0].update(exception=[CITY, CITY]),
            "nothing to withdraw": lambda d: d["withdrawal"].append(
                {"id": "ana", "recorded": "2026-03-01", "by": "b", "why": "w"}),
            "withdrawn twice": lambda d: d["withdrawal"].extend(
                [{"id": "S1", "recorded": "2026-03-01", "by": "b", "why": "w"}] * 2),
            "withdrawn before": lambda d: d["withdrawal"].append(
                {"id": "S1", "recorded": "2026-01-31", "by": "b", "why": "w"}),
            "expect": lambda d: d["question"][0].update(expect="yes"),
            "copy of a later one": lambda d: d["source"][0].update(copy_of="audit"),
            "control": lambda d: d["source"][0].update(title="a\u0007")}
        for name, change in cases.items():
            with self.subTest(name):
                book = Ledger(self).ask()
                change(book.data)
                self.refused(book=book)

    def test_a_file_that_is_missing_or_not_toml_is_refused(self):
        for name, content in (("none.toml", None), ("bad.toml", b"x = "), ("latin.toml", b"id = '\xe9'")):
            if content:
                (self.book.dir / name).write_bytes(content)
            r = subprocess.run([sys.executable, str(TOOL), "--ledger", name, "--report", "r.json"], cwd=self.book.dir,
                               capture_output=True, text=True, encoding="utf-8")
            self.assertEqual((r.returncode, r.stdout.count("\n"), r.stderr), (2, 1, ""))

    def test_an_existing_report_is_kept(self):
        (self.book.dir / "r.json").write_text("mine", encoding="utf-8", newline="\n")
        self.book.ask()
        with self.assertRaises(AssertionError):   # the helper expects no file after exit 2
            self.book.report("r.json")
        self.assertEqual((self.book.dir / "r.json").read_text(encoding="utf-8"), "mine")

    def test_the_template_is_a_sound_ledger(self):
        self.book.data = tomllib.loads(TEMPLATE.read_text(encoding="utf-8"))
        code, out, report = self.book.report()
        self.assertEqual((code, [(a["as_known"]["answer"], a["now"]["answer"]) for a in report["answers"]]),
                         (0, [("supported",) * 2, ("unknown",) * 2, ("absent",) * 2]), out)

    def test_a_large_ledger_is_answered(self):
        for n in range(400):
            self.book.data["thing"].append({"id": f"l{n}", "kind": "loan"})
            self.book.state(f"T{n}", "has-size", f"l{n}", "large")
        self.book.ask("needs", "l399", "two")
        self.assertEqual(self.answers()[0][0], "supported")


def answer_rule(for_it: bool, against: bool, waits_for: bool, waits_against: bool, complete: bool,
                pending: bool) -> str:
    """
    post: (__return__ == "supported") == (for_it and not against and not waits_against)
    post: (__return__ == "contradicted") == (against and not for_it and not waits_for)
    post: __return__ != "absent" or complete and not (pending or for_it or against or waits_for or waits_against)
    post: (__return__ == "unknown") <= (not (for_it or against or waits_for or waits_against))
    """
    return conclusions.answer_of(for_it, against, waits_for, waits_against, complete, pending)


class Answers(unittest.TestCase):
    def test_every_combination(self):
        for f, a, wf, wa, complete, pending in itertools.product((False, True), repeat=6):
            outcomes = {(f or x, a or y) for x in {False, wf} for y in {False, wa}}   # once what waits is settled
            if outcomes == {(True, False)}:
                want = "supported"
            elif outcomes == {(False, True)}:
                want = "contradicted"
            elif outcomes == {(False, False)}:
                want = "absent" if complete and not pending else "unknown"
            else:
                want = "unresolved"
            self.assertEqual(answer_rule(f, a, wf, wa, complete, pending), want)


if __name__ == "__main__":
    unittest.main()
