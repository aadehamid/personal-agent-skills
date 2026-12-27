"""Tests for views.py: one item in several classifications, what is left out, and what each use can rely on.

Run: uv run --no-project --python=">=3.11" python -m unittest test_views
"""
import importlib.util
import itertools
import json
import os
import re
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(HERE))
import reconcile  # noqa: E402
import test_trace_claim as tt  # noqa: E402
import views  # noqa: E402
from test_reuse import passage, toml  # noqa: E402

HANDBOOK = """# Handbook
Invoice approval: a manager accepts that an invoice may be paid.
Credit approval: a lender accepts the risk of a new loan.
Finance: the department that keeps the accounts.
Lending: the department that grants loans.
Procure to pay: the steps from an order to its payment.
Loan origination: the steps from an application to a loan.
Finance approves every invoice.
Lending approves every loan.
An invoice is approved in procure to pay.
A loan is approved in loan origination.
An invoice under ten dollars is paid without approval.
"""
LINES = HANDBOOK.splitlines()
WORKSHOP = """Paying a supplier is an invoice approval and never a credit approval.
Nobody could say who approves an invoice for a loan fee.
"""
GLOSSARY = "# Glossary\n\n## Approval\n\nIt has two meanings.\n"
DECISION = "# What approval means\n\nOpen. The definitions are in the handbook.\n"


def says(line):
    """A passage that quotes one whole line of the handbook."""
    return passage("H1", line, LINES[line - 1])


def item(iid, label, line, **changes):
    return {"id": iid, "label": label, "definition": [says(line)], **changes}


def place(iid, view, under, line, relation="is done by"):
    return {"item": iid, "view": view, "under": under, "relation": relation, "basis": [says(line)]}


class Project(tt.Project):
    """A handbook, a workshop and a record in which two approvals each have a department and a process."""

    def __init__(self, case):
        super().__init__(case)
        self.source("H1", "handbook.md", HANDBOOK)
        self.source("W1", "workshop.txt", WORKSHOP, kind="interview", speaker="the finance lead", attribution="named",
                    date="2026-12-20", scope="approvals")
        self.file("GLOSSARY.md", GLOSSARY)
        self.file("decisions/approval.md", DECISION)
        self.r = {
            "views": "ontology-views/1", "id": "V1", "question": "Where does each approval belong?",
            "item": [item("invoice-approval", "Invoice approval", 2), item("credit-approval", "Credit approval", 3),
                     item("finance", "Finance", 4), item("lending", "Lending", 5),
                     item("procure-to-pay", "Procure to pay", 6), item("origination", "Loan origination", 7)],
            "view": [{"id": "by-department", "label": "Department", "criterion": "Who does the work?", "strict": True},
                     {"id": "by-process", "label": "Process", "criterion": "When is it done?", "strict": True}],
            "place": [place("invoice-approval", "by-department", "finance", 8),
                      place("credit-approval", "by-department", "lending", 9),
                      place("invoice-approval", "by-process", "procure-to-pay", 10, "is a step of"),
                      place("credit-approval", "by-process", "origination", 11, "is a step of")],
            "use": [{"id": "route", "statement": "Send each invoice to the people who approve it.",
                     "needs": ["invoice-approval"], "views": ["by-department"]},
                    {"id": "audit", "statement": "Show when each loan was approved.",
                     "needs": ["credit-approval"], "views": ["by-process"]}],
        }

    def term(self, **changes):
        """The workshop's record of the two meanings of approval."""
        self.r["term"] = [{
            "label": "approval", "state": "agreed", "glossary": "GLOSSARY.md#approval",
            "decision": "decisions/approval.md#what-approval-means",
            "meaning": [{"item": "invoice-approval", "context": "accounts payable"},
                        {"item": "credit-approval", "context": "retail lending"}],
            "counterexample": [{"statement": "Paying a supplier.", "fits": "invoice-approval",
                                "fails": "credit-approval",
                                "basis": [passage("W1", 1, WORKSHOP.splitlines()[0])]}],
            "exception": [{"statement": "Who approves an invoice for a loan fee?", "state": "open",
                           "affects": ["route"], "basis": [passage("W1", 2, WORKSHOP.splitlines()[1])]}], **changes}]
        return self

    def omit(self, **changes):
        self.r.setdefault("omission", []).append({
            "what": "Invoices under ten dollars", "kind": "excluded", "reason": "They are paid without approval.",
            "review_when": "The limit changes.", "affects": [], **changes})
        return self

    def check(self, name="report.json", previous=None, candidates=None):
        args = ["--sources", self.write_sources(), "--record", self.file("views.toml", toml(self.r)),
                "--report", self.dir / name]
        if previous:
            args += ["--previous", self.dir / previous]
        if candidates:
            args += ["--candidates", self.dir / candidates]
        r = subprocess.run([sys.executable, str(HERE / "views.py"), *map(str, args)], capture_output=True, text=True, encoding="utf-8")
        path = self.dir / name
        if r.returncode == 2:
            self.case.assertFalse(path.exists(), r.stderr)
            return 2, r.stderr, None
        self.case.assertEqual((r.returncode in (0, 1), r.stderr), (True, ""))   # a crash exits with 1 too
        return r.returncode, r.stdout, json.loads(path.read_text(encoding="utf-8"))


class Base(unittest.TestCase):
    def reviewed(self, p, *lines, **how):
        """The record gives a report whose review list has a line holding each of these."""
        code, out, report = p.check(**how)
        self.assertEqual(code, 1, out)
        for words in lines:
            self.assertTrue(any(words in line for line in report["to_review"]), (words, report["to_review"]))
        return report

    def refused(self, p, *words):
        code, out, _ = p.check()
        self.assertEqual(code, 2, out)
        for w in words:
            self.assertIn(w, out)
        return out

    def entry(self, report, iid):
        return next(i for i in report["items"] if i["id"] == iid)

    def use(self, report, uid):
        return next(u for u in report["uses"] if u["id"] == uid)


class OneItemInTwoViews(Base):
    """An item keeps one identity, and each view says where it belongs by its own criterion."""

    def test_an_item_is_found_by_department_and_by_process(self):
        code, out, report = Project(self).check()
        self.assertEqual((code, report["to_review"]), (0, []), out)
        self.assertEqual([i["id"] for i in report["items"]].count("invoice-approval"), 1)
        places = self.entry(report, "invoice-approval")["places"]
        self.assertEqual([(p["view"], p["path"], p["standing"]) for p in places],
                         [("by-department", ["finance"], "stands"), ("by-process", ["procure-to-pay"], "stands")])
        self.assertEqual(places[0]["parents"][0]["relation"], "is done by")
        self.assertEqual(places[0]["parents"][0]["basis"][0]["original_wording"], LINES[7])
        self.assertIn("Department: Finance", out)
        self.assertIn("Process: Procure to pay", out)

    def test_a_path_goes_up_to_the_top(self):
        p = Project(self)
        p.r["item"].append(item("company", "Company", 1, definition=[passage("H1", 1, "Handbook")]))
        p.r["place"].append(place("finance", "by-department", "company", 8, "is part of"))
        _, out, report = p.check()
        self.assertEqual(self.entry(report, "invoice-approval")["places"][0]["path"], ["company", "finance"])
        self.assertIn("Department: Company > Finance", out)

    def test_an_id_names_one_thing(self):
        p = Project(self)
        p.r["item"].append(item("invoice-approval", "Another", 3))
        self.refused(p, "id")
        p = Project(self)
        p.r["view"][0]["id"] = "finance"
        self.refused(p, "id")

    def test_two_items_with_one_label_are_kept_apart_and_listed(self):
        p = Project(self)
        p.r["item"][1]["label"] = "invoice Approval"
        report = self.reviewed(p, "invoice-approval, credit-approval share a label")
        self.assertEqual(len(report["items"]), 6)
        self.assertEqual({u["state"] for u in report["uses"]}, {"blocked"})

    def test_an_equivalence_cannot_be_written(self):
        p = Project(self)
        p.r["item"][0]["same_as"] = "credit-approval"
        self.refused(p, "item table 1 has a field this tool does not know")


class Boundaries(Base):
    """A domain, a module and a release say what they hold. None is a view, and none gives an item a parent."""

    def boundaries(self, p):
        p.r["boundary"] = [
            {"id": "payables", "kind": "domain", "label": "Payables", "holds": ["invoice-approval"]},
            {"id": "core", "kind": "module", "label": "Core module", "holds": ["invoice-approval", "credit-approval"]},
            {"id": "r1", "kind": "release", "label": "Release 1", "holds": ["credit-approval"]}]
        return p

    def test_boundaries_are_shown_apart_from_the_views(self):
        code, out, report = self.boundaries(Project(self)).check()
        self.assertEqual(code, 0, out)
        entry = self.entry(report, "invoice-approval")
        self.assertEqual(entry["held_by"], {"domain": ["payables"], "module": ["core"], "release": []})
        self.assertEqual([p["view"] for p in entry["places"]], ["by-department", "by-process"])

    def test_a_boundary_is_neither_a_view_nor_a_parent(self):
        for field, value in (("view", "core"), ("under", "payables")):
            with self.subTest(field=field):
                p = self.boundaries(Project(self))
                p.r["place"][0][field] = value
                self.refused(p, f"place table 1 {field}", "a module" if value == "core" else "a domain")

    def test_an_item_may_share_its_label_with_a_boundary_only_visibly(self):
        p = self.boundaries(Project(self))
        p.r["boundary"][0]["label"] = "Finance"
        report = self.reviewed(p, "finance, payables share a label")
        self.assertEqual({u["state"] for u in report["uses"]}, {"ready to model"})


class SecondParent(Base):
    """A strict view gives each item one parent. The tool rejects a second and picks neither."""

    def second(self, p, strict=True):
        p.r["view"][0]["strict"] = strict
        p.r["place"].append(place("invoice-approval", "by-department", "lending", 12, "is waived by"))
        return p

    def test_a_second_parent_in_a_strict_view_is_rejected_and_both_stay_visible(self):
        p = self.second(Project(self))
        report = self.reviewed(p, "invoice-approval has 2 parents in the strict view by-department (finance, lending)")
        self.assertIn("Department: Finance or Lending (rejected)", p.check(name="again.json")[1])
        dept, process = self.entry(report, "invoice-approval")["places"]
        self.assertEqual((dept["standing"], [q["under"] for q in dept["parents"]]),
                         ("rejected", ["finance", "lending"]))
        self.assertEqual(process["standing"], "stands")
        self.assertEqual(self.use(report, "route")["state"], "blocked")
        self.assertEqual(self.use(report, "audit")["state"], "ready to model")

    def test_a_rejected_place_blocks_only_the_uses_of_its_view(self):
        p = self.second(Project(self))
        p.r["use"][1]["needs"] = ["invoice-approval"]
        self.assertEqual([u["state"] for u in p.check()[2]["uses"]], ["blocked", "ready to model"])

    def test_every_parent_of_a_place_needs_evidence(self):
        p = self.second(Project(self), strict=False)
        p.r["place"][4]["basis"] = [passage("H1", 12, "Words that are not there.")]
        _, _, report = p.check()
        self.assertEqual(self.entry(report, "invoice-approval")["places"][0]["standing"], "unverified")

    def test_an_item_below_a_loop_is_not_in_it(self):
        p = Project(self)
        p.r["view"][0]["strict"] = False
        p.r["place"] += [place(a, "by-department", b, 12) for a, b in (("finance", "lending"), ("lending", "finance"))]
        _, _, report = p.check()
        self.assertEqual({e["id"]: e["places"][0]["standing"] for e in report["items"][:4]},
                         {"invoice-approval": "stands", "credit-approval": "stands", "finance": "rejected",
                          "lending": "rejected"})
        self.assertEqual(self.use(report, "route")["state"], "blocked")

    def test_a_second_parent_in_an_open_view_waits_for_review(self):
        report = self.reviewed(self.second(Project(self), strict=False), "has 2 parents in the view by-department")
        self.assertEqual(self.entry(report, "invoice-approval")["places"][0]["standing"], "for review")
        self.assertEqual(self.use(report, "route")["state"], "blocked")

    def test_a_second_parent_higher_up_blocks_what_lies_below(self):
        p = Project(self)
        p.r["place"] += [place("finance", "by-department", u, 12) for u in ("lending", "origination")]
        report = self.reviewed(p, "finance has 2 parents")
        self.assertEqual(self.entry(report, "invoice-approval")["places"][0]["standing"], "stands")
        self.assertEqual(self.use(report, "route")["state"], "blocked")

    def test_an_item_above_itself_is_rejected(self):
        for chain in (["finance"], ["invoice-approval"], ["lending", "finance"]):
            with self.subTest(chain=chain):
                p = Project(self)
                p.r["view"][0]["strict"] = False
                p.r["place"] += [place(a, "by-department", b, 12) for a, b in zip(["finance"] + chain, chain)]
                report = self.reviewed(p, "above itself")
                self.assertEqual(self.entry(report, "finance")["places"][0]["standing"], "rejected")
                self.assertEqual(self.use(report, "route")["state"], "blocked")

    def test_the_same_place_twice_is_refused(self):
        p = Project(self)
        p.r["place"].append(dict(p.r["place"][0], relation="belongs to"))
        self.refused(p, "place table 5")


class Evidence(Base):
    """A place or a definition counts only when its words are in its source."""

    def test_words_that_are_not_in_the_source_leave_the_place_unverified(self):
        p = Project(self)
        p.r["place"][0]["basis"][0]["quote"] = "Lending approves every invoice."
        report = self.reviewed(p, "place table 1: passage 1 is mismatch")
        self.assertEqual(self.entry(report, "invoice-approval")["places"][0]["standing"], "unverified")
        self.assertEqual(self.use(report, "route")["state"], "blocked")

    def test_a_changed_source_blocks_every_use_that_rests_on_it(self):
        p = Project(self)
        p.file("handbook.md", HANDBOOK + "New.\n")
        report = self.reviewed(p, "item table 1: passage 1 is unresolved")
        self.assertEqual({u["state"] for u in report["uses"]}, {"blocked"})

    def test_an_item_without_a_definition_says_why_and_blocks_its_uses(self):
        for iid, n in (("invoice-approval", 0), ("finance", 2)):
            with self.subTest(item=iid):
                p = Project(self)
                del p.r["item"][n]["definition"]
                p.r["item"][n]["undefined"] = "Two teams disagree."
                report = self.reviewed(p, f"{iid} has no definition: Two teams disagree.")
                self.assertIn(iid, " ".join(self.use(report, "route")["blocked_by"]))
                self.assertEqual(self.use(report, "audit")["state"], "ready to model")

    def test_an_item_gives_a_definition_or_the_reason_for_none(self):
        for changes in ({"undefined": "x"}, {}):
            p = Project(self)
            p.r["item"][0].update(changes)
            if not changes:
                del p.r["item"][0]["definition"]
            self.refused(p, "item table 1 must give either")

    def test_evidence_from_interviews_alone_is_marked(self):
        p = Project(self)
        p.r["place"][0]["basis"] = [passage("W1", 1, "Paying a supplier is an invoice approval")]
        self.reviewed(p, "place table 1 rests only on interviews")
        p.r["place"][0]["basis"].append(says(8))
        code, out, _ = p.check(name="second.json")
        self.assertEqual(code, 0, out)

    def test_an_interview_alone_makes_no_use_ready(self):
        spoken = [passage("W1", 1, WORKSHOP.splitlines()[0])]
        for change in (lambda p: p.r["place"][0].update(basis=spoken),
                       lambda p: p.r["item"][0].update(definition=spoken),
                       lambda p: p.r["item"][2].update(definition=spoken)):
            p = Project(self)
            change(p)
            report = self.reviewed(p)
            self.assertEqual([u["state"] for u in report["uses"]], ["blocked", "ready to model"])
        p.r["item"][2]["definition"] = spoken + [says(4)]   # and beside a document it takes nothing away
        self.assertEqual(self.use(p.check(name="both.json")[2], "route")["state"], "ready to model")

    def test_a_restricted_workbook_leaves_a_check_for_a_person(self):
        p = Project(self)
        p.source("B1", "pay.xlsx", b"cells", kind="workbook", access="restricted")
        self.reviewed(p, "restricted workbook")

    def test_restricted_evidence_is_refused_without_naming_it(self):
        for restrict in ({"access": "restricted"}, {"restricted_lines": [[2, 2]]}):
            with self.subTest(restrict=restrict):
                p = Project(self)
                p.source("R1", "secret.md", "# Secret merger\nThe Falcon desk approves every large invoice.\n",
                         **restrict)
                p.r["place"][0]["basis"] = [passage("R1", 2, "The Falcon desk approves every large invoice.")]
                out = self.refused(p, "place table 1", "restricted")
                self.assertNotIn("Falcon", out)
                self.assertNotIn("secret", out)

    def test_the_records_own_words_may_not_repeat_restricted_material(self):
        p = Project(self)
        p.source("R1", "secret.md", "The Falcon desk\n", access="restricted")
        p.r["question"] = "What does the Falcon desk do?"
        self.assertNotIn("Falcon", self.refused(p, "restricted"))


class LeftOut(Base):
    """What a view does not cover is said, with the reason and what brings it back."""

    def test_a_missing_place_must_be_explained(self):
        p = Project(self)
        del p.r["place"][3]
        report = self.reviewed(p, "credit-approval has no place in by-process, and no omission says why")
        self.assertEqual(self.use(report, "audit")["state"], "blocked")
        self.assertEqual(self.use(report, "route")["state"], "ready to model")

    def test_an_explained_gap_is_shown_and_still_blocks_the_use_that_needs_it(self):
        p = Project(self)
        del p.r["place"][3]
        p.omit(what="When a loan is approved", kind="uncovered", reason="Nobody from lending was asked.",
               review_when="Lending joins.", item="credit-approval", view="by-process")
        report = self.reviewed(p, "not covered: When a loan is approved: Nobody from lending was asked. "
                                  "Review when: Lending joins.")
        self.assertFalse(any("credit-approval has no place in by-process, and" in x for x in report["to_review"]))
        self.assertEqual(self.use(report, "audit")["state"], "blocked")

    def test_an_exclusion_is_shown_and_needs_no_review(self):
        code, out, report = Project(self).omit(affects=["route"]).check()
        self.assertEqual(code, 0, out)
        self.assertEqual(report["omissions"][0]["review_when"], "The limit changes.")
        self.assertEqual(self.use(report, "route")["leaves_out"], ["Invoices under ten dollars"])
        self.assertIn("The limit changes.", out)

    def test_uncovered_scope_blocks_only_the_uses_it_affects(self):
        report = self.reviewed(Project(self).omit(kind="uncovered", affects=["route"]), "not covered")
        self.assertEqual([u["state"] for u in report["uses"]], ["blocked", "ready to model"])

    def test_the_kinds_of_omission_are_the_words_that_the_template_quotes(self):
        line = next(x for x in (HERE.parent / "templates/views.toml").read_text(encoding="utf-8").splitlines()
                    if x.startswith("kind = 'uncovered'"))
        quoted = re.findall(r"'(\w+)'", line.split("#")[1])
        self.assertEqual(quoted, ["excluded", "uncovered"])
        for kind in quoted:
            report = Project(self).omit(kind=kind).check()[2]
            self.assertEqual(report["omissions"][0]["kind"], kind)
        self.refused(Project(self).omit(kind="excluded on purpose"), "omission table 1 kind must be one of excluded, uncovered")

    def test_an_omission_cannot_contradict_a_place(self):
        self.refused(Project(self).omit(item="invoice-approval", view="by-process"), "omission table 1", "has a place")

    def test_an_omission_cannot_contradict_a_parent(self):
        p = Project(self).omit(what="Finance", item="finance", view="by-department")
        self.refused(p, "omission table 1")

    def test_a_parent_is_shown_with_the_views_it_is_not_in(self):
        _, out, report = Project(self).check()
        self.assertEqual({i["id"]: i["not_in"] for i in report["items"]}, {
            "invoice-approval": [], "credit-approval": [], "finance": ["by-process"], "lending": ["by-process"],
            "procure-to-pay": ["by-department"], "origination": ["by-department"]})
        self.assertIn("not in Process", out)

    def test_an_omission_names_an_item_and_a_view_or_neither(self):
        self.refused(Project(self).omit(item="invoice-approval"), "omission table 1", "both")


class Meanings(Base):
    """Two meanings of one word stay two items, traced to their views, their glossary entry and their decision."""

    def test_a_workshop_keeps_two_meanings_a_counterexample_and_an_open_exception(self):
        report = self.reviewed(Project(self).term(),
                               "exception 1 of term table 1 is open: Who approves an invoice for a loan fee?",
                               "the use route is blocked: exception 1 of term table 1 is open")
        self.assertFalse(any("rests only on interviews" in line for line in report["to_review"]))
        term = report["terms"][0]
        self.assertEqual([(m["item"], m["context"], m["views"]) for m in term["meanings"]],
                         [("invoice-approval", "accounts payable", ["by-department", "by-process"]),
                          ("credit-approval", "retail lending", ["by-department", "by-process"])])
        self.assertEqual((term["glossary"], term["decision"]),
                         ("GLOSSARY.md#approval", "decisions/approval.md#what-approval-means"))
        self.assertEqual(term["counterexamples"][0]["basis"][0]["interview"]["speaker"], "the finance lead")
        self.assertEqual([u["state"] for u in report["uses"]], ["blocked", "ready to model"])

    def test_an_open_term_blocks_every_use_of_either_meaning(self):
        report = self.reviewed(Project(self).term(state="open"), "term table 1 is open")
        self.assertEqual({u["state"] for u in report["uses"]}, {"blocked"})

    def test_a_settled_exception_blocks_nothing(self):
        p = Project(self).term()
        p.r["term"][0]["exception"][0]["state"] = "settled"
        _, _, report = p.check()
        self.assertEqual({u["state"] for u in report["uses"]}, {"ready to model"})

    def test_words_that_are_not_in_the_source_settle_nothing(self):
        wrong = [passage("W1", 1, "Nobody said this.")]
        p = Project(self).term(exception=[])
        p.r["term"][0]["counterexample"][0]["basis"] = wrong
        report = self.reviewed(p, "counterexample 1 of term table 1 has not been read")
        self.assertEqual({u["state"] for u in report["uses"]}, {"blocked"})
        p = Project(self).term()
        p.r["term"][0]["exception"][0].update(state="settled", basis=wrong)
        report = self.reviewed(p, "exception 1 of term table 1 is settled, and its evidence has not been read")
        self.assertEqual([u["state"] for u in report["uses"]], ["blocked", "ready to model"])

    def test_both_definitions_must_be_read_to_tell_two_meanings_apart(self):
        for label in ("Credit approval", "Invoice approval"):   # joined by the term record, and by the label too
            p = Project(self).term(exception=[])
            p.r["item"][1].update(label=label, definition=[passage("H1", 3, "Words that are not there.")])
            p.r["use"][1]["needs"] = ["finance"]
            p.r["use"][1]["views"] = ["by-department"]
            report = self.reviewed(p, "the use route is blocked: the definition of credit-approval has not been read")
            self.assertEqual(self.use(report, "audit")["state"], "ready to model")

    def test_an_agreed_term_without_a_counterexample_blocks_its_uses(self):
        report = self.reviewed(Project(self).term(counterexample=[], exception=[]),
                               "the use route is blocked: term table 1 has no counterexample")
        self.assertEqual({u["state"] for u in report["uses"]}, {"blocked"})

    def test_two_meanings_cannot_name_one_item(self):
        p = Project(self).term()
        p.r["term"][0]["meaning"][1]["item"] = "invoice-approval"
        self.refused(p, "term table 1", "two meanings name one item")
        p = Project(self).term(counterexample=[], exception=[])
        p.r["term"][0]["meaning"].pop()
        self.refused(p, "term table 1 must give at least two meanings")

    def test_a_counterexample_fits_one_meaning_and_not_another(self):
        for fits in ("credit-approval", "finance"):
            with self.subTest(fits=fits):
                p = Project(self).term()
                p.r["term"][0]["counterexample"][0]["fits"] = fits
                self.refused(p, "counterexample 1: fits and fails must be two different meanings")

    def test_a_term_blocks_only_the_uses_of_its_meanings(self):
        p = Project(self)
        p.r["item"].append(item("sign-off", "Sign-off", 12))
        p.r["place"] += [place("sign-off", v, "finance", 8) for v in ("by-department", "by-process")]
        p.term(state="open", exception=[], counterexample=[],
               meaning=[{"item": i, "context": "c"} for i in ("credit-approval", "sign-off")])
        report = self.reviewed(p, "term table 1 is open: its meanings stay apart", "the use audit is blocked")
        self.assertEqual([u["state"] for u in report["uses"]], ["ready to model", "blocked"])

    def test_a_record_of_two_items_does_not_tell_a_third_apart(self):
        p = Project(self).term()
        for i in (0, 1, 5):
            p.r["item"][i]["label"] = "Approval"
        report = self.reviewed(p, "invoice-approval, credit-approval, origination share a label")
        self.assertEqual(self.use(report, "audit")["state"], "blocked")

    def test_a_link_into_restricted_material_does_not_resolve(self):
        p = Project(self).term()
        p.source("R1", "decisions/approval.md", DECISION, access="restricted")
        p.r["term"][0]["decision"] = "decisions/approval.md"
        p.r["question"] = "Where?"
        code, out, _ = p.check()
        self.assertEqual(code, 1, out)   # the link itself is not shown, so nothing repeats the restricted path
        self.assertIn("its decision link does not resolve", out)
        self.assertNotIn("decisions/approval.md", out)

    def test_one_label_with_a_term_record_is_settled_by_that_record(self):
        p = Project(self).term()
        for i in (0, 1):
            p.r["item"][i]["label"] = "Approval"
        report = self.reviewed(p, "exception 1")
        self.assertFalse(any("share a label" in line for line in report["to_review"]))
        self.assertEqual(self.use(report, "audit")["state"], "ready to model")

    def test_agreement_needs_a_counterexample_and_a_readable_decision(self):
        p = Project(self).term()
        del p.r["term"][0]["counterexample"]
        self.reviewed(p, "no counterexample shows the meanings apart")
        for key in ("glossary", "decision"):
            with self.subTest(link=key):
                p = Project(self).term(**{key: "missing.md"})
                report = self.reviewed(p, f"its {key} link does not resolve")
                self.assertIsNone(report["terms"][0][key])
                self.assertEqual(self.use(report, "audit")["state"], "blocked")

    def test_a_decision_that_copies_the_definition_is_listed(self):
        p = Project(self).term()
        p.file("decisions/approval.md", DECISION + "\n" + LINES[1] + "\n")
        self.reviewed(p, "its decision record repeats a definition")
        p.r["term"][0]["decision"] = "handbook.md"   # the source of the definition is no copy of it
        report = self.reviewed(p, "exception 1", name="source.json")
        self.assertFalse(any("repeats" in line for line in report["to_review"]))
        p.term()
        p.file("GLOSSARY.md", GLOSSARY + LINES[1] + "\n")
        p.file("decisions/approval.md", DECISION)
        report = self.reviewed(p, "exception 1", name="second.json")
        self.assertFalse(any("repeats" in line for line in report["to_review"]))

    def test_a_meaning_without_a_view_is_listed(self):
        p = Project(self)
        p.r["item"].append(item("sign-off", "Sign-off", 12))
        p.term(meaning=[{"item": "invoice-approval", "context": "payables"}, {"item": "sign-off", "context": "tests"}],
               counterexample=[], exception=[])
        self.reviewed(p, "sign-off is a meaning of term table 1 and has no place in any view")


class NextSession(Base):
    """A later record is compared with an earlier report, so nothing is merged or dropped between sessions unseen."""

    def resume(self, change, *lines):
        p = Project(self).term(state="open").omit()
        p.check(name="first.json")
        change(p)
        return self.reviewed(p, *lines, name="second.json", previous="first.json")

    def test_nothing_changed_adds_nothing(self):
        p = Project(self).omit()
        p.check(name="first.json")
        code, out, report = p.check(name="second.json", previous="first.json")
        self.assertEqual((code, report["to_review"]), (0, []), out)

    def test_a_merge_is_listed_and_blocks_the_uses_of_both(self):
        def merge(p):
            del p.r["term"]
            del p.r["item"][1]
            p.r["place"] = [q for q in p.r["place"] if q["item"] != "credit-approval"]
            p.r["use"].pop()
        report = self.resume(merge, "item 2 of the previous report is not in this record; a person must confirm it",
                             "the use route is blocked: term 1 of the previous report is not in this record as it was",
                             "term 1 of the previous report is not in this record as it was")
        self.assertNotIn("credit-approval", json.dumps(report))

    def test_a_dropped_term_record_a_new_parent_and_a_dropped_omission_are_listed(self):
        def drop(p):
            del p.r["term"], p.r["omission"]
            p.r["place"][0] = place("invoice-approval", "by-department", "lending", 12)
        self.resume(drop, "term 1 of the previous report is not in this record as it was",
                    "invoice-approval's place in by-department is not as it was in the previous report",
                    "omission 1 of the previous report is not in this record as it was")

    def test_a_view_that_is_gone_is_not_named(self):
        def drop(p):
            p.r["view"].pop()
            p.r["place"] = [q for q in p.r["place"] if q["view"] == "by-department"]
            p.r["use"][1]["views"] = ["by-department"]
        report = self.resume(drop, "view 2 of the previous report is not in this record",
                             "the use route is blocked")
        self.assertNotIn("by-process", json.dumps(report))

    def test_every_change_is_listed_and_blocks_the_uses_it_touches(self):
        term, omission = "term 1 of the previous report", "omission table 1 is not in the previous report"

        def swap(p):
            x = p.r["term"][0]["counterexample"][0]
            x["fits"], x["fails"] = x["fails"], x["fits"]

        def within(*keys):
            """The table that these keys lead to in the record."""
            def table(p):
                at = p.r
                for k in keys:
                    at = at[k]
                return at
            return table

        exception, first = within("term", 0, "exception", 0), within("place", 0)
        both, route, none = {"route", "audit"}, {"route"}, set()
        def meaning(p):
            p.r["item"].append(item("loan-fee", "Loan fee", 12))
            p.r["term"][0]["meaning"].append({"item": "loan-fee", "context": "fees"})
            p.r["omission"] += [{**p.r["omission"][0], "what": "fee", "kind": "excluded", "item": "loan-fee", "view": v,
                                 "affects": []} for v in ("by-department", "by-process")]

        place_a, place_b = "invoice-approval's place in by-department", "invoice-approval's place in by-process"
        for name, change, words, touched in (
                ("definition", lambda p: p.r["item"][0].update(definition=[says(12)]), "the item invoice-approval",
                 both),
                ("label", lambda p: p.r["item"][0].update(label="Paying"), "the item invoice-approval", both),
                ("needs", lambda p: p.r["use"][0].update(needs=["lending"]), "the use route", route),
                ("strict", lambda p: p.r["view"][0].update(strict=False), "the view by-department", route),
                ("criterion", lambda p: p.r["view"][1].update(criterion="Why?"), "the view by-process", {"audit"}),
                ("relation", lambda p: first(p).update(relation="is not done by"), place_a, route),
                ("fewer passages", lambda p: first(p)["basis"].pop(), place_a, route),
                ("another view", lambda p: p.r["place"][2].update(relation="follows"), place_b, none),
                ("settled", lambda p: exception(p).update(state="settled"), term, both),
                ("spared", lambda p: exception(p).update(affects=[]), term, both),
                ("exception's passage", lambda p: exception(p)["basis"].pop(), term, both),
                ("context", lambda p: p.r["term"][0]["meaning"][0].update(context="lending"), term, both),
                ("counterexample", swap, term, both),
                ("reopened", lambda p: p.r["term"][0].update(state="open"), term, both),
                ("another meaning", meaning, "term table 1 is not in the previous report as it is here", both),
                ("another term", lambda p: p.r["term"].append({**p.r["term"][0], "exception": []}),
                 "term table 2 is not in the previous report as it is here", both),
                ("trigger", lambda p: p.r["omission"][0].update(review_when="Never."), omission, {"audit"}),
                ("omission's uses", lambda p: p.r["omission"][0].update(affects=["route"]), omission, both),
                ("another omission", lambda p: p.omit(affects=["route"]), "omission table 3 is not in the previous",
                 route),
                ("one of two alike", lambda p: p.r["omission"].pop(), "omission 2 of the previous", {"audit"}),
                ("no place", lambda p: p.r["place"].pop(0), place_a + " was in the previous report and is gone", route),
                ("boundary", lambda p: p.r["boundary"][0].update(holds=["lending"]), "the boundary books", none),
                ("statement", lambda p: p.r["use"][0].update(statement="Pay."), "the use route", route),
                ("narrowed", lambda p: p.r["use"][0].update(views=["by-process"]), "the use route", route),
                ("a parent above", lambda p: p.r["place"].append(place("finance", "by-department", "lending", 12)),
                 "finance's place in by-department is not as it was", route),
                ("question", lambda p: p.r.update(question="What may go?"), "the record question is not as it was",
                 none),
                ("record", lambda p: p.r.update(id="V2"), "the record id is not as it was", none)):
            with self.subTest(change=name):
                p = Project(self).term().omit(affects=["audit"]).omit(affects=["audit"])
                first(p)["basis"].append(says(4))
                exception(p)["basis"].append(says(12))
                p.r["boundary"] = [{"id": "books", "kind": "domain", "label": "Books", "holds": ["finance"]}]
                p.check(name="first.json")
                change(p)
                report = self.reviewed(p, words, name="second.json", previous="first.json")
                blocked = {u["id"] for u in report["uses"] if any("previous report" in w for w in u["blocked_by"])}
                self.assertEqual(blocked, touched)

    def test_an_item_that_no_use_rests_on_blocks_none_when_it_goes(self):
        p = Project(self)
        p.r["item"].append(item("fee", "Loan fee", 12))
        for view in ("by-department", "by-process"):
            p.omit(what="The loan fee", item="fee", view=view)
        p.check(name="first.json")
        del p.r["omission"], p.r["item"][-1]
        report = self.reviewed(p, "item 7 of the previous report is not in this record", name="second.json",
                               previous="first.json")
        self.assertEqual({u["state"] for u in report["uses"]}, {"ready to model"})

    def test_one_of_two_items_with_one_label_that_goes_blocks_the_uses_of_the_other(self):
        p = Project(self)
        p.r["item"][1]["label"] = "Invoice approval"
        p.check(name="first.json")
        del p.r["item"][1], p.r["use"][1], p.r["place"][3], p.r["place"][1]
        for i in ("lending", "origination"):
            for view in ("by-department", "by-process"):
                p.omit(what=i, item=i, view=view)
        report = self.reviewed(p, "item 2 of the previous report", name="second.json", previous="first.json")
        self.assertEqual(self.use(report, "route")["state"], "blocked")

    def test_what_is_only_new_blocks_nothing(self):
        p = Project(self)
        p.check(name="first.json")
        p.r["item"].append(item("fee", "Loan fee", 12))
        p.r["place"] += [place("fee", "by-department", "lending", 9), place("fee", "by-process", "origination", 9)]
        p.r["use"].append({"id": "fees", "statement": "Find fees.", "needs": ["fee"], "views": ["by-department"]})
        code, out, report = p.check(name="second.json", previous="first.json")
        self.assertEqual((code, report["to_review"]), (0, []), out)

    def test_a_change_blocks_what_rested_on_it_before_and_what_rests_on_it_now(self):
        """The place of Finance is below one use before, and below the other use after."""
        p = Project(self)
        p.r["item"].append(item("company", "Company", 12))
        p.r["place"].append(place("finance", "by-department", "company", 12))
        p.r["use"][1]["views"] = ["by-department"]
        p.omit(what="The company", item="company", view="by-process")
        p.check(name="first.json")
        p.r["place"][0]["under"], p.r["place"][1]["under"] = "lending", "finance"
        p.r["place"][-1]["relation"] = "belongs to"
        report = self.reviewed(p, "finance's place in by-department is not as it was", name="second.json",
                               previous="first.json")
        note = "finance's place in by-department is not as it was in the previous report"
        self.assertEqual([note in u["blocked_by"] for u in report["uses"]], [True, True])

    def test_another_version_of_a_source_blocks_the_uses_that_rest_on_it(self):
        p = Project(self)
        p.source("H2", "lending.md", LINES[2] + "\n" + LINES[4] + "\n" + LINES[10] + "\n")
        p.r["item"][1]["definition"] = [passage("H2", 1, LINES[2])]
        p.r["item"][5]["definition"] = [passage("H2", 2, LINES[4])]
        p.r["place"][3]["basis"] = [passage("H2", 3, LINES[10])]
        p.check(name="first.json")
        p.sources = [s for s in p.sources if s["id"] != "H2"]
        p.source("H2", "lending.md", LINES[2] + "\n" + LINES[4] + "\n" + LINES[10] + "\nExcept on Fridays.\n")
        report = self.reviewed(p, "the source H2 is not as it was in the previous report; a person must confirm it",
                               name="second.json", previous="first.json")
        self.assertEqual([u["state"] for u in report["uses"]], ["ready to model", "blocked"])
        self.assertEqual(sum("previous report;" in line for line in report["to_review"]), 1)
        self.assertEqual([s["id"] for s in report["sources"]], ["H1", "H2"])   # and not the workshop, which none cites

    def test_the_original_of_a_compiled_copy_is_compared_too(self):
        """Another blank line changes the original's bytes, and no word of the copy."""
        p = Project(self)
        p.source("H2", "copy.txt", HANDBOOK, kind="compiled", compiled_from="H1", method="a converter")
        for x in p.r["item"]:
            x["definition"][0]["source"] = "H2"
        for x in p.r["place"]:
            x["basis"][0]["source"] = "H2"
        p.check(name="first.json")
        p.sources = p.sources[1:]
        p.source("H1", "handbook.md", HANDBOOK + "\n")
        report = self.reviewed(p, "the source H1 is not as it was", name="second.json", previous="first.json")
        self.assertEqual({u["state"] for u in report["uses"]}, {"blocked"})

    def test_a_source_that_is_cited_no_more_has_no_line_of_its_own(self):
        p = Project(self)
        p.r["place"][0]["basis"].append(passage("W1", 1, WORKSHOP.splitlines()[0]))
        p.check(name="first.json")
        p.r["place"][0]["basis"].pop()
        report = self.reviewed(p, "invoice-approval's place in by-department", name="second.json",
                               previous="first.json")
        self.assertFalse(any("source" in line for line in report["to_review"]))

    def test_an_item_that_a_new_item_brings_into_a_view_is_listed_and_blocks(self):
        p = Project(self)
        p.r["use"][0].update(needs=["finance"], views=["by-process"])
        p.check(name="first.json")
        p.r["item"].append(item("fee", "Loan fee", 12))
        p.r["place"].append(place("fee", "by-process", "finance", 12))
        p.omit(what="The loan fee", item="fee", view="by-department")
        words = "the use route is blocked: finance's place in by-process is not in the previous report"
        report = self.reviewed(p, words, name="second.json", previous="first.json")
        self.assertEqual(self.use(report, "audit")["state"], "ready to model")

    def test_labels_of_signs_alone_are_the_same_only_when_they_are_equal(self):
        p = Project(self)
        p.r["item"][0]["label"], p.r["item"][1]["label"] = "+", "-"
        p.check(name="first.json")
        p.r["item"][1]["definition"] = [says(12)]
        report = self.reviewed(p, "the item credit-approval is not as it was", name="second.json",
                               previous="first.json")
        self.assertEqual([u["state"] for u in report["uses"]], ["ready to model", "blocked"])

    def test_an_exception_or_an_omission_reaches_a_use_that_does_not_need_its_items(self):
        p = Project(self).term(exception=[])
        p.r["use"].append({"id": "pay", "statement": "Show who pays.", "needs": ["finance"],
                           "views": ["by-department"]})
        p.check(name="first.json")
        p.term()
        p.r["term"][0]["exception"][0].update(affects=["pay"], state="settled")
        report = self.reviewed(p, "the use pay is blocked: term table 1 is not in the previous report as it is here",
                               name="second.json", previous="first.json")
        p.r["place"].pop(0)
        p.omit(what="Invoices", item="invoice-approval", view="by-department")
        p.check(name="third.json")
        p.r["omission"][0]["reason"] = "Another reason."
        report = self.reviewed(p, "the use route is blocked: omission table 1 is not in the previous report as it is",
                               name="fourth.json", previous="third.json")
        self.assertFalse(any("omission" in w for w in self.use(report, "audit")["blocked_by"]))

    def test_a_settled_exception_frees_its_use_once_a_person_has_confirmed_it(self):
        p = Project(self).term()
        p.check(name="first.json")
        p.r["term"][0]["exception"][0]["state"] = "settled"
        report = self.reviewed(p, "a person must confirm it", name="second.json", previous="first.json")
        self.assertEqual(self.use(report, "route")["state"], "blocked")
        _, out, report = p.check(name="third.json", previous="second.json")
        self.assertEqual(self.use(report, "route")["state"], "ready to model", out)

    def test_a_changed_earlier_report_is_refused(self):
        p = Project(self)
        p.check(name="first.json")
        path = p.dir / "first.json"
        path.write_text(path.read_text(encoding="utf-8").replace("Finance", "Money"), encoding="utf-8", newline="\n")
        code, out, _ = p.check(name="second.json", previous="first.json")
        self.assertEqual(code, 2)
        self.assertIn("previous report", out)
        path.write_bytes(reconcile.sealed({"views": "ontology-views/2"}))   # sound, but no report of this tool's
        self.assertIn("previous report", p.check(name="second.json", previous="first.json")[1])
        report = p.check(name="again.json")[2]
        del report["digest"]
        for body in ({"views": "ontology-views-report/1"}, {**report, "items": 3}, ["views"],
                     *({**report, k: {}} for k in ("items", "by_view", "boundaries", "terms", "omissions", "uses",
                                                "sources")),
                     {**report, "record": None}, {**report, "items": [{**report["items"][0], "id": ["a"]}]}):
            path.write_bytes(reconcile.sealed(body))
            code, out, _ = p.check(name="second.json", previous="first.json")
            self.assertEqual((code, out.count("\n")), (2, 1), out)
            self.assertIn("previous report", out)


LOAN = """# Lending policy

A secured loan agreement needs a signature.
A secured loan needs collateral.
"""


class Phrases(Base):
    """A long term keeps the short ones inside it, each with its own item, and the steward picks the reading."""

    PATTERNS = {"p-agreement": ("secured loan agreement", "agreement"), "p-loan": ("secured loan", "secured-loan"),
                "p-contract": ("loan agreement", "loan-contract")}

    def project(self):
        """Three items that a longer phrase and the two inside it stand for, each in a product and a document view."""
        p = Project(self)
        p.source("L1", "lending.md", LOAN)
        shelf = [("agreement", "Secured loan agreement"), ("secured-loan", "Secured loan"),
                 ("loan-contract", "Loan agreement"), ("products", "Products"), ("papers", "Papers")]
        p.r.update({
            "item": [{"id": i, "label": label, "definition": [passage("L1", 3, "A secured loan agreement")]}
                     for i, label in shelf],
            "view": [{"id": "by-kind", "label": "Kind", "criterion": "What is it?", "strict": True},
                     {"id": "by-use", "label": "Use", "criterion": "Who reads it?", "strict": True}],
            "place": [{"item": i, "view": v, "under": u, "relation": "is one of",
                       "basis": [passage("L1", 3, "A secured loan agreement needs a signature.")]}
                      for i, a, b in (("agreement", "papers", "products"), ("secured-loan", "products", "papers"),
                                      ("loan-contract", "papers", "products"))
                      for v, u in (("by-kind", a), ("by-use", b))],
            "use": [{"id": "find", "statement": "Find loans.", "needs": ["secured-loan"], "views": ["by-kind"]}],
            "phrase": [{"pattern": k, "item": i} for k, (_, i) in self.PATTERNS.items()]})
        return p

    def candidates(self, p, phrases=None, **changes):
        """A candidates report in the form extract.py writes, found here by a plain search."""
        items = []
        for pid, (phrase, _) in (phrases or self.PATTERNS).items():
            a = LOAN.find(phrase)
            while a != -1:
                b = a + len(phrase)
                line = LOAN.count("\n", 0, a) + 1
                items.append({"label": "term", "text": phrase, "chars": [a, b], "bytes": [a, b], "lines": [line, line],
                              "patterns": [pid], "status": "candidate"})
                a = LOAN.find(phrase, b)
        items.sort(key=lambda i: i["chars"])
        for n, i in enumerate(items, 1):
            i["n"] = n
        source = next(s for s in p.sources if s["id"] == "L1")
        p.file("candidates.json", json.dumps({
            "candidates": "ontology-candidates/1", "extraction": "done",
            "source": {k: source[k] for k in ("id", "title", "version", "sha256")}, "items": items, **changes}))
        return p

    def test_every_phrase_is_kept_with_its_item_its_characters_and_its_views(self):
        report = self.reviewed(self.candidates(self.project()),
                               'line 3 can be read in more than one way: 1 "secured loan" (secured-loan); '
                               '2 "secured loan agreement" (agreement); '
                               '3 "loan agreement" (loan-contract)', candidates="candidates.json")
        found = report["document"]
        start = LOAN.index("secured loan agreement")
        self.assertEqual([(t["text"], t["items"], t["chars"], t["lines"]) for t in found["terms"]], [
            ("secured loan", ["secured-loan"], [start, start + 12], [3, 3]),
            ("secured loan agreement", ["agreement"], [start, start + 22], [3, 3]),
            ("loan agreement", ["loan-contract"], [start + 8, start + 22], [3, 3]),
            ("secured loan", ["secured-loan"], [LOAN.rindex("secured"), LOAN.rindex("secured") + 12], [4, 4])])
        self.assertEqual(found["overlaps"], [[1, 2, 3]])
        self.assertEqual({p["view"]: p["path"] for p in self.entry(report, "secured-loan")["places"]},
                         {"by-kind": ["products"], "by-use": ["papers"]})

    def test_an_overlap_changes_no_place_and_no_use(self):
        p = self.candidates(self.project())
        _, _, alone = p.check(name="alone.json")
        _, _, report = p.check(candidates="candidates.json")
        for key in ("items", "uses", "terms", "boundaries", "by_view"):
            self.assertEqual(report[key], alone[key])
        self.assertIn("the record's phrases were not looked for: no candidates report was given", alone["to_review"])

    def test_one_phrase_may_stand_for_two_items(self):
        p = self.project()
        p.r["phrase"] = [{"pattern": "one", "item": "secured-loan"}, {"pattern": "two", "item": "agreement"}]
        self.candidates(p, {"one": ("collateral", None)})
        path = p.dir / "candidates.json"
        path.write_text(path.read_text(encoding="utf-8").replace('["one"]', '["one", "two"]'), encoding="utf-8", newline="\n")
        report = self.reviewed(p, '1 "collateral" (secured-loan, agreement)', candidates="candidates.json")
        self.assertEqual(report["document"]["overlaps"], [[1]])

    def test_phrases_side_by_side_do_not_overlap(self):
        p = self.candidates(self.project(), {"p-loan": ("secured ", None), "p-contract": ("loan", None)})
        code, out, report = p.check(candidates="candidates.json")
        self.assertEqual((code, report["document"]["overlaps"]), (0, []), out)

    def test_two_short_phrases_inside_a_long_one_are_one_overlap(self):
        p = self.candidates(self.project(), {"p-agreement": ("secured loan agreement", None), "p-loan": ("loan", None),
                                             "p-contract": ("agreement", None)})
        _, _, report = p.check(candidates="candidates.json")
        self.assertEqual(report["document"]["overlaps"], [[1, 2, 3]])

    def test_a_claim_is_not_a_phrase(self):
        p = self.candidates(self.project())
        path = p.dir / "candidates.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data["items"].insert(1, {**data["items"][0], "label": "claim"})
        for n, i in enumerate(data["items"], 1):
            i["n"] = n
        path.write_text(json.dumps(data), encoding="utf-8", newline="\n")
        _, _, report = p.check(candidates="candidates.json")
        self.assertEqual(len(report["document"]["terms"]), 4)

    def test_a_pattern_without_an_item_is_listed(self):
        p = self.project()
        p.r["phrase"].pop()
        self.reviewed(self.candidates(p), "pattern p-contract stands for no item in the record",
                      '3 "loan agreement" (no item)', candidates="candidates.json")

    def test_a_report_that_does_not_fit_the_document_is_refused(self):
        def changed(p):
            p.file("lending.md", LOAN + "More.\n")

        for change, words in ((changed, "does not match the document"),
                              (lambda p: self.candidates(p, extraction="skipped"), "holds no extraction"),
                              (lambda p: self.candidates(p, items=[{"text": "x"}]), "does not match"),
                              (lambda p: self.candidates(p, items=[{**self.first(p), "patterns": [["a"]]}]), "item 1"),
                              (lambda p: self.candidates(p, items=[{**self.first(p), "label": ["term"]}]), "item 1"),
                              (lambda p: self.candidates(p, items=[{**self.first(p), "patterns": []}]), "item 1"),
                              (lambda p: self.candidates(p, items=[{**self.first(p), "lines": [9, 9]}]), "item 1"),
                              (lambda p: self.candidates(p, items=[{**self.first(p), "status": "approved"}]), "item 1"),
                              (lambda p: self.candidates(p, items=[{**self.first(p), "n": True}]), "item 1"),
                              (lambda p: self.candidates(p, items=[self.first(p), {**self.first(p), "n": 2}]),
                               "item 2")):
            with self.subTest(words=words):
                p = self.candidates(self.project())
                change(p)
                code, out, _ = p.check(candidates="candidates.json")
                self.assertEqual(code, 2, out)
                self.assertIn(words, out)

    def test_a_line_that_another_source_restricts_since_then_is_refused(self):
        p = self.candidates(self.project())
        self.reviewed(p, "line 3 can be read", candidates="candidates.json")
        p.source("R1", "secret.md", "A secured loan needs collateral.\n", access="restricted")
        code, out, _ = p.check(name="second.json", candidates="candidates.json")
        self.assertEqual(code, 2, out)
        self.assertIn("does not match the document and its restrictions now", out)
        self.assertNotIn("secured", out)
        self.assertFalse((p.dir / "second.json").exists())

    def test_a_person_with_access_must_check_when_another_source_is_restricted(self):
        for restrict in ({"access": "restricted"}, {"restricted_lines": [[1, 1]]},
                         {"kind": "interview", "speaker": "Morgan Carter", "attribution": "withheld",
                          "date": "2026-12-20", "scope": "large invoices"}):
            with self.subTest(restrict=restrict):
                p = self.candidates(self.project())
                p.source("R1", "secret.md", "The Falcon desk approves every large invoice.\n", **restrict)
                self.reviewed(p, "a person with access must check the candidates", candidates="candidates.json")

    def test_a_phrase_across_two_blocks_is_refused(self):
        p = self.candidates(self.project())
        a, b = LOAN.index("policy"), LOAN.index("A secured") + 1
        p.file("candidates.json", json.dumps({**json.loads((p.dir / "candidates.json").read_text(encoding="utf-8")), "items": [
            {**self.first(p), "text": LOAN[a:b], "chars": [a, b], "bytes": [a, b], "lines": [1, 3]}]}))
        code, out, _ = p.check(candidates="candidates.json")
        self.assertEqual(code, 2, out)
        self.assertIn("does not match the document", out)

    def first(self, p):
        return json.loads((p.dir / "candidates.json").read_text(encoding="utf-8"))["items"][0]

    def test_a_phrase_that_stands_for_another_item_since_then_is_listed(self):
        p = self.candidates(self.project())
        p.check(name="first.json", candidates="candidates.json")
        p.r["phrase"][1]["item"] = "agreement"
        report = self.reviewed(p, "the phrase p-loan is not as it was in the previous report", name="second.json",
                               previous="first.json", candidates="candidates.json")
        self.assertEqual(self.use(report, "find")["state"], "ready to model")   # a phrase is no part of a use
        p.r["phrase"].pop(1)
        self.reviewed(p, "phrase 2 of the previous report is not in this record", name="third.json",
                      previous="first.json", candidates="candidates.json")

    def test_a_pattern_stands_for_one_item(self):
        p = self.project()
        p.r["phrase"].append({"pattern": "p-loan", "item": "agreement"})
        self.refused(p, "phrase table 4", "a pattern stands for one item")

    @unittest.skipUnless(importlib.util.find_spec("spacy") or os.environ.get("REQUIRE_SPACY"), "spaCy is not installed")
    def test_spacy_keeps_what_the_longest_match_alone_loses(self):
        import spacy
        import spacy.util
        p = self.project()
        p.file("patterns.toml", toml({"patterns": "ontology-patterns/1", "language": "en", "approved_by": "the steward",
                                      "pattern": [{"id": k, "label": "term", "phrase": phrase}
                                                  for k, (phrase, _) in self.PATTERNS.items()]}))
        r = subprocess.run([sys.executable, str(HERE / "extract.py"), "--sources", str(p.write_sources()), "--patterns",
                            str(p.dir / "patterns.toml"), "--source", "L1", "--report", str(p.dir / "candidates.json")],
                           capture_output=True, text=True, encoding="utf-8")
        self.assertIn(r.returncode, (0, 1), r.stderr)
        _, _, report = p.check(candidates="candidates.json")
        kept = [t["text"] for t in report["document"]["terms"]]
        self.assertEqual(kept, ["secured loan", "secured loan agreement", "loan agreement", "secured loan"])
        nlp = spacy.blank("en")
        nlp.add_pipe("span_ruler").add_patterns([{"label": "term", "id": k, "pattern": phrase}
                                                 for k, (phrase, _) in self.PATTERNS.items()])
        doc = nlp(LOAN)
        longest = [s.text for s in sorted(spacy.util.filter_spans(doc.spans["ruler"]), key=lambda s: s.start)]
        self.assertEqual(longest, ["secured loan agreement", "secured loan"])
        self.assertIn("loan agreement", set(kept) - set(longest))   # a valid item, and in no other place in the text


class Input(Base):
    def test_a_report_too_large_to_read_again_is_not_written(self):
        p = Project(self)
        with mock.patch("extract.REPORT_LIMIT", 100), self.assertRaisesRegex(views.Invalid, "nothing was written"):
            views.run(p.write_sources(), p.file("views.toml", toml(p.r)), p.dir / "report.json")
        self.assertFalse((p.dir / "report.json").exists())

    def test_references_must_exist(self):
        cases = [(("place", 0, "item"), "place table 1 item"), (("place", 0, "under"), "place table 1 under"),
                 (("use", 0, "needs"), "use table 1 needs"), (("use", 0, "views"), "use table 1 views")]
        for (table, n, field), words in cases:
            with self.subTest(field=field):
                p = Project(self)
                p.r[table][n][field] = ["nobody"] if table == "use" else "nobody"
                self.assertNotIn("nobody", self.refused(p, words))

    def test_values_of_another_type_are_refused(self):
        paths = [("views",), ("id",), ("question",), ("item", 0, "label"), ("item", 0, "definition"),
                 ("view", 0, "strict"), ("view", 0, "criterion"), ("place", 0, "relation"), ("place", 0, "view"),
                 ("use", 0, "needs"), ("term", 0, "state"), ("term", 0, "meaning"), ("term", 0, "exception"),
                 ("omission", 0, "affects"), ("omission", 0, "kind"), ("boundary", 0, "holds"), ("boundary", 0, "kind")]
        for path, value in itertools.product(paths, (7, [], [7], [[]], {"a": 1}, "")):
            with self.subTest(path=path, value=value):
                p = Project(self).term().omit()
                p.r["boundary"] = [{"id": "core", "kind": "module", "label": "Core", "holds": ["finance"]}]
                at = p.r
                for step in path[:-1]:
                    at = at[step]
                if value == [] and path[-1] in ("affects", "exception"):
                    continue
                at[path[-1]] = value
                self.assertNotIn("Traceback", self.refused(p, "ERROR"))

    def test_an_existing_report_is_kept(self):
        p = Project(self)
        p.file("report.json", "keep me")
        r = subprocess.run([sys.executable, str(HERE / "views.py"), "--sources", str(p.write_sources()), "--record",
                            str(p.file("views.toml", toml(p.r))), "--report", str(p.dir / "report.json")],
                           capture_output=True, text=True, encoding="utf-8")
        self.assertEqual((r.returncode, (p.dir / "report.json").read_text(encoding="utf-8")), (2, "keep me"))

    def test_the_template_is_a_valid_record(self):
        import tomllib
        record = tomllib.loads((HERE.parent / "templates" / "views.toml").read_text(encoding="utf-8"))
        p = Project(self)
        p.sources.clear()
        p.source("H1", "handbook.md", "Handbook\n" + "Text.\n" * 20)
        p.source("I1", "workshop.txt", "Workshop\n" * 20, kind="interview", speaker="the lead", attribution="named",
                 date="2026-12-20", scope="approvals")
        p.r = record
        code, out, _ = p.check()
        self.assertEqual(code, 1, out)


# The standing of a place, over every combination of its facts.

def standing_rule(read: bool, circular: bool, strict: bool, parents: int) -> str:
    """A place stands only with evidence that was read, no loop and one parent. A strict view rejects a second.

    pre: 1 <= parents <= 4
    post: (__return__ == "stands") == (read and not circular and parents == 1)
    post: (__return__ == "rejected") == (circular or (strict and parents > 1))
    post: __return__ != "for review" or (read and not strict and parents > 1)
    """
    return views.standing(read, circular, strict, parents)


class Rules(unittest.TestCase):
    def test_every_combination_has_the_standing_expected(self):
        yes_no = (False, True)
        for read, circular, strict, parents in itertools.product(yes_no, yes_no, yes_no, (1, 2, 3)):
            expected = ("rejected" if circular or (strict and parents > 1) else "unverified" if not read
                        else "stands" if parents == 1 else "for review")
            self.assertEqual(standing_rule(read, circular, strict, parents), expected)


if __name__ == "__main__":
    unittest.main()
