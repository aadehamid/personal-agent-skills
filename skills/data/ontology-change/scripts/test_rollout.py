"""Tests for rollout.py: a bakery's till moves from bread 1.0.0 to 2.0.0 and back, on two stores in this process.

Run: uv run --no-project --python=">=3.11" --with rdflib --with pyshacl --with pyoxigraph \
         python -m unittest test_rollout
The model in formal/ needs tla2tools.jar 1.7.4 in TLA2TOOLS. Without it, it is skipped, which is not a pass. With
REQUIRE_TLC=1, as CI sets it, a missing TLA2TOOLS fails the check instead.
"""

import contextlib
from datetime import timedelta
import http.server
import io
import itertools
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import threading
import unittest
from unittest import mock

import pyoxigraph as ox

from reading import sibling
import rollout
from test_impact import BREAD, CQ1, QUERY, TEMPLATES, Bakery, B, field, sha

deliver = rollout.deliver()
Handler = sibling("rdf-store", "test_deliver").Handler
FORMAL = Path(__file__).resolve().parent.parent / "formal"
TLC_SHA256 = "936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88"
SAID = 'role = "till owner", words = "Said so."'


def where_rule(store: int, tablet: int, viewer: int) -> str:
    """
    pre: all(0 <= u <= 3 for u in (store, tablet, viewer))
    post: __return__ != "before" or (store in (1, 3) and tablet in (1, 3) and viewer in (1, 3))
    post: __return__ != "after" or (store in (2, 3) and tablet in (2, 3) and viewer in (2, 3))
    post: (__return__ == "unknown") == (0 in (store, tablet, viewer))
    """
    return rollout.where([store, tablet, viewer])


def use_rule(at: str, asked: str) -> bool:
    """
    pre: at in ("before", "after", "partial", "unknown") and asked in ("", "before", "after")
    post: not __return__ or at in ("before", "after")
    post: not (at == "after" and asked != "after") or not __return__
    post: at != "before" or __return__
    """
    return rollout.may_use(at, asked)


def verdict_rule(at: str, asked: str, open_consequences: bool) -> str:
    """
    pre: at in ("before", "after", "partial", "unknown") and asked in ("", "before", "after")
    post: __return__ != "restored" or (at == "before" and asked == "before" and not open_consequences)
    post: __return__ != "moved" or (at == "after" and asked == "after" and not open_consequences)
    post: __return__ != "repair open" or (at == asked and open_consequences)
    post: __return__ != "not started" or (asked == "" and at == "before")
    """
    return rollout.verdict(at, asked, open_consequences)


class Till(Bakery):
    def setUp(self):
        super().setUp()
        self.numbers = itertools.count()
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.stores, self.server.seen = {"a": ox.Store(), "b": ox.Store()}, []
        self.server.broken = self.server.after_update = self.server.answer = None
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.trial(BREAD + field("allergen"), "2.0.0-rc.1")
        self.edit("assessment.toml", ('class = "minor"', 'class = "major"'))
        code, out = self.run_main(
            "assess", self.home / "assessment.toml", "--report", self.home / "assessment-report.json"
        )
        self.assertEqual(code, 1, out)
        self.package("releases", "bread", "2.0.0", BREAD + field("allergen"))
        self.write("contracts/cq1-2.toml", CQ1.replace(f"['<{B}price>']", f"['<{B}price>'], ['<{B}allergen>']"))
        self.delivery("1.0.0", "contracts/cq1.toml")
        self.delivery("2.0.0", "contracts/cq1-2.toml")
        for name in ("rollout.toml", "approval.toml", "corrections.toml"):
            shutil.copy(TEMPLATES / "rollout" / name, self.home / name)
        for version, count in (("1.0.0", 2), ("2.0.0", 3)):
            self.write(f"viewer-{version}.html", f"<p>A loaf has {count} fields</p>")
        self.refresh("1.0.0")
        self.quiet(deliver.main, ["load", str(self.home / "delivery-1.0.0.toml"), "--slot", "a"])

    def delivery(self, version, question):
        base = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.write(
            f"delivery-{version}.toml",
            f'''delivery = "rdf-delivery/1"
consumer = "till"
files = ["releases/bread/{version}/bread.ttl"]
questions = ["{question}"]
fresh_days = 30
if_not_current = "stop"
record = "current.json"
'''
            + "".join(
                f"[slots.{s}]\n" + "".join(f'{k} = "{base}/{s}/{k}"\n' for k in ("data", "query", "update"))
                for s in "ab"
            ),
        )

    def changed(self, name, old, new):
        """The file with this change, for the length of one block."""

        @contextlib.contextmanager
        def block():
            before = (self.home / name).read_text(encoding="utf-8")
            self.edit(name, (old, new))
            yield
            self.write(name, before)

        return block()

    def current_slot(self):
        return json.loads((self.home / "current.json").read_text(encoding="utf-8"))["current"]["slot"]

    def refresh(self, version, *only):
        for name, source in (
            ("tablet/bread.ttl", f"releases/bread/{version}/bread.ttl"),
            ("viewer/index.html", f"viewer-{version}.html"),
        ):
            if not only or name.split("/")[0] in only:
                self.write(name, (self.home / source).read_text(encoding="utf-8"))

    def quiet(self, main, args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = main([str(a) for a in args])
        return code, out.getvalue()

    def tool(self, command, *more):
        return self.quiet(rollout.main, [command, self.home / "rollout.toml", *more])

    def approve(self, **changes):
        code, out = self.tool("plan")
        self.assertEqual(code, 0, out)
        today = deliver.now().date()
        fields = {"digest": out.split()[-1], "role": "till owner", "on": today, "until": today, **changes}
        text = (TEMPLATES / "rollout/approval.toml").read_text(encoding="utf-8")
        lines = text.splitlines()
        for key, value in fields.items():
            [at] = [n for n, line in enumerate(lines) if line.startswith(key + " ")]
            lines[at] = f'{key} = "{value}"' if isinstance(value, str) else f"{key} = {value}"
        text = "\n".join(lines) + "\n"
        self.write("approval.toml", text)

    def move(self, *more):
        return self.tool("move", "--approval", self.home / "approval.toml", *more)

    def moved(self):
        self.approve()
        code, out = self.move()
        self.assertEqual(code, 0, out)

    def nothing_done(self):
        self.write(
            "consequences.toml",
            f"""consequences = "rollout-consequences/1"
rollout = "R-1"
complete = {{ {SAID}, on = {deliver.now().date()} }}
""",
        )

    def held_invoice(self, repair=""):
        self.nothing_done()
        with open(self.home / "consequences.toml", "a", encoding="utf-8", newline="\n") as f:
            f.write(
                '[[consequence]]\nid = "flour-invoice"\nwhat = "Held."\nowner = "purchasing lead"\n'
                f'ledger = "corrections.toml"\nquestion = "flour-invoice-needs-approval"\n{repair}\n'
            )

    def status(self):
        path = self.home / f"status-{next(self.numbers)}.json"
        code, out = self.tool("status", "--report", path)
        self.assertTrue(path.exists(), out)
        return code, json.loads(path.read_text(encoding="utf-8"))

    def assertStatus(self, code, at, may, verdict):
        found, report = self.status()
        self.assertEqual(
            (found, report["at"], report["consumer_may"], report["verdict"]),
            (code, at, may, verdict),
            json.dumps(report, indent=1),
        )
        return report

    def assertRefused(self, part, ran, touched=False):
        code, out = ran
        self.assertEqual(code, 1, out)
        self.assertIn(part, out)
        if not touched:
            self.assertFalse((self.home / "rollout.journal.json").exists())
            self.assertEqual(len(self.server.stores["b"]), 0)


class ThereAndBack(Till):
    def test_the_consumer_moves_and_comes_back(self):
        self.assertStatus(0, "before", "use", "not started")
        self.moved()
        self.nothing_done()
        report = self.assertStatus(1, "partial", "stop", "under way")
        self.assertEqual(
            report["waits_for"], ["counter staff: tablet is on before", "store operator: viewer is on before"]
        )
        self.refresh("2.0.0", "tablet")
        self.assertStatus(1, "partial", "stop", "under way")
        self.refresh("2.0.0")
        self.assertStatus(0, "after", "use", "moved")
        code, out = self.tool("back")
        self.assertEqual(code, 0, out)
        self.assertStatus(1, "partial", "stop", "under way")
        self.refresh("1.0.0", "viewer")
        report = self.assertStatus(1, "partial", "stop", "under way")
        self.assertEqual(report["waits_for"], ["counter staff: tablet is on after"])
        self.refresh("1.0.0")
        report = self.assertStatus(0, "before", "use", "restored")
        self.assertTrue(report["went_over"])
        self.assertIn("REFUSED this rollout was taken back", self.move()[1])

    def test_the_new_side_is_no_longer_good_once_the_way_back_was_asked_for(self):
        self.moved()
        self.nothing_done()
        self.refresh("2.0.0")
        self.server.broken = lambda slot, service, asked: "before" if slot == "a" else None
        self.assertEqual(self.tool("back")[0], 1)
        self.server.broken = None
        report = self.assertStatus(1, "after", "stop", "under way")
        ended = [(e["side"], e["accepted"]) for e in report["events"] if e["event"] == "ended"]
        self.assertEqual(ended, [("after", True), ("before", False)])
        self.assertNotIn("was interrupted", str(report["why"]))

    def test_a_version_number_alone_restores_nothing(self):
        self.moved()
        self.nothing_done()
        self.tool("back")
        self.refresh("1.0.0")
        good = (self.home / "tablet/bread.ttl").read_text(encoding="utf-8")
        self.write("tablet/bread.ttl", good.replace('"A field."', '"Another field."'))  # it still says 1.0.0
        self.assertIn(
            "neither the old nor the new file", str(self.assertStatus(1, "unknown", "stop", "under way")["why"])
        )
        self.write("tablet/bread.ttl", good)
        self.assertStatus(0, "before", "use", "restored")
        self.server.stores["a"].update(f"DELETE WHERE {{ GRAPH ?g {{ <{B}price> ?p ?o }} }}")
        self.assertIn("damaged", str(self.assertStatus(1, "unknown", "stop", "under way")["why"]))

    def test_a_store_or_a_copy_that_does_not_answer_is_unknown(self):
        (self.home / "tablet/bread.ttl").unlink()
        self.assertIn("could not be read", str(self.assertStatus(1, "unknown", "stop", "under way")["why"]))
        self.refresh("1.0.0")
        self.server.broken = lambda *_: "before"
        self.assertIn("unavailable", str(self.assertStatus(1, "unknown", "stop", "under way")["why"]))
        self.server.broken = None
        (self.home / "current.json").unlink()
        self.assertIn("has no record", str(self.assertStatus(1, "unknown", "stop", "under way")["why"]))

    def test_the_store_answers_the_approved_questions_and_not_only_the_recorded_ones(self):
        self.moved()
        self.nothing_done()
        self.tool("back")
        self.refresh("1.0.0")
        self.assertStatus(0, "before", "use", "restored")
        record = json.loads((self.home / "current.json").read_text(encoding="utf-8"))
        record["current"]["answers"] = []
        self.write("current.json", json.dumps(record))
        self.assertStatus(0, "before", "use", "restored")
        self.server.answer = lambda data: data.replace(b"price", b"wrong")
        self.assertIn("answer CQ1 as approved", str(self.assertStatus(1, "unknown", "stop", "under way")["why"]))

    def test_a_record_that_names_another_store_counts_for_nothing(self):
        text = (self.home / "current.json").read_text(encoding="utf-8")
        for old, new in (("/a/data", "/b/data"), ('"slot": "a"', '"slot": "b"')):
            self.assertIn(old, text)
            self.write("current.json", text.replace(old, new))
            self.assertIn("other addresses than", str(self.assertStatus(1, "unknown", "stop", "under way")["why"]))

    def test_the_approved_days_count_and_not_those_in_the_record(self):
        record = json.loads((self.home / "current.json").read_text(encoding="utf-8"))
        record["current"]["loaded_at"] = (deliver.now() - timedelta(days=45)).isoformat()
        record["current"]["fresh_days"] = 60
        self.write("current.json", json.dumps(record))
        self.assertIn("counts as fresh for 30", str(self.assertStatus(1, "unknown", "stop", "under way")["why"]))

    def test_restored_was_true_at_one_moment(self):
        self.moved()
        self.refresh("2.0.0")
        self.held_invoice()
        self.tool("back")
        self.refresh("1.0.0")
        self.assertStatus(3, "before", "use", "repair open")
        real = rollout.read_consequences

        def later(*args):  # the repair is recorded only after the viewer has left the old side
            self.refresh("2.0.0", "viewer")
            self.nothing_done()
            return real(*args)

        with mock.patch.object(rollout, "read_consequences", later):
            self.assertStatus(1, "unknown", "stop", "under way")

    def test_what_changes_during_the_look_is_on_no_side(self):
        self.moved()
        self.nothing_done()
        real, done = rollout.read_copy, []

        def meanwhile(at, home):  # the store goes back, and a refresh of the move arrives late
            if not done:
                done.append(at)
                with mock.patch.object(rollout, "read_copy", real):
                    self.assertEqual(self.tool("back")[0], 0)
                self.refresh("2.0.0")
            return real(at, home)

        with mock.patch.object(rollout, "read_copy", meanwhile):
            why = str(self.assertStatus(1, "unknown", "stop", "under way")["why"])
        self.assertIn("store changed while it was looked at", why)
        self.assertIn("another run wrote to the journal", why)
        self.assertStatus(1, "partial", "stop", "under way")

    def test_a_page_that_breaks_off_is_not_read(self):
        class Short(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Length", "115")
                self.end_headers()
                self.wfile.write(b"<p>A loaf has 2")

        server = http.server.HTTPServer(("127.0.0.1", 0), Short)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.edit("rollout.toml", ("viewer/index.html", f"http://127.0.0.1:{server.server_address[1]}/"))
        self.assertIn("could not be read", str(self.assertStatus(1, "unknown", "stop", "under way")["why"]))

    def test_a_copy_can_be_read_from_an_address(self):
        served, asked = {"/": (self.home / "viewer-1.0.0.html").read_bytes()}, []

        class Page(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                asked.append(self.headers["Cache-Control"])
                self.send_response(200 if self.path in served else 404)
                self.end_headers()
                self.wfile.write(served.get(self.path, b""))

        server = http.server.HTTPServer(("127.0.0.1", 0), Page)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.edit("rollout.toml", ("viewer/index.html", f"http://127.0.0.1:{server.server_address[1]}/"))
        self.assertStatus(0, "before", "use", "not started")
        served["/"] = (self.home / "viewer-2.0.0.html").read_bytes()
        self.assertStatus(1, "partial", "stop", "under way")
        del served["/"]
        self.assertStatus(1, "unknown", "stop", "under way")
        self.assertEqual(set(asked), {"no-cache"})

    def test_a_part_on_neither_side_says_what_it_still_could_be(self):
        """What cannot be read could be on either side. What was read and is another thing could not."""
        def could(unit):
            return next(u["could_be_on"] for u in self.status()[1]["units"] if u["unit"] == unit)

        both = ["before", "after"]
        self.assertEqual([could(u) for u in ("store", "tablet", "viewer")], [["before"]] * 3)
        self.write("viewer/index.html", "Another page.")
        self.assertEqual(could("viewer"), [])
        self.edit("rollout.toml", ("viewer/index.html", "viewer/gone.html"))
        self.assertEqual(could("viewer"), both)
        self.edit("rollout.toml", ('holder = "counter staff"\nfiles = [', (
            'holder = "counter staff"\nfiles = [{ at = "tablet/2.html", before = "viewer-1.0.0.html", '
            'after = "viewer-2.0.0.html", shows_before = "2 fields", shows_after = "3 fields" }, ')))
        self.assertEqual(could("tablet"), ["before"])   # one of its files cannot be read, and the other one is old
        self.write("tablet/2.html", (self.home / "viewer-2.0.0.html").read_text(encoding="utf-8"))
        self.assertEqual(could("tablet"), [])
        self.server.broken = lambda *_: "before"
        self.assertEqual(could("store"), ["before"])
        self.server.broken = None
        self.server.answer = lambda data: data.replace(b"price", b"wrong")
        self.assertEqual(could("store"), [])
        self.server.answer = None
        self.server.stores["a"].update(f"DELETE WHERE {{ GRAPH ?g {{ <{B}price> ?p ?o }} }}")
        self.assertEqual(could("store"), [])
        with self.changed("delivery-2.0.0.toml", "fresh_days = 30", "fresh_days = 0"):   # the new side cannot be read
            self.assertEqual((could("store"), could("tablet")), (["after"], ["after"]))
            with self.changed("delivery-1.0.0.toml", "fresh_days = 30", "fresh_days = 0"):
                self.assertEqual((could("store"), could("tablet")), (both, both))
        self.write("current.json", "{")
        self.assertEqual(could("store"), both)
        (self.home / "current.json").unlink()
        self.assertEqual(could("store"), both)

    def test_a_file_that_does_not_show_its_side_proves_nothing(self):
        """The viewer already shows the new release, and so does the file that says how the old one looks."""
        self.write("viewer-1.0.0.html", (self.home / "viewer-2.0.0.html").read_text(encoding="utf-8"))
        self.write("viewer/index.html", (self.home / "viewer-2.0.0.html").read_text(encoding="utf-8"))
        report = self.assertStatus(1, "partial", "stop", "under way")
        self.assertIn("viewer-1.0.0.html does not show '2 fields'", str(report["why"]))
        self.assertEqual(report["units"][2]["could_be_on"], ["before", "after"])
        with self.changed("delivery-2.0.0.toml", "fresh_days = 30", "fresh_days = 0"):   # the new side cannot be read
            self.assertIn("viewer-1.0.0.html does not show '2 fields'", str(self.status()[1]["why"]))

    def test_a_file_that_does_not_show_its_side_says_nothing_about_the_rest(self):
        self.write("viewer-2.0.0.html", "Nothing.\n")
        report = self.assertStatus(0, "before", "use", "not started")
        self.assertIn("viewer-2.0.0.html does not show '3 fields'", str(report["why"]))
        self.refresh("2.0.0", "tablet")
        report = self.assertStatus(1, "partial", "stop", "under way")
        self.assertEqual([(u["on"], u["could_be_on"]) for u in report["units"]], [
            ("before", ["before"]), ("after", ["after"]), ("before", ["before", "after"])])
        self.write("viewer/index.html", "Nothing.\n")   # as the file says that does not count
        self.assertEqual(self.status()[1]["units"][2]["on"], "neither side")
        self.edit("rollout.toml", ('id = "viewer"', 'id = "store"'))   # a copy may have the name that the store has
        self.assertEqual(self.status()[1]["units"][0]["could_be_on"], ["before"])

    def test_a_side_that_one_of_two_looks_ruled_out_is_ruled_out(self):
        def look(on, could):
            return [{"unit": "store", "on": on, "could_be_on": could}], []

        with mock.patch.object(rollout, "look_once", side_effect=[look(0, 3), look(1, 1)]):
            unit, = rollout.look_all(None, None, None)[0]
        self.assertEqual((unit["on"], unit["could_be_on"]), (0, 1))
        with mock.patch.object(rollout, "look_once", side_effect=[look(1, 1), look(2, 2)]):
            unit, = rollout.look_all(None, None, None)[0]
        self.assertEqual((unit["on"], unit["could_be_on"]), (0, 0))   # it was on each of them, and stayed on none

    def test_an_answer_that_was_not_approved_rules_the_side_out(self):
        record = json.loads((self.home / "current.json").read_text(encoding="utf-8"))
        record["current"]["answers"] = []
        self.write("current.json", json.dumps(record))
        self.server.answer = lambda data: data.replace(b"price", b"wrong")
        self.assertEqual(self.status()[1]["units"][0]["could_be_on"], [])
        self.server.answer = lambda data: b"no reply that one can read"
        self.assertEqual(self.status()[1]["units"][0]["could_be_on"], ["before"])

    def test_the_files_of_one_copy_are_on_one_side(self):
        self.edit(
            "rollout.toml",
            (
                'holder = "counter staff"\nfiles = [',
                'holder = "counter staff"\nfiles = [{ at = '
                '"tablet/2.html", before = "viewer-1.0.0.html", after = "viewer-2.0.0.html", '
                'shows_before = "2 fields", '
                'shows_after = "3 fields" }, ',
            ),
        )
        self.write("tablet/2.html", (self.home / "viewer-2.0.0.html").read_text(encoding="utf-8"))
        self.assertIn(
            "its files are on different sides", str(self.assertStatus(1, "unknown", "stop", "under way")["why"])
        )


class Approved(Till):
    def test_each_input_that_changes_after_the_approval_refuses_the_move(self):
        self.approve()
        for name, old, new in (
            ("releases/bread/2.0.0/bread.ttl", '"price"@en', '"cost"@en'),
            ("releases/bread/1.0.0/bread.ttl", '"price"@en', '"cost"@en'),
            ("contracts/cq1-2.toml", "1 December", "2 December"),
            ("contracts/cq1.rq", "SELECT", "SELECT "),
            ("delivery-2.0.0.toml", "fresh_days = 30", "fresh_days = 31"),
            ("viewer-2.0.0.html", "3 fields", "3 fields now"),
            ("viewer-1.0.0.html", "2 fields", "2 fields now"),
            ("rollout.toml", "finish_within_hours = 4", "finish_within_hours = 5"),
            ("assessment-report.json", '"applied": false', '"applied":  false'),
        ):
            with self.subTest(name):
                before = (self.home / name).read_text(encoding="utf-8")
                self.edit(name, (old, new))
                code, out = self.move()
                self.assertEqual((code, "REFUSED" in out), (1, True), out)
                self.assertFalse((self.home / "rollout.journal.json").exists())
                self.assertEqual(len(self.server.stores["b"]), 0)
                self.write(name, before)
        for version in ("1.0.0", "2.0.0"):  # another store behind the same slot
            self.edit(f"delivery-{version}.toml", ("/b/data", "/c/data"))
        self.assertRefused("something changed after it", self.move())
        for version in ("1.0.0", "2.0.0"):
            self.edit(f"delivery-{version}.toml", ("/c/data", "/b/data"))
        self.edit("rollout.toml", ("The till reads the allergen", "Till reads the allergen"))
        self.edit("contracts/cq1-2.toml", (f", ['<{B}allergen>']", ""))
        self.assertRefused("REFUSED the plan is not ready", self.move())
        self.edit("contracts/cq1-2.toml", (f"['<{B}price>']", f"['<{B}price>'], ['<{B}allergen>']"))
        self.edit("rollout.toml", ("Till reads the allergen", "The till reads the allergen"))
        self.assertEqual(self.move()[0], 0)

    def test_what_was_compared_is_what_is_loaded(self):
        self.approve()
        real = rollout.check_approval

        def later(*args):
            self.edit("releases/bread/2.0.0/bread.ttl", ('"price"@en', '"cost"@en'))
            return real(*args)

        with mock.patch.object(rollout, "check_approval", later):
            self.assertEqual(self.move()[0], 0)
        self.assertNotIn("cost", str(list(self.server.stores["b"])))
        self.assertIn("changed after its approval", str(self.status()[1]["why"]))

    def test_a_query_that_changes_after_the_approval_is_not_asked(self):
        self.approve()
        real = rollout.check_approval

        def later(*args):
            answer = real(*args)
            self.write("contracts/cq1.rq", QUERY + "SELECT ?field { VALUES ?field { b:weight b:price b:allergen } }")
            return answer

        with mock.patch.object(rollout, "check_approval", later):
            self.assertRefused("changed after the delivery was read", self.move(), touched=True)
        self.assertEqual((len(self.server.stores["b"]), self.current_slot()), (0, "a"))

    def test_a_query_that_changes_during_the_load_never_reaches_the_store(self):
        self.approve()
        checks, ask, sent = deliver.checks, deliver.ask_store, []

        def later(*args):
            self.edit("contracts/cq1.rq", ("SELECT ?field", "SELECT DISTINCT ?field"))
            return checks(*args)

        def asked(slot, text, *more):
            sent.append(text)
            return ask(slot, text, *more)

        with mock.patch.object(deliver, "checks", later), mock.patch.object(deliver, "ask_store", asked):
            code, out = self.move()
        self.assertEqual((code, self.current_slot()), (1, "a"), out)
        self.assertFalse([text for text in sent if "DISTINCT ?field" in text])

    def test_a_slot_that_nobody_approved_is_not_used(self):
        self.approve()
        for version in ("1.0.0", "2.0.0"):
            with open(self.home / f"delivery-{version}.toml", "a", encoding="utf-8", newline="\n") as f:
                f.write(
                    "[slots.c]\n" + "".join(f'{k} = "http://127.0.0.1:1/c/{k}"\n' for k in ("data", "query", "update"))
                )
        self.assertRefused("something changed after it", self.move())

    def test_a_rollout_file_that_changes_after_the_move_hides_nothing(self):
        self.moved()
        self.refresh("2.0.0")
        self.held_invoice()
        self.tool("back")
        self.refresh("1.0.0")
        self.assertStatus(3, "before", "use", "repair open")
        self.write("none.toml", (self.home / "consequences.toml").read_text(encoding="utf-8").split("[[consequence]]")[0])
        with self.changed("rollout.toml", 'consequences = "consequences.toml"', 'consequences = "none.toml"'):
            self.assertIn("before side changed", str(self.assertStatus(1, "unknown", "stop", "under way")["why"]))
            self.assertRefused("(rollout changed)", self.tool("back"), touched=True)
        self.assertStatus(3, "before", "use", "repair open")

    def test_an_approval_counts_for_its_rollout_its_role_and_its_days(self):
        day = deliver.now().date()
        for changes, part in (
            ({"digest": "0" * 64}, "the approval is of other inputs"),
            ({"rollout": "R-2"}, "the approval is for rollout R-2"),
            ({"role": "store operator"}, "the rollout asks for the till owner"),
            ({"on": day - timedelta(3), "until": day - timedelta(1)}, "the approval counts from"),
            ({"on": day + timedelta(1), "until": day + timedelta(1)}, "the approval counts from"),
        ):
            with self.subTest(part):
                self.approve(**changes)
                self.assertRefused(part, self.move())
        self.approve(by="agent")
        self.assertEqual(self.move()[0], 2)

    def test_a_consumer_that_is_not_whole_does_not_leave(self):
        self.approve()
        self.refresh("2.0.0", "tablet")
        self.assertRefused("not whole on the before side", self.move())

    def test_a_side_that_changes_after_the_move_no_longer_counts(self):
        self.moved()
        self.nothing_done()
        self.refresh("2.0.0")
        self.assertStatus(0, "after", "use", "moved")
        self.edit("contracts/cq1-2.toml", ("1 December", "2 December"))
        self.assertIn("the after side changed", str(self.assertStatus(1, "unknown", "stop", "under way")["why"]))
        self.assertEqual(self.tool("back")[0], 0)  # the way back does not need the after side
        self.refresh("1.0.0")
        self.assertStatus(0, "before", "use", "restored")

    def test_the_way_back_needs_the_approved_before_side(self):
        self.moved()
        self.edit("viewer-1.0.0.html", ("2 fields", "2 old fields"))
        self.assertRefused("(copies changed)", self.tool("back"), touched=True)
        self.edit("viewer-1.0.0.html", ("2 old fields", "2 fields"))
        new = self.home / "releases/bread/2.0.0/bread.ttl"
        self.nothing_done()
        good = new.read_text(encoding="utf-8")
        new.write_text("@prefix invalid remainder", encoding="utf-8", newline="\n")
        self.assertIn("cannot be read", str(self.assertStatus(1, "unknown", "stop", "under way")["why"]))
        self.write("consequences.toml", "not toml")
        self.assertEqual(self.tool("back")[0], 0)
        self.assertEqual(self.current_slot(), "a")
        new.unlink()
        self.assertEqual(self.tool("back")[0], 0)
        new.write_text(good, encoding="utf-8", newline="\n")
        self.edit("delivery-2.0.0.toml", ('"current.json"', '"\\u0000"'))
        self.assertEqual(self.tool("back")[0], 0)


class Plans(Till):
    def assertNotReady(self, part):
        code, out = self.tool("plan")
        self.assertEqual(code, 1, out)
        self.assertIn(part, out)
        self.assertNotIn("READY for", out)

    def test_each_answer_that_differs_has_its_reason(self):
        reason = 'answers_to_change = { CQ1 = "The till reads the allergen field from this release on." }'
        with self.changed("rollout.toml", reason, "answers_to_change = {}"):
            self.assertNotReady("CQ1 changes from")
        with self.changed("rollout.toml", reason, 'answers_to_change = { CQ1 = "Yes.", CQ7 = "No." }'):
            self.assertNotReady("CQ7 is named in answers_to_change and asked on neither side")
        self.write(
            "contracts/cq2.rq", QUERY + "SELECT ?field WHERE { ?field rdfs:domain b:Loaf ; rdfs:label 'price'@en }"
        )
        self.write(
            "contracts/cq2.toml",
            CQ1.replace("CQ1", "CQ2").replace("cq1.rq", "cq2.rq").replace(f"['<{B}weight>'], ", ""),
        )
        questions = 'questions = ["contracts/cq1.toml"'
        with self.changed("delivery-1.0.0.toml", questions, questions + ', "contracts/cq2.toml"'):
            self.assertNotReady("CQ2 is asked on one side only")
            with self.changed(
                "delivery-2.0.0.toml", '"contracts/cq1-2.toml"', '"contracts/cq1-2.toml", "contracts/cq2.toml"'
            ):
                self.assertEqual(self.tool("plan")[0], 0)
                with self.changed("rollout.toml", reason, 'answers_to_change = { CQ1 = "Yes.", CQ2 = "Yes." }'):
                    self.assertNotReady("CQ2 is named in answers_to_change and keeps its answer")
        with self.changed("contracts/cq1-2.toml", f", ['<{B}allergen>']", ""):
            self.assertNotReady("the files of the after side do not answer CQ1")

    def test_two_contracts_with_one_name_are_refused(self):
        self.write("contracts/price.toml", CQ1)
        questions = 'questions = ["contracts/cq1.toml"'
        with self.changed("delivery-1.0.0.toml", questions, questions + ', "contracts/price.toml"'):
            code, out = self.tool("plan")
            self.assertEqual((code, "two contracts are named CQ1" in out), (2, True), out)

    def test_each_file_of_a_copy_shows_its_side(self):
        for old, new, part in (
            (', shows_before = "2 fields"', "", "is no file of that release"),
            ('"3 fields"', '"4 fields"', "does not show '4 fields'"),
            ('"3 fields"', '"A loaf"', "does not tell them apart"),
            ('"releases/bread/2.0.0/bread.ttl"', '"releases/bread/1.0.0/bread.ttl"', "is no file of that release"),
        ):
            with self.subTest(part), self.changed("rollout.toml", old, new):
                self.assertNotReady(part)
        same = '"viewer-1.0.0.html", shows_before = "2 fields", shows_after = "2 fields"'
        with self.changed(
            "rollout.toml", '"viewer-2.0.0.html", shows_before = "2 fields", shows_after = "3 fields"', same
        ):
            code, out = self.tool("plan")  # a page that is the same on both sides
            self.assertEqual(code, 0, out)
            self.assertIn(f"CHANGES CQ1: <{B}price>; <{B}weight> -> <{B}allergen>; <{B}price>; <{B}weight>", out)

    def test_the_assessment_is_about_this_consumer_and_this_baseline(self):
        name = "assessment-report.json"
        for old, new, part in (
            ('"request": "CR-1"', '"request": "CR-2"', "is about request CR-2"),
            ('"id": "till"', '"id": "shop"', "does not know the consumer till"),
            ('"state": "breaks"', '"state": "unknown"', "leaves till unknown"),
            (
                sha(self.home / "releases/bread/1.0.0/bread.ttl"),
                "0" * 64,
                "did not read releases/bread/1.0.0/bread.ttl",
            ),
        ):
            with self.subTest(part), self.changed(name, old, new):
                self.assertNotReady(part)
        self.write(name, '{"report": "change-impact/1"}')
        self.assertEqual(self.tool("plan")[0], 2)

    def test_both_sides_share_one_record_and_differ(self):
        with self.changed("delivery-2.0.0.toml", "current.json", "other.json"):
            self.assertNotReady("the same record and the same slots")
        with self.changed("delivery-2.0.0.toml", "/b/query", "/c/query"):
            self.assertNotReady("the same record and the same slots")
        with self.changed("rollout.toml", "delivery-2.0.0.toml", "delivery-1.0.0.toml"):
            self.assertNotReady("so there is nothing to move")

    def test_a_live_rollout_needs_a_rehearsal_that_went_there_and_back(self):
        self.moved()
        self.nothing_done()
        self.refresh("2.0.0")
        self.tool("back")
        self.refresh("1.0.0")
        code, out = self.tool("status", "--report", self.home / "rehearsal-status.json")
        self.assertEqual(code, 0, out)
        (self.home / "rollout.journal.json").unlink()
        self.edit(
            "rollout.toml", ('environment = "rehearsal"', 'environment = "live"\nrehearsal = "rehearsal-status.json"')
        )
        self.assertNotReady("which this consumer uses")
        good = json.loads((self.home / "rehearsal-status.json").read_text(encoding="utf-8"))
        apart, used = "/elsewhere/current.json", good["uses"]
        self.assertEqual(len(used), 9)
        for one in used:
            self.write("rehearsal-status.json", json.dumps({**good, "uses": [apart, one]}))
            self.assertNotReady(f"the rehearsal used {one}, which")
        good["uses"] = [apart]
        for change, part in (
            ({}, None),
            ({"went_over": False}, "did not go"),
            ({"went_over": "false"}, "did not go"),
            ({"verdict": "moved"}, "did not go"),
            ({"environment": "live"}, "did not go"),
            ({"releases": {**good["releases"], "after": "x"}}, "was of other releases"),
        ):
            self.write("rehearsal-status.json", json.dumps({**good, **change}))
            if part:
                self.assertNotReady(part)
            else:
                self.assertEqual(self.tool("plan")[0], 0)

    def test_a_field_that_does_not_fit_is_refused(self):
        for old, new in (
            ('environment = "rehearsal"', 'environment = "live"'),
            ('slot = "b"', 'slot = "a"'),
            ('slot = "b"', 'slot = "c"'),
            ('id = "viewer"', 'id = "tablet"'),
            ('at = "viewer/index.html"', 'at = "tablet/bread.ttl"'),
            ("finish_within_hours = 4", "finish_within_hours = 0"),
            ("stop_when = [", "stop_when = []\nx = ["),
            ('request = "CR-1"', ""),
            ('request = "CR-1"', f'request = "CR-1"\nno_copies = {{ {SAID}, on = 2026-12-20 }}'),
        ):
            with self.subTest(new), self.changed("rollout.toml", old, new):
                self.assertEqual(self.tool("plan")[0], 2)

    def test_a_consumer_without_other_copies_says_who_knows_that(self):
        text = (self.home / "rollout.toml").read_text(encoding="utf-8")
        head, tail = text[: text.index("# Every other copy")], f"no_copies = {{ {SAID}, on = 2026-12-20 }}\n"
        self.write("rollout.toml", head)
        self.assertEqual(self.tool("plan")[0], 2)
        self.write("rollout.toml", head.replace("[before]", tail.replace("words", "says") + "[before]"))
        self.assertEqual(self.tool("plan")[0], 2)
        self.write("rollout.toml", head.replace("[before]", tail + "[before]"))
        self.moved()
        self.nothing_done()
        self.assertStatus(0, "after", "use", "moved")


class Interrupted(Till):
    def test_a_load_that_stops_at_any_request_leaves_a_consumer_that_is_whole(self):
        self.approve()
        self.nothing_done()
        record, halves = (self.home / "current.json").read_text(encoding="utf-8"), 0
        for stop in range(1, 60):

            def broken(slot, service, asked):
                if slot == "b" and asked == stop and service == "update":  # one statement arrives and the rest does not
                    self.server.stores["b"].update(
                        f"INSERT DATA {{ GRAPH <{B}bread/2.0.0> {{ <{B}Loaf> <{B}half> 1 }} }}"
                    )
                return "before" if slot == "b" and asked >= stop else None

            self.server.seen.clear()
            self.server.broken = broken
            code, out = self.move("--clear")
            self.server.broken = None
            if not code:
                break
            halves += bool(len(self.server.stores["b"]))
            self.assertStatus(3, "before", "use", "under way")
            code, out = self.move("--clear")  # the same step again
            self.assertEqual(code, 0, out)
            self.assertStatus(1, "partial", "stop", "under way")
            self.server.stores["b"].clear()
            self.write("current.json", record)
            (self.home / "rollout.journal.json").unlink()
        self.assertGreater(stop, 5)
        self.assertGreater(halves, 0)

    def test_a_run_that_dies_is_judged_by_what_is_there(self):
        self.approve()
        self.nothing_done()
        for at, code, side, may in (
            ("before the load", 3, "before", "use"),
            ("after the switch", 1, "partial", "stop"),
        ):
            with self.subTest(at):
                real = deliver.cmd_load

                def dies(*args):
                    if at == "after the switch":
                        real(*args)
                    raise KeyboardInterrupt

                with mock.patch.object(deliver, "cmd_load", dies), self.assertRaises(KeyboardInterrupt):
                    self.move()
                report = self.assertStatus(code, side, may, "under way")
                self.assertIn('the step "move" of', str(report["why"]))
        self.server.seen.clear()
        code, out = self.move()  # the same step again: the store is there already
        self.assertEqual(code, 0, out)
        self.assertIn("nothing was loaded", out)
        self.assertNotIn("update", str(self.server.seen))
        self.refresh("2.0.0")
        self.assertStatus(0, "after", "use", "moved")
        with mock.patch.object(deliver, "cmd_load", dies), self.assertRaises(KeyboardInterrupt):
            self.tool("back")
        self.assertStatus(1, "partial", "stop", "under way")
        self.refresh("1.0.0")
        self.assertStatus(0, "before", "use", "restored")

    def test_a_damaged_old_slot_is_replaced_from_the_other_slot(self):
        self.moved()
        self.nothing_done()
        self.tool("back")
        self.refresh("1.0.0")
        self.server.stores["a"].clear()
        code, out = self.tool("back")
        self.assertEqual((code, "slot a is in use" in out), (1, True), out)
        report = self.assertStatus(1, "unknown", "stop", "under way")
        self.assertEqual((report["events"][-1]["event"], report["events"][-1]["accepted"]), ("ended", False))
        load = ["load", self.home / "delivery-1.0.0.toml", "--slot", "b", "--clear"]
        code, out = self.quiet(deliver.main, load)
        self.assertEqual(code, 0, out)
        self.assertStatus(0, "before", "use", "restored")

    def test_a_second_move_keeps_the_first_way_back(self):
        self.moved()
        self.edit("viewer-1.0.0.html", ("2 fields", "2 fields now"))
        self.approve()
        self.assertRefused("has begun with another before side", self.move(), touched=True)

    def test_a_rollout_that_takes_too_long_is_escalated(self):
        self.moved()
        self.nothing_done()
        self.assertIsNone(self.status()[1]["tell"])
        late = deliver.now() + timedelta(hours=5)
        with mock.patch.object(deliver, "now", lambda: late):
            self.assertEqual(self.status()[1]["tell"], "bakery owner")
            self.refresh("2.0.0")
            self.nothing_done()
            self.assertIsNone(self.assertStatus(0, "after", "use", "moved")["tell"])
            self.tool("back")
            self.assertIsNone(
                self.assertStatus(1, "partial", "stop", "under way")["tell"], "the way back has its own time"
            )

    def test_coming_back_before_the_copies_went_over_rehearses_nothing(self):
        self.moved()
        self.nothing_done()
        self.tool("back")
        self.assertFalse(self.assertStatus(0, "before", "use", "restored")["went_over"])

    def test_a_journal_that_another_run_changed_is_left_as_it_is(self):
        self.approve()
        real = rollout.check_approval

        def meanwhile(*args):
            self.write("rollout.journal.json", '{"journal": "rollout-journal/1", "events": []}')
            return real(*args)

        with mock.patch.object(rollout, "check_approval", meanwhile):
            code, out = self.move()
        self.assertEqual((code, len(self.server.stores["b"])), (2, 0), out)

    def test_nothing_goes_back_before_it_went(self):
        self.assertEqual(self.tool("back")[0], 2)
        self.write("rollout.journal.json", "{}")
        self.assertEqual(self.tool("status")[0], 2)


class Consequences(Till):
    def setUp(self):
        super().setUp()
        self.moved()
        self.refresh("2.0.0")

    def test_no_switch_repairs_what_was_done(self):
        self.assertIn("nobody has said", str(self.assertStatus(3, "after", "use", "repair open")["open"]))
        self.held_invoice()
        report = self.assertStatus(3, "after", "use", "repair open")
        [row] = report["consequences"]
        self.assertEqual(
            (row["effective"], row["known_then"], row["answer_then"]), ("2026-05-15", "2026-05-15", "supported")
        )
        self.assertEqual((row["known_now"], row["answer_now"], row["state"]), ("2026-07-01", "absent", "open"))
        self.assertIn({"id": "middle-band@2", "effective": "2026-04-01", "recorded": "2026-07-01"}, row["changed_by"])
        self.tool("back")
        self.refresh("1.0.0")
        self.assertStatus(3, "before", "use", "repair open")
        note = self.write("credit-note.txt", "The discount is granted again.")
        today = deliver.now().date()
        for on, digest, settled in (
            (today, "0" * 64, False),
            ("2026-06-30", sha(note), False),
            (today + timedelta(1), sha(note), False),
            (today, sha(note), True),
        ):
            with self.subTest(on=on, digest=digest):
                self.held_invoice(
                    f'repair = {{ what = "Granted.", by = "purchasing lead", on = {on}, '
                    f'evidence = "credit-note.txt", sha256 = "{digest}" }}'
                )
                if settled:
                    [row] = self.assertStatus(0, "before", "use", "restored")["consequences"]
                    self.assertEqual((row["state"], row["answer_then"]), ("repaired", "supported"))
                else:
                    self.assertStatus(3, "before", "use", "repair open")
        note.unlink()
        self.assertStatus(3, "before", "use", "repair open")

    def test_an_action_whose_answer_still_holds_needs_no_repair(self):
        self.edit("corrections.toml", ("from = 2026-04-01", "from = 2026-06-01"))
        self.held_invoice()
        [row] = self.assertStatus(0, "after", "use", "moved")["consequences"]
        self.assertEqual(row["state"], "stands")

    def test_an_entry_of_a_day_to_come_settles_nothing(self):
        self.held_invoice()
        day = deliver.now().date()
        for recorded, code in ((day, 3), (day + timedelta(1), 1)):
            with self.changed(
                "corrections.toml",
                "from = 2026-04-01\nrecorded = 2026-07-01",
                f"from = 2026-04-01\nrecorded = {recorded}",
            ):
                found, out = self.tool("status")
                self.assertEqual((found, "a day to come" in out), (code, code == 1), out)

    def test_the_ledger_has_to_give_the_answer_that_was_acted_on(self):
        self.held_invoice()
        for old, new, part in (
            ("known = 2026-05-15", "known = 2026-07-01", "the question names supported in expect"),
            ('expect = "supported"', "", "the question names nothing in expect"),
        ):
            with self.changed("corrections.toml", old, new):
                code, out = self.tool("status")
                self.assertEqual((code, part in out), (3, True), out)

    def test_the_ledger_is_read_once(self):
        self.held_invoice()
        ledger = self.home / "corrections.toml"
        kept, read, other = ledger.read_bytes(), Path.read_bytes, b"from = 2026-06-01"

        def replaced(path):
            found = read(path)
            if path.name == ledger.name:   # from now on, and until somebody reads it again, it says another day
                ledger.write_bytes(kept if other in found else kept.replace(b"from = 2026-04-01", other))
            return found

        with mock.patch.object(Path, "read_bytes", replaced):
            self.assertStatus(3, "after", "use", "repair open")

    def test_an_answer_that_is_not_settled_goes_to_its_owner(self):
        self.edit(
            "corrections.toml",
            ('source = "policy-1"\nwhere = "section 1', 'source = "policy-2"\nwhere = "section 1'),
            (
                "from = 2026-01-01\nrecorded = 2026-01-05\n\n[[question]]",
                "from = 2026-06-01\nrecorded = 2026-07-01\n\n[[question]]",
            ),
        )
        self.held_invoice(
            'repair = { what = "Granted.", by = "purchasing lead", on = 2026-07-02, evidence = "x", '
            f'sha256 = "{"0" * 64}" }}'
        )
        self.assertIn(
            "no settled answer now (unknown)", str(self.assertStatus(3, "after", "use", "repair open")["open"])
        )

    def test_the_list_is_complete_as_of_the_last_step(self):
        self.nothing_done()
        self.assertStatus(0, "after", "use", "moved")
        today = deliver.now().date()
        for day in (today - timedelta(1), today + timedelta(1)):
            self.edit("consequences.toml", (str(today), str(day)))
            self.assertStatus(3, "after", "use", "repair open")
            self.edit("consequences.toml", (str(day), str(today)))
        self.edit("consequences.toml", ('"R-1"', '"R-2"'))
        report = self.assertStatus(1, "unknown", "stop", "under way")
        self.assertIn("consequences.toml is about rollout R-2", str(report["why"]))
        self.assertEqual({u["on"] for u in report["units"]}, {"after"})   # this much is known

    def test_a_question_the_ledger_does_not_have_is_refused(self):
        self.held_invoice()
        self.edit("consequences.toml", ("flour-invoice-needs-approval", "another"))
        self.assertIn("the ledger has no question another",
                      str(self.assertStatus(1, "unknown", "stop", "under way")["why"]))

    def test_two_consequences_with_one_id_are_refused(self):
        self.held_invoice()
        text = (self.home / "consequences.toml").read_text(encoding="utf-8")
        self.write("consequences.toml", text + text[text.index("[[consequence]]") :])
        self.assertIn("two consequences have the id",
                      str(self.assertStatus(1, "unknown", "stop", "under way")["why"]))

    def test_a_repair_comes_after_the_entry_that_changed_the_answer(self):
        # entries of 1 June and 1 August have nothing to do with the answer, which changes on 1 July
        ledger = (self.home / "corrections.toml").read_text(encoding="utf-8")
        other = '[[thing]]\nid = "oven-invoice"\nkind = "invoice"\n\n' + ledger[
            ledger.index("[[statement]]") : ledger.index("[[rule]]")
        ].replace('"S1"', '"S2"').replace('"flour-invoice"', '"oven-invoice"').replace("2026-05-15", "2026-06-01")
        later = other[other.index("[[statement]]") :].replace('"S2"', '"S3"').replace("2026-06-01", "2026-08-01")
        self.write("corrections.toml", ledger.replace("[[rule]]", other + later + "[[rule]]", 1))
        note = self.write("credit-note.txt", "The discount is granted again.")
        for on, state in (("2026-06-15", "open"), ("2026-07-01", "repaired")):
            with self.subTest(on):
                self.held_invoice(
                    f'repair = {{ what = "Granted.", by = "purchasing lead", on = {on}, '
                    f'evidence = "credit-note.txt", sha256 = "{sha(note)}" }}'
                )
                [row] = self.status()[1]["consequences"]
                self.assertEqual((row["state"], row["answer_now_since"]), (state, "2026-07-01"))
                self.assertIn("S2", [x["id"] for x in row["changed_by"]])

    def test_a_report_is_never_overwritten(self):
        self.nothing_done()
        path = self.write("status.json", "kept")
        self.assertEqual(self.tool("status", "--report", path)[0], 2)
        self.assertEqual(path.read_text(encoding="utf-8"), "kept")


@unittest.skipUnless(
    os.environ.get("TLA2TOOLS") or os.environ.get("REQUIRE_TLC") == "1",
    "TLC is not installed (set TLA2TOOLS); this is not a pass",
)
class Model(unittest.TestCase):
    """TLC checks Rollout.tla. Each broken variant is made here, from one of the two configurations, and must fail."""

    def tlc(self, name, *change):
        if not os.environ.get("TLA2TOOLS"):
            self.fail("REQUIRE_TLC=1 needs TLA2TOOLS to name tla2tools.jar 1.7.4")
        jar = os.environ["TLA2TOOLS"]
        self.assertEqual(sha(jar), TLC_SHA256, f"{jar} is not tla2tools.jar 1.7.4")
        with tempfile.TemporaryDirectory() as work:
            shutil.copy(FORMAL / "Rollout.tla", work)
            config = (FORMAL / name).read_text(encoding="utf-8")
            if change:
                self.assertEqual(config.count(change[0]), 1)
                config = config.replace(*change)
            (Path(work) / "Rollout.cfg").write_text(config, encoding="utf-8", newline="\n")
            # TLC unpacks its modules into the temporary folder, so two runs at once need one each
            java = [os.environ.get("JAVA", "java"), f"-Djava.io.tmpdir={work}", "-XX:+UseParallelGC", "-cp", jar]
            r = subprocess.run(
                [*java, "tlc2.TLC", "-workers", "1", "-deadlock", "Rollout.tla"],
                capture_output=True,
                text=True,
                cwd=work,
                timeout=600, encoding="utf-8"
            )
        return r.returncode, r.stdout + r.stderr, re.findall(r"^State \d+: <?(\w+)", r.stdout, re.M)

    def test_the_consumer_uses_one_whole_approved_release_whatever_fails(self):
        code, out, _ = self.tlc("Rollout.cfg")
        self.assertEqual(code, 0, out)
        self.assertIn("No error has been found", out)

    def test_a_consumer_can_get_there_and_come_back(self):
        for name in ("NeverMoved", "NeverRestored"):
            with self.subTest(name):
                _, out, _ = self.tlc("Rollout.cfg", "INVARIANT UseIsWhole", f"INVARIANT {name}")
                self.assertIn(f"Invariant {name} is violated", out)

    def test_each_look_that_is_left_out_lets_something_wrong_through(self):
        for name, broken, step in (
            ("Binds", "Invariant CurrentWasWhole", "Switch"),
            ("ChecksLoad", "Action property SwitchesAreWhole", "Switch"),
            ("AsksCopies", "Invariant UseIsWhole", "Refresh"),
            ("LooksInside", "Invariant UseIsWhole", "Damage"),
            ("AsksHarm", "Invariant RestoredIsTrue", "Act"),
        ):
            with self.subTest(name):
                _, out, steps = self.tlc("Rollout.cfg", f"{name} = TRUE", f"{name} = FALSE")
                self.assertIn(f"{broken} is violated", out)
                self.assertIn(step, steps)

    def test_the_old_release_comes_back_only_when_everybody_does_their_part(self):
        code, out, _ = self.tlc("RolloutRecovery.cfg")
        self.assertEqual(code, 0, out)
        self.assertIn("No error has been found", out)
        for name in ("NoRepeat", "NoHolder", "NoOwner"):
            with self.subTest(name):
                _, out, steps = self.tlc("RolloutRecovery.cfg", "SPECIFICATION Recovers", f"SPECIFICATION {name}")
                self.assertIn("Temporal properties were violated", out)
                self.assertEqual(steps[-1], "Stuttering")


class Templates(unittest.TestCase):
    def test_the_example_of_the_consequences_is_sound(self):
        folder = TEMPLATES / "rollout"
        self.assertIn('ledger = "corrections.toml"', (folder / "consequences.toml").read_text(encoding="utf-8"))
        answer, learned, since = rollout.dated_answer(
            rollout.Inputs(folder), folder / "corrections.toml", "flour-invoice-needs-approval", "here"
        )
        self.assertEqual((answer["as_known"]["answer"], answer["now"]["answer"]), ("supported", "absent"))
        self.assertEqual(([x["id"] for x in learned], since), (["middle-band@2"], "2026-07-01"))


if __name__ == "__main__":
    unittest.main()
