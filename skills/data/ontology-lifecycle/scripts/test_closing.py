r"""Tests for closing and reopening a case with watch.py: a library's letters and van, a bakery's till.

Run: uv run --no-project --python=">=3.11" --with rdflib --with pyshacl --with pyoxigraph \
         python -m unittest test_closing
Without pyoxigraph the tests of a rollout skip; REQUIRE_STORE=1 makes that a failure. The model in formal/ needs
tla2tools.jar 1.7.4 in TLA2TOOLS. Without it, it is skipped, which is not a pass; REQUIRE_TLC=1 makes that a failure.
"""
import copy
import itertools
import json
import os
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from test_watch import NEEDS_TLC, START, Library, Tlc, toml, watch  # noqa: E402

sys.path.append(str(HERE.parents[1] / "ontology-change" / "scripts"))
try:
    from test_rollout import Till
except ImportError:
    if os.environ.get("REQUIRE_STORE") == "1":
        raise
    Till = None


DAY = timedelta(days=1)


class Closing(Library):
    """The policy changed and was repaired. The letters are printed from a file here; the van holds a copy elsewhere."""

    def setUp(self):
        super().setUp()
        self.write("letters.txt", "Late after 21 days.\n")
        self.item("letters", "source", path="letters.txt", sha256=self.sha("letters.txt"), version="21 days")
        self.item("van", "receipt", path="van.toml", holds="21 days")
        self.uses["reminders"] |= {"served_by": ["letters", "van"], "observe_days": 2}
        self.receipt("21 days")
        self.assertEqual(self.run_("scan")[0], 0)
        self.write("policy.md", "A loan lasts at most 14 days.\n")
        self.assertEqual(self.run_("scan")[0], 1)

    def receipt(self, holds, at=None, **more):
        fields = {"receipt": "use-receipt/1", "item": "van", "holds": holds, "by": "driver", "words": "Read aloud."}
        self.write("van.toml", "".join(f"{k} = {toml(v)}\n" for k, v in (fields | more).items())
                   + f"looked_at = {(at or self.clock).isoformat()}\n")

    def repair(self):
        """The new rule reaches the policy's pin, the letters and the van."""
        self.items["policy"]["look"]["sha256"] = self.sha("policy.md")
        self.write("letters.txt", "Late after 14 days.\n")
        self.items["letters"]["look"] |= {"sha256": self.sha("letters.txt"), "version": "14 days"}
        self.items["van"]["look"]["holds"] = "14 days"
        self.receipt("14 days")

    def act(self, command, *more, by, case="C1", review=None):
        review = review or next((c["review"] for c in self.status()["open_cases"] if c["id"] == case), "none")
        return self.run_(command, "--case", case, "--review", review, "--by", by, "--words", "Repaired in 2.0.0.",
                         "--evidence", self.dir / "why.md", *more)

    def accept(self, by="head", **more):
        return self.act("accept", "--use", "reminders", by=by, **more)

    def close(self, by="steward", **more):
        return self.act("close", by=by, **more)

    def days(self, count):
        """Days go by, with a scan and a new receipt each day."""
        for _ in range(count):
            self.clock += DAY
            self.receipt("14 days")
            self.run_("scan")

    def closed(self):
        self.repair()
        self.run_("scan")
        for command in (self.accept, lambda: self.days(2) or self.close()):
            code, out = command()
            self.assertEqual(code, 0, out)

    def stays(self, because, **how):
        code, out = self.close(**how)
        self.assertEqual(code, 2, out)
        self.assertIn(because, out)
        self.assertEqual(self.status()["open_cases"][0]["id"], "C1")

    def test_a_repair_that_is_found_everywhere_accepted_and_observed_closes_the_case(self):
        self.closed()
        code, report = self.look()
        self.assertEqual((code, report["open_cases"], self.states(report)["reminders"]), (0, [], "supported"))
        ended, = report["ended"]
        self.assertEqual((ended["id"], ended["ended"]["how"], ended["ended"]["by"]), ("C1", "closed", "steward"))
        self.assertEqual(set(ended["ended"]["rests_on"]), {"policy", "letters", "van"})
        self.assertEqual(ended["ended"]["evidence"], {"why.md": self.sha("why.md")})

    def test_each_thing_that_is_missing_keeps_it_open(self):
        self.repair()
        self.run_("scan")
        self.stays("head has not accepted the repair")
        self.assertEqual(self.accept()[0], 0)
        self.stays("has to be found good for 2 days")
        self.days(2)
        self.stays("only deputy, head, steward may close it", by="driver")
        self.stays("not what was reviewed", review="0" * 16)
        self.write("letters.txt", "Late after 21 days.\n")
        self.stays("the last look at letters did not find it good")

    def test_a_consumer_that_still_has_the_old_rule_keeps_it_open(self):
        self.repair()
        self.write("letters.txt", "Late after 21 days.\n")
        self.run_("scan")
        self.assertIn("C1 stays open: the last look at letters did not find it good\n", self.accept()[1])
        self.days(3)
        self.stays("the last look at letters did not find it good")

    def test_a_use_that_nothing_looks_at_cannot_be_called_repaired(self):
        for key in ("served_by", "observe_days"):
            del self.uses["reminders"][key]
        self.repair()
        self.run_("scan")
        self.assertIn("served_by of reminders names nothing", self.accept()[1])
        self.days(3)
        self.stays("served_by names nothing that looks at what it reads")

    def test_every_use_that_the_case_reaches_counts(self):
        self.items["policy"]["uses"] = ["reminders", "shelves"]
        self.repair()
        self.run_("scan")
        self.accept()
        self.days(2)
        self.stays("shelves: served_by names nothing")

    def test_a_case_that_reaches_no_use_still_needs_its_own_item_to_be_good(self):
        self.closed()
        with mock.patch.object(watch, "reached", lambda *_: []):
            self.write("policy.md", "A loan lasts at most 10 days.\n")
            self.run_("scan")
            code, out = self.close(case="C2")
        self.assertEqual(code, 2)
        self.assertIn("the last look at policy did not find it good", out)

    def test_a_review_from_before_the_reopening_does_not_close_the_case_again(self):
        """The change is taken back, returns, and is taken back again: only the reopening tells the two times apart."""
        with mock.patch.object(watch, "reached", lambda *_: []):
            self.write("policy.md", "A loan lasts at most 21 days.\n")
            self.run_("scan")
            review = self.status()["open_cases"][0]["review"]
            self.assertEqual(self.close(review=review)[0], 0)
            self.write("policy.md", "A loan lasts at most 14 days.\n")
            self.run_("scan")
            self.assertEqual(len(self.status()["open_cases"][0]["reopened"]), 1)
            self.write("policy.md", "A loan lasts at most 21 days.\n")
            self.run_("scan")
            self.stays("not what was reviewed", review=review)

    def test_a_consumer_that_was_added_since_has_to_be_named_as_unchanged(self):
        self.repair()
        self.write("flyer.txt", "Two weeks.\n")
        self.item("flyer", "source", path="flyer.txt", sha256=self.sha("flyer.txt"), version="1")
        self.uses["reminders"]["served_by"].append("flyer")
        self.run_("scan")
        self.assertIn("flyer is compared with what it was compared with when the case opened, or was not",
                      self.accept()[1])

    def test_a_use_that_was_deleted_from_the_file_is_not_forgotten(self):
        self.repair()
        self.run_("scan")
        del self.uses["reminders"]
        for item in self.items.values():
            item["uses"] = ["shelves"]
        self.uses["shelves"] |= {"served_by": ["letters"], "observe_days": 0}
        self.run_("scan")
        self.assertEqual(self.act("accept", "--use", "shelves", by="head")[0], 0)
        self.stays("reminders: this use is no longer in the watch file")
        code, out = self.act("close", "--gone", "reminders", by="steward")
        self.assertEqual(code, 0, out)

    def test_only_the_owner_of_a_use_accepts_it_and_only_what_they_read(self):
        self.repair()
        self.run_("scan")
        self.assertIn("only head may accept it", self.accept(by="steward")[1])
        self.assertIn("not what was reviewed", self.accept(review="0" * 16)[1])
        self.assertIn("does not reach a use shelves", self.act("accept", "--use", "shelves", by="head")[1])

    def test_a_consumer_that_was_forgotten_in_the_repair_has_to_be_named_as_unchanged(self):
        self.repair()
        self.write("letters.txt", "Late after 21 days.\n")   # nobody corrected the letters, nor what they have to say
        self.items["letters"]["look"] |= {"sha256": self.sha("letters.txt"), "version": "21 days"}
        self.run_("scan")
        self.assertIn("letters is compared with what it was compared with", self.accept()[1])
        self.assertEqual(self.act("accept", "--use", "reminders", "--unchanged", "letters", by="head")[0], 0)

    def test_an_acceptance_of_another_repair_or_of_another_use_does_not_count(self):
        self.repair()
        self.run_("scan")
        self.accept()
        self.days(1)
        self.write("letters.txt", "Late after 14 days!\n")
        self.items["letters"]["look"]["sha256"] = self.sha("letters.txt")
        self.days(3)
        self.stays("head has not accepted")
        self.accept()
        self.uses["reminders"]["observe_days"] = 1
        self.assertIn("reminders: head has not accepted", str(self.status()["open_cases"][0]["to_close"]))
        self.stays("head has not accepted")

    def test_days_without_a_look_are_not_observed(self):
        self.repair()
        self.run_("scan")
        self.accept()
        self.clock += 8 * DAY   # every_days is 7
        self.receipt("14 days")
        self.stays("has to be found good for 2 days")

    def test_an_old_receipt_counts_from_the_day_it_was_written(self):
        self.repair()
        self.run_("scan")
        self.accept()
        self.clock += 3 * DAY   # the scans go on, and the van is silent
        self.run_("scan")
        self.stays("van has to be found good for 2 days")
        self.assertEqual(self.status()["items"]["van"]["compared"], START.isoformat().replace("09:00", "09:02"))
        self.clock += 5 * DAY
        self.run_("scan")
        self.assertEqual(self.states()["reminders"], "suspended")
        self.stays("which is too long ago")

    def test_a_receipt_that_is_about_something_else_or_not_yet_true_gives_nothing(self):
        for change, says in (({"item": "bus"}, "is about bus"), ({"at": self.clock + DAY}, "later than this clock"),
                             ({"receipt": "other/1"}, "receipt")):
            with self.subTest(says):
                (self.dir / "watch.toml.cases.jsonl").unlink()
                self.receipt("21 days", **change)
                self.run_("scan")
                found = next(c for c in self.status()["open_cases"] if c["item"] == "van")["findings"][0]
                self.assertEqual(found["outcome"], "unverified")
                self.assertIn(says, found["says"][0])

    def test_stale_output_after_the_close_reopens_the_case(self):
        self.repair()
        self.run_("scan")
        self.accept()
        self.days(2)
        before = self.status()["open_cases"][0]["review"]
        self.assertEqual(self.close()[0], 0)
        self.receipt("21 days")
        code, report = self.look()
        self.stays("not what was reviewed", review=before)
        self.assertEqual((code, self.states(report)["reminders"]), (1, "suspended"))
        case = next(c for c in report["open_cases"] if c["id"] == "C1")
        self.assertEqual((case["reopened"][0]["why"], case["reopened"][0]["ended"]["how"]), ("van differs", "closed"))
        self.assertEqual(self.run_("scan")[0], 1)
        self.assertEqual(len(next(c for c in self.status()["open_cases"] if c["id"] == "C1")["reopened"]), 1)

    def test_an_old_success_that_arrives_after_the_reopening_closes_nothing(self):
        self.closed()
        old = self.clock - timedelta(hours=1)
        self.receipt("21 days")
        self.run_("scan")
        self.receipt("14 days", at=old)   # written before the case was opened again, and delivered now
        self.assertIn("van has not been found good since the last trouble", self.accept()[1])
        self.clock += 3 * DAY
        self.run_("scan")
        self.stays("van has not been found good since the last trouble")
        self.stays("head has not accepted")
        self.receipt("14 days")
        self.run_("scan")
        self.assertEqual(self.accept()[0], 0)
        self.days(2)
        self.assertEqual(self.close()[0], 0)

    def test_a_report_that_names_the_case_reopens_it(self):
        self.closed()
        say = ("report", "--case", "C1", "--by", "reader", "--words", "My letter says 21.", "--on", "2026-12-17")
        self.assertIn("recorded in C1", self.run_(*say)[1])
        self.assertEqual(self.status()["open_cases"][0]["reopened"][0]["why"], "reported by reader")
        self.assertIn("on record already", self.run_(*say)[1])
        self.stays("head has not accepted")
        self.assertEqual(self.run_("report", "--case", "C7", *say[3:])[0], 2)
        self.assertEqual(self.run_("report", "--item", "policy", *say[1:])[0], 2)

    def test_the_same_wrong_content_reopens_and_another_change_is_another_case(self):
        self.closed()
        self.write("policy.md", "A loan lasts at most 10 days.\n")
        self.assertEqual([c["id"] for c in self.look()[1]["open_cases"]], ["C2"])
        self.receipt("21 days")   # and now the old repair proves wrong too: the newer case takes it over
        report = self.look()[1]
        self.assertEqual([c["id"] for c in report["open_cases"]], ["C2", "C3"])
        self.assertEqual(report["open_cases"][0]["contradicts"][0]["case"], "C1")
        self.run_("scan")
        self.assertEqual(len(self.status()["open_cases"][0]["contradicts"]), 1)

    def test_a_difference_under_a_later_pin_is_not_the_old_case(self):
        self.closed()
        self.items["van"]["look"]["holds"] = "10 days"
        self.assertEqual([(c["id"], c["item"]) for c in self.look()[1]["open_cases"]], [("C2", "van")])

    def test_the_same_wrong_content_of_the_source_opens_the_same_case(self):
        self.write("policy.md", "A loan lasts at most 21 days.\n")   # what upstream had published was a mistake
        self.clock += timedelta(minutes=1)
        self.receipt("21 days")
        self.run_("scan")
        self.assertEqual(self.act("accept", "--use", "reminders", "--unchanged", "letters", "van", by="head")[0], 0)
        self.uses["reminders"]["observe_days"] = 0
        self.assertEqual(self.act("accept", "--use", "reminders", "--unchanged", "letters", "van", by="head")[0], 0)
        self.assertEqual(self.close()[0], 0)
        self.write("policy.md", "A loan lasts at most 14 days.\n")
        self.assertEqual([c["id"] for c in self.look()[1]["open_cases"]], ["C1"])

    def test_the_newer_case_takes_over_the_uses_and_needs_a_new_acceptance(self):
        self.uses["shelves"] |= {"served_by": ["plan"], "observe_days": 0}
        self.items["policy"]["uses"] = ["reminders", "shelves"]
        self.repair()
        self.run_("scan")
        self.accept()
        self.act("accept", "--use", "shelves", "--unchanged", "plan", by="head")
        self.days(2)
        self.assertEqual(self.close()[0], 0)
        self.items["policy"]["uses"] = ["reminders"]
        self.write("policy.md", "A loan lasts at most 10 days.\n")
        self.run_("scan")
        self.assertEqual(self.status()["open_cases"][0]["uses"], ["reminders"])
        self.items["policy"]["look"]["sha256"] = self.sha("policy.md")
        self.receipt("14 days")
        self.run_("scan")
        code, out = self.act("accept", "--use", "reminders", "--unchanged", "letters", "van", case="C2", by="head")
        self.assertEqual(code, 0, out)
        self.write("plan.md", "Shelf B.\n")
        self.run_("scan")
        case = self.status()["open_cases"][0]
        self.assertEqual((case["id"], case["uses"]), ("C2", ["reminders", "shelves"]))
        self.assertIn("reminders: head has not accepted the repair as it is now", case["to_close"])

    def test_every_trouble_ends_the_acceptance_and_starts_the_days_again(self):
        def report():
            self.run_("report", "--item", "policy", "--by", "x", "--words", "Still 21.", "--on", "2026-12-15")

        def unreadable():
            (self.dir / "policy.md").rename(self.dir / "away.md")
            self.run_("scan")
            (self.dir / "away.md").rename(self.dir / "policy.md")

        def old_letters():
            self.write("letters.txt", "Late after 21 days.\n")
            self.run_("scan")
            self.write("letters.txt", "Late after 14 days.\n")

        self.repair()
        for trouble in (report, unreadable, old_letters):
            with self.subTest(trouble.__name__):
                self.receipt("14 days")
                self.run_("scan")
                self.assertEqual(self.accept()[0], 0)
                self.days(1)
                trouble()
                self.days(1)
                self.stays("head has not accepted")
                self.stays("letters has to be found good for 2 days")

    def test_a_receipt_that_cannot_be_read_now_proves_nothing_now(self):
        self.repair()
        self.run_("scan")
        self.accept()
        self.days(2)
        (self.dir / "van.toml").unlink()
        self.stays("the last look at van did not find it good")

    def test_an_older_receipt_after_a_newer_one_starts_the_days_again(self):
        self.repair()
        self.run_("scan")
        self.accept()
        self.days(2)
        self.receipt("14 days", at=self.clock - DAY)
        self.run_("scan")
        self.receipt("14 days")
        self.stays("van has to be found good for 2 days")

    def test_after_a_reopening_every_consumer_is_observed_again(self):
        self.closed()
        self.receipt("21 days")
        self.run_("scan")
        self.receipt("14 days")
        self.run_("scan")
        self.stays("letters has to be found good for 2 days")

    def test_the_ledger_keeps_who_gave_a_receipt(self):
        self.repair()
        self.run_("scan")
        last = json.loads((self.dir / "watch.toml.cases.jsonl").read_text(encoding="utf-8").splitlines()[-1])
        self.assertEqual(last["found"]["van"]["by"], "driver")

    def test_a_difference_that_was_dismissed_proves_no_repair(self):
        self.closed()
        self.receipt("21 days")
        self.run_("scan")
        self.assertEqual(self.dismiss(case="C2")[0], 0)
        self.receipt("21 days")
        self.run_("scan")
        self.assertIn("the last look at van did not find it good", self.accept()[1])
        self.stays("the last look at van did not find it good")

    def test_a_dismissed_difference_that_comes_back_contradicts_a_later_closing(self):
        self.repair()
        self.receipt("21 days")
        self.run_("scan")
        self.assertEqual(self.dismiss(case="C2")[0], 0)
        self.receipt("14 days")
        self.clock += timedelta(minutes=1)
        self.closed()
        self.receipt("21 days")
        self.run_("scan")
        self.assertEqual([c["id"] for c in self.status()["open_cases"]], ["C1"])

    def test_an_acceptance_is_of_the_pins_of_that_day(self):
        old = self.clock
        self.receipt("21 days")
        self.clock += timedelta(minutes=2)
        self.repair()
        self.run_("scan")
        self.assertEqual(self.accept()[0], 0)
        self.items["van"]["look"]["holds"] = "21 days"
        self.receipt("21 days", at=old)
        self.run_("scan")
        for _ in range(2):
            self.clock += DAY
            self.receipt("21 days")
            self.run_("scan")
        self.stays("head has not accepted")
        self.assertIn("van is compared with what it was compared with", self.accept()[1])

    def test_a_review_is_of_what_everything_rests_on(self):
        never_good = self.status()["open_cases"][0]["review"]
        self.items["letters"]["look"]["version"] = "14 days"
        self.assertNotEqual(self.status()["open_cases"][0]["review"], never_good)
        self.repair()
        self.run_("scan")
        before = self.status()["open_cases"][0]["review"]
        self.run_("scan")
        self.assertEqual(self.status()["open_cases"][0]["review"], before)   # nothing new was found
        self.write("letters.txt", "Late after 10 days.\n")
        self.items["letters"]["look"]["sha256"] = self.sha("letters.txt")
        self.assertIn("not what was reviewed", self.accept(review=before)[1])
        unaccepted = self.status()["open_cases"][0]["review"]
        self.assertEqual(self.accept()[0], 0)
        self.assertNotEqual(self.status()["open_cases"][0]["review"], unaccepted)
        self.days(2)
        self.stays("not what was reviewed", review=before)
        accepted = self.status()["open_cases"][0]["review"]
        self.uses["reminders"]["observe_days"] = 1
        self.assertNotEqual(self.status()["open_cases"][0]["review"], accepted)

    def test_nobody_can_accept_what_is_too_old(self):
        self.repair()
        self.run_("scan")
        self.clock += 8 * DAY
        self.assertIn("van was last found good at 2026-12-14T09:02:00+00:00, which is too long ago", self.accept()[1])

    def test_a_consumer_that_failed_once_needs_another_acceptance_and_a_newer_receipt(self):
        self.repair()
        for wrong in ("gone", "21 days"):
            with self.subTest(wrong):
                self.receipt("14 days")
                self.run_("scan")
                self.assertEqual(self.accept()[0], 0)
                old = self.clock
                self.days(1)
                self.receipt(wrong)
                if wrong == "gone":
                    (self.dir / "van.toml").unlink()
                self.run_("scan")
                self.receipt("14 days", at=old)
                self.run_("scan")
                self.stays("van has not been found good since")
                self.days(3)
                self.stays("head has not accepted")

    def test_a_failure_in_the_same_second_as_a_good_look_is_a_failure(self):
        self.repair()
        self.run_("scan")
        self.accept()
        self.days(2)
        review = self.status()["open_cases"][0]["review"]
        self.receipt("14 days")
        self.run_("scan")
        self.clock -= timedelta(minutes=1)
        (self.dir / "van.toml").unlink()
        self.stays("the last look at van did not find it good", review=review)

    def test_days_after_the_trouble_that_nobody_looked_at_do_not_count(self):
        self.closed()
        self.run_("report", "--case", "C1", "--by", "reader", "--words", "Look again.", "--on", "2026-12-17")
        self.clock += 2 * DAY
        self.receipt("14 days")
        self.run_("scan")
        self.assertEqual(self.accept()[0], 0)
        self.stays("has to be found good for 2 days")

    def test_a_use_that_was_deleted_is_missed_also_when_the_case_reached_every_use(self):
        self.items["policy"]["uses"] = "unknown"
        self.run_("scan")
        del self.uses["shelves"], self.items["plan"]
        self.repair()
        self.run_("scan")
        self.assertEqual(self.accept()[0], 0)
        self.days(2)
        self.stays("shelves: this use is no longer in the watch file")
        self.assertEqual(self.act("close", "--gone", "shelves", by="steward")[0], 0)

    def test_what_an_item_was_compared_with_is_taken_from_the_day_the_case_opened(self):
        (self.dir / "watch.toml.cases.jsonl").unlink()
        self.write("policy.md", "A loan lasts at most 21 days.\n")
        self.run_("scan")
        self.items["letters"]["look"]["version"] = "14 days, once they are printed"
        self.write("policy.md", "A loan lasts at most 14 days.\n")
        self.run_("scan")
        self.items["policy"]["look"]["sha256"] = self.sha("policy.md")
        self.items["van"]["look"]["holds"] = "14 days"
        self.receipt("14 days")
        self.run_("scan")
        self.assertIn("letters is compared with what it was compared with", self.accept()[1])

    def observed(self):
        self.repair()
        self.run_("scan")
        self.assertEqual(self.accept()[0], 0)
        self.days(2)

    def ledger(self):
        return [json.loads(line) for line in (self.dir / "watch.toml.cases.jsonl").read_text(encoding="utf-8").splitlines()]

    def test_a_run_that_starts_again_on_the_same_day_is_another_run(self):
        self.repair()
        first = self.clock
        self.receipt("14 days", at=first)
        self.run_("scan")
        self.assertEqual(self.accept()[0], 0)
        self.days(2)
        review = self.status()["open_cases"][0]["review"]
        self.receipt("14 days", at=first)   # the first receipt is delivered again
        self.run_("scan")
        self.receipt("14 days")
        self.run_("scan")
        self.assertEqual(self.status()["open_cases"][0]["good"]["van"]["first"], first.isoformat())
        self.stays("head has not accepted")
        self.stays("not what was reviewed", review=review)

    def test_what_changed_and_was_put_back_ends_an_acceptance(self):
        def pin():
            self.items["letters"]["look"]["version"] += "!"

        def owner():
            self.uses["reminders"]["owner"] = "deputy"

        def pace():
            self.items["letters"]["every_days"] = 6

        def use():
            del self.uses["reminders"]
            for item in self.items.values():
                item["uses"] = ["shelves"]

        def item():
            del self.items["letters"]
            self.uses["reminders"]["served_by"] = ["van"]

        self.repair()
        self.run_("scan")
        for change in (pin, owner, pace, use, item):
            for see in (("scan",), ("report", "--item", "plan", "--by", "reader", "--words", change.__name__, "--on",
                                    "2026-12-14")):
                with self.subTest(change.__name__, see=see[0]):
                    self.receipt("14 days")
                    self.run_("scan")
                    self.assertEqual(self.accept()[0], 0)
                    self.days(2)
                    kept = copy.deepcopy((self.uses, self.items))
                    change()
                    self.clock -= timedelta(minutes=1)   # also when all of it is in the same second
                    self.assertNotEqual(self.run_(*see)[0], 2)
                    self.uses, self.items = kept
                    self.clock -= timedelta(minutes=1)
                    self.run_("scan")
                    self.days(3)
                    self.stays("reminders: head has not accepted")

    def test_an_old_review_does_not_survive_a_change_that_was_put_back(self):
        report = ("report", "--item", "plan", "--by", "reader", "--words", "Hm.")
        self.repair()
        self.run_("scan")
        review = self.status()["open_cases"][0]["review"]
        for owner in ("deputy", "head"):
            self.uses["reminders"]["owner"] = owner
            self.run_(*report, "--on", "2026-12-15" if owner == "head" else "2026-12-14")
        code, out = self.accept(review=review)
        self.assertEqual(code, 2)
        self.assertIn("not what was reviewed", out)

    def test_a_review_is_of_the_words_that_describe_a_use_and_not_only_of_how_often_they_changed(self):
        self.repair()
        self.run_("scan")
        reviews = []
        for what in ("Letters to the van's readers", "Letters to every reader"):
            self.uses["reminders"]["what"] = what
            reviews.append(self.status()["open_cases"][0]["review"])
        self.assertNotEqual(*reviews)
        self.assertIn("not what was reviewed", self.accept(review=reviews[0])[1])
        self.assertEqual(self.accept(review=reviews[1])[0], 0)
        self.days(2)
        self.assertEqual(self.close()[0], 0)   # the ledger that was read again says the same about the use

    def test_every_command_notes_what_the_watch_file_says(self):
        report = ("report", "--item", "unwatched", "--by", "reader", "--words", "Hm.", "--on", "2026-12-14")
        self.run_(*report)
        self.repair()
        absent = ("--case", "C1", "--review", "0", "--by", "head", "--words", "x", "--evidence", self.dir / "absent.md")
        commands = {   # no news, no look to make, refused after the looks, and refused before anything else
            "again": (0, lambda: self.run_(*report)),
            "unwatched": (0, lambda: self.act("dismiss", by="steward", case="C2")),
            "refused": (2, lambda: self.act("dismiss", by="steward", case="C2")),
            "no such day": (2, lambda: self.run_(*report[:-1], "2026-13-14")),
            "no item": (2, lambda: self.run_("report", "--by", "reader", "--words", "Hm.", "--on", "2026-12-14")),
            "close": (2, lambda: self.run_("close", *absent)), "dismiss": (2, lambda: self.run_("dismiss", *absent)),
            "accept": (2, lambda: self.run_("accept", *absent, "--use", "reminders"))}
        for name, (code, command) in commands.items():
            with self.subTest(name):
                self.receipt("14 days")
                self.run_("scan")
                self.assertEqual(self.accept()[0], 0)
                self.days(2)
                self.uses["reminders"]["owner"] = "deputy"
                self.assertEqual(command()[0], code)
                self.uses["reminders"]["owner"] = "head"
                self.stays("reminders: head has not accepted")

    def test_a_consumer_that_opened_the_case_has_to_be_named_when_nothing_changed_there(self):
        self.closed()
        self.receipt("21 days")
        self.run_("scan")   # this opens C1 again, and a case on the van itself
        self.receipt("14 days")
        self.run_("scan")
        code, out = self.accept(case="C2")
        self.assertEqual(code, 2)
        self.assertIn("letters, van is compared with what it was compared with when the case opened", out)
        code, out = self.act("accept", "--use", "reminders", "--unchanged", "letters", "van", by="head", case="C2")
        self.assertEqual(code, 0, out)

    def test_a_case_that_was_contradicted_is_not_dismissed_on_a_look_from_before(self):
        self.closed()
        self.receipt("21 days")
        self.run_("scan")
        self.receipt("14 days")
        self.run_("scan")
        self.act("accept", "--use", "reminders", "--unchanged", "letters", "van", by="head", case="C2")
        self.days(2)
        self.assertEqual(self.act("close", by="head", case="C2")[0], 0)
        kept = (self.dir / "letters.txt").read_text(encoding="utf-8")
        self.write("letters.txt", "Late after 21 days.\n")
        self.run_("scan")
        self.write("letters.txt", kept)
        code, out = self.act("dismiss", by="head", case="C2")
        self.assertEqual(code, 2)
        self.assertIn("older than a report, a reopening or another look", out)

    def test_a_report_after_the_last_look_has_to_be_answered_by_another_look(self):
        self.receipt("10 days")
        self.run_("scan")
        self.run_("report", "--item", "van", "--by", "reader", "--words", "It is wrong.", "--on", "2026-12-14")
        self.assertIn("older than a report", self.act("dismiss", by="head", case="C2")[1])
        self.receipt("10 days")
        self.assertIn("not what was reviewed", self.act("dismiss", by="head", case="C2", review="0")[1])
        self.assertEqual(self.act("dismiss", by="head", case="C2")[0], 0)

    def test_a_look_that_failed_does_not_make_a_newer_receipt_old(self):
        self.receipt("10 days")
        self.run_("scan")
        self.receipt("10 days")
        kept = (self.dir / "van.toml").read_text(encoding="utf-8")
        self.write("van.toml", "")
        self.clock += timedelta(minutes=1)
        self.run_("scan")
        self.write("van.toml", kept)
        self.run_("scan")
        self.assertEqual(self.act("dismiss", by="head", case="C2")[0], 0)

    def dismissed(self):
        """A case on the van that was a false alarm, and the time before it."""
        before = self.clock
        self.receipt("10 days")
        self.run_("scan")
        self.assertEqual(self.act("dismiss", by="head", case="C2")[0], 0)
        return before

    def test_an_old_receipt_ends_no_false_alarm(self):
        """The case was opened again by a report, and then a receipt from before it arrives."""
        before = self.dismissed()
        self.run_("report", "--case", "C2", "--by", "reader", "--words", "It is wrong.", "--on", "2026-12-14")
        self.receipt("21 days", at=before)
        self.run_("scan")
        code, out = self.act("dismiss", by="head", case="C2")
        self.assertEqual(code, 2)
        self.assertIn("older than a report, a reopening or another look", out)
        self.receipt("21 days")
        self.run_("scan")
        self.assertEqual(self.act("dismiss", by="head", case="C2")[0], 0)

    def test_an_older_look_than_the_last_one_ends_no_false_alarm(self):
        self.repair()
        before = self.clock
        self.run_("scan")
        self.receipt("21 days")
        self.run_("scan")
        for holds in ("14 days", "10 days"):   # an older look that is good, and an older one with something else
            with self.subTest(holds):
                self.receipt(holds, at=before)
                self.run_("scan")
                code, out = self.act("dismiss", by="head", case="C2")
                self.assertEqual(code, 2)
                self.assertIn("older than a report, a reopening or another look", out)

    def test_who_may_close_is_judged_by_the_file_that_is_there_in_the_end(self):
        self.repair()
        self.run_("scan")
        self.accept()
        self.days(2)
        look = watch.look

        def new_owner(*args):
            text = (self.dir / "watch.toml").read_text(encoding="utf-8")
            self.write("watch.toml", text.replace('"steward"', '"clerk"'))
            return look(*args)

        with mock.patch.object(watch, "look", new_owner):
            self.stays("only clerk")

    def test_a_use_that_rested_on_the_item_for_a_moment_has_to_be_accepted(self):
        self.repair()
        self.run_("scan")
        self.assertEqual(self.accept()[0], 0)
        self.days(2)
        self.items["policy"]["uses"] = ["reminders", "shelves"]
        refused = self.run_("report", "--item", "absent", "--by", "x", "--words", "y", "--on", "2026-12-14")
        self.assertEqual(refused[0], 2)
        self.items["policy"]["uses"] = ["reminders"]
        self.stays("shelves: head has not accepted the repair as it is now")
        self.assertEqual(self.status()["open_cases"][0]["uses"], ["reminders", "shelves"])

    def test_a_case_about_the_whole_item_reaches_a_use_whatever_concepts_it_lists(self):
        self.uses["shelves"]["concepts"] = ["urn:x:loan"]
        self.repair()   # C1, on a difference
        self.run_("scan")
        self.assertEqual(self.run_("report", "--item", "letters", "--by", "reader", "--words", "It is wrong.",
                                   "--on", "2026-12-14")[0], 0)
        for item in ("policy", "letters"):
            self.items[item]["uses"] = ["reminders", "shelves"]
        self.run_("scan")
        for item in ("policy", "letters"):
            self.items[item]["uses"] = ["reminders"]
        self.run_("scan")
        self.assertEqual([c["uses"] for c in self.status()["open_cases"]], [["reminders", "shelves"]] * 2)

    def test_a_case_about_some_concepts_reaches_who_relies_on_them_or_does_not_say(self):
        def scan(day, outcome, scope, *concepts, pin="p", item="terms"):
            uses = [u for u, listed in scope.items() if set(concepts) & set(listed or [])]
            return {"event": "scan", "at": f"2026-12-{day:02}", "found": {item: {
                "outcome": outcome, "key": " ".join(concepts), "says": [], "pin": pin, "scope": scope, "uses": uses,
                "respond_days": 1, "every_days": 9, **({"concepts": list(concepts)} if concepts else {})}}}

        till = {"till": ["price"]}
        later = {**till, "shop": ["price", "tax"], "van": ["tax"], "kiosk": None}
        opened = [scan(1, "differs", till, "price"), scan(2, "same", till)]
        case = watch.Standing([*opened, scan(3, "same", later), scan(4, "same", till)]).cases["C1"]
        self.assertEqual(case["uses"], ["kiosk", "shop", "till"])
        # C1 is closed and tax changes. Then the letter of C1 proves wrong: C2 takes over what C1 was about
        closing = {"event": "close", "case": "C1", "at": "2026-12-05", "by": "", "words": "", "evidence": {},
                   "gone": [], "rests_on": {"terms": "p", "letter": "l"}}
        again = [closing, scan(6, "differs", till, "tax", pin="q"), scan(7, "differs", till, pin="l", item="letter")]
        standing = watch.Standing([*opened, *again, scan(8, "same", {**till, "cart": ["price"]}, pin="q")])
        self.assertEqual(standing.cases["C2"]["uses"], ["cart", "till"])

    def test_a_slow_look_adds_no_time_to_the_others(self):
        """The policy and the letters are read ten minutes too early, and a checker takes a quarter of an hour."""
        self.item("printer", "checker", program=["true"], says="ok", seconds=1800)
        self.uses["reminders"]["served_by"].append("printer")
        with mock.patch.object(watch, "run", lambda *_: (0, "ok")):
            self.repair()
            self.run_("scan")
            self.assertEqual(self.act("accept", "--use", "reminders", "--unchanged", "printer", by="head")[0], 0)
            self.days(1)
        first = self.clock

        def slow(*_):
            self.clock += timedelta(minutes=15)
            return 0, "ok"

        self.clock += DAY - timedelta(minutes=10)
        self.receipt("14 days")
        with mock.patch.object(watch, "run", slow):
            self.stays("reminders: letters has to be found good for 2 days")
            self.clock = first + DAY
            self.receipt("14 days")
        with mock.patch.object(watch, "run", lambda *_: (0, "ok")):
            self.clock += timedelta(minutes=30)
            self.assertEqual(self.close()[0], 0)

    def test_one_slow_look_is_enough_where_no_time_is_asked_for(self):
        def slow(*_):
            self.clock += timedelta(minutes=15)
            return 0, "ok"

        self.item("printer", "checker", program=["true"], says="ok", seconds=1800)
        self.uses["reminders"] |= {"served_by": ["letters", "van", "printer"], "observe_days": 0}
        with mock.patch.object(watch, "run", slow):
            self.repair()
            self.run_("scan")
            self.assertEqual(self.status()["open_cases"][0]["to_close"], [
                "reminders: head has not accepted the repair as it is now"])
            self.assertEqual(self.act("accept", "--use", "reminders", "--unchanged", "printer", by="head")[0], 0)
            self.assertEqual(self.close()[0], 0)

    def test_a_run_begins_when_its_first_look_is_over(self):
        """Nobody knows when in a quarter of an hour a slow checker read what it checks."""
        self.item("printer", "checker", program=["true"], says="ok", seconds=1800)
        self.uses["reminders"] |= {"served_by": ["letters", "van", "printer"], "observe_days": 1}
        first = self.clock

        def slow(*_):
            self.clock += timedelta(minutes=15)
            return 0, "ok"

        with mock.patch.object(watch, "run", slow):
            self.repair()
            self.run_("scan")
            run = self.status()["open_cases"][0]["good"]["printer"]
            self.assertEqual([datetime.fromisoformat(run[k]) - first for k in ("last", "first")],
                             [timedelta(0), timedelta(minutes=15)])
            self.assertEqual(self.act("accept", "--use", "reminders", "--unchanged", "printer", by="head")[0], 0)
            for minutes, enough in ((10, False), (30, True)):
                self.clock = first + DAY + timedelta(minutes=minutes)
                self.receipt("14 days")
                code, out = self.close()
                self.assertEqual(code == 0, enough, out)
                self.assertEqual("printer has to be found good for 1 days" in out, not enough, out)

    def test_a_use_that_came_and_went_without_a_scan_has_to_be_named(self):
        self.repair()
        self.run_("scan")
        self.accept()
        self.uses["labels"] = {**self.uses["reminders"], "id": "labels"}
        kept = [item["uses"] for item in self.items.values()]
        for item in self.items.values():
            item["uses"] = [*item["uses"], "labels"]
        code, out = self.run_("report", "--item", "plan", "--by", "x", "--words", "Look.", "--on", self.clock.date())
        self.assertEqual(code, 0, out)   # a command about something else notes the watch file
        del self.uses["labels"]
        for item, uses in zip(self.items.values(), kept):
            item["uses"] = uses
        self.run_("scan")
        self.accept()
        self.days(2)
        self.stays("--gone labels")

    def test_a_receipt_that_is_too_old_ends_no_false_alarm(self):
        self.receipt("10 days")
        self.run_("scan")
        for days, code in ((7, 0), (8, 2)):
            with self.subTest(days):
                self.clock += timedelta(days=days) - timedelta(hours=1)
                found, out = self.act("dismiss", by="head", case="C2")
                self.assertEqual(found, code, out)
                self.run_("report", "--case", "C2", "--by", "reader", "--words", f"{days}", "--on", "2026-12-14")
                self.receipt("10 days")
                self.run_("scan")
        self.assertIn("is too old", out)

    def test_an_item_that_was_taken_out_ends_no_false_alarm(self):
        self.receipt("10 days")
        self.run_("scan")
        del self.items["van"]
        self.uses["reminders"]["served_by"] = ["letters"]
        for by in ("head", "steward", "deputy"):
            self.assertEqual(self.act("dismiss", by=by, case="C2")[0], 2)

    def test_a_pin_that_was_changed_and_put_back_is_no_false_alarm(self):
        kept = copy.deepcopy(self.items)
        self.items["policy"]["look"]["version"] += "!"
        self.run_("report", "--item", "plan", "--by", "reader", "--words", "Hm.", "--on", "2026-12-14")
        self.items = kept
        code, out = self.act("dismiss", by="steward")
        self.assertEqual(code, 2)
        self.assertIn("was changed since the case opened, which is a repair", out)

    def test_another_pace_starts_the_days_again(self):
        self.repair()
        self.run_("scan")
        self.assertEqual(self.accept()[0], 0)
        self.clock += 3 * DAY
        self.receipt("14 days")
        self.run_("scan")
        review = self.status()["open_cases"][0]["review"]
        self.items["letters"]["every_days"] = 1   # three days without a look are too long now
        self.assertIn("letters was not looked at since its pin or its every_days changed",
                      str(self.status()["open_cases"][0]["to_close"]))
        self.stays("letters has to be found good for 2 days", review=review)
        self.stays("not what was reviewed", review=review)

    def test_an_item_that_is_taken_out_is_not_forgotten(self):
        self.repair()
        self.run_("scan")
        del self.items["van"]
        self.uses["reminders"]["served_by"] = ["letters"]
        self.run_("scan")
        self.assertEqual(self.accept()[0], 0)
        self.days(2)
        self.stays("reminders: van looked at what it reads while the case was open, and does so no longer")
        code, out = self.act("close", "--gone", "reminders/van", by="steward")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.ledger()[-1]["gone"], ["reminders/van"])

    def test_a_use_that_a_newer_case_took_over_is_not_forgotten(self):
        self.items["policy"]["uses"] = "unknown"
        self.uses["shelves"] |= {"served_by": ["plan"], "observe_days": 0}
        self.run_("scan")
        self.observed()
        self.assertEqual(self.act("accept", "--use", "shelves", "--unchanged", "plan", by="head")[0], 0)
        self.assertEqual(self.close()[0], 0)
        del self.items["plan"], self.uses["shelves"]
        self.items["policy"]["uses"] = ["reminders"]
        self.write("policy.md", "A loan lasts at most 10 days.\n")
        self.run_("scan")
        self.run_("report", "--case", "C1", "--by", "reader", "--words", "Old labels.", "--on", "2026-12-17")
        self.items["policy"]["look"]["sha256"] = self.sha("policy.md")
        self.days(1)
        case, = self.status()["open_cases"]
        self.assertEqual(case["id"], "C2")
        self.assertIn("shelves: this use is no longer in the watch file", str(case["to_close"]))

    def test_an_item_that_only_the_older_case_relied_on_is_not_forgotten(self):
        self.closed()
        del self.items["van"]
        self.uses["reminders"]["served_by"] = ["letters"]
        self.write("policy.md", "A loan lasts at most 10 days.\n")
        self.run_("scan")
        self.assertNotIn("--gone reminders/van", str(self.status()["open_cases"][0]["to_close"]))
        self.run_("report", "--case", "C1", "--by", "reader", "--words", "Old letter.", "--on", "2026-12-17")
        self.assertIn("--gone reminders/van", str(self.status()["open_cases"][0]["to_close"]))

    def test_an_older_ledger_still_names_the_uses_that_it_knew(self):
        self.items["policy"]["uses"] = "unknown"
        self.run_("scan")
        events = self.ledger()
        (self.dir / "watch.toml.cases.jsonl").unlink()
        for event in (e for e in events if e["event"] != "watched"):
            self.clock += timedelta(minutes=1)
            watch.Ledger(self.dir / "watch.toml.cases.jsonl").add(
                {k: v for k, v in event.items() if k in ("event", "found")})
        del self.uses["shelves"], self.items["plan"]
        self.repair()
        self.run_("scan")
        self.assertIn("shelves: this use is no longer", str(self.status()["open_cases"][0]["to_close"]))

    def test_a_dismissal_that_was_given_twice_is_taken_back_whole(self):
        (self.dir / "watch.toml.cases.jsonl").unlink()
        self.run_("scan")
        self.assertEqual(self.act("dismiss", by="steward")[0], 0)
        self.run_("report", "--item", "policy", "--by", "reader", "--words", "Is it right?", "--on", "2026-12-14")
        self.run_("scan")
        self.assertEqual(self.act("dismiss", by="steward", case="C2")[0], 0)
        self.run_("report", "--case", "C1", "--by", "reader", "--words", "It is 14 now.", "--on", "2026-12-14")
        policy = self.look()[1]["items"]["policy"]
        self.assertGreater(policy["changed"], policy["verified"])

    def test_status_says_what_is_missing_without_a_look(self):
        self.repair()
        self.run_("scan")
        self.items["van"]["look"]["holds"] = "10 days"
        self.assertIn("reminders: van was not looked at since its pin or its every_days changed",
                      self.status()["open_cases"][0]["to_close"])
        del self.items["policy"]
        self.assertIn("policy is no longer in the watch file, so it cannot be looked at",
                      self.status()["open_cases"][0]["to_close"])

    def test_words_that_were_said_about_the_item_count_again_for_the_ended_case(self):
        say = ("--by", "reader", "--words", "My letter says 21.", "--on", "2026-12-14")
        self.run_("report", "--item", "policy", *say)
        self.closed()
        self.run_("report", "--case", "C1", *say)
        self.assertEqual([c["id"] for c in self.status()["open_cases"]], ["C1"])

    def test_a_dismissal_is_of_the_content_that_was_last_when_it_was_read(self):
        self.write("policy.md", "A loan lasts at most 14 days!\n")
        self.run_("scan")
        review = self.status()["open_cases"][0]["review"]
        self.write("policy.md", "A loan lasts at most 14 days.\n")   # both were read, and the other one is there now
        self.assertIn("not what was reviewed", self.act("dismiss", by="steward", review=review)[1])

    def test_a_dismissal_that_was_wrong_is_taken_back(self):
        (self.dir / "watch.toml.cases.jsonl").unlink()
        self.run_("scan")
        self.assertEqual(self.act("dismiss", by="steward")[0], 0)
        self.assertEqual(self.run_("scan")[0], 0)
        self.run_("report", "--case", "C1", "--by", "reader", "--words", "It is 14 now.", "--on", "2026-12-14")
        code, report = self.look()
        self.assertEqual((code, [c["id"] for c in report["open_cases"]]), (1, ["C1"]))
        self.assertIn("the last look at policy did not find it good", self.accept()[1])
        self.assertEqual(self.states(report)["reminders"], "suspended")
        policy = report["items"]["policy"]
        self.assertGreater(policy["changed"], policy["verified"])   # it is a change again, and not a known difference

    def test_an_expired_exception_that_is_renewed_can_be_closed_and_reopens_when_it_lapses(self):
        self.item("fee", "exception", until=self.clock.date() - DAY, approved_by="head")
        self.run_("scan")
        self.items["fee"]["look"]["until"] = self.clock.date() + 4 * DAY
        self.repair()
        self.run_("scan")
        for case in ("C1", "C2"):
            self.assertEqual(self.accept(case=case)[0], 0)
        self.days(2)
        self.assertEqual((self.close(case="C2")[0], self.close()[0]), (0, 0))
        self.days(3)
        self.assertEqual([c["id"] for c in self.status()["open_cases"]], ["C2"])

    def test_an_unwatched_report_is_closed_by_what_every_use_reads(self):
        (self.dir / "watch.toml.cases.jsonl").unlink()
        self.repair()
        del self.uses["shelves"], self.items["plan"]
        self.run_("scan")
        self.run_("report", "--item", "unwatched", "--by", "x", "--words", "Fees rose.", "--on", "2026-12-14")
        self.stays("head has not accepted")
        self.receipt("14 days")
        self.run_("scan")
        self.assertEqual(self.act("accept", "--use", "reminders", "--unchanged", "letters", "van", by="head")[0], 0)
        self.days(2)
        self.assertIn("only steward may close it", self.close(by="deputy")[1])
        self.assertEqual(self.close()[0], 0)

    def test_an_item_that_was_taken_out_cannot_be_closed(self):
        self.repair()
        self.run_("scan")
        del self.items["policy"]
        self.assertIn("no longer in the watch file", self.close()[1])

    def test_what_serves_a_use_has_to_be_an_item_of_that_use(self):
        for change in ({"served_by": ["plan"]}, {"served_by": ["gone"]}, {"served_by": []}, {"observe_days": -1}):
            with self.subTest(change):
                kept = dict(self.uses["reminders"])
                self.uses["reminders"] |= change
                self.assertEqual(self.run_("scan")[0], 2)
                self.uses["reminders"] = kept
        del self.uses["reminders"]["observe_days"]
        self.assertEqual(self.run_("scan")[0], 2)

    def test_a_ledger_that_was_written_before_closing_existed_can_still_be_used(self):
        self.repair()
        self.run_("scan")
        self.run_("scan")
        path = self.dir / "watch.toml.cases.jsonl"
        events = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
        path.unlink()
        for event in (e for e in events if e["event"] != "watched"):   # that version did not note the watch file
            for found in event["found"].values():
                for new in {"every_days", "as_of", "until", "against"} & set(found):
                    del found[new]
            self.clock += timedelta(minutes=1)
            watch.Ledger(path).add({k: v for k, v in event.items() if k in ("event", "found")})
        self.clock += timedelta(minutes=1)
        self.receipt("14 days")
        self.run_("scan")
        held = watch.Standing(watch.Ledger(path).events).cases["C1"]["held"]
        self.assertEqual({"policy", "letters", "van"} - set(held), set())   # its scans say what they compared with
        looks = next(e for e in events if e["event"] == "scan")
        opened = watch.Standing([looks, {"event": "report", "item": "van", "pin": "p", "at": "2026-12-14", "by": "",
                                             "words": "", "on": "", "respond_days": 1, "uses": []}])
        self.assertEqual(opened.cases["C1"]["held"]["van"], "p")   # and a report says it of its own item
        self.assertEqual(self.accept()[0], 0)
        self.days(2)
        self.assertEqual(self.close()[0], 0)
        self.assertEqual(self.states()["reminders"], "supported")


@unittest.skipIf(Till is None, "needs pyoxigraph, pyshacl and rdflib")
class Bakery(Till or unittest.TestCase):
    """Another domain and a real consumer: the till reads a store, a tablet and a viewer hold copies."""

    def setUp(self):
        super().setUp()
        self.clock = datetime.now(timezone.utc)
        patch = mock.patch.object(watch, "now", lambda: self.clock)
        patch.start()
        self.addCleanup(patch.stop)
        self.write("rule.md", "Name the price.\n")
        self.pins = {"rule": watch.file_digest(self.home / "rule.md"), "till": self.status()[1]["releases"]["before"]}

    def watch_file(self):
        day = self.clock.date()
        same = {"what": "x", "owner": "baker", "deputy": "", "escalation": "till owner", "expected": "yearly",
                "every_days": 7, "respond_days": 3, "uses": ["till"]}
        parts = [("coverage", {"stated_by": "baker", "on": day, "review_by": day + timedelta(days=90),
                               "words": "All.", "not_watched": []}),
                 *(("[person]", {"role": r, "contact": r}) for r in ("baker", "till owner")),
                 ("[use]", {"id": "till", "what": "Labels", "owner": "till owner", "served_by": ["store"],
                            "observe_days": 1}),
                 ("[item]", {"id": "rule", "kind": "source", **same, "look": {
                     "path": "rule.md", "sha256": self.pins["rule"], "version": "1"}}),
                 ("[item]", {"id": "store", "kind": "rollout", **same, "look": {
                     "path": "rollout.toml", "release": self.pins["till"]}})]
        self.write("watch.toml", 'watch = "ontology-watch/1"\n' + "".join(
            f"[{name}]\n" + "".join(f"{k} = {toml(v)}\n" for k, v in fields.items()) for name, fields in parts))
        return self.home / "watch.toml"

    def ask(self, *args):
        found = self.quiet(watch.main, [args[0], self.watch_file(), *args[1:]])
        self.clock += timedelta(minutes=1)
        return found

    def case(self, name="C1"):
        self.ask("status", "--report", self.home / f"w-{next(self.numbers)}.json")
        newest = max(self.home.glob("w-*.json"), key=lambda p: int(p.stem[2:]))
        return next((c for c in json.loads(newest.read_text(encoding="utf-8"))["open_cases"] if c["id"] == name), None)

    def act(self, command, *more, by):
        return self.ask(command, "--case", "C1", "--review", self.case()["review"], "--by", by, "--words", "Done.",
                        "--evidence", self.home / "rule.md", *more)

    def test_a_case_ends_when_the_store_and_every_copy_moved_and_opens_again_when_one_goes_back(self):
        self.assertEqual(self.ask("scan")[0], 0)
        self.write("rule.md", "Name the price and the allergens.\n")
        self.assertEqual(self.ask("scan")[0], 1)
        self.pins["rule"] = watch.file_digest(self.home / "rule.md")
        self.moved()
        self.nothing_done()
        self.pins["till"] = self.status()[1]["releases"]["after"]
        self.ask("scan")
        refused = self.act("accept", "--use", "till", by="till owner")   # the copies still hold the old release
        self.assertIn("the last look at store did not find it good", refused[1])
        self.refresh("2.0.0")
        self.ask("scan")
        code, out = self.act("accept", "--use", "till", by="till owner")
        self.assertEqual(code, 0, out)
        self.assertIn("has to be found good for 1 days", self.act("close", by="baker")[1])
        self.clock += timedelta(days=1)
        code, out = self.act("close", by="baker")
        self.assertEqual(code, 0, out)
        self.refresh("1.0.0", "tablet")
        self.assertEqual(self.ask("scan")[0], 1)
        self.assertEqual(self.case()["reopened"][0]["why"], "store differs")

    def at_every_moment(self, other, command, name="rollout.toml"):
        """Run a command again and again from the same state. Each time the file is other from one of the reads of it
        on, and is put back before one of the later reads, or stays. Yields what came of it, and what was read."""
        plan, ledger = self.home / name, self.home / "watch.toml.cases.jsonl"
        kept, before, clock, read = plan.read_bytes(), ledger.read_bytes(), self.clock, Path.read_bytes
        first, back = 1, 2
        while True:
            seen = []

            def reading(path):
                if path.name != plan.name:
                    return read(path)
                if len(seen) + 1 in (first, back):
                    plan.write_bytes(other if len(seen) + 1 == first else kept)
                seen.append(read(path))
                return seen[-1]

            plan.write_bytes(kept)
            ledger.write_bytes(before)
            self.clock = clock
            with mock.patch.object(Path, "read_bytes", reading):
                code, out = command()
            events = watch.Ledger(ledger).events
            if name == "rollout.toml":
                self.assertLessEqual({self.pin_with(data) for data in seen},
                                     {e["pins"]["store"] for e in events if e["event"] == "watched"}, (first, back))
            yield code, out, seen, watch.Standing(events)
            if len(seen) < first:   # the file was never changed: every moment was tried
                break
            first, back = (first, back + 1) if back <= len(seen) else (first + 1, first + 2)
        plan.write_bytes(kept)
        ledger.write_bytes(before)

    def pin_with(self, data):
        seen = watch.Watch(self.watch_file())
        seen.kept["rollout.toml"] = data
        return watch.pin(seen, seen.items["store"])

    def ready(self):
        """The rule was repaired, the owner of the till accepted that, and the days are over."""
        self.ask("scan")
        self.write("rule.md", "Name the price and what is in it.\n")
        self.ask("scan")
        self.pins["rule"] = watch.file_digest(self.home / "rule.md")
        self.ask("scan")
        self.assertEqual(self.act("accept", "--use", "till", "--unchanged", "store", by="till owner")[0], 0)
        self.clock += timedelta(days=1)
        self.ask("scan")

    def close_with(self):
        review = self.case()["review"]
        return lambda: self.ask("close", "--case", "C1", "--review", review, "--by", "baker", "--words", "Done.",
                                "--evidence", self.home / "rule.md")

    def test_a_case_closes_on_one_version_of_the_rollout_file(self):
        self.ready()
        plan, tried = (self.home / "rollout.toml").read_bytes(), set()
        for code, out, seen, standing in self.at_every_moment(plan + b"# explained\n", self.close_with()):
            self.assertEqual(code, 0 if set(seen) == {plan} else 2, out)
            self.assertEqual(bool(standing.cases["C1"]["ended"]), set(seen) == {plan})
            tried.add(code)
        self.assertEqual(tried, {0, 2})

    def test_a_case_closes_on_one_version_of_the_watch_file(self):
        """Another owner has not accepted anything, however short they were the owner."""
        self.ready()
        close, tried = self.close_with(), set()
        kept = self.watch_file().read_bytes()
        other = kept.replace(b'owner = "till owner"', b'owner = "baker"')
        for code, out, seen, _ in self.at_every_moment(other, close, "watch.toml"):
            self.assertEqual(code, 0 if set(seen) == {kept} else 2, out)
            tried.add(code)
        self.assertEqual(tried, {0, 2})

    def test_a_changed_file_that_says_how_a_copy_should_look_proves_nothing(self):
        self.ready()
        self.refresh("2.0.0", "viewer")
        self.write("viewer-1.0.0.html", (self.home / "viewer-2.0.0.html").read_text(encoding="utf-8"))
        code, out = self.act("close", by="baker")
        self.assertEqual(code, 2)
        self.assertIn("the last look at store did not find it good", out)
        self.assertEqual(self.ask("scan")[0], 1)

    def test_an_acceptance_is_of_the_files_that_say_how_a_copy_should_look(self):
        """Before the first move no approval keeps them the same. The page still shows what tells the sides apart."""
        self.ready()
        self.write("viewer-1.0.0.html", (self.home / "viewer-1.0.0.html").read_text(encoding="utf-8") + "<p>Collect no price.</p>")
        self.refresh("1.0.0", "viewer")
        code, out = self.act("close", by="baker")
        self.assertEqual(code, 2)
        self.assertIn("till owner has not accepted the repair as it is now", out)
        self.assertIn("store has to be found good for 1 days", out)
        self.write("viewer-2.0.0.html", (self.home / "viewer-2.0.0.html").read_text(encoding="utf-8") + "<p>Soon.</p>")
        self.assertEqual(self.act("accept", "--use", "till", "--unchanged", "store", by="till owner")[0], 0)
        self.clock += timedelta(days=1)   # how the release looks that is still to come is no part of this repair
        self.write("viewer-2.0.0.html", (self.home / "viewer-2.0.0.html").read_text(encoding="utf-8") + "<p>Very soon.</p>")
        self.assertEqual(self.act("close", by="baker")[0], 0)

    def test_what_is_wrong_elsewhere_does_not_hide_a_copy_that_is_wrong(self):
        self.ready()
        self.assertEqual(self.act("close", by="baker")[0], 0)
        self.refresh("2.0.0", "tablet")
        self.write("viewer-2.0.0.html", "Nothing.\n")
        self.ask("scan")
        self.assertEqual(self.case()["reopened"][0]["why"], "store differs")

    def test_consequences_that_nobody_can_read_do_not_hide_a_copy_that_is_wrong(self):
        self.closed()
        self.assertEqual(self.act("close", by="baker")[0], 0)
        self.held_invoice()
        (self.home / "corrections.toml").unlink()
        self.ask("scan")
        self.assertIsNone(self.case())   # nothing is known to be wrong yet
        self.assertIn("nobody can say what the answers led to", str(self.case("C2")["findings"]))
        self.refresh("1.0.0", "viewer")
        self.ask("scan")
        self.assertEqual(self.case("C2")["contradicts"] or self.case()["reopened"][0]["why"], "store differs")

    def test_a_copy_that_recovers_during_the_look_opens_the_case_again(self):
        self.ready()
        self.assertEqual(self.act("close", by="baker")[0], 0)
        self.refresh("2.0.0", "tablet")
        rollout = watch.sibling("ontology-change", "rollout")
        look = rollout.look_once

        def and_recover(*args):
            found = look(*args)
            self.refresh("1.0.0", "tablet")
            return found

        with mock.patch.object(rollout, "look_once", and_recover):
            self.ask("scan")
        self.assertEqual(self.case()["reopened"][0]["why"], "store differs")

    def test_a_copy_that_leaves_the_rollout_file_for_a_moment_is_not_forgotten(self):
        self.ready()
        close = self.close_with()
        self.refresh("2.0.0", "tablet")   # the tablet moved without a word
        plan = (self.home / "rollout.toml").read_text(encoding="utf-8")
        start, end = plan.index('[[copy]]\nid = "tablet"'), plan.index('[[copy]]\nid = "viewer"')
        for code, out, _, _ in self.at_every_moment((plan[:start] + plan[end:]).encode(), close):
            self.assertEqual(code, 2, out)

    def test_what_a_case_opened_with_is_what_was_there_when_it_was_written(self):
        self.ask("scan")
        plan = (self.home / "rollout.toml").read_bytes()
        self.write("rule.md", "Name the price and what is in it.\n")
        report = ("report", "--item", "rule", "--by", "baker", "--words", "Look.", "--on", self.clock.date())
        for command in (lambda: self.ask("scan"), lambda: self.ask(*report)):
            for _, _, seen, standing in self.at_every_moment(plan + b"# explained\n", command):
                self.assertEqual(standing.cases["C1"]["held"]["store"], self.pin_with(seen[-1]))

    def test_a_pin_that_a_command_saw_changed_is_no_false_alarm(self):
        self.ask("scan")
        plan = (self.home / "rollout.toml").read_bytes()
        self.ask("report", "--item", "store", "--by", "baker", "--words", "Look.", "--on", self.clock.date())
        self.ask("scan")
        for _, _, seen, _ in self.at_every_moment(plan + b"# explained\n", lambda: self.ask("scan")):
            (self.home / "rollout.toml").write_bytes(plan)
            self.ask("scan")
            self.assertEqual(self.act("dismiss", by="baker")[0], 0 if set(seen) == {plan} else 2)

    def test_one_copy_that_cannot_be_read_does_not_hide_another_that_is_wrong(self):
        self.moved()
        self.nothing_done()
        self.refresh("2.0.0")
        self.pins["till"] = self.status()[1]["releases"]["after"]
        self.assertEqual(self.ask("scan")[0], 0)
        self.refresh("1.0.0", "tablet")
        (self.home / "viewer/index.html").unlink()
        self.assertEqual(self.status()[1]["at"], "unknown")
        self.ask("scan")
        found, = self.case()["findings"]
        self.assertEqual((found["outcome"], found["says"]), ("differs", [
            f"till: tablet does not hold release {self.pins['till'][:12]} (side of the rollout: before)"]))

    def closed(self):
        self.ask("scan")
        self.write("rule.md", "Name the price and the allergens.\n")
        self.ask("scan")
        self.pins["rule"] = watch.file_digest(self.home / "rule.md")
        self.moved()
        self.nothing_done()
        self.refresh("2.0.0")
        self.pins["till"] = self.status()[1]["releases"]["after"]
        self.ask("scan")
        self.assertEqual(self.act("accept", "--use", "till", by="till owner")[0], 0)
        self.clock += timedelta(days=1)

    def test_a_copy_that_holds_something_else_altogether_contradicts_the_closing(self):
        self.closed()
        self.assertEqual(self.act("close", by="baker")[0], 0)
        (self.home / "tablet").rename(self.home / "away")
        self.ask("scan")
        self.assertIsNone(self.case())   # a copy that cannot be read contradicts nothing
        (self.home / "away").rename(self.home / "tablet")
        self.write("viewer/index.html", "Neither the old nor the new page.\n")
        self.ask("scan")
        self.assertEqual(self.case()["reopened"][0]["why"], "store differs")

    def test_a_side_that_cannot_be_read_proves_nothing_wrong(self):
        self.ask("scan")
        self.pins["till"] = "0" * 64
        text = (self.home / "delivery-1.0.0.toml").read_text(encoding="utf-8")
        self.write("delivery-1.0.0.toml", "")
        self.ask("scan")
        self.assertEqual(self.case()["findings"][0]["outcome"], "unverified")
        self.write("delivery-1.0.0.toml", text)
        self.ask("scan")
        self.assertEqual(self.case()["findings"][1]["outcome"], "differs")

    def test_a_copy_that_is_taken_out_of_the_rollout_needs_another_acceptance(self):
        self.ask("scan")
        self.write("rule.md", "Name the price, please.\n")   # the store and the copies need no change for this
        self.ask("scan")
        self.pins["rule"] = watch.file_digest(self.home / "rule.md")
        self.ask("scan")
        self.assertEqual(self.act("accept", "--use", "till", "--unchanged", "store", by="till owner")[0], 0)
        self.clock += timedelta(days=1)
        text = (self.home / "rollout.toml").read_text(encoding="utf-8")
        self.write("rollout.toml", text[:text.index('[[copy]]\nid = "viewer"')])
        code, out = self.act("close", by="baker")
        self.assertEqual(code, 2)
        self.assertIn("till owner has not accepted the repair as it is now", out)

    def test_a_store_on_another_release_or_with_a_repair_open_is_not_good(self):
        self.pins["till"] = "0" * 64
        self.ask("scan")
        self.assertEqual(self.case()["findings"][0]["says"][0],
                         "till: store does not hold release 000000000000 (side of the rollout: before)")
        self.moved()
        self.refresh("2.0.0")   # everything moved, and nobody said which decisions rested on the old release
        code, report = self.status()
        self.assertEqual((report["verdict"], report["consumer_may"]), ("repair open", "use"))
        self.pins["till"] = report["releases"]["after"]
        self.ask("scan")
        self.assertIn('is "repair open"', self.case()["findings"][-1]["says"][0])

    def test_a_store_that_does_not_answer_is_not_the_same(self):
        self.ask("scan")
        self.server.broken = lambda *_: "before"
        self.ask("scan")
        found = self.case()["findings"][0]
        self.assertEqual(found["outcome"], "unverified")


@NEEDS_TLC
class Model(Tlc):
    """TLC checks CaseClosure.tla: two closings of one case, receipts that are late or delivered again."""
    module = "CaseClosure"

    def test_a_case_is_closed_only_on_a_repair_that_was_there_observed_and_accepted(self):
        for name in ("CaseClosure.cfg", "CaseClosureAtOnce.cfg"):
            with self.subTest(name):
                code, out = self.tlc(name)
                self.assertEqual(code, 0, out)
                self.assertIn("No error has been found", out)

    def test_the_case_is_closed_opened_again_and_closed_again(self):
        for name in ("NeverClosed", "NeverReopened", "NeverClosedAgain"):
            with self.subTest(name):
                self.assertIn(f"Invariant {name} is violated",
                              self.tlc("CaseClosure.cfg", "INVARIANT TypeOK", f"INVARIANT {name}")[1])

    def test_each_guard_that_is_left_out_closes_a_case_wrongly(self):
        there, observed = "RepairWasThere", "RepairWasObserved"
        for name, broken in (("OwnDate", there), ("AsksConsumer", there), ("AfterTrouble", there),
                             ("Observes", observed), ("NoGaps", observed)):
            with self.subTest(name):   # with that property alone, so that TLC cannot stop at another one
                others = [x for p in (there, observed, "AcceptedWhatWasThere", "AcceptedThisRun", "StaleReopens")
                          if p != broken for x in (f"PROPERTY {p}\n", "")]
                self.assertIn(f"Action property {broken} is violated", self.tlc(
                    "CaseClosure.cfg", f"{name} = TRUE", f"{name} = FALSE", *others)[1])

    def test_an_acceptance_of_another_run_would_close_a_case(self):
        for change in ((), ("PROPERTY AcceptedWhatWasThere\n", "")):
            self.assertIn("Action property AcceptedThisRun is violated",
                          self.tlc("CaseClosure.cfg", "BindsAcceptance = TRUE", "BindsAcceptance = FALSE", *change)[1])

    def test_without_its_guard_somebody_accepts_what_they_could_not_see(self):
        for name in ("OwnDate", "AfterTrouble", "FreshAcceptance"):
            with self.subTest(name):
                self.assertIn("Action property AcceptedWhatWasThere is violated",
                              self.tlc("CaseClosure.cfg", f"{name} = TRUE", f"{name} = FALSE")[1])


class Rules(unittest.TestCase):
    def test_every_small_case_of_the_two_time_rules(self):
        for looked, since, incident, needed in itertools.product(range(5), repeat=4):
            self.assertEqual(watch.observed(since, looked, incident, needed), incident < since <= looked - needed)
            self.assertEqual(watch.carries_on(looked, since, incident > 2, needed),
                             incident > 2 and looked <= since <= looked + needed)


if __name__ == "__main__":
    unittest.main()
