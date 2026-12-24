"""Tests for identities.py through its command line, and for its rule for links over every combination.

Run: uv run --no-project --python=">=3.11" python -m unittest test_identities
"""
import copy
import datetime
import itertools
import json
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path

import identities

HERE = Path(__file__).resolve().parent
TOOL, TEMPLATE = HERE / "identities.py", HERE.parent / "templates/identities.toml"


def toml(value):
    if isinstance(value, dict):
        return "{ " + ", ".join(f"{json.dumps(k)} = {toml(v)}" for k, v in value.items()) + " }"
    if isinstance(value, list):
        return "[" + ", ".join(map(toml, value)) + "]"
    return value.isoformat() if isinstance(value, datetime.date) else json.dumps(value)


def key(name, value, issuer="HR", **period):
    return {"name": name, "issuer": issuer, "value": value, **period}


KIND = {"id": "person", "names": "records", "authority": "HR", "scope": "one employer", "valid": "never reissued",
        "review_when": "HR changes its numbers", "reissued": False, "apart_by": ["born"]}
TERM = {"id": "concept", "names": "terms", "authority": "the owner", "scope": "one vocabulary", "valid": "permanent",
        "review_when": "a definition changes"}


class Ledger:
    """A ledger with two people of one name, an account of the first under a new name, and one concept."""

    def __init__(self, case):
        folder = tempfile.TemporaryDirectory()
        case.addCleanup(folder.cleanup)
        self.case, self.dir = case, Path(folder.name)
        self.data = {
            "identities": "ontology-identities/1", "id": "L1", "kind": [dict(KIND), dict(TERM)],
            "rule": [{"id": "same-number", "version": "1", "kind": "person", "keys": ["number"],
                      "approved_by": "HR head", "date": "2026-12-01", "decision": "D1",
                      "example": [{"records": ["hr-1", "crm-1"], "same": True},
                                  {"records": ["hr-1", "hr-2"], "same": False}]}],
            "record": [self.record("hr-1", "Ana Silva", key("number", "4411"), key("born", "1980-02-01")),
                       self.record("hr-2", "Ana Silva", key("number", "7702"), key("born", "1995-06-30")),
                       self.record("crm-1", "Ana Reis", key("number", "4411"))],
            "event": []}
        for thing, record, label in (("p1", "hr-1", "Ana Silva"), ("p2", "hr-2", "Ana Silva"),
                                     ("p3", "crm-1", "Ana Reis")):
            self.event("name", thing=thing, kind="person", label=label, record=record)
        self.event("name", thing="c1", kind="concept", label="Renewal")

    @staticmethod
    def record(rid, label, *keys):
        return {"id": rid, "kind": "person", "source": "extract of 2026-12-02", "label": label, "key": list(keys)}

    def event(self, do, **fields):
        self.data["event"].append({"do": do, "date": "2026-12-03", "by": "steward", "why": "a reason", **fields})
        return self

    def merge(self, thing="p3", into="p1", impact=(), **basis):
        return self.event("merge", thing=thing, into=into, impact=list(impact),
                          **(basis or {"rule": "same-number@1"}))

    def correct(self, record, *keys):
        return self.event("correct", record=record, source="extract of 2026-12-03", key=list(keys))

    def apart(self, a="p1", b="p2"):
        return self.event("apart", things=[a, b], decision="D2")

    def split(self):
        """The thing p1 into p5 with its own record, and p6 with the record of p3."""
        return self.event("split", thing="p1", impact=[], decision="D6", into=[
            {"thing": "p5", "label": "a", "records": ["hr-1"]}, {"thing": "p6", "label": "b", "records": ["crm-1"]}])

    def tool(self, *args):
        lines = [f"{k} = {toml(v)}" for k, v in self.data.items() if not isinstance(v, list)]
        lines += [f"{k} = {toml(v)}" for k, v in self.data.items() if isinstance(v, list)]
        (self.dir / "ledger.toml").write_text("\n".join(lines), encoding="utf-8", newline="\n")
        r = subprocess.run([sys.executable, str(TOOL), "--ledger", "ledger.toml", *args], cwd=self.dir,
                           capture_output=True, text=True, encoding="utf-8")
        self.case.assertNotIn("Traceback", r.stderr)
        return r.returncode, r.stdout + r.stderr

    def report(self, name=None, previous=None):
        name = name or f"report-{len(list(self.dir.iterdir()))}.json"
        code, out = self.tool("--report", name, *(["--previous", previous] if previous else []))
        path = self.dir / name
        self.case.assertEqual(path.exists(), code != 2, out)
        return code, out, json.loads(path.read_text(encoding="utf-8")) if code != 2 else None


class Base(unittest.TestCase):
    def setUp(self):
        self.book = Ledger(self)

    def things(self, code=None, book=None):
        got, out, report = (book or self.book).report()
        if code is not None:
            self.assertEqual(got, code, out)
        self.assertIsNotNone(report, out)
        return {t["id"]: t for t in report["things"]}, report

    def held(self, *words):
        things, report = self.things(1)
        self.assertEqual(report["events"][-1]["outcome"], "held")
        for w in words:
            self.assertIn(w, " ".join(report["events"][-1]["reasons"]))
        self.assertTrue(any("is held" in line for line in report["to_review"]), report["to_review"])
        self.assertEqual(things["p1"]["records"], ["hr-1"])
        return report

    def refused(self, *words, book=None):
        code, out, _ = (book or self.book).report()
        self.assertEqual(code, 2, out)
        self.assertEqual(len(out.strip().splitlines()), 1, out)
        for w in words:
            self.assertIn(w, out)
        for private in ("Ana", "4411", "1980"):
            self.assertNotIn(private, out)


class TwoPeopleOneName(Base):
    def test_two_people_with_one_name_stay_separate_and_are_listed(self):
        things, report = self.things(1)
        self.assertEqual((things["p1"]["records"], things["p2"]["records"]), (["hr-1"], ["hr-2"]))
        self.assertTrue(any("p1, p2 share a label" in line for line in report["to_review"]))

    def test_once_a_person_said_they_are_two_nothing_is_left_to_review(self):
        self.book.apart()
        self.things(0)

    def test_an_equal_name_or_a_score_links_nothing(self):
        self.book.data["record"][1]["key"].pop()   # so that nothing else tells the two apart
        self.book.merge("p2", "p1", score=0.99, method="name similarity")
        self.held("a score or an equal name does not")

    def test_two_values_of_a_key_that_tells_people_apart_hold_even_a_decision(self):
        self.book.merge("p2", "p1", decision="D3")
        self.held("the key born differs")

    def test_people_recorded_as_apart_cannot_be_merged(self):
        self.book.data["record"][1]["key"].pop()
        self.book.apart().merge("p2", "p1", decision="D3")
        self.refused("event 6", "recorded as apart")

    def test_apart_holds_for_what_is_merged_into_either_side(self):
        self.book.apart().merge().data["record"][1]["key"].pop()
        self.book.merge("p2", "p1", decision="D3")
        self.refused("event 7", "recorded as apart")

    def test_things_already_one_cannot_be_called_apart(self):
        self.book.merge().apart("p1", "p3")
        self.refused("event 6", "retired identifier")


class Renames(Base):
    def test_a_renamed_concept_keeps_its_identifier_and_its_history(self):
        self.book.apart().event("rename", thing="c1", label="Loan extension")
        things, _ = self.things(0)
        self.assertEqual((things["c1"]["label"], things["c1"]["former_labels"], things["c1"]["state"]),
                         ("Loan extension", ["Renewal"], "live"))
        code, out = self.book.tool("--show", "c1")
        self.assertEqual(code, 0, out)
        self.assertIn('c1 is given to "Renewal"', out)
        self.assertIn('c1 is now called "Loan extension"', out)

    def test_a_new_role_is_not_a_new_person(self):
        self.book.apart()
        for role, start in (("clerk", "2019-03-01"), ("team lead", "2023-01-01")):
            self.book.event("role", thing="p1", role=role, context="main branch", **{"from": start})
        things, _ = self.things(0)
        self.assertEqual([r["role"] for r in things["p1"]["roles"]], ["clerk", "team lead"])
        self.assertEqual(len(things), 4)

    def test_a_term_has_no_role(self):
        self.book.event("role", thing="c1", role="x", context="y", **{"from": "2026-01-01"})
        self.refused("event 5", "a term a role")

    def test_an_identifier_is_never_given_out_again(self):
        for again in ("p3", "P3", "\uff503"):
            with self.subTest(again=again):
                book = Ledger(self).merge()
                book.data["record"].append(book.record("hr-9", "Someone"))
                book.event("name", thing=again, kind="person", label="Someone", record="hr-9")
                self.refused("event 6", "is or was in use", book=book)

    def test_a_retired_identifier_is_not_used_as_if_it_were_live(self):
        for do, fields in (("rename", {"label": "x"}), ("role", {"role": "x", "context": "y", "from": "2026-01-01"})):
            with self.subTest(do=do):
                self.refused("event 6", "retired identifier", book=Ledger(self).merge().event(do, thing="p3", **fields))

    def test_a_name_cannot_be_undone(self):
        self.book.event("undo", event=1)
        self.refused("event 5", "an identifier once given stays")


class Rules(Base):
    def test_an_approved_rule_links_two_records_and_keeps_both(self):
        self.book.apart().merge()
        things, report = self.things(0)
        self.assertEqual((things["p1"]["records"], things["p1"]["was"]), (["hr-1", "crm-1"], ["p3"]))
        self.assertEqual((things["p3"]["state"], things["p3"]["now"]), ("merged", ["p1"]))
        self.assertEqual(report["rules"], [{"rule": "same-number@1", "examples": 2, "false_matches": 0,
                                            "missed_matches": 0}])

    def test_a_rule_that_fails_its_own_example_links_nothing(self):
        self.book.data["record"][1]["key"] = [key("number", "4411")]
        self.book.merge()
        self.held("its own example keeps apart")

    def test_a_rule_needs_an_example_of_each_sort(self):
        for keep in (0, 1):
            with self.subTest(keep=keep):
                self.book = Ledger(self).merge()
                self.book.data["rule"][0]["example"] = [self.book.data["rule"][0]["example"][keep]]
                self.held("no example of each sort")

    def test_a_rule_that_gets_no_match_right_links_nothing(self):
        self.book.data["record"] += [self.book.record("a-1", "A", key("number", "1")),
                                     self.book.record("a-2", "A", key("number", "01"))]
        self.book.data["rule"][0]["example"][0]["records"] = ["a-1", "a-2"]
        self.book.merge()
        self.held("no example of each sort")

    def test_a_missed_example_is_counted_and_listed(self):
        self.book.data["record"].append(self.book.record("old-1", "A. Silva", key("number", "04411")))
        self.book.data["rule"][0]["example"].append({"records": ["hr-1", "old-1"], "same": True})
        _, report = self.things(1)
        self.assertEqual(report["rules"][0]["missed_matches"], 1)
        self.assertTrue(any("misses 1 of its examples" in line for line in report["to_review"]))

    def test_keys_of_another_issuer_or_value_do_not_agree(self):
        for other in (key("number", "4411", issuer="payroll"), key("number", "4412"), key("desk", "4411")):
            with self.subTest(other=other):
                self.book = Ledger(self).merge()
                self.book.data["record"].append(self.book.record("crm-2", "Ana Reis", key("number", "4411")))
                self.book.data["rule"][0]["example"][0]["records"] = ["hr-1", "crm-2"]
                self.book.data["record"][2]["key"] = [other]
                self.held("do not agree")

    def test_every_key_of_a_rule_must_agree_on_the_same_two_records(self):
        self.book.data["rule"][0]["keys"] = ["number", "site"]
        self.book.data["record"][0]["key"].append(key("site", "north"))
        self.book.data["record"] += [self.book.record("x-1", "Ana", key("number", "4411"), key("site", "north"))]
        self.book.data["rule"][0]["example"][0]["records"] = ["hr-1", "x-1"]
        self.book.merge()
        self.held("do not agree")

    def test_a_number_that_can_pass_on_must_be_held_at_the_same_time(self):
        spans = {"together": ({"from": "2020-01-01", "until": "2022-01-01"}, {"from": "2021-01-01"}, "applied"),
                 "one after the other": ({"from": "2020-01-01", "until": "2022-01-01"}, {"from": "2022-01-02"}, "held"),
                 "the last year": ({"from": "9999-01-01"}, {"from": "9999-01-01"}, "applied"),
                 "one day": ({"from": "2022-01-01", "until": "2022-01-01"}, {"from": "2022-01-01"}, "applied"),
                 "unknown": ({"from": "2020-01-01"}, {}, "held")}
        for name, (first, second, outcome) in spans.items():
            with self.subTest(name):
                book = Ledger(self).merge()
                book.data["kind"][0]["reissued"] = True
                book.data["record"] += [book.record("e-1", "E", key("number", "9", **{"from": "2020-01-01"})),
                                        book.record("e-2", "E", key("number", "9", **{"from": "2020-01-01"}))]
                book.data["rule"][0]["example"][0]["records"] = ["e-1", "e-2"]
                book.data["record"][0]["key"][0] = key("number", "4411", **first)
                book.data["record"][2]["key"][0] = key("number", "4411", **second)
                _, report = self.things(book=book)
                self.assertEqual(report["events"][4]["outcome"], outcome)

    def test_a_rule_links_nothing_when_a_consumer_is_affected(self):
        self.book.merge(rule="same-number@1", impact=["the lending report must follow the retired identifier"])
        self.held("a consumer is affected")
        self.book.merge(decision="D4", impact=["the lending report must follow the retired identifier"])
        self.assertEqual(self.things()[0]["p3"]["now"], ["p1"])

    def test_a_chain_does_not_join_what_the_rule_keeps_apart(self):
        for basis in ({"rule": "same-number@1"}, {"decision": "D3"}):
            with self.subTest(basis=basis):
                self.book = Ledger(self)
                self.book.data["kind"][0]["reissued"] = True
                for n, (start, end) in enumerate((("2020", "2020"), ("2021", "2021"), ("2020", "2021"))):
                    self.book.data["record"][n]["key"] = [key("number", "4411", **{"from": f"{start}-01-01",
                                                                                   "until": f"{end}-12-31"})]
                later = self.book.data["event"].pop(1)   # the third record is loaded after the first merge
                self.book.merge(**basis).data["event"].append(later)
                self.book.merge("p2", "p1")
                things, report = self.things(1)
                self.assertIn("an example of the rule keeps two of these records apart",
                              report["events"][-1]["reasons"])
                self.assertEqual((things["p2"]["now"], things["p3"]["now"]), (["p2"], ["p1"]))

    def test_a_rule_adds_nothing_to_a_thing_that_its_example_would_not_make(self):
        self.book.data["record"][1]["key"].pop()
        self.book.merge("p2", "p1", decision="D3").merge()
        things, report = self.things(1)
        self.assertIn("an example of the rule keeps two of these records apart", report["events"][-1]["reasons"])
        self.assertEqual((things["p2"]["now"], things["p3"]["now"]), (["p1"], ["p3"]))

    def test_all_keys_of_a_rule_must_agree_on_one_day(self):
        def spans(number, site):
            return [key("number", "4411", **{"from": f"{number}-01-01", "until": f"{number}-12-31"}),
                    key("site", "north", **{"from": f"{site}-01-01", "until": f"{site}-12-31"})]
        for first, second, outcome in (((2020, 2022), (2020, 2022), "held"), ((2020, 2020), (2020, 2020), "applied"),
                                       ((2020, 2020), (2020, 2022), "held")):
            with self.subTest(first=first, second=second):
                book = Ledger(self).merge()
                book.data["kind"][0]["reissued"] = True
                book.data["rule"][0]["keys"] = ["number", "site"]
                book.data["record"] += [book.record("e-1", "E", *spans(2010, 2010)),
                                        book.record("e-2", "E", *spans(2010, 2010))]
                book.data["rule"][0]["example"][0]["records"] = ["e-1", "e-2"]
                book.data["record"][0]["key"] = spans(*first)
                book.data["record"][2]["key"] = spans(*second)
                self.assertEqual(self.things(book=book)[1]["events"][4]["outcome"], outcome)

    def test_dates_count_also_when_a_key_never_passes_on(self):
        for days, outcome in ((("2025-01", "2025-02"), "held"), (("2025-01", "2025-01"), "applied"),
                              ((None, "2025-02"), "applied")):
            with self.subTest(days=days):
                book = Ledger(self).merge()
                book.data["rule"][0]["keys"] = ["number", "site"]
                keys = [key(name, "7", **({"from": f"{d}-01", "until": f"{d}-28"} if d else {}))
                        for name, d in zip(("number", "site"), days)]
                same = [key("number", "1"), key("site", "1")]
                book.data["record"] += [book.record("e-1", "E", *same), book.record("e-2", "E", *same)]
                book.data["rule"][0]["example"][0]["records"] = ["e-1", "e-2"]
                book.data["record"][0]["key"] = book.data["record"][2]["key"] = keys
                self.assertEqual(self.things(book=book)[1]["events"][4]["outcome"], outcome)

    def test_a_shared_birth_date_does_not_hide_another_one(self):
        self.book.data["record"][1]["key"][1]["value"] = "1980-02-01"
        self.book.data["record"][2]["key"].append(key("born", "1980-02-01"))
        self.book.merge("p2", "p1", decision="D3").correct("hr-2", key("born", "1995-06-30")).merge(decision="D4")
        _, report = self.things(1)
        self.assertEqual((report["events"][6]["outcome"], report["events"][6]["reasons"]),
                         ("held", ["the key born differs"]))

    def test_what_is_ruled_out_does_not_make_a_match_ambiguous(self):
        for born, apart in (("1995-06-30", False), (None, True)):
            with self.subTest(born=born, apart=apart):
                book = Ledger(self)
                book.data["record"][1]["key"] = [key("number", "4411")] + ([key("born", born)] if born else [])
                book.data["record"][2]["key"].append(key("born", "1980-02-01"))
                book.data["record"].append(book.record("x-1", "X", key("number", "5")))
                book.data["rule"][0]["example"][1]["records"] = ["hr-1", "x-1"]
                if apart:
                    book.apart().apart("p2", "p3")
                book.merge()
                self.assertEqual(self.things(book=book)[0]["p3"]["now"], ["p1"])

    def test_a_match_that_fits_two_people_is_held(self):
        self.book.data["record"].append(self.book.record("web-1", "A.S.", key("number", "4411")))
        self.book.event("name", thing="p4", kind="person", label="A.S.", record="web-1").merge()
        self.held("p4 fits the rule too")

    def test_a_pair_left_to_a_person_is_not_linked_by_a_rule(self):
        self.book.event("propose", things=["p1", "p3"], score=0.8, method="name similarity").merge()
        self.held("event 5 leaves this pair to a person")
        self.book.merge(decision="D4")
        things, report = self.things(1)
        self.assertEqual(things["p3"]["now"], ["p1"])
        self.assertFalse(any("event 5" in line or "event 6" in line for line in report["to_review"]))

    def test_an_open_proposal_waits_until_a_person_answers(self):
        self.book.apart().event("propose", things=["p2", "p3"], score=0.8)
        _, report = self.things(1)
        self.assertEqual(report["to_review"], ["event 6 proposes that p2 and p3 are one; a person must decide"])
        self.book.apart("p3", "p2")
        self.things(0)

    def test_a_proposal_waits_for_the_parts_that_nobody_answered(self):
        self.book.data["record"][1]["key"].pop()
        self.book.merge(decision="D").event("propose", things=["p1", "p2"]).split()
        self.book.merge("p6", "p2", decision="D")
        self.assertIn("event 6 proposes", " ".join(self.things(1)[1]["to_review"]))
        self.book.apart("p5", "p2")
        self.assertNotIn("event 6 proposes", " ".join(self.things()[1]["to_review"]))

    def test_a_split_does_not_open_an_answered_proposal(self):
        self.book.event("propose", things=["p1", "p3"]).merge(decision="D").split().merge("p6", "p5")
        self.assertEqual(self.things()[0]["p6"]["now"], ["p5"])

    def test_no_rule_merges_terms_and_no_event_says_that_terms_are_equal(self):
        book = Ledger(self)
        book.data["rule"][0]["kind"] = "concept"
        self.refused("rule table 1", "no rule may merge terms", book=book)
        for do in ("exactMatch", "sameAs", ["merge"]):
            with self.subTest(do=do):
                self.refused("event 5", "is a mapping, not an identity event",
                             book=Ledger(self).event(do, things=["c1", "p1"]))

    def test_two_kinds_never_become_one(self):
        self.book.merge("c1", "p1", decision="D3")
        self.refused("event 5", "two kinds")

    def test_terms_are_merged_by_a_decision_and_the_old_one_leads_on(self):
        self.book.apart().event("name", thing="c2", kind="concept", label="Prolongation")
        self.book.merge("c2", "c1", decision="D5")
        things, _ = self.things(0)
        self.assertEqual(things["c2"]["now"], ["c1"])

    def test_a_link_that_cannot_be_undone_cannot_be_written(self):
        for extra in ({"permanent": True}, {"delete_records": True}):
            with self.subTest(extra=extra):
                self.refused("event 5", "does not know", book=Ledger(self).merge(rule="same-number@1", **extra))


class Undo(Base):
    def test_undoing_a_merge_gives_back_both_with_their_records_and_roles(self):
        self.book.apart().event("role", thing="p3", role="borrower", context="web", **{"from": "2024-01-01"})
        before, _ = self.things(0)
        self.book.merge().event("undo", event=7)
        after, report = self.things(0)
        self.assertEqual(after, before)
        self.assertEqual((report["events"][6]["outcome"], report["events"][6]["undone_by"]), ("undone", 8))

    def test_undoing_a_split_gives_back_the_one_and_uses_up_the_parts(self):
        self.book.apart().merge().event("split", thing="p1", impact=["the report follows"], decision="D6", into=[
            {"thing": "p5", "label": "Ana Silva", "records": ["hr-1"]},
            {"thing": "p6", "label": "Ana Reis", "records": ["crm-1"]}])
        things, _ = self.things(0)
        self.assertEqual((things["p1"]["state"], things["p1"]["now"], things["p3"]["now"]),
                         ("split", ["p5", "p6"], ["p5", "p6"]))
        self.book.event("undo", event=7)
        things, _ = self.things(0)
        self.assertEqual((things["p1"]["records"], set(things)), (["hr-1", "crm-1"], {"p1", "p2", "p3", "c1"}))
        self.assertIn("p5: now not in use", self.book.tool("--show", "p5")[1])
        self.book.event("name", thing="p5", kind="concept", label="x")
        self.refused("event 9", "is or was in use")

    def test_an_undone_merge_is_brought_back_by_recording_it_again(self):
        self.book.apart().merge().event("undo", event=6).merge()
        things, report = self.things(0)
        self.assertEqual(things["p3"]["now"], ["p1"])
        self.assertEqual([e["outcome"] for e in report["events"][5:]], ["undone", "applied", "applied"])
        self.book.event("undo", event=7)
        self.refused("event 9 undoes an undo", "record it again")

    def test_a_later_event_that_rests_on_it_must_be_undone_first(self):
        self.book.merge().event("split", thing="p1", impact=["the report follows"], decision="D6", into=[
            {"thing": "p5", "label": "a", "records": ["hr-1"]}, {"thing": "p6", "label": "b", "records": ["crm-1"]}])
        self.book.event("undo", event=5)
        self.refused("event 7 cannot take effect", "undo event 6 first")

    def test_a_rule_link_that_was_certain_only_through_the_undone_merge_rests_on_it(self):
        self.book.data["record"].append(self.book.record("web-1", "A.S.", key("number", "4411")))
        self.book.event("name", thing="p4", kind="person", label="A.S.", record="web-1")
        self.book.merge("p4", "p1", decision="D3").merge().event("undo", event=6)
        self.refused("event 8 cannot take effect", "undo event 7 first")

    def test_an_undo_links_nothing_new(self):
        self.book.event("propose", things=["p1", "p3"]).merge().event("undo", event=5)
        things, report = self.things(1)
        self.assertEqual((report["events"][5]["outcome"], things["p3"]["now"]), ("held", ["p3"]))

    def test_what_was_recorded_in_between_is_listed(self):
        self.book.apart().merge().event("rename", thing="p1", label="Ana Reis-Silva").event("undo", event=6)
        things, report = self.things(1)
        self.assertEqual(things["p1"]["label"], "Ana Reis-Silva")
        self.assertTrue(any("check whether what was recorded in between belongs to p3: events 7" in line
                            for line in report["to_review"]), report["to_review"])

    def test_what_was_recorded_on_a_later_holder_is_listed_too(self):
        self.book.data["record"][1]["key"].pop()
        self.book.merge(decision="D3").merge("p1", "p2", decision="D4")
        self.book.event("role", thing="p2", role="manager", context="x", **{"from": "2026-01-01"})
        self.book.event("undo", event=5)
        self.assertIn("belongs to p3: events 6, 7", " ".join(self.things(1)[1]["to_review"]))

    def test_what_was_recorded_after_the_holder_moved_on_or_came_back_is_told_apart(self):
        """p3 in p1, p1 in p2, and out again: a role of p2 belongs to p3 only in between."""
        self.book.data["record"][1]["key"].pop()
        role = {"role": "x", "context": "y", "from": "2026-01-01"}
        self.book.merge(decision="D3").merge("p1", "p2", decision="D4").event("role", thing="p2", **role)
        self.book.event("undo", event=6).event("role", thing="p2", **role).event("role", thing="p1", **role)
        self.book.event("undo", event=5)
        self.assertIn("event 11 undid the merge of p3 into p1; check whether what was recorded in between belongs to "
                      "p3: events 7, 10", " ".join(self.things(1)[1]["to_review"]))
        out = self.book.tool("--show", "crm-1")[1]
        self.assertIn("  7. ", out)
        self.assertNotIn("  9. ", out)

    def test_an_undo_names_an_earlier_event_that_still_counts(self):
        for target, words in ((6, "an earlier event"), (0, "an earlier event"), (True, "the number of an event")):
            with self.subTest(target=target):
                self.refused("event 6", words, book=Ledger(self).merge().event("undo", event=target))
        self.refused("event 7", "already undid",
                     book=Ledger(self).merge().event("undo", event=5).event("undo", event=5))

    def test_a_split_gives_each_record_to_exactly_one_part(self):
        parts = {"lost": (["hr-1"], []), "twice": (["hr-1", "crm-1"], ["crm-1"]), "none": (["hr-1", "crm-1"], []),
                 "another's": (["hr-1", "crm-1"], ["hr-2"])}
        for name, (first, second) in parts.items():
            with self.subTest(name):
                self.refused("event 6", "part", book=Ledger(self).merge().event(
                    "split", thing="p1", impact=["the report follows"], decision="D6", into=[
                        {"thing": "p5", "label": "a", "records": first},
                        {"thing": "p6", "label": "b", "records": second}]))

    def test_the_roles_of_a_split_thing_are_given_again(self):
        self.book.apart().event("role", thing="p1", role="clerk", context="x", **{"from": "2024-01-01"}).merge()
        self.book.event("split", thing="p1", impact=["the report follows"], decision="D6", into=[
            {"thing": "p5", "label": "a", "records": ["hr-1"]}, {"thing": "p6", "label": "b", "records": ["crm-1"]}])
        role = {"role": "clerk", "context": "x", "from": "2024-01-01"}
        waits = ["p1 had roles before event 8 split it; record each one again on the part it belongs to: clerk in x"]
        self.assertEqual(self.things(1)[1]["to_review"], waits)
        self.book.event("role", thing="p2", **role).event("role", thing="p5", **{**role, "from": "2025-01-01"})
        self.assertEqual(self.things(1)[1]["to_review"], waits)   # another thing, and another period
        self.book.event("role", thing="p5", **role)
        self.assertEqual(self.things()[1]["to_review"], [])

    def test_two_people_with_the_same_role_each_get_it_again(self):
        role = {"role": "clerk", "context": "x", "from": "2024-01-01"}
        self.book.event("role", thing="p1", **role).event("role", thing="p3", **role).merge(decision="D3").split()
        self.assertIn("belongs to: clerk in x, clerk in x", " ".join(self.things(1)[1]["to_review"]))
        self.book.event("role", thing="p5", **role)
        self.assertIn("belongs to: clerk in x", " ".join(self.things(1)[1]["to_review"]))
        self.book.event("role", thing="p6", **role)
        self.assertNotIn("had roles before", " ".join(self.things()[1]["to_review"]))
        self.book.event("undo", event=10)
        self.assertIn("belongs to: clerk in x", " ".join(self.things(1)[1]["to_review"]))

    def test_a_role_can_be_given_to_a_part_of_a_part(self):
        role = {"role": "clerk", "context": "x", "from": "2024-01-01"}
        self.book.data["record"].append(self.book.record("web-1", "A.S."))
        self.book.event("name", thing="p4", kind="person", label="A.S.", record="web-1")
        self.book.event("role", thing="p1", **role)
        self.book.merge("p4", "p1", decision="D3").merge(decision="D3")
        for thing, parts in (("p1", {"p5": ["hr-1", "web-1"], "p6": ["crm-1"]}),
                             ("p5", {"p7": ["hr-1"], "p8": ["web-1"]})):
            self.book.event("split", thing=thing, impact=[], decision="D6", into=[
                {"thing": t, "label": t, "records": r} for t, r in parts.items()])
        self.assertIn("p1 had roles", " ".join(self.things(1)[1]["to_review"]))
        self.book.event("role", thing="p8", **role)
        self.assertNotIn("had roles", " ".join(self.things()[1]["to_review"]))

    def test_a_role_that_is_split_off_twice_answers_for_the_latest_split(self):
        """p1 and p3 were both clerk. p5 gets its role back, is split itself, and its part p7 gets it back."""
        role = {"role": "clerk", "context": "x", "from": "2024-01-01"}
        self.book.data["record"].append(self.book.record("web-1", "A.S."))
        self.book.event("name", thing="p4", kind="person", label="A.S.", record="web-1")
        self.book.merge("p4", "p1", decision="D3").event("role", thing="p1", **role)
        self.book.event("role", thing="p3", **role).merge(decision="D3")
        for thing, parts in (("p1", {"p5": ["hr-1", "web-1"], "p6": ["crm-1"]}),
                             ("p5", {"p7": ["hr-1"], "p8": ["web-1"]})):
            self.book.event("split", thing=thing, impact=[], decision="D6", into=[
                {"thing": t, "label": t, "records": r} for t, r in parts.items()])
            self.book.event("role", thing=min(parts), **role)
            review = " ".join(self.things(1)[1]["to_review"])
            self.assertIn("p1 had roles before event 10", review)
            self.assertNotIn("p5 had roles", review)
        self.book.event("role", thing="p6", **role)
        self.assertNotIn("had roles", " ".join(self.things()[1]["to_review"]))

    def test_a_role_of_a_split_thing_can_be_given_to_what_a_part_became(self):
        role = {"role": "clerk", "context": "x", "from": "2024-01-01"}
        self.book.data["record"][1]["key"].pop()
        self.book.event("role", thing="p1", **role).merge(decision="D3").split()
        self.book.merge("p6", "p2", decision="D4").event("role", thing="p2", **role)
        self.assertNotIn("had roles before", " ".join(self.things()[1]["to_review"]))


class History(Base):
    def test_a_record_leads_to_the_one_identifier_it_has_now(self):
        self.book.merge().event("split", thing="p1", impact=["the report follows"], decision="D6", into=[
            {"thing": "p5", "label": "a", "records": ["hr-1"]}, {"thing": "p6", "label": "b", "records": ["crm-1"]}])
        for name, now in (("crm-1", "p6"), ("hr-1", "p5"), ("p3", "p5, p6")):
            with self.subTest(name):
                code, out = self.book.tool("--show", name)
                self.assertEqual((code, out.splitlines()[0]), (0, f"{name}: now {now}"))
                self.assertIn("5. 2026-12-03 p3 goes into p1", out)

    def test_parts_that_were_joined_again_lead_to_one_thing(self):
        self.book.data["record"][1]["key"].pop()
        self.book.apart("p1", "p2").event("undo", event=5).event("propose", things=["p3", "p2"]).merge()
        self.book.event("split", thing="p1", impact=[], decision="D6", into=[
            {"thing": "p5", "label": "a", "records": ["hr-1"]}, {"thing": "p6", "label": "b", "records": ["crm-1"]}])
        self.book.merge("p5", "p2", decision="D7").merge("p6", "p2", decision="D8")
        things, _ = self.things(0)
        self.assertEqual(things["p3"]["now"], ["p2"])
        out = self.book.tool("--show", "p3")[1]
        for step in ("p3 goes into p1", "p1 becomes p5, p6", "p5 goes into p2", "p6 goes into p2"):
            self.assertIn(step, out)
        self.assertIn("p3 goes into p1", self.book.tool("--show", "p6")[1])

    def test_the_history_of_a_retired_identifier_covers_what_it_is_now(self):
        self.book.data["record"][1]["key"].pop()
        self.book.merge(decision="D3").merge("p2", "p1", decision="D4").correct("hr-2", key("number", "1"))
        out = self.book.tool("--show", "p3")[1]
        for step in ("p3 goes into p1", "p2 goes into p1", "record hr-2 has other keys", "p1 is given to"):
            self.assertIn(step, out)

    def test_the_history_of_a_record_covers_a_part_of_an_undone_split(self):
        self.book.merge().event("split", thing="p1", impact=[], decision="D6", into=[
            {"thing": "p5", "label": "a", "records": ["hr-1"]}, {"thing": "p6", "label": "b", "records": ["crm-1"]}])
        self.book.event("rename", thing="p5", label="Ana S.").event("undo", event=7).event("undo", event=6)
        out = self.book.tool("--show", "hr-1")[1]
        self.assertIn('p5 is now called "Ana S."', out)
        self.assertIn("event 7 is undone", out)

    def test_a_part_of_an_undone_split_shows_where_it_came_from(self):
        self.book.merge().event("role", thing="p1", role="clerk", context="x", **{"from": "2026-01-01"}).split()
        self.book.event("undo", event=7)
        out = self.book.tool("--show", "p6")[1]
        for step in ("p6: now not in use", "p3 goes into p1", "p1 is clerk in x", "p1 becomes p5, p6"):
            self.assertIn(step, out)

    def test_the_history_shows_the_policy_that_let_a_merge_through(self):
        policy = {k: v for k, v in KIND.items() if k not in ("id", "names")}
        self.book.data["kind"][0]["reissued"] = True
        self.book.merge().event("policy", kind="person", decision="D7", **policy).merge()
        self.assertIn("person has a new policy: a reason (steward; decision D7)", self.book.tool("--show", "crm-1")[1])

    def test_an_undone_or_held_event_stays_in_the_history(self):
        self.book.merge().event("undo", event=5).merge("p2", "p1", score=0.9)
        _, out = self.book.tool("--show", "p1")
        self.assertIn("p3 goes into p1: a reason (steward; rule same-number@1) [undone by event 6]", out)
        self.assertIn("6. 2026-12-03 event 5 is undone", out)
        self.assertIn("p2 goes into p1: a reason (steward) [held: ", out)

    def test_an_unknown_identifier_is_not_repeated(self):
        code, out = self.book.tool("--show", "Ana-Silva")
        self.assertEqual(code, 2)
        self.assertNotIn("Ana", out)

    def test_control_characters_are_refused_and_never_printed(self):
        self.book.event("rename", thing="c1", label="a\u001b[31m")
        self.refused("event 5 label", "control character")


class LaterSessions(Base):
    def second(self, change):
        self.book.apart().merge()
        self.assertEqual(self.book.report("first.json")[0], 0)
        change(self.book.data)
        return self.book.report("second.json", previous="first.json")

    def test_events_are_only_added(self):
        def edit(d):
            d["event"][5]["why"] = "another reason"
        for change, words in ((edit, "event 6 of the previous report is changed"),
                              (lambda d: d["event"].pop(), "event 6 of the previous report is changed or gone"),
                              (lambda d: d["event"].insert(4, {**d["event"][4], "things": ["p2", "p3"]}),
                               "event 5 of the previous report"),
                              (lambda d: d["rule"][0].update(approved_by="x"), "add a rule with a new version"),
                              (lambda d: d["record"][2]["key"].clear(), "add a correct event"),
                              (lambda d: d["kind"][0].update(scope="x"), "add a policy event"),
                              (lambda d: d["kind"].pop() and d["event"].pop(3), "event 4 of the previous report"),
                              (lambda d: d.update(id="L2"), "another ledger")):
            with self.subTest(words=words):
                self.book = Ledger(self)
                code, out, _ = self.second(change)
                self.assertEqual(code, 2, out)
                self.assertIn(words, out)

    def test_a_record_is_kept(self):
        self.book.data["record"].append(Ledger.record("x-2", "X"))
        self.book.apart().report("first.json")
        self.book.data["record"].pop()
        code, out, _ = self.book.report("second.json", previous="first.json")
        self.assertEqual(code, 2, out)
        self.assertIn("a record of the previous report is changed or gone; add a correct event", out)

    def test_new_events_are_welcome(self):
        code, out, _ = self.second(lambda d: self.book.event("undo", event=6))
        self.assertEqual(code, 0, out)

    def test_what_an_earlier_event_did_never_changes(self):
        """A correction once turned a held merge into one that counts, and left the ledger unreadable."""
        self.book.apart("p1", "p3").merge("p2", "p1", decision="D3").event("rename", thing="p2", label="Ana S.")
        self.assertEqual(self.book.report("first.json")[2]["events"][5]["outcome"], "held")
        self.book.correct("hr-2", key("number", "7702"))
        code, out, report = self.book.report("second.json", previous="first.json")
        self.assertEqual([e["outcome"] for e in report["events"][4:]], ["applied", "held", "applied", "applied"], out)
        self.book.merge("p2", "p1", decision="D3")
        code, out, report = self.book.report("third.json", previous="second.json")
        self.assertEqual((code, report["events"][-1]["outcome"]), (0, "applied"), out)


class Corrections(Base):
    def lost(self, words):
        things, report = self.things(1)
        self.assertEqual(things["p3"]["now"], ["p1"])
        self.assertTrue(any(words in line for line in report["to_review"]), report["to_review"])

    def test_a_correction_that_takes_away_a_link_is_listed_and_the_link_can_be_undone(self):
        self.book.apart().merge().correct("crm-1", key("number", "5000"))
        self.lost("the rule's keys do not agree at one time")
        self.book.event("undo", event=6)
        self.assertEqual(self.things()[0]["p3"]["now"], ["p3"])

    def test_a_correction_that_shows_two_people_is_listed_for_a_decision_too(self):
        self.book.apart().merge(decision="D3").correct("crm-1", key("born", "1990-01-01"))
        self.lost("p1 holds records in which the key born differs")

    def test_a_correction_counts_for_later_matches_and_is_in_the_history(self):
        self.book.data["rule"][0]["example"][0]["records"] = ["hr-1", "web-1"]
        self.book.data["record"][2]["key"] = [key("number", "5000")]
        self.book.data["record"].append(self.book.record("web-1", "A", key("number", "4411")))
        self.book.apart().correct("crm-1", key("number", "4411")).merge()
        self.assertEqual(self.things()[0]["p3"]["now"], ["p1"])
        for name in ("crm-1", "p3", "p1"):
            out = self.book.tool("--show", name)[1]
            self.assertIn("record crm-1 has other keys, read in extract of 2026-12-03", out)

    def test_a_correction_is_undone_after_what_rests_on_it(self):
        self.book.data["record"][1]["key"][1]["value"] = "1980-01-02"
        self.book.correct("hr-2", key("born", "1980-02-01")).merge("p2", "p1", decision="D3").event("undo", event=5)
        self.refused("event 7 cannot take effect", "undo event 6 first")

    def test_a_new_policy_counts_from_its_event_on(self):
        policy = {k: v for k, v in KIND.items() if k not in ("id", "names")}
        self.book.apart().merge().event("policy", kind="person", decision="D7", **{**policy, "reissued": True})
        self.lost("the rule's keys do not agree at one time")
        self.book.event("undo", event=6).merge()
        _, report = self.things(1)
        self.assertEqual([e["outcome"] for e in report["events"][5:]], ["undone", "applied", "applied", "held"])

    def test_a_split_does_not_hide_a_correction_that_shows_two_people(self):
        born = key("born", "1980-02-01")
        self.book.data["record"][1]["key"] = [born]
        self.book.data["record"][2]["key"] = [born]
        self.book.merge("p2", "p1", decision="D3").merge(decision="D4")
        self.book.event("split", thing="p1", impact=[], decision="D6", into=[
            {"thing": "p5", "label": "a", "records": ["hr-1", "hr-2"]},
            {"thing": "p6", "label": "b", "records": ["crm-1"]}]).correct("hr-2", key("born", "1995-06-30"))
        self.assertIn("p5 holds records in which the key born differs", " ".join(self.things(1)[1]["to_review"]))

    def test_a_link_is_listed_when_its_rule_no_longer_passes_its_examples(self):
        self.book.apart().merge().correct("hr-2", key("number", "4411"))
        self.lost("the rule links two records that its own example keeps apart")

    def test_a_link_is_listed_when_another_thing_fits_after_a_correction(self):
        self.book.apart().merge().correct("hr-2", key("number", "4411"))
        self.book.data["rule"][0]["example"][1]["records"] = ["hr-1", "x-1"]
        self.book.data["record"].append(self.book.record("x-1", "X", key("number", "5")))
        self.book.event("undo", event=5)
        self.lost("p2 fits the rule too")

    def test_a_link_that_a_split_took_apart_is_not_listed(self):
        self.book.apart().merge().event("split", thing="p1", impact=[], decision="D6", into=[
            {"thing": "p5", "label": "a", "records": ["hr-1"]}, {"thing": "p6", "label": "b", "records": ["crm-1"]}])
        self.book.correct("crm-1", key("number", "5000"))
        self.assertNotIn("event 6", " ".join(self.things(1)[1]["to_review"]))

    def test_a_rule_approved_later_links_nothing(self):
        self.book.data["rule"][0]["date"] = "2026-12-04"
        self.book.merge()
        self.held("approved after this event")

    def test_a_correction_or_policy_that_does_not_fit_is_refused(self):
        policy = {k: v for k, v in KIND.items() if k not in ("id", "names")}
        for do, fields in (("correct", {"record": "ghost", "source": "x", "key": []}), ("correct", {"record": "hr-1"}),
                           ("correct", {"record": "hr-1", "source": "x", "key": [{"name": "born"}]}),
                           ("policy", {**policy, "kind": "ghost", "decision": "D"}),
                           ("policy", {**policy, "kind": "concept", "decision": "D"}),
                           ("policy", {"kind": "person", "decision": "D", "scope": "x"})):
            with self.subTest(do=do, fields=fields):
                self.refused("event 5", book=Ledger(self).event(do, **fields))


class PreviousReport(Base):
    def test_a_later_rule_changes_no_earlier_outcome(self):
        def later(d, *pairs):
            d["rule"].append({**d["rule"][0], "version": "2", "date": "2026-12-05", "example": [
                {"records": list(p), "same": False} for p in pairs]})
        self.book.apart().merge().report("first.json")
        later(self.book.data, ("hr-1", "crm-1"))
        code, out, report = self.book.report("second.json", previous="first.json")
        self.assertEqual((code, report["events"][5]["outcome"]), (1, "applied"), out)
        self.assertIn("an approved example keeps two of these records apart", " ".join(report["to_review"]))
        self.book = Ledger(self)
        self.book.data["record"].append(self.book.record("web-1", "A.S.", key("number", "4411")))
        self.book.event("name", thing="p4", kind="person", label="A.S.", record="web-1").merge()
        later(self.book.data, ("hr-1", "web-1"), ("crm-1", "web-1"))
        self.held("p4 fits the rule too")

    def test_a_split_answers_an_example_that_keeps_two_records_apart(self):
        self.book.data["record"].append(self.book.record("web-1", "A.S."))
        self.book.data["rule"].append({**self.book.data["rule"][0], "version": "2", "example": [
            {"records": ["crm-1", "web-1"], "same": False}]})
        self.book.event("name", thing="p4", kind="person", label="A.S.", record="web-1")
        self.book.merge("p4", "p1", decision="D3").merge()
        self.assertIn("event 7 made p3 and p1 one by a rule", " ".join(self.things(1)[1]["to_review"]))
        self.book.event("split", thing="p1", impact=[], decision="D6", into=[
            {"thing": "p5", "label": "a", "records": ["hr-1", "crm-1"]},
            {"thing": "p6", "label": "b", "records": ["web-1"]}])
        self.assertNotIn("event 7 made", " ".join(self.things(None)[1]["to_review"]))

    def test_a_split_that_leaves_the_two_records_together_does_not_answer_the_example(self):
        """p1 and p4 are joined by a decision and p3 by the rule; the split takes p3 away with web-2."""
        self.book.data["record"] += [self.book.record(r, "A.S.") for r in ("web-1", "web-2")]
        self.book.data["rule"].append({**self.book.data["rule"][0], "version": "2", "example": [
            {"records": ["hr-1", "web-1"], "same": False}]})
        for n, r in ((4, "web-1"), (5, "web-2")):
            self.book.event("name", thing=f"p{n}", kind="person", label="A.S.", record=r)
            self.book.merge(f"p{n}", "p1", decision="D3")
        self.book.merge().event("split", thing="p1", impact=[], decision="D6", into=[
            {"thing": "p6", "label": "a", "records": ["hr-1", "web-1"]},
            {"thing": "p7", "label": "b", "records": ["crm-1", "web-2"]}])
        self.assertIn("an approved example keeps two", " ".join(self.things(1)[1]["to_review"]))

    def test_an_edited_report_is_refused(self):
        self.book.report("first.json")
        path = self.book.dir / "first.json"
        good = json.loads(path.read_text(encoding="utf-8"))
        def sealed(d):
            return {**d, "digest": identities.digest(d)}
        body = {k: v for k, v in good.items() if k != "digest"}
        path.write_text('{"events": [], ' + json.dumps(good)[1:], encoding="utf-8", newline="\n")   # json would keep the second and hide the first
        self.assertEqual(self.book.report("twice.json", previous="first.json")[0], 2)
        for bad in (sealed({"identities": good["identities"]}), sealed({**body, "events": {}}),
                    sealed({**body, "events": []}), sealed({**body, "tables": []}), {**good, "to_review": []},
                    {**good, "events": good["events"][:1]},
                    {k: v for k, v in good.items() if k != "digest"}, [], "x"):
            with self.subTest(bad=type(bad)):
                path.write_text(json.dumps(bad), encoding="utf-8", newline="\n")
                code, out, _ = self.book.report("second.json", previous="first.json")
                self.assertEqual(code, 2, out)
                self.assertIn("not one this tool wrote, or was edited", out)

    def test_a_large_ledger_can_go_on(self):
        n = 400
        self.book.data["record"] += [Ledger.record(f"m-{k}", "M") for k in range(n)]
        for k in range(n):
            self.book.event("name", thing=f"m{k}", kind="person", label="M", record=f"m-{k}")
        for k in range(1, n):
            self.book.merge(f"m{k}", "m0", decision="D")
        self.book.event("split", thing="m0", impact=[], decision="D", into=[
            {"thing": f"s{k}", "label": f"S{k}", "records": [f"m-{k}"]} for k in range(n)])
        self.assertEqual(self.book.report("first.json")[0], 1)
        self.book.event("undo", event=len(self.book.data["event"]))
        _, _, report = self.book.report("second.json", previous="first.json")
        self.assertEqual({t["id"]: len(t["records"]) for t in report["things"] if t["state"] == "live"}["m0"], n)

    def test_long_chains_and_repeated_splits_are_followed(self):
        n = 1200
        self.book.data["event"] = []
        for k in range(n):
            self.book.event("name", thing=f"c{k}", kind="concept", label=f"C{k}")
        for k in range(n - 1):
            self.book.merge(f"c{k}", f"c{k + 1}", decision="D")
        top = f"c{n - 1}"
        for k in range(40):   # split in two and joined again, each time
            self.book.event("split", thing=top, impact=[], decision="D", into=[
                {"thing": f"l{k}", "label": "l"}, {"thing": f"r{k}", "label": "r"}])
            self.book.merge(f"l{k}", f"r{k}", decision="D")
            top = f"r{k}"
        self.assertEqual(self.book.tool("--show", "c0")[1].splitlines()[0], f"c0: now {top}")

    def test_a_date_does_not_go_back(self):
        self.book.event("rename", thing="c1", label="x")
        self.book.data["event"][-1]["date"] = "2026-12-02"
        self.refused("event 5 is dated before")


class Input(Base):
    def test_values_that_do_not_fit_are_refused(self):
        def change(path, value):
            def go(d):
                for k in path[:-1]:
                    d = d[k]
                if value is None:
                    del d[path[-1]]
                else:
                    d[path[-1]] = value
            return go
        cases = [
            (("identities",), "x"), (("id",), ""), (("event",), []), (("extra",), 1),
            (("kind", 0, "names"), "x"), (("kind", 0, "reissued"), "no"), (("kind", 0, "authority"), None),
            (("kind", 0, "apart_by"), ["born", "born"]), (("kind", 1, "id"), "person"),
            (("kind", 1, "reissued"), False), (("record", 0, "kind"), "concept"), (("record", 0, "kind"), "ghost"),
            (("record", 1, "id"), "hr-1"), (("record", 0, "key"), {"name": "x"}),
            (("record", 0, "key", 0, "value"), 4411), (("record", 0, "key", 0, "value"), " 4411"),
            (("record", 0, "key", 0, "from"), "soon"), (("record", 0, "key", 0, "until"), 5),
            (("rule", 0, "keys"), []), (("rule", 0, "decision"), None), (("rule", 0, "kind"), "ghost"),
            (("rule", 0, "example", 0, "records"), ["hr-1"]), (("rule", 0, "example", 0, "same"), 1),
            (("event", 0, "thing"), "p 1"), (("event", 0, "thing"), "hr-2"), (("event", 0, "record"), "ghost"),
            (("event", 0, "record"), None), (("event", 3, "record"), "hr-1"), (("event", 0, "kind"), "ghost"),
            (("event", 1, "record"), "hr-1"), (("event", 0, "by"), None), (("event", 0, "date"), 20261203)]
        for path, value in cases:
            with self.subTest(path=path, value=value):
                book = Ledger(self)
                change(path, value)(book.data)
                self.refused("ERROR", book=book)

    def test_event_fields_that_do_not_fit_are_refused(self):
        for do, fields in (("merge", {"thing": "p3", "into": "p1"}),
                           ("merge", {"thing": "p1", "into": "p1", "impact": []}),
                           ("merge", {"thing": "p3", "into": "p1", "impact": [], "rule": "same-number@2"}),
                           ("merge", {"thing": "p3", "into": "p1", "impact": [], "rule": "same-number@1",
                                      "decision": "D"}),
                           ("merge", {"thing": "p3", "into": "ghost", "impact": []}),
                           ("merge", {"thing": "p3", "into": "p1", "impact": [], "score": 2}),
                           ("merge", {"thing": "p3", "into": "p1", "impact": "nobody"}),
                           ("merge", {"thing": "p3", "into": "p1", "impact": [], "score": True}),
                           ("propose", {"things": ["p1"]}), ("propose", {"things": ["p1", "c1"]}),
                           ("apart", {"things": ["p1", "p2"]}), ("undo", {"event": 1.0}),
                           ("role", {"thing": "p1", "role": "x", "context": "y", "from": "2026-01-01",
                                     "until": "2025-01-01"}),
                           ("split", {"thing": "p1", "impact": [], "decision": "D", "into": [
                               {"thing": "p5", "label": "x", "records": ["hr-1"]}]})):
            with self.subTest(do=do, fields=fields):
                self.refused("event 5", book=Ledger(self).event(do, **fields))

    def test_a_proposal_about_things_kept_apart_is_refused(self):
        self.book.apart().event("propose", things=["p2", "p1"])
        self.refused("event 6", "already recorded as apart")

    def test_a_rule_for_another_kind_is_refused(self):
        self.book.data["kind"].append({**KIND, "id": "branch"})
        self.book.data["record"] += [{**Ledger.record(r, "Main"), "kind": "branch"} for r in ("b-1", "b-2")]
        for n in "12":
            self.book.event("name", thing=f"b{n}", kind="branch", label="Main", record=f"b-{n}")
        self.book.merge("b2", "b1")
        self.refused("event 7", "another kind")

    def test_a_file_that_is_missing_or_not_toml_is_refused(self):
        for data in (None, b"\xff", b"a = [", b"[" * 100_000):
            with self.subTest(data=data and data[:3]):
                path = self.book.dir / "bad.toml"
                path.unlink(missing_ok=True)
                if data is not None:
                    path.write_bytes(data)
                r = subprocess.run([sys.executable, str(TOOL), "--ledger", str(path), "--report", "r.json"],
                                   cwd=self.book.dir, capture_output=True, text=True, encoding="utf-8")
                self.assertEqual((r.returncode, r.stderr), (2, ""))
                self.assertTrue(r.stdout.startswith("ERROR "), r.stdout)

    def test_a_record_without_an_identifier_is_listed(self):
        self.book.data["record"].append(Ledger.record("x-1", "X"))
        _, report = self.things(1)
        self.assertIn("record x-1 has no identifier yet", report["to_review"])

    def test_an_existing_report_is_kept(self):
        (self.book.dir / "report.json").write_text("mine", encoding="utf-8", newline="\n")
        code, out = self.book.tool("--report", "report.json")
        self.assertEqual((code, (self.book.dir / "report.json").read_text(encoding="utf-8")), (2, "mine"), out)

    @unittest.skipIf(sys.platform == "win32", "needs a limit on file size")
    def test_a_report_that_cannot_be_written_in_full_leaves_nothing(self):
        import resource
        self.book.tool("--report", "whole.json")
        r = subprocess.run([sys.executable, str(TOOL), "--ledger", "ledger.toml", "--report", "part.json"],
                           cwd=self.book.dir, capture_output=True, text=True,
                           preexec_fn=lambda: resource.setrlimit(resource.RLIMIT_FSIZE, (1024, 1024)), encoding="utf-8")
        self.assertEqual((r.returncode, r.stderr, (self.book.dir / "part.json").exists()), (2, "", False), r.stdout)

    def test_the_command_needs_one_task(self):
        for args in ((), ("--report", "a.json", "--show", "p1"), ("--show", "p1", "--previous", "a.json")):
            self.assertEqual(self.book.tool(*args)[0], 2)

    def test_the_template_is_a_sound_ledger(self):
        self.book.data = tomllib.loads(TEMPLATE.read_text(encoding="utf-8"))
        things, _ = self.things(0)
        base = "https://id.example.org/library/"
        self.assertEqual(things[base + "staff/s0003"]["now"], [base + "staff/s0001"])
        self.assertEqual(things[base + "renewal"]["former_labels"], ["Renewal"])


class EveryShortHistory(Base):
    def test_three_events_in_any_order_leave_what_a_plain_model_says(self):
        """Every sequence of three decisions about three things, compared with a model that keeps only sets."""
        self.book.data["record"][1]["key"].pop()
        pairs = list(itertools.permutations(("p1", "p2", "p3"), 2))
        steps = [("merge", a, b) for a, b in pairs] + [("apart", a, b) for a, b in pairs if a < b]
        steps += [("undo", n, None) for n in (5, 6)]
        refused = applied = 0
        for story in itertools.product(steps, repeat=3):
            data = copy.deepcopy(self.book.data)
            for do, a, b in story:
                data["event"].append({"do": do, "date": "2026-12-03", "by": "x", "why": "y", **(
                    {"thing": a, "into": b, "impact": ["i"], "decision": "d"} if do == "merge" else
                    {"things": [a, b], "decision": "d"} if do == "apart" else {"event": a})})
            expected = model(story)
            try:
                state, _ = identities.replay(read(data))
                got = {x: (state.now(x)[0], sorted(state.records(state.now(x)[0]))) for x in ("p1", "p2", "p3")}
                applied += 1
            except identities.Invalid as exc:
                got, refused, story = None, refused + 1, (story, str(exc))
            self.assertEqual(got, expected, story)
        self.assertGreater(min(refused, applied), 100)


RECORD = {"p1": "hr-1", "p2": "hr-2", "p3": "crm-1"}


def model(story):
    """Where each thing leads and which records it shares, or None when the story is refused."""
    def tell(events):
        to, apart = {p: p for p in RECORD}, []
        for do, a, b in events:
            if to[a] != a or to[b] != b or any({to[x], to[y]} == {a, b} for x, y in apart):
                return None
            if do == "merge":
                to = {p: b if t == a else t for p, t in to.items()}
            else:
                apart.append((a, b))
        return to
    counted = []
    for n, (do, a, b) in enumerate(story, 5):
        if do == "undo":
            if a >= n:
                return None
            if a not in {k for k, _ in counted}:   # undone before, or an undo itself
                return None
            counted = [c for c in counted if c[0] != a]
        else:
            counted.append((n, (do, a, b)))
        if tell([e for _, e in counted]) is None:
            return None
    to = tell([e for _, e in counted])
    return {p: (t, sorted(RECORD[q] for q in RECORD if to[q] == t)) for p, t in to.items()}


def read(data):
    with tempfile.TemporaryDirectory() as folder:       # Windows cannot open a temporary file a second time
        path = Path(folder) / "ledger.toml"
        path.write_text("\n".join(f"{k} = {toml(v)}" for k, v in sorted(data.items(), key=lambda kv: isinstance(kv[1], list))),
                        encoding="utf-8", newline="\n")
        return identities.read_ledger(path)


# The rule for a link, checked over every combination here and symbolically by CrossHair in the check script.

def link_rule(decided: bool, tested: bool, agree: bool, conflict: bool, unique: bool, affects: bool,
              waits: bool) -> bool:
    """
    post: not (conflict and __return__)
    post: decided or __return__ == (tested and agree and unique and not (affects or waits or conflict))
    post: not decided or __return__ == (not conflict)
    """
    return identities.may_link(decided, tested, agree, conflict, unique, affects, waits)


class Links(unittest.TestCase):
    def test_every_combination(self):
        for decided, tested, agree, conflict, unique, affects, waits in itertools.product((False, True), repeat=7):
            by_rule = (tested, agree, unique, affects, waits) == (True, True, True, False, False)
            self.assertEqual(link_rule(decided, tested, agree, conflict, unique, affects, waits),
                             (decided or by_rule) and not conflict)


if __name__ == "__main__":
    unittest.main()
