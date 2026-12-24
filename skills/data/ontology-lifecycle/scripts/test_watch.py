"""Tests for watch.py: a small library whose lending policy, checked code, exception and vocabulary change unannounced.

Run: uv run --no-project --python=">=3.11" --with spacy==3.8.21 --with rdflib python -m unittest test_watch
Without spaCy or rdflib the tests of terms items skip; REQUIRE_SPACY=1 and REQUIRE_RDFLIB=1 turn a skip into a failure.
The model in formal/ needs tla2tools.jar 1.7.4 in TLA2TOOLS. Without it, it is skipped, which is not a pass. With
REQUIRE_TLC=1 a missing TLA2TOOLS fails instead.
"""
import contextlib
import hashlib
import io
import itertools
import json
import multiprocessing
import os
import shutil
import subprocess
import sys
import tempfile
import tomllib
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(HERE))
import watch  # noqa: E402

FORMAL, TEMPLATE = HERE.parent / "formal", HERE.parent / "templates" / "watch.toml"
TLC_SHA256 = "936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88"
NO_ALARM = ("expired", "broken", "unverified")   # outcomes that nobody can dismiss
START = datetime(2026, 12, 14, 9, tzinfo=timezone.utc)
STATES = ("suspended", "restricted", "unknown", "under review", "supported")


def use_rule(conflict: bool, unverified: bool, questioned: bool, level: str) -> str:
    """
    pre: level in ("", "restricted", "suspended")
    post: (__return__ == "supported") == (not conflict and not unverified and not questioned)
    post: not conflict or __return__ == (level or "under review")
    post: conflict or __return__ not in ("restricted", "suspended")
    post: not (unverified and not conflict) or __return__ == "unknown"
    """
    return watch.use_state(conflict, unverified, questioned, level)


def disposition_rule(covered: bool, check: str, witness: str, renewed: bool) -> str:
    """
    pre: check in ("pass", "fail", "none") and witness in ("pass", "fail", "none")
    post: (__return__ == "bug") == (witness == "fail")
    post: (__return__ in ("in sync", "updated")) == (covered and check == "pass" and witness == "pass")
    post: (__return__ != "in sync" or not renewed) and (__return__ != "updated" or renewed)
    post: __return__ in ("in sync", "updated", "bug", "blocked")
    """
    return watch.disposition(covered, check, witness, renewed)


def dismiss_rule(outcome: str, was_serious: bool, same_pin: bool, current: bool, same_review: bool,
                 accountable: bool) -> bool:
    """
    pre: outcome in ("same", "differs", "expired", "broken", "unverified")
    post: not __return__ or outcome in ("same", "differs")
    post: not __return__ or (same_pin and current and same_review and accountable and not was_serious)
    post: __return__ or was_serious or outcome in NO_ALARM or False in (same_pin, current, same_review, accountable)
    """
    return watch.may_dismiss(outcome, was_serious, same_pin, current, same_review, accountable)


def assignee_rule(owner_here: bool, deputy_here: bool) -> str:
    """
    post: (__return__ == "owner") == owner_here
    post: (__return__ == "escalation") == (not owner_here and not deputy_here)
    post: __return__ in ("owner", "deputy", "escalation")
    """
    return watch.assignee(owner_here, deputy_here)


def carry_rule(last: int, seen: int, same_pin: bool, allowed: int) -> bool:
    """
    post: not __return__ or (same_pin and last <= seen)
    post: not __return__ or seen <= last + allowed
    post: __return__ or not same_pin or seen < last or seen > last + allowed
    """
    return watch.carries_on(last, seen, same_pin, allowed)


def observed_rule(first: int, last: int, incident: int, needed: int) -> bool:
    """
    post: not __return__ or first > incident
    post: not __return__ or last >= first + needed
    post: __return__ or first <= incident or last < first + needed
    """
    return watch.observed(first, last, incident, needed)


def close_rule(shown: bool, same_review: bool, accountable: bool) -> bool:
    """
    post: __return__ == (shown and same_review and accountable)
    """
    return watch.may_close(shown, same_review, accountable)


def toml(value):
    if isinstance(value, dict):
        return "{ " + ", ".join(f"{k} = {toml(v)}" for k, v in value.items()) + " }"
    if isinstance(value, list):
        return "[" + ", ".join(map(toml, value)) + "]"
    return json.dumps(value) if isinstance(value, (str, int)) else str(value)


def git(folder, *args):
    return subprocess.run(["git", "-C", str(folder), "-c", "user.name=t", "-c", "user.email=t@example.org", *args],
                          check=True, capture_output=True, text=True, encoding="utf-8").stdout.strip()


class Library(unittest.TestCase):
    """A folder with a watch file. Two uses: reminders is suspended by its rule, shelves has no rule."""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)
        self.clock = START
        patch = mock.patch.object(watch, "now", lambda: self.clock)
        patch.start()
        self.addCleanup(patch.stop)
        self.write("policy.md", "A loan lasts at most 21 days.\n")
        self.write("why.md", "Only the layout differs; both versions were read side by side.\n")
        day = START.date()
        self.coverage = {"stated_by": "steward", "on": day, "review_by": day + timedelta(days=90),
                         "words": "All sources of the lending module.", "not_watched": ["opening hours"]}
        self.people = {r: {"role": r, "contact": f"{r} desk"} for r in ("steward", "deputy", "head")}
        rule = {"level": "suspended", "means": "Send no letters.", "approved_by": "head", "on": day}
        self.uses = {"reminders": {"id": "reminders", "what": "Late letters", "owner": "head", "restriction": rule},
                     "shelves": {"id": "shelves", "what": "Shelf labels", "owner": "head"}}
        self.items = {}
        self.item("policy", "source", path="policy.md", sha256=self.sha("policy.md"), version="2026")
        self.write("plan.md", "Shelf A.\n")
        self.item("plan", "source", ["shelves"], path="plan.md", sha256=self.sha("plan.md"), version="1")

    def write(self, name, text):
        path = self.dir / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
        return path

    def sha(self, name):
        return watch.file_digest(self.dir / name)

    def item(self, name, kind, uses=("reminders",), **look):
        self.items[name] = {"id": name, "kind": kind, "what": name, "owner": "steward", "deputy": "deputy",
                            "escalation": "head", "expected": "yearly", "every_days": 7, "respond_days": 3,
                            "uses": uses if isinstance(uses, str) else list(uses), "look": look}

    def file(self):
        body = 'watch = "ontology-watch/1"\ncoverage = ' + toml(self.coverage) + "\n"
        for kind, found in (("person", self.people), ("use", self.uses), ("item", self.items)):
            for entry in found.values():
                body += f"\n[[{kind}]]\n" + "".join(f"{k} = {toml(v)}\n" for k, v in entry.items())
        return self.write("watch.toml", body)

    def run_(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = watch.main([args[0], str(self.file()), *map(str, args[1:])])
        self.clock += timedelta(minutes=1)
        return code, out.getvalue()

    def look(self):
        """One scan, and the status it leaves."""
        code, _ = self.run_("scan")
        return code, self.status()

    def status(self):
        report = self.dir / "status.json"
        report.unlink(missing_ok=True)
        self.run_("status", "--report", report)
        return json.loads(report.read_text(encoding="utf-8"))

    def states(self, report=None):
        return {u["id"]: u["state"] for u in (report or self.status())["uses"]}

    def told(self, report=None):
        return [(t["role"], t["says"]) for t in (report or self.status())["tell"]]

    def dismiss(self, case="C1", review=None, by="steward"):
        review = review or next((c["review"] for c in self.status()["open_cases"] if c["id"] == case), "none")
        return self.run_("dismiss", "--case", case, "--review", review, "--by", by, "--words", "Layout only.",
                         "--evidence", self.dir / "why.md")


class Sources(Library):
    def both_rest_on_the_policy(self):
        self.items["plan"]["look"] = dict(self.items["policy"]["look"])

    def test_a_change_that_nobody_reported_is_found_and_stops_the_use_that_rests_on_it(self):
        self.assertEqual(self.run_("scan")[0], 0)
        self.write("policy.md", "A loan lasts at most 14 days.\n")
        code, report = self.look()
        self.assertEqual((code, self.states(report)), (1, {"reminders": "suspended", "shelves": "supported"}))
        self.assertEqual(report["items"]["policy"]["changed"], report["items"]["policy"]["attempted"])
        case, = report["open_cases"]
        self.assertEqual((case["item"], case["assigned_to"], case["respond_by"], case["uses"]),
                         ("policy", "steward", "2026-12-17", ["reminders"]))
        self.assertEqual(self.run_("status", "--use", "reminders")[0], 1)
        self.assertEqual(self.run_("status", "--use", "shelves")[0], 0)

    def test_nothing_but_the_ledger_and_its_lock_is_written(self):
        self.file()
        before = {p.name: p.read_bytes() for p in self.dir.iterdir()}
        self.write("policy.md", "14 days.\n")
        before["policy.md"] = b"14 days.\n"
        self.run_("scan")
        after = {p.name: p.read_bytes() for p in self.dir.iterdir()}
        self.assertEqual(set(after) - set(before), {"watch.toml.cases.jsonl", "watch.toml.cases.jsonl.lock"})
        self.assertEqual({k: after[k] for k in before}, before)

    def test_repeated_scans_and_a_second_change_stay_one_case(self):
        self.both_rest_on_the_policy()
        self.run_("scan")
        self.write("policy.md", "14 days.\n")
        for _ in range(3):
            _, report = self.look()
        self.assertEqual([(c["item"], len(c["findings"])) for c in report["open_cases"]],
                         [("policy", 1), ("plan", 1)])
        self.write("policy.md", "10 days.\n")
        _, report = self.look()
        self.assertEqual([len(c["findings"]) for c in report["open_cases"]], [2, 2])

    def test_a_use_that_is_reached_without_an_approved_rule_is_under_review_and_its_owner_is_told(self):
        self.both_rest_on_the_policy()
        self.write("policy.md", "14 days.\n")
        code, report = self.look()
        self.assertEqual((code, self.states(report)["shelves"]), (1, "under review"))
        self.assertTrue(any(r == "head" and "no restriction was approved" in s for r, s in self.told(report)))

    def test_a_missing_file_is_not_the_same_and_does_not_move_the_last_verification(self):
        _, first = self.look()
        (self.dir / "policy.md").unlink()
        code, report = self.look()
        self.assertEqual((code, self.states(report)["reminders"]), (3, "unknown"))
        self.assertEqual(report["items"]["policy"]["verified"], first["items"]["policy"]["verified"])
        self.assertGreater(report["items"]["policy"]["attempted"], first["items"]["policy"]["attempted"])
        self.assertEqual(report["items"]["policy"]["compared"], first["items"]["policy"]["compared"])
        self.assertIsNone(report["items"]["policy"]["changed"])
        self.assertEqual(report["open_cases"][0]["findings"][0]["says"],
                         ["cannot read policy.md: No such file or directory"])
        self.write("policy.md", "A loan lasts at most 21 days.\n")
        code, report = self.look()
        self.assertEqual((code, self.states(report)["reminders"]), (1, "under review"))   # until somebody says why

    def test_a_look_that_is_too_old_or_never_happened_supports_nothing(self):
        self.assertEqual(self.status()["uses"][0]["why"], ["policy was never compared with its pin"])
        self.assertEqual(self.states(), {"reminders": "unknown", "shelves": "unknown"})
        self.clock = START
        self.run_("scan")
        self.clock = START + timedelta(days=7)
        self.assertEqual(self.states(), {"reminders": "supported", "shelves": "supported"})
        self.clock = START + timedelta(days=7, minutes=2)
        self.assertEqual(self.run_("status")[0], 3)
        self.assertTrue(any(r == "steward" and "policy was last compared" in s for r, s in self.told()))

    def test_a_look_counts_only_for_what_the_watch_file_says_now(self):
        self.assertEqual(self.run_("scan")[0], 0)
        self.write("other.md", "A loan lasts at most 14 days.\n")
        kept = dict(self.items["policy"]["look"])
        self.items["policy"]["look"]["path"] = "other.md"
        self.assertEqual(self.states(), {"reminders": "unknown", "shelves": "supported"})
        self.items["policy"]["look"] = kept
        self.items["policy"]["uses"] = ["reminders", "shelves"]
        self.assertEqual(self.states(), {"reminders": "supported", "shelves": "unknown"})
        self.write("policy.md", "14 days.\n")
        self.items["policy"]["uses"] = ["reminders"]
        self.run_("scan")
        self.items["policy"]["uses"] = ["reminders", "shelves"]
        self.assertEqual(self.states(), {"reminders": "suspended", "shelves": "unknown"})
        _, report = self.look()
        self.assertEqual(self.states(report), {"reminders": "suspended", "shelves": "under review"})
        self.assertTrue(any("C1 reaches shelves, and no restriction" in s for _, s in self.told(report)))

    def test_a_clock_that_goes_back_between_two_readings_supports_nothing(self):
        def scan(turn, hours=2):
            """The clock goes back an hour just before one reading of it."""
            read = []
            with mock.patch.object(watch, "now", lambda: read.append(1) or START + timedelta(
                    hours=hours - (len(read) > turn))):
                return *self.run_("scan"), len(read)

        scan(99, 0)
        count = scan(99, 0)[2]
        # The last two readings are for the ledger and for the status.
        for back, said in ((2, "the clock went back while"), (1, "later than this clock")):
            code, out, _ = scan(count - back)
            self.assertEqual((code, said in out), (2, True), out)

    def test_an_open_report_reaches_a_use_that_came_later(self):
        self.run_("report", "--item", "policy", "--by", "x", "--words", "14 days.", "--on", "2026-12-14")
        self.run_("scan")
        self.items["policy"]["uses"] = ["reminders", "shelves"]
        self.assertEqual(self.states(self.look()[1]), {"reminders": "under review", "shelves": "under review"})

    def test_a_difference_that_went_away_reaches_a_use_that_came_later(self):
        self.write("policy.md", "14 days.\n")
        self.run_("scan")
        self.write("policy.md", "A loan lasts at most 21 days.\n")
        self.items["policy"]["uses"] = ["reminders", "shelves"]
        self.assertEqual(self.states(self.look()[1])["shelves"], "under review")

    def test_a_restriction_applies_from_the_day_it_is_approved(self):
        self.uses["reminders"]["restriction"]["on"] = START.date() + timedelta(days=1)
        self.write("policy.md", "14 days.\n")
        _, report = self.look()
        self.assertEqual(self.states(report)["reminders"], "under review")
        self.assertTrue(any(r == "head" and "no restriction was approved" in s for r, s in self.told(report)))
        self.clock = START + timedelta(days=1)
        self.assertEqual(self.states()["reminders"], "suspended")

    def test_a_use_that_nothing_watches_is_unknown(self):
        del self.items["plan"]
        _, report = self.look()
        self.assertEqual(self.states(report), {"reminders": "supported", "shelves": "unknown"})
        self.assertEqual(report["not_watched"], ["opening hours"])

    def test_an_unknown_scope_reaches_every_use_and_goes_up(self):
        self.items["policy"]["uses"] = "unknown"
        self.write("policy.md", "14 days.\n")
        _, report = self.look()
        self.assertEqual(self.states(report), {"reminders": "suspended", "shelves": "under review"})
        self.assertTrue(any(r == "head" and "not known which uses" in s for r, s in self.told(report)))


class People(Library):
    def assigned(self):
        report = self.look()[1]
        return report["open_cases"][0]["assigned_to"], self.told(report)

    def away(self, role, first=0, last=0):
        day = START.date()
        self.people[role] |= {"away_from": day + timedelta(days=first), "away_until": day + timedelta(days=last)}

    def setUp(self):
        super().setUp()
        self.write("policy.md", "14 days.\n")

    def test_the_deputy_gets_the_case_while_the_owner_is_away(self):
        self.away("steward")
        self.assertEqual(self.assigned()[0], "deputy")
        self.people["steward"] = {"role": "steward", "contact": "x"}
        self.away("steward", 1, 2)
        self.assertEqual(self.assigned()[0], "steward")
        self.away("steward", -2, -1)
        self.assertEqual(self.assigned()[0], "steward")

    def test_with_nobody_there_the_gap_reaches_the_escalation_contact(self):
        self.away("steward")
        self.away("deputy")
        role, told = self.assigned()
        self.assertEqual(role, "head")
        self.assertTrue(any(r == "head" and "neither an owner nor a deputy" in s for r, s in told))
        for role in ("steward", "deputy"):
            self.people[role] = {"role": role, "contact": "x"}
        self.items["policy"] |= {"owner": "", "deputy": ""}
        self.assertEqual(self.assigned()[0], "head")

    def test_a_missed_deadline_goes_up(self):
        self.run_("scan")
        self.clock = START + timedelta(days=3)
        self.assertFalse(any("was to be answered" in s for _, s in self.told()))
        self.clock = START + timedelta(days=4)
        self.assertIn(("head", "C1 was to be answered by 2026-12-17"), self.told())

    def test_a_late_review_of_the_coverage_is_told(self):
        self.clock = START + timedelta(days=91)
        self.assertTrue(any(r == "steward" and "review what is watched" in s for r, s in self.told()))


class Reports(Library):
    def report(self, words="The policy was reissued.", item="policy", by="a reader"):
        return self.run_("report", "--item", item, "--by", by, "--words", words, "--on", "2026-12-13")

    def test_two_reports_and_a_finding_are_one_case_and_a_redelivery_adds_nothing(self):
        self.run_("scan")
        self.assertEqual(self.report()[0], 0)
        self.assertEqual(self.states()["reminders"], "under review")
        self.report("Is it 14 days now?")
        self.report()
        self.write("policy.md", "14 days.\n")
        _, report = self.look()
        case, = report["open_cases"]
        self.assertEqual((len(case["reports"]), len(case["findings"])), (2, 1))
        self.assertEqual(self.states(report)["reminders"], "suspended")

    def test_a_report_about_something_unwatched_reaches_every_use(self):
        self.run_("scan")
        self.report("The fee table changed.", "unwatched")
        report = self.status()
        self.assertEqual(self.states(report)["reminders"], "under review")
        self.assertTrue(any(r == "steward" and "no item of the watch file" in s for r, s in self.told(report)))
        self.assertEqual(self.dismiss()[0], 0)
        self.assertEqual(self.states()["reminders"], "supported")

    def test_a_report_needs_an_item_a_day_and_words(self):
        for bad in ({"item": "fees"}, {"words": " "}, {"by": ""}):
            with self.subTest(bad):
                self.assertEqual(self.report(**bad)[0], 2)
        self.assertEqual(self.run_("report", "--item", "policy", "--by", "x", "--words", "y", "--on", "soon")[0], 2)


class FalseAlarms(Library):
    def setUp(self):
        super().setUp()
        self.run_("scan")
        self.write("policy.md", "A loan lasts at most  21 days.\n")
        self.run_("scan")

    def test_the_ledger_is_the_same_on_every_system(self):
        """The digest was taken on macOS. The same bytes can be read wherever they were written."""
        self.assertEqual(self.dismiss()[0], 0)
        written = (self.dir / "watch.toml.cases.jsonl").read_bytes()
        self.assertEqual(hashlib.sha256(written).hexdigest(), "75cb0b14b0cb8360f1ce940ae27cd793d103fd620318d2fac7d173f4383a0424", written.decode())

    def test_a_dismissed_difference_stays_quiet_and_the_next_one_does_not(self):
        code, out = self.dismiss()
        self.assertEqual(code, 0, out)
        for _ in range(2):
            code, report = self.look()
            self.assertEqual((code, report["open_cases"]), (0, []))
        self.assertEqual(report["ended"][0]["ended"]["words"], "Layout only.")
        self.assertEqual(report["ended"][0]["ended"]["evidence"], {"why.md": self.sha("why.md")})
        self.write("policy.md", "A loan lasts at most 14 days.\n")
        code, report = self.look()
        self.assertEqual((code, [c["id"] for c in report["open_cases"]]), (1, ["C2"]))

    def stays(self, because, **how):
        code, out = self.dismiss(**how)
        self.assertEqual(code, 2, out)
        self.assertIn(because, out)
        self.assertEqual(self.states()["reminders"], "suspended")

    def test_what_was_not_reviewed_cannot_be_dismissed(self):
        review = self.status()["open_cases"][0]["review"]
        self.write("policy.md", "A loan lasts at most 14 days.\n")
        self.stays("not what was reviewed", review=review)

    def test_what_came_and_went_since_the_review_counts_too(self):
        layout, review = (self.dir / "policy.md").read_text(encoding="utf-8"), self.status()["open_cases"][0]["review"]
        self.write("policy.md", "A loan lasts at most 14 days.\n")
        self.run_("scan")
        self.write("policy.md", layout)
        self.stays("not what was reviewed", review=review)

    def test_a_report_since_the_review_counts_too(self):
        review = self.status()["open_cases"][0]["review"]
        self.run_("report", "--item", "policy", "--by", "x", "--words", "New.", "--on", "2026-12-14")
        self.stays("not what was reviewed", review=review)

    def test_a_source_that_went_back_is_another_state_than_the_one_reviewed(self):
        review = self.status()["open_cases"][0]["review"]
        self.write("policy.md", "A loan lasts at most 21 days.\n")
        self.stays("not what was reviewed", review=review)
        self.assertEqual(self.dismiss()[0], 0)

    def test_a_dismissal_holds_for_the_pin_it_was_made_against(self):
        self.assertEqual(self.dismiss()[0], 0)
        self.items["policy"]["look"]["sha256"] = self.sha("plan.md")
        self.assertEqual(self.look()[0], 1)

    def test_only_somebody_accountable_can_dismiss(self):
        self.stays("may dismiss it", by="a reader")
        self.assertEqual(self.dismiss(by="deputy")[0], 0)

    def test_a_repair_is_not_a_false_alarm(self):
        self.items["policy"]["look"]["sha256"] = self.sha("policy.md")
        code, report = self.look()
        self.assertEqual((code, self.states(report)["reminders"]), (1, "suspended"))
        self.stays("which is a repair")

    def test_a_pin_that_was_renewed_and_put_back_is_no_false_alarm_either(self):
        kept, review = self.items["policy"]["look"]["sha256"], self.status()["open_cases"][0]["review"]
        self.items["policy"]["look"]["sha256"] = self.sha("policy.md")
        self.run_("scan")
        self.items["policy"]["look"]["sha256"] = kept
        self.run_("scan")
        self.stays("which is a repair")
        self.stays("which is a repair", review=review)

    def test_a_renewal_that_only_a_report_saw_counts_too(self):
        kept = self.items["policy"]["look"]["sha256"]
        self.items["policy"]["look"]["sha256"] = self.sha("policy.md")
        self.run_("report", "--item", "policy", "--by", "x", "--words", "New.", "--on", "2026-12-14")
        self.items["policy"]["look"]["sha256"] = kept
        self.stays("which is a repair")

    def test_who_may_dismiss_is_read_after_the_wait_for_the_lock(self):
        review = self.status()["open_cases"][0]["review"]
        lock = watch.portable.lock

        def waited(*args):
            self.items["policy"] |= {"owner": "head", "deputy": ""}
            self.file()
            return lock(*args)

        with mock.patch.object(watch.portable, "lock", waited):
            self.stays("only head may dismiss it", review=review)

    @unittest.skipUnless(os.name == "nt", "macOS and Linux let a file be renamed while it is open")
    def test_the_lock_file_keeps_its_name_while_a_command_holds_it(self):
        lock, tried = watch.portable.lock, []

        def taken(*args):
            lock(*args)
            for change in (lambda: os.rename(*names), lambda: os.unlink(names[0])):
                with self.assertRaises(PermissionError):
                    change()
                tried.append(1)

        names = str(self.dir / "watch.toml.cases.jsonl.lock"), str(self.dir / "elsewhere")
        with mock.patch.object(watch.portable, "lock", taken):
            self.assertEqual(self.dismiss()[0], 0)
        self.assertEqual(len(tried), 2)

    @unittest.skipIf(os.name == "nt", "many Windows accounts cannot make a link")
    def test_a_link_in_place_of_the_lock_file_is_refused(self):
        lock = self.dir / "watch.toml.cases.jsonl.lock"
        lock.unlink()
        lock.symlink_to(self.dir / "elsewhere")
        self.assertEqual(self.dismiss()[0], 2)
        self.assertFalse((self.dir / "elsewhere").exists())

    def test_a_case_that_reaches_more_uses_has_to_be_reviewed_again(self):
        review = self.status()["open_cases"][0]["review"]
        self.items["policy"]["uses"] = ["reminders", "shelves"]
        self.run_("scan")
        self.stays("not what was reviewed", review=review)
        self.assertEqual(self.dismiss()[0], 0)
        self.assertEqual(self.look()[0], 0)

    def test_a_dismissal_does_not_cover_a_use_that_came_later(self):
        self.assertEqual(self.dismiss()[0], 0)
        self.items["policy"]["uses"] = ["reminders", "shelves"]
        self.assertEqual([c["id"] for c in self.look()[1]["open_cases"]], ["C2"])

    def test_a_file_that_is_gone_cannot_be_dismissed(self):
        (self.dir / "policy.md").unlink()
        self.run_("scan")
        self.stays("the last look gave unverified")

    def test_a_closed_or_unknown_case_and_missing_evidence_are_refused(self):
        (self.dir / "why.md").rename(self.dir / "other.md")
        self.assertEqual(self.dismiss()[0], 2)
        (self.dir / "other.md").rename(self.dir / "why.md")
        review = self.status()["open_cases"][0]["review"]
        self.assertEqual(self.dismiss(review=review)[0], 0)
        self.assertIn("C1 is not an open case", self.dismiss(review=review)[1])
        self.assertEqual(self.dismiss("C9")[0], 2)

    def test_an_item_that_left_the_file_keeps_its_case(self):
        self.items["other"] = self.items.pop("policy") | {"id": "other"}
        self.stays("no longer in the watch file")


class Exceptions(Library):
    def test_an_exception_lapses_after_its_last_day_and_is_no_false_alarm(self):
        self.item("grace", "exception", until=START.date(), approved_by="head")
        self.assertEqual(self.run_("scan")[0], 0)
        self.clock = START + timedelta(days=1)
        code, report = self.look()
        self.assertEqual((code, report["open_cases"][0]["findings"][0]["outcome"]), (1, "expired"))
        code, out = self.dismiss()
        self.assertEqual(code, 2)
        self.assertIn("lapsed exception", out)


class Checkers(Library):
    def test_a_checker_that_is_missing_wrong_or_slow_supports_nothing(self):
        good = [sys.executable, "-c", "print('checker 1.7')"]
        self.item("tlc", "checker", program=good, says="1.7", seconds=20)
        self.assertEqual(self.run_("scan")[0], 0)
        lines = "import sys; sys.stdout.buffer.write(b'ready\\r\\npassed\\r\\n')"   # as a program prints on Windows
        self.items["tlc"]["look"] |= {"program": good[:2] + [lines], "says": "ready\npassed"}
        (self.dir / "watch.toml.cases.jsonl").unlink()
        self.assertEqual(self.look()[0], 0)
        self.items["tlc"]["look"] |= {"program": good, "says": "1.7"}
        for change in ({"program": ["no-such-checker"]}, {"says": "1.8"},
                       {"program": good[:2] + ["print('1.7'); raise SystemExit(4)"]},
                       {"program": good[:2] + ["import time; print('1.7', flush=True); time.sleep(9)"], "seconds": 1}):
            with self.subTest(change):
                (self.dir / "watch.toml.cases.jsonl").unlink()
                kept = dict(self.items["tlc"]["look"])
                self.items["tlc"]["look"] |= change
                code, report = self.look()
                self.assertEqual((code, report["open_cases"][0]["findings"][0]["outcome"]), (3, "unverified"))
                self.items["tlc"]["look"] = kept


CODE = "def late(days):\n    return days > 21\n"
MODEL = "LateIsLate == days > 21\n"
WITNESS = ("import sys\nsys.path.insert(0, 'src')\nimport loans\n"
           "sys.exit(0 if loans.late(22) and not loans.late(21) else 9)\n")
CHECK = "import sys\nsys.exit(0 if open('model/steps.txt').read() == open('src/loans.py').read() else 12)\n"


class Properties(Library):
    """A property whose check compares the model's copy of the steps with the code, and whose witness runs the code."""

    def setUp(self):
        super().setUp()
        for name, text in (("src/loans.py", CODE), ("model/Loans.tla", MODEL), ("model/steps.txt", CODE),
                           ("model/witness.py", WITNESS), ("model/check.py", CHECK), ("out.txt", "No error.\n")):
            self.write(name, text)
        git(self.dir, "init", "-q")
        self.confirm()
        python = [sys.executable, "-B"]
        self.item("late", "property", map="verified.toml", id="late", repository=".", check=[*python, "model/check.py"],
                  check_fails=[12], witness=[*python, "model/witness.py"], witness_fails=[9], seconds=20)

    def confirm(self):
        """Commit the code and the model, and confirm the property at that commit."""
        git(self.dir, "add", "src", "model", "out.txt")
        git(self.dir, "commit", "-qm", "x", "--allow-empty")
        fields = {"id": "late", "says": "A loan is late after 21 days.", "invariant": MODEL.strip(),
                  "invariant_file": "model/Loans.tla", "approved_in": "decision 1", "symbols": ["src/loans.py::late"],
                  "inputs": ["model/steps.txt"], "scope": ["src"], "touches": [], "check": "check.py",
                  "outcome": "TESTED", "revision": git(self.dir, "rev-parse", "HEAD"),
                  "evidence": {"out.txt": self.sha("out.txt")}}
        self.write("verified.toml", 'verified = "verified-properties/1"\n[[property]]\n' + "".join(
            f"{k} = {toml(v)}\n" for k, v in fields.items() if k != "evidence")
            + f'evidence = {{ "out.txt" = "{self.sha("out.txt")}" }}\n')

    def shown(self):
        code, report = self.look()
        case = next((c for c in report["open_cases"] if c["item"] == "late"), {})
        says = " ".join(s for f in case.get("findings", []) for s in f["says"])
        return code, case.get("disposition", "no case"), says

    def test_in_sync(self):
        self.assertEqual(self.shown()[:2], (0, "no case"))

    def test_code_that_breaks_the_property_is_a_bug(self):
        self.write("src/loans.py", CODE.replace("21", "28"))
        code, found, says = self.shown()
        self.assertEqual((code, found), (1, "bug"))
        self.assertIn("does not hold on the present code", says)
        self.assertEqual(self.states()["reminders"], "suspended")
        self.write("src/loans.py", CODE)   # back again: still not a false alarm
        self.run_("scan")
        self.assertIn("broken property", self.dismiss()[1])
        case = self.status()["open_cases"][0]["findings"][0]
        self.assertEqual((case["property"], case["claim"]), ("A loan is late after 21 days.", "TESTED"))
        self.assertEqual(case["last_verified_revision"], git(self.dir, "rev-parse", "HEAD"))

    def test_a_model_that_is_behind_is_blocked_until_it_is_updated_and_confirmed(self):
        self.write("src/loans.py", "def late(days):\n    return days >= 22\n")
        code, found, says = self.shown()
        self.assertEqual((code, found), (3, "blocked"))
        self.assertIn("the model is out of date and not the code", says)
        self.write("model/steps.txt", (self.dir / "src/loans.py").read_text(encoding="utf-8"))
        self.assertEqual(self.shown()[1], "blocked")   # the check passes, but nobody confirmed it at a revision
        self.confirm()
        code, found, _ = self.shown()
        self.assertEqual((code, found), (1, "updated"))
        self.assertIn("which is a repair", self.dismiss()[1])

    def test_a_run_that_is_missing_or_does_not_finish_is_blocked(self):
        look = self.items["late"]["look"]
        for change, says in (({"check": ["no-such-checker"]}, "the check gave no result"),
                             ({"witness": ["no-such-witness"]}, "the witness gave no result"),
                             ({"witness": [sys.executable, "-c", "raise ValueError"]}, "neither yes nor no"),
                             ({"check": [sys.executable, "-c", "import time; time.sleep(9)"], "seconds": 1},
                              "did not finish in 1 seconds"),
                             ({"id": "other"}, "has no property other"), ({"map": "gone.toml"}, "cannot compare")):
            with self.subTest(change):
                (self.dir / "watch.toml.cases.jsonl").unlink(missing_ok=True)
                self.items["late"]["look"] = look | change
                code, found, said = self.shown()
                self.assertEqual((code, found), (3, "blocked"))
                self.assertIn(says, said)

    def test_a_run_that_failed_for_a_moment_is_in_sync_again_and_not_updated(self):
        kept = dict(self.items["late"]["look"])
        self.write("model/check.py", "raise SystemExit(5)\n")
        self.assertEqual(self.shown()[1], "blocked")
        self.write("model/check.py", CHECK)
        self.assertEqual(self.items["late"]["look"], kept)
        self.assertEqual(self.shown()[:2], (1, "in sync"))
        self.assertEqual(self.dismiss()[0], 0)
        self.assertEqual(self.shown()[:2], (0, "no case"))

    def test_a_witness_that_changes_the_code_gives_nothing(self):
        self.write("model/witness.py", "open('src/loans.py', 'a').write('# x\\n')\n")
        self.confirm()
        self.assertIn("changed while it was being checked", self.shown()[2])

    def test_a_witness_in_python_leaves_no_bytecode(self):
        self.items["late"]["look"]["witness"].remove("-B")
        with mock.patch.dict(os.environ):
            os.environ.pop("PYTHONDONTWRITEBYTECODE", None)
            self.assertEqual(self.shown()[:2], (0, "no case"))
        self.assertFalse(list(self.dir.rglob("__pycache__")))

    def test_the_script_itself_leaves_no_bytecode_in_the_skills(self):
        skills = self.dir / "skills"
        shutil.copytree(watch.SKILLS, skills, ignore=shutil.ignore_patterns("__pycache__"))
        clean = {k: v for k, v in os.environ.items() if k != "PYTHONDONTWRITEBYTECODE"}
        done = subprocess.run([sys.executable, str(skills / "ontology-lifecycle" / "scripts" / "watch.py"), "status",
                               str(self.file())], env=clean, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(done.returncode, 3, done.stdout + done.stderr)
        self.assertFalse(list(skills.rglob("__pycache__")))

    def test_the_ledger_quotes_no_changed_line(self):
        self.write("model/steps.txt", CODE + "# Seniors have a private exemption.\n")
        code, _, says = self.shown()
        self.assertEqual(code, 3)
        self.assertIn("model/steps.txt changed", says)
        self.assertIn("run assurance.py on verified.toml", says)
        self.assertNotIn("exemption", (self.dir / "watch.toml.cases.jsonl").read_text(encoding="utf-8"))
        self.write("model/steps.txt", CODE + "# Seniors must ask.\n")
        self.shown()
        self.assertEqual(len(self.status()["open_cases"][0]["findings"]), 2)   # another change is another finding

    def test_a_watch_file_that_is_not_there_leaves_no_file_behind(self):
        self.assertEqual(watch.main(["scan", str(self.dir / "wach.toml")]), 2)
        self.assertFalse(list(self.dir.glob("wach*")))

    def test_a_map_that_is_another_one_for_a_moment_changes_nothing(self):
        kept, look = (self.dir / "verified.toml").read_text(encoding="utf-8"), watch.look

        def for_a_moment(*args):
            self.write("verified.toml", kept.replace("[[property]]", "[[other]]"))
            found = look(*args)
            self.write("verified.toml", kept)
            return found

        with mock.patch.object(watch, "look", for_a_moment):
            self.assertEqual(self.shown()[0], 0)

    def test_a_pin_that_changes_during_the_look_gives_nothing(self):
        self.write("model/witness.py", "open('verified.toml', 'a').write('# x\\n')\n" + WITNESS)
        self.confirm()
        code, out = self.run_("scan")
        self.assertEqual(code, 2)
        self.assertIn("watch.toml, or a file that it names, changes all the time", out)
        events = watch.Ledger(self.dir / "watch.toml.cases.jsonl").events
        self.assertEqual([e["event"] for e in events[-3:]], ["watched"] * 3)   # each version is on record

    def test_a_crash_cannot_be_named_as_a_violation(self):
        self.items["late"]["look"]["witness_fails"] = [1]
        self.assertEqual(self.run_("scan")[0], 2)


try:
    TERMS = watch.sibling("ontology-discovery", "test_terms")
except watch.BadInput:
    TERMS = None


@(TERMS.needs("rdflib", "spacy") if TERMS else unittest.skip("the ontology-discovery skill is not beside this one"))
class Terms(Library):
    """A memo matched by terms.py itself. reminders relies on exposure, shelves on default, risk on no named concept."""

    def setUp(self):
        super().setUp()
        self.items.clear()
        self.memo = TERMS.Project(self)
        self.dir = self.memo.dir
        self.write("why.md", "Read again.\n")
        self.uses["reminders"]["concepts"] = [TERMS.L + "exposure"]
        self.uses["shelves"]["concepts"] = [TERMS.L + "default"]
        self.item("memo", "terms", ["reminders", "shelves"], sources="sources.toml", source="S1", profile="terms.toml",
                  matcher="matcher.json", report="report.json", baseline="base.json", sha256="0" * 64)
        self.again()
        code, out = self.run_("baseline", "--item", "memo", "--out", self.dir / "base.json")
        self.assertEqual(code, 0, out)
        self.items["memo"]["look"]["sha256"] = self.sha("base.json")
        self.assertIn(self.sha("base.json"), out)
        self.assertNotIn("amount owed", (self.dir / "base.json").read_text(encoding="utf-8"))
        self.assertEqual(self.run_("baseline", "--item", "memo", "--out", self.dir / "base.json")[0], 2)
        self.assertEqual(self.run_("baseline", "--item", "plan", "--out", self.dir / "other.json")[0], 2)

    def rebase(self, **change):
        """Another approved baseline."""
        self.memo.file("base.json", json.dumps(json.loads((self.dir / "base.json").read_bytes()) | change))
        self.items["memo"]["look"]["sha256"] = self.sha("base.json")

    def again(self):
        """Build the matcher and match the memo again, as terms.py does it."""
        for name in ("matcher.json", "report.json"):
            (self.dir / name).unlink(missing_ok=True)
        code, out, report = self.memo.both()
        self.assertIn(code, (0, 1), out)
        return report

    def document(self, text):
        self.memo.sources[0]["sha256"] = TERMS.te.sha(self.memo.file("memo.md", text).read_bytes())

    def vocabulary(self, text):
        self.memo.vocabularies[0]["sha256"] = TERMS.te.sha(self.memo.file("lending.ttl", text).read_bytes())

    def found(self):
        code, report = self.look()
        says = "; ".join(s for c in report["open_cases"] for f in c["findings"] for s in f["says"])
        return code, self.states(report), says

    def test_an_unchanged_document_gives_no_alert_however_often_it_is_processed(self):
        for _ in range(2):
            self.again()
            self.assertEqual(self.found(), (0, {"reminders": "supported", "shelves": "supported"}, ""))

    def test_a_new_synonym_reaches_only_the_use_that_relies_on_its_concept(self):
        self.vocabulary(TERMS.LENDING.replace('"amount owed"@en', '"amount owed"@en, "sum at risk"@en'))
        self.again()
        code, states, says = self.found()
        self.assertEqual((code, states), (1, {"reminders": "suspended", "shelves": "supported"}))
        self.assertIn("1 approved labels of https://example.org/lending/exposure are new", says)
        self.assertNotIn("sum at risk", (self.dir / "watch.toml.cases.jsonl").read_text(encoding="utf-8"))
        self.assertEqual(self.dismiss()[0], 0)
        self.assertEqual(self.found()[0], 0)

    def test_a_case_that_reaches_no_use_is_reviewed_with_its_pace(self):
        self.uses["reminders"]["concepts"] = [TERMS.L + "default"]
        self.vocabulary(TERMS.LENDING.replace('"amount owed"@en', '"amount owed"@en, "sum at risk"@en'))
        self.again()
        self.look()
        self.vocabulary(TERMS.LENDING)
        self.again()
        self.look()
        case, = self.status()["open_cases"]
        self.assertEqual(case["uses"], [])
        self.items["memo"]["every_days"] = 1
        for review, code in ((case["review"], 2), (None, 0)):
            review = review or self.status()["open_cases"][0]["review"]
            out = self.run_("close", "--case", "C1", "--review", review, "--by", "steward", "--words", "Repaired.",
                            "--evidence", self.dir / "why.md")
            self.assertEqual(out[0], code, out)

    def test_a_retired_label_and_a_changed_passage_are_told_apart(self):
        self.vocabulary(TERMS.LENDING.replace('"amount owed"@en, ', ""))
        self.again()
        self.assertIn("labels of https://example.org/lending/exposure were retired", self.found()[2])
        self.vocabulary(TERMS.LENDING)
        self.document(TERMS.MEMO.replace("never uses pd", "seldom uses pd"))
        self.again()
        code, states, says = self.found()
        self.assertEqual(states, {"reminders": "suspended", "shelves": "under review"})
        self.assertIn("the passages that mention https://example.org/lending/default changed", says)

    def test_a_term_that_no_label_knows_is_shown_as_a_passage_and_reaches_every_use_of_the_document(self):
        self.document(TERMS.MEMO + "\nA forbearance was granted.\n")
        self.again()
        code, states, says = self.found()
        self.assertEqual((code, states), (1, {"reminders": "suspended", "shelves": "under review"}))
        self.assertIn("hold no known term and are new", says)
        self.assertNotIn("forbearance", (self.dir / "watch.toml.cases.jsonl").read_text(encoding="utf-8"))

    def test_one_of_two_equal_lines_and_the_order_of_lines_count(self):
        twice = TERMS.MEMO + "\nA moratorium is new.\n"
        for before, after in ((twice, TERMS.MEMO), (TERMS.MEMO, twice),
                              (TERMS.MEMO + "\nOne.\n\nTwo.\n", TERMS.MEMO + "\nTwo.\n\nOne.\n")):
            with self.subTest(after):
                for name in ("again.json", "watch.toml.cases.jsonl"):
                    (self.dir / name).unlink(missing_ok=True)
                self.document(before)
                self.again()
                self.run_("baseline", "--item", "memo", "--out", self.dir / "again.json")
                self.items["memo"]["look"] |= {"baseline": "again.json", "sha256": self.sha("again.json")}
                self.assertEqual(self.found()[0], 0)
                self.document(after)
                self.again()
                self.assertEqual(self.found()[1], {"reminders": "suspended", "shelves": "under review"})

    def test_a_changed_passage_reaches_only_its_concept_and_stays_dismissed_when_lines_move_down(self):
        text = TERMS.MEMO.replace("rose in May", "rose in June")
        self.document(text)
        self.again()
        _, states, says = self.found()
        self.assertEqual(states, {"reminders": "suspended", "shelves": "supported"}, says)
        self.assertEqual(self.dismiss()[0], 0)
        self.document("\n" + text)
        self.again()
        self.assertEqual(self.found()[0], 0)

    def test_a_use_that_comes_to_rely_on_a_changed_concept_is_reached_too(self):
        """The new terms were approved, so the next looks find nothing, and shelves still has to be repaired."""
        self.vocabulary(TERMS.LENDING.replace('"amount owed"@en', '"amount owed"@en, "sum at risk"@en'))
        self.again()
        self.run_("scan")
        self.assertEqual([c["uses"] for c in self.status()["open_cases"]], [["reminders"]])
        (self.dir / "base.json").unlink()
        self.assertEqual(self.run_("baseline", "--item", "memo", "--out", self.dir / "base.json")[0], 0)
        self.items["memo"]["look"]["sha256"] = self.sha("base.json")
        self.run_("scan")
        self.uses["shelves"]["concepts"].append(TERMS.L + "other")   # this one did not change
        self.run_("scan")
        self.assertEqual([c["uses"] for c in self.status()["open_cases"]], [["reminders"]])
        self.uses["shelves"]["concepts"].append(TERMS.L + "exposure")
        self.assertEqual([c["uses"] for c in self.status()["open_cases"]], [["reminders", "shelves"]])
        self.run_("scan")
        self.uses["shelves"]["concepts"] = [TERMS.L + "default"]   # and it stays reached
        self.run_("scan")
        self.assertEqual([c["uses"] for c in self.status()["open_cases"]], [["reminders", "shelves"]])

    def test_a_use_that_relies_on_more_concepts_needs_a_new_review(self):
        self.vocabulary(TERMS.LENDING.replace('"amount owed"@en, ', ""))
        self.again()
        self.found()
        review = self.status()["open_cases"][0]["review"]
        self.uses["reminders"]["concepts"].append(TERMS.L + "default")
        self.assertIn("not what was reviewed", self.dismiss(review=review)[1])
        self.assertEqual(self.dismiss()[0], 0)
        self.assertEqual(self.found()[0], 0)
        self.uses["reminders"]["concepts"].append(TERMS.L + "other")
        self.assertEqual(self.found()[0], 1)

    def test_the_baseline_that_is_compared_is_the_one_that_was_approved(self):
        self.document(TERMS.MEMO.replace("rose in May", "fell in May"))
        self.again()
        self.run_("baseline", "--item", "memo", "--out", self.dir / "other.json")
        other, read = (self.dir / "other.json").read_bytes(), Path.read_bytes

        def swapped(path):
            data = read(path)
            if path.name == "base.json":
                path.write_bytes(other)
            return data

        with mock.patch.object(Path, "read_bytes", swapped):
            self.assertEqual(self.run_("scan")[0], 1)

    def test_a_baseline_of_another_shape_is_not_used(self):
        self.rebase(lines={"1": "x"})
        self.assertIn("does not have the shape", self.found()[2])

    def test_a_line_that_only_moved_or_was_spaced_is_no_change(self):
        self.document("\n" + TERMS.MEMO.replace("exposure rose", "exposure  rose").replace("is new", "is  new"))
        self.again()
        self.assertEqual(self.found()[0], 0)

    def test_a_new_label_that_finds_an_old_line_reaches_only_its_concept(self):
        self.vocabulary(TERMS.LENDING.replace('"amount owed"@en', '"amount owed"@en, "moratorium"@en'))
        self.again()
        _, states, says = self.found()
        self.assertEqual(states, {"reminders": "suspended", "shelves": "supported"})
        self.assertNotIn("are gone", says)

    def test_a_use_that_relies_on_another_concept_now_waits_for_the_next_scan(self):
        self.assertEqual(self.found()[0], 0)
        self.uses["reminders"]["concepts"].append(TERMS.L + "default")
        self.assertEqual(self.states(), {"reminders": "unknown", "shelves": "supported"})
        self.assertEqual(self.found()[0], 0)

    def test_a_concept_that_appears_or_goes_away_is_named(self):
        self.document(TERMS.MEMO.replace("It uses PD, but it never uses pd.", "It uses none."))
        self.again()
        self.assertIn("default is no longer found", self.found()[2])
        lines = json.loads((self.dir / "base.json").read_bytes())["lines"]
        self.rebase(lines=[[n, d, [c for c in about if "exposure" not in c]] for n, d, about in lines])
        (self.dir / "watch.toml.cases.jsonl").unlink()
        self.assertIn("exposure is mentioned for the first time", self.found()[2])

    def test_another_tool_and_a_use_without_named_concepts(self):
        self.uses["risk"] = {"id": "risk", "what": "Risk notes", "owner": "head"}
        self.items["memo"]["uses"].append("risk")
        self.vocabulary(TERMS.LENDING.replace('"amount owed"@en, ', ""))
        self.again()
        self.assertEqual(self.found()[1], {"reminders": "suspended", "shelves": "supported", "risk": "under review"})
        self.memo.file("report.json", "{}")   # a failed look after it reaches the others too, and hides nothing
        self.assertEqual(self.found()[1], {"reminders": "suspended", "shelves": "unknown", "risk": "under review"})
        self.vocabulary(TERMS.LENDING)
        self.again()
        self.rebase(tools=["older", "older"])
        (self.dir / "watch.toml.cases.jsonl").unlink()
        self.assertIn("the matching tools are another version", self.found()[2])

    def test_a_report_that_was_edited_is_not_used(self):
        good = json.loads((self.dir / "report.json").read_bytes())
        moved = [{**good["items"][0], "chars": [0, 3]}, *good["items"][1:]]
        for change, says in (({"terms": "other/1"}, "not one that terms.py match wrote"),
                             ({"items": moved}, "do not replay"),
                             ({"unmatched_lines": []}, "they do not cover lines"),
                             ({"matcher": {**good["matcher"], "sha256": "0" * 64}}, "with another matcher"),
                             ({"source": {**good["source"], "sha256": "0" * 64}}, "another version of the document")):
            with self.subTest(says):
                (self.dir / "watch.toml.cases.jsonl").unlink(missing_ok=True)
                self.memo.file("report.json", json.dumps(good | change))
                self.assertIn(says, self.found()[2])

    def test_a_baseline_that_is_not_the_approved_one_or_about_another_source_is_not_used(self):
        self.memo.file("base.json", (self.dir / "base.json").read_bytes() + b"\n")
        self.assertIn("is not the baseline that was approved", self.found()[2])
        self.rebase(source="S2")
        self.assertIn("is not a baseline of source S1", self.found()[2])

    def test_results_that_are_not_about_the_present_files_are_stale(self):
        good = {n: (self.dir / n).read_bytes() for n in ("report.json", "memo.md", "lending.ttl", "sources.toml")}
        for name, change in (
                ("document", lambda: (self.document(TERMS.MEMO + "More.\n"), self.memo.write_sources())),
                ("unrecorded document", lambda: self.memo.file("memo.md", "Other.\n")),
                ("vocabulary", lambda: self.memo.file("lending.ttl", TERMS.LENDING + "# x\n")),
                ("policy", lambda: (self.memo.sources[0].update(restricted_lines=[[2, 2]]), self.memo.write_sources())),
                ("no report", lambda: (self.dir / "report.json").unlink()),
                ("no matching", lambda: self.memo.file("report.json", json.dumps(
                    json.loads(good["report.json"]) | {"matching": "skipped"}))),
                ("another shape", lambda: self.memo.file("report.json", '{"terms": "ontology-terms-report/1"}')),
                ("another baseline", lambda: self.memo.file("base.json", "{}"))):
            with self.subTest(name):
                kept = dict(self.memo.sources[0])
                (self.dir / "watch.toml.cases.jsonl").unlink(missing_ok=True)
                change()
                code, states, says = self.found()
                self.assertEqual((code, states), (3, {"reminders": "unknown", "shelves": "unknown"}), says)
                self.memo.sources[0] = kept
                for n, data in good.items():
                    self.memo.file(n, data)

    def test_lines_that_were_closed_or_opened_reach_every_use(self):
        self.memo.sources[0]["restricted_lines"] = [[7, 7]]
        self.memo.write_sources()
        self.assertIn("they cover lines that may not be read now", self.found()[2])
        self.again()
        self.assertIn("what may be read of the document changed", self.found()[2])
        self.run_("baseline", "--item", "memo", "--out", self.dir / "closed.json")
        self.items["memo"]["look"] |= {"baseline": "closed.json", "sha256": self.sha("closed.json")}
        del self.memo.sources[0]["restricted_lines"]
        self.memo.write_sources()
        (self.dir / "watch.toml.cases.jsonl").unlink()
        code, _, says = self.found()
        self.assertEqual(code, 3)
        self.assertIn("they do not cover lines 7", says)
        self.assertIn("the last look gave unverified", self.dismiss()[1])
        self.assertEqual(self.run_("baseline", "--item", "memo", "--out", self.dir / "more.json")[0], 2)

    def test_a_sign_and_a_passage_that_went_away_are_changes(self):
        self.document(TERMS.MEMO.replace("rose in May", "rose by -5 in May"))
        self.again()
        self.run_("baseline", "--item", "memo", "--out", self.dir / "signed.json")
        self.items["memo"]["look"] |= {"baseline": "signed.json", "sha256": self.sha("signed.json")}
        self.assertEqual(self.found()[0], 0)
        self.document(TERMS.MEMO.replace("rose in May", "rose by +5 in May"))
        self.again()
        self.assertIn("the passages that mention https://example.org/lending/exposure changed", self.found()[2])
        self.document(TERMS.MEMO.replace("rose in May", "rose by -5 in May").replace("A moratorium is new.\n", ""))
        self.again()
        (self.dir / "watch.toml.cases.jsonl").unlink()
        self.assertIn("lines 7 of the approved version held no known term and are gone", self.found()[2])

    def test_lines_that_may_not_be_read_send_every_new_version_to_a_person_once(self):
        self.memo.source("S9", "secret.md", "x\n", access=None, title="amber ledger")
        for text, closed in (("\nThe amber\nledger is kept.\n", 2), ("\nThe amber\nledger is kept!\n", 2)):
            self.document(TERMS.MEMO + text)
            self.again()
            code, _, says = self.found()
            self.assertEqual(code, 1)
            self.assertIn(f"{closed} lines of this version may not be read here (0 in the approved one)", says)
            self.assertNotIn("amber", (self.dir / "watch.toml.cases.jsonl").read_text(encoding="utf-8"))
            case = self.status()["open_cases"][0]["id"]
            self.assertEqual(self.dismiss(case)[0], 0)
            self.assertEqual(self.found()[0], 0)
        self.run_("baseline", "--item", "memo", "--out", self.dir / "two.json")
        self.items["memo"]["look"] |= {"baseline": "two.json", "sha256": self.sha("two.json")}
        self.assertEqual(self.found()[0], 0)
        self.document(TERMS.MEMO + "\nThe amber\nledger is lost.\n")
        self.again()
        self.assertIn("2 lines of this version may not be read here (2 in the approved one)", self.found()[2])

    def test_a_block_that_terms_py_withholds_when_it_joins_the_lines_is_counted_too(self):
        self.memo.source("S9", "secret.md", "x\n", access=None, title="\u00a7\u00a7 \u00b6\u00b6")
        self.document(TERMS.MEMO + "\nSee \u00a7\u00a7\n\u00b6\u00b6 here.\n")
        report = self.again()
        self.assertTrue(any("read as one line" in s for s in report["to_review"]), report["to_review"])
        self.assertIn("2 lines of this version may not be read here", self.found()[2])

    def test_a_scan_needs_neither_spacy_nor_rdflib(self):
        path = self.file()
        code = ("import sys\nsys.modules['spacy'] = sys.modules['rdflib'] = None\nsys.path.insert(0, sys.argv[1])\n"
                "import watch\nsys.exit(watch.main(['scan', sys.argv[2]]))\n")
        done = subprocess.run([sys.executable, "-B", "-c", code, str(HERE), str(path)], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)


class TheLedger(Library):
    def test_a_ledger_that_was_edited_or_is_from_a_later_day_is_refused(self):
        self.run_("scan")
        self.run_("scan")
        path = self.dir / "watch.toml.cases.jsonl"
        good = path.read_bytes()
        for bad in (good.replace(b'"same"', b'"differs"', 1), good.split(b"\n", 1)[1], good + b"{}\n", b"x\n"):
            path.write_bytes(bad)
            self.assertEqual(self.run_("status")[0], 2)
        path.write_bytes(good)
        self.clock = START - timedelta(days=1)
        self.assertEqual((self.run_("scan")[0], self.run_("status")[0]), (2, 2))
        self.assertEqual(path.read_bytes(), good)

    def test_scans_at_the_same_time_are_all_kept_and_open_one_case(self):
        self.write("policy.md", "14 days.\n")
        path, self.clock = str(self.file()), datetime.now(timezone.utc) + timedelta(minutes=5)   # the pool's own clock
        with multiprocessing.get_context("spawn").Pool(4) as pool:
            codes = pool.map(scan_now, [path] * 8)
        self.assertEqual(codes, [1] * 8)
        events = watch.Ledger(self.dir / "watch.toml.cases.jsonl").events
        self.assertEqual([e["event"] for e in events], ["watched"] + ["scan"] * 8)
        self.assertEqual(len(watch.Standing(events).cases), 1)


def scan_now(path):
    with contextlib.redirect_stdout(io.StringIO()):
        return watch.main(["scan", path])


class TheFile(Library):
    def test_what_does_not_fit_is_refused(self):
        def gone(d, k):
            d.pop(k)
        for name, change in (
                ("unknown person", lambda: self.items["policy"].update(owner="nobody")),
                ("no escalation", lambda: self.items["policy"].update(escalation="")),
                ("unknown use", lambda: self.items["policy"].update(uses=["other"])),
                ("no use", lambda: self.items["policy"].update(uses=[])),
                ("unknown kind", lambda: self.items["policy"].update(kind="rumour")),
                ("zero days", lambda: self.items["policy"].update(every_days=0)),
                ("a field too many", lambda: self.items["policy"]["look"].update(colour="blue")),
                ("no digest", lambda: gone(self.items["policy"]["look"], "sha256")),
                ("no coverage day", lambda: gone(self.coverage, "review_by")),
                ("half an absence", lambda: self.people["steward"].update(away_from=START.date())),
                ("a rule nobody approved", lambda: gone(self.uses["reminders"]["restriction"], "approved_by")),
                ("one id twice", lambda: self.items.update(again=self.items["policy"])),
                ("the reserved name", lambda: self.items["policy"].update(id="unwatched"))):
            with self.subTest(name):
                self.setUp()
                change()
                code, out = self.run_("scan")
                self.assertEqual(code, 2, out)
                self.assertFalse((self.dir / "watch.toml.cases.jsonl").exists())

    def test_the_template_is_valid(self):
        shutil.copy(TEMPLATE, self.dir / "watch.toml")
        self.assertEqual(set(watch.Watch(self.dir / "watch.toml").items), {"lending-policy"})
        self.assertEqual(tomllib.loads(TEMPLATE.read_text(encoding="utf-8"))["watch"], watch.WATCH)


class Tlc(unittest.TestCase):
    """Runs one model of formal/ with one of its configurations, or with a variant made here."""
    module = ""

    def tlc(self, name, *change):
        if not os.environ.get("TLA2TOOLS"):
            self.fail("REQUIRE_TLC=1 needs TLA2TOOLS to name tla2tools.jar 1.7.4")
        jar = os.environ["TLA2TOOLS"]
        self.assertEqual(watch.file_digest(jar), TLC_SHA256, f"{jar} is not tla2tools.jar 1.7.4")
        with tempfile.TemporaryDirectory() as work:
            shutil.copy(FORMAL / f"{self.module}.tla", work)
            config = (FORMAL / name).read_text(encoding="utf-8")
            for old, new in zip(change[::2], change[1::2], strict=True):
                self.assertEqual(config.count(old), 1)
                config = config.replace(old, new)
            (Path(work) / f"{self.module}.cfg").write_text(config, encoding="utf-8", newline="\n")
            # TLC unpacks its modules into the temporary folder, so two runs at once need one each
            java = [os.environ.get("JAVA", "java"), f"-Djava.io.tmpdir={work}", "-XX:+UseParallelGC", "-cp", jar]
            r = subprocess.run([*java, "tlc2.TLC", "-workers", "2", "-deadlock", f"{self.module}.tla"],
                               capture_output=True, text=True, cwd=work, timeout=600, encoding="utf-8")
        return r.returncode, r.stdout + r.stderr


NEEDS_TLC = unittest.skipUnless(os.environ.get("TLA2TOOLS") or os.environ.get("REQUIRE_TLC") == "1",
                                "TLC is not installed (set TLA2TOOLS); this is not a pass")


@NEEDS_TLC
class Model(Tlc):
    """TLC checks MissedChange.tla. Each broken variant, made here from a configuration, must fail."""
    module = "MissedChange"

    def test_support_is_earned_and_a_lasting_harmful_change_is_found(self):
        for name in ("MissedChange.cfg", "MissedChangeFound.cfg"):
            with self.subTest(name):
                code, out = self.tlc(name)
                self.assertEqual(code, 0, out)
                self.assertIn("No error has been found", out)

    def test_the_states_that_matter_are_reached(self):
        for name in ("NeverSupported", "NeverDismissed", "NeverSuspended"):
            with self.subTest(name):
                self.assertIn(f"Invariant {name} is violated",
                              self.tlc("MissedChange.cfg", "INVARIANT TypeOK", f"INVARIANT {name}")[1])

    def test_each_guard_that_is_left_out_lets_something_wrong_through(self):
        for name, config, broken in (
                ("FailIsNoLook", "MissedChange.cfg", "Invariant SupportIsEarned is violated"),
                ("LooksExpire", "MissedChange.cfg", "Invariant SupportIsEarned is violated"),
                ("BindsReview", "MissedChange.cfg", "Invariant SupportIsEarned is violated"),
                ("LooksAgain", "MissedChange.cfg", "Action property EndsOnWhatIsThere is violated"),
                ("Reconciles", "MissedChangeFound.cfg", "Temporal properties were violated")):
            with self.subTest(name):
                self.assertIn(broken, self.tlc(config, f"{name} = TRUE", f"{name} = FALSE")[1])


class Rules(unittest.TestCase):
    """Every combination of the pure rules, against the words of the docstring."""

    def test_a_use_is_supported_only_when_nothing_speaks_against_it(self):
        for conflict, unverified, questioned, level in itertools.product(
                (True, False), (True, False), (True, False), ("", "restricted", "suspended")):
            state = watch.use_state(conflict, unverified, questioned, level)
            self.assertIn(state, STATES)
            self.assertEqual(state == "supported", not (conflict or unverified or questioned))

    def test_only_a_complete_pass_is_in_sync_or_updated(self):
        for covered, check, witness, open_ in itertools.product(
                (True, False), ("pass", "fail", "none"), ("pass", "fail", "none"), (True, False)):
            found = watch.disposition(covered, check, witness, open_)
            self.assertEqual(found in ("in sync", "updated"), covered and check == witness == "pass")
            self.assertEqual(found == "bug", witness == "fail")


if __name__ == "__main__":
    unittest.main()
