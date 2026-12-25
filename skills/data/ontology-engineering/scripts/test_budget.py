"""Tests for budget.py: a spending ledger that two workers cannot overspend and a lost outcome cannot be retried past.

Run: uv run --no-project python -m unittest test_budget
The TLC model check runs when TLA2TOOLS names tla2tools.jar (and JAVA a java binary, default java); without them
it is skipped, which is not a pass. With REQUIRE_TLC=1, as CI sets it, a missing TLA2TOOLS fails the check instead.
"""
import copy
import hashlib
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import budget  # noqa: E402

SCRIPT = HERE / "budget.py"
FORMAL = HERE.parent / "formal"
# tla2tools.jar 1.7.4, the TLC pin in SOURCES.md. The model check runs only a jar with this digest.
TLC_SHA256 = "936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88"


def run(*args, cwd=None):
    """Run budget.py as a script; return (exit code, stdout + stderr)."""
    r = subprocess.run([sys.executable, str(SCRIPT), *map(str, args)], capture_output=True, text=True,
                       cwd=cwd, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}, timeout=120, encoding="utf-8")
    return r.returncode, r.stdout + r.stderr


class LedgerCase(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir)
        self.ledger = self.dir / "budget.json"

    def init(self, limit=300, localities=("local",), max_elapsed=3600, max_workers=2, max_attempts=2,
             start=None):
        args = ["init", "--owner", "steward", "--limit", limit, "--unit", "USD cents",
                "--max-elapsed", max_elapsed, "--max-workers", max_workers, "--max-attempts", max_attempts]
        for loc in localities:
            args += ["--locality", loc]
        if start is not None:
            args += ["--start", start]
        code, out = run(self.ledger, *args)
        self.assertEqual(code, 0, out)

    def reserve(self, key, amount, step=None, worker="w1", locality="local"):
        return run(self.ledger, "reserve", key, "--step", step or key, "--worker", worker,
                   "--locality", locality, "--amount", amount)

    def data(self):
        return json.loads(self.ledger.read_text(encoding="utf-8"))

    def states(self):
        return {e["key"]: e["state"] for e in self.data()["entries"]}


class Allowance(LedgerCase):
    def test_the_ledger_is_the_same_on_every_system(self):
        """The digest was taken on macOS. The same bytes can be read wherever they were written."""
        self.init(start=1000)
        for key, now in (("k1", 1001), ("k2", 1002)):
            done = budget.transact(str(self.ledger), {"op": "reserve", "key": key, "step": key, "worker": "w1", "locality": "local",
                                                      "amount": 20}, now)
            self.assertEqual(done["status"], "done")
        budget.transact(str(self.ledger), {"op": "settle", "key": "k1", "cost": 15, "meter": "meter-1"}, 1003)
        written = self.ledger.read_bytes()
        self.assertEqual(hashlib.sha256(written).hexdigest(), "0fdb0f3eae3b6ae547aee1313dadc1a6881d23b8660329c577312a92da1723bc", written.decode())

    def test_a_reservation_within_the_limit_is_held_and_one_beyond_it_is_refused(self):
        self.init(limit=300)
        code, out = self.reserve("k1", 200)
        self.assertEqual(code, 0, out)
        self.assertIn("RESERVED k1 200", out)
        code, out = self.reserve("k2", 200, worker="w2")
        self.assertEqual(code, 1, out)
        self.assertIn("REFUSED", out)
        self.assertIn("held 200 + committed 0 + 200 exceeds the limit 300", out)
        self.assertEqual(self.states(), {"k1": "reserved"})

    def test_settling_frees_what_was_not_spent_and_releasing_frees_it_all(self):
        self.init(limit=300)
        self.reserve("k1", 200)
        code, out = run(self.ledger, "settle", "k1", "--cost", 120, "--meter", "meter-1")
        self.assertEqual(code, 0, out)
        self.assertEqual(budget.totals(self.data()), (0, 120))
        self.assertEqual(self.reserve("k2", 180, worker="w2")[0], 0)
        self.assertEqual(self.reserve("k3", 1, worker="w1")[0], 1)
        self.assertEqual(run(self.ledger, "release", "k2")[0], 0)
        self.assertEqual(budget.totals(self.data()), (0, 120))
        self.assertEqual(self.reserve("k3", 180)[0], 0)

    def test_a_cost_above_its_reservation_is_refused_and_the_reservation_stays_held(self):
        self.init(limit=300)
        self.reserve("k1", 100)
        code, out = run(self.ledger, "settle", "k1", "--cost", 101, "--meter", "meter-1")
        self.assertEqual(code, 1, out)
        self.assertIn("more than was reserved", out)
        self.assertEqual(self.states(), {"k1": "reserved"})
        self.assertEqual(budget.totals(self.data()), (100, 0))

    def test_the_admission_rule(self):
        self.assertTrue(budget.admit(300, 100, 100, 100))
        self.assertFalse(budget.admit(300, 100, 100, 101))
        self.assertFalse(budget.admit(300, 0, 0, 0))
        self.assertFalse(budget.admit(300, 0, 0, -1))


class Race(LedgerCase):
    def test_two_workers_racing_for_the_last_allowance_never_both_win(self):
        child = (
            "import os, sys, time, subprocess\n"
            "go = sys.argv[1]\n"
            "while not os.path.exists(go): time.sleep(0.0005)\n"
            "r = subprocess.run([sys.executable, *sys.argv[2:]], capture_output=True, text=True)\n"
            "print(r.returncode)\n")
        for round_ in range(12):
            with self.subTest(round=round_):
                if self.ledger.exists():
                    self.ledger.unlink()
                self.init(limit=300)
                self.assertEqual(self.reserve("seed", 100)[0], 0)
                go = self.dir / f"go-{round_}"
                procs = [subprocess.Popen(
                    [sys.executable, "-c", child, str(go), str(SCRIPT), str(self.ledger), "reserve", f"r{w}",
                     "--step", f"s{w}", "--worker", f"w{w}", "--locality", "local", "--amount", "200"],
                    stdout=subprocess.PIPE, text=True, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}, encoding="utf-8")
                    for w in (1, 2)]
                time.sleep(0.2)
                go.touch()
                codes = sorted(int(p.communicate(timeout=60)[0].strip()) for p in procs)
                self.assertEqual(codes, [0, 1])
                held, committed = budget.totals(self.data())
                self.assertEqual((held, committed), (300, 0))
                self.assertEqual(len(self.data()["entries"]), 2)

    def test_the_lock_file_is_closed_when_the_system_refuses_the_lock_or_its_end(self):
        self.init(limit=300)
        for step in ("lock", "unlock"):
            with self.subTest(step):
                held = budget.Locked(self.ledger)
                with mock.patch.object(budget.portable, step, side_effect=OSError("no")), self.assertRaises(OSError):
                    with held:
                        pass
                with self.assertRaises(OSError):
                    os.fstat(held.fd)

    def test_a_link_to_the_folder_that_moves_meanwhile_does_not_split_the_lock_from_the_ledger(self):
        """A worker who has the lock of one folder must not write the ledger of another one."""
        for name in ("one", "two"):
            (self.dir / name).mkdir()
            self.ledger = self.dir / name / "ledger.json"
            self.init(limit=300)
        live = self.dir / "live"
        try:
            live.symlink_to(self.dir / "one", target_is_directory=True)
        except OSError as exc:
            self.skipTest(f"this account cannot make a symbolic link: {exc}")
        lock = budget.portable.lock

        def moved(fd, *more):
            live.unlink()
            live.symlink_to(self.dir / "two", target_is_directory=True)
            return lock(fd, *more)
        with mock.patch.object(budget.portable, "lock", moved):
            done = budget.transact(str(live / "ledger.json"), {"op": "reserve", "key": "k", "step": "s", "worker": "w",
                                                               "locality": "local", "amount": 100})
        self.assertEqual(done["status"], "done")
        self.assertEqual([len(budget.load(str(self.dir / n / "ledger.json"))["entries"]) for n in ("one", "two")], [1, 0])

    def test_a_worker_waits_for_the_lock_and_decides_on_what_the_holder_wrote(self):
        self.init(limit=300)
        with budget.Locked(self.ledger):
            worker = subprocess.Popen([sys.executable, str(SCRIPT), str(self.ledger), "reserve", "r2", "--step", "s2",
                                       "--worker", "w2", "--locality", "local", "--amount", "200"],
                                      stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                      env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}, encoding="utf-8")
            time.sleep(1.0)
            self.assertIsNone(worker.poll(), "the worker did not wait for the lock")
            ledger = budget.load(self.ledger)
            after, outcome = budget.apply(ledger, {"op": "reserve", "key": "r1", "step": "s1", "worker": "w1",
                                                   "locality": "local", "amount": 200}, int(time.time()))
            self.assertEqual(outcome["status"], "done")
            budget.store(self.ledger, after)
        out = worker.communicate(timeout=60)[0]
        self.assertEqual(worker.returncode, 1, out)
        self.assertIn("held 200 + committed 0 + 200 exceeds the limit 300", out)
        self.assertEqual(self.states(), {"r1": "reserved"})

    def test_the_failing_interleaving_from_the_model_overspends_without_the_lock(self):
        # TLC's counterexample for the non-atomic variant: both workers read the ledger, then both write.
        # Replayed with budget's own read, decide and write steps and no lock, both reservations are granted
        # although together they exceed the limit, and the second write loses the first.
        self.init(limit=300)
        now = int(time.time())
        ops = [{"op": "reserve", "key": f"r{w}", "step": f"s{w}", "worker": f"w{w}", "locality": "local",
                "amount": 200} for w in (1, 2)]
        seen1 = budget.load(self.ledger)                       # ReadBudget(w1)
        seen2 = budget.load(self.ledger)                       # ReadBudget(w2)
        after1, result1 = budget.apply(seen1, ops[0], now)     # WriteReserve(w1)
        budget.store(self.ledger, after1)
        after2, result2 = budget.apply(seen2, ops[1], now)     # WriteReserve(w2)
        budget.store(self.ledger, after2)
        self.assertEqual((result1["status"], result2["status"]), ("done", "done"))
        self.assertGreater(ops[0]["amount"] + ops[1]["amount"], self.data()["limit"])
        self.assertEqual(sorted(self.states()), ["r2"])
        # The same order through transact, which reads, decides and writes under one lock: the second is refused.
        self.ledger.unlink()
        self.init(limit=300)
        self.assertEqual(budget.transact(self.ledger, ops[0])["status"], "done")
        self.assertEqual(budget.transact(self.ledger, ops[1])["status"], "refused")
        self.assertEqual(self.states(), {"r1": "reserved"})


class UnknownOutcome(LedgerCase):
    def test_a_timeout_holds_the_reservation_and_blocks_any_retry_until_the_meter_settles_it(self):
        self.init(limit=300, max_attempts=2)
        self.reserve("a1", 100, step="extract")
        code, out = run(self.ledger, "timeout", "a1")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.states(), {"a1": "unknown"})
        self.assertEqual(budget.totals(self.data()), (100, 0))
        code, out = self.reserve("a2", 100, step="extract")
        self.assertEqual(code, 1, out)
        self.assertIn("outcome of a1 is unknown", out)
        code, out = run(self.ledger, "release", "a1")
        self.assertEqual(code, 1, out)
        self.assertIn("settle it from the meter", out)
        code, out = run(self.ledger, "settle", "a1", "--cost", 0, "--meter", "meter-7")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.reserve("a2", 100, step="extract")[0], 0)

    def test_a_step_takes_one_attempt_at_a_time_and_no_more_than_its_limit(self):
        self.init(limit=1000, max_attempts=2)
        self.reserve("a1", 100, step="extract")
        code, out = self.reserve("a2", 100, step="extract")
        self.assertEqual(code, 1, out)
        self.assertIn("a1 is still open", out)
        run(self.ledger, "settle", "a1", "--cost", 50, "--meter", "m1")
        self.assertEqual(self.reserve("a2", 100, step="extract")[0], 0)
        run(self.ledger, "settle", "a2", "--cost", 50, "--meter", "m2")
        code, out = self.reserve("a3", 100, step="extract")
        self.assertEqual(code, 1, out)
        self.assertIn("2 attempts", out)

    def test_a_released_reservation_is_not_an_attempt(self):
        self.init(limit=1000, max_attempts=1)
        self.reserve("a1", 100, step="extract")
        run(self.ledger, "release", "a1")
        self.assertEqual(self.reserve("a2", 100, step="extract")[0], 0)

    def test_settling_needs_a_meter_record(self):
        self.init()
        self.reserve("a1", 100)
        code, out = run(self.ledger, "settle", "a1", "--cost", 10)
        self.assertEqual(code, 2, out)

    def test_a_worker_that_restarts_reads_its_open_reservation_and_settles_it(self):
        self.init()
        self.reserve("a1", 100, worker="w1")
        code, out = run(self.ledger, "status")      # a fresh process: nothing is held in memory
        self.assertEqual(code, 0, out)
        self.assertIn("OPEN a1 reserved 100 by w1 for a1", out)
        self.assertEqual(run(self.ledger, "settle", "a1", "--cost", 40, "--meter", "m1")[0], 0)


class DuplicateDelivery(LedgerCase):
    def test_a_repeated_reservation_changes_nothing_and_a_changed_one_is_refused(self):
        self.init()
        self.reserve("k1", 100)
        before = self.ledger.read_bytes()
        code, out = self.reserve("k1", 100)
        self.assertEqual(code, 0, out)
        self.assertIn("DUPLICATE k1", out)
        self.assertEqual(self.ledger.read_bytes(), before)
        code, out = self.reserve("k1", 150)
        self.assertEqual(code, 1, out)
        self.assertIn("already used", out)

    def test_a_late_repeat_never_reopens_a_settled_or_released_reservation(self):
        self.init()
        self.reserve("k1", 100)
        run(self.ledger, "settle", "k1", "--cost", 60, "--meter", "m1")
        before = self.ledger.read_bytes()
        self.assertEqual(self.reserve("k1", 100)[0], 0)
        code, out = run(self.ledger, "timeout", "k1")
        self.assertEqual(code, 0, out)
        self.assertIn("DUPLICATE k1 is already settled at 60", out)
        self.assertEqual(self.ledger.read_bytes(), before)
        self.assertEqual(self.states(), {"k1": "settled"})
        self.reserve("k2", 100)
        run(self.ledger, "release", "k2")
        before = self.ledger.read_bytes()
        code, out = run(self.ledger, "timeout", "k2")
        self.assertEqual(code, 1, out)
        self.assertIn("was released as never started", out)
        self.assertEqual(self.ledger.read_bytes(), before)

    def test_a_repeated_settlement_changes_nothing_and_a_different_one_is_refused(self):
        self.init()
        self.reserve("k1", 100)
        run(self.ledger, "settle", "k1", "--cost", 60, "--meter", "m1")
        code, out = run(self.ledger, "settle", "k1", "--cost", 60, "--meter", "m1")
        self.assertEqual(code, 0, out)
        self.assertIn("DUPLICATE k1", out)
        code, out = run(self.ledger, "settle", "k1", "--cost", 70, "--meter", "m2")
        self.assertEqual(code, 1, out)
        self.assertIn("already settled", out)


class Limits(LedgerCase):
    def test_a_locality_outside_the_ledger_is_refused(self):
        self.init(localities=("local",))
        code, out = self.reserve("k1", 100, locality="hosted")
        self.assertEqual(code, 1, out)
        self.assertIn("locality hosted is not allowed", out)

    def test_work_past_the_elapsed_limit_is_refused(self):
        self.init(max_elapsed=3600, start=int(time.time()) - 7200)
        code, out = self.reserve("k1", 100)
        self.assertEqual(code, 1, out)
        self.assertIn("elapsed limit", out)

    def test_a_worker_beyond_the_delegation_limit_waits_for_an_open_one_to_close(self):
        self.init(max_workers=1)
        self.reserve("k1", 100, worker="w1")
        code, out = self.reserve("k2", 100, worker="w2")
        self.assertEqual(code, 1, out)
        self.assertIn("1 worker", out)
        self.assertEqual(self.reserve("k3", 50, worker="w1")[0], 0)
        run(self.ledger, "settle", "k1", "--cost", 10, "--meter", "m1")
        run(self.ledger, "release", "k3")
        self.assertEqual(self.reserve("k2", 100, worker="w2")[0], 0)

    def test_status_shows_the_limits_and_what_is_held(self):
        self.init(limit=300, max_elapsed=3600, max_workers=2)
        self.reserve("k1", 100, worker="w1")
        self.reserve("k2", 50, worker="w2")
        run(self.ledger, "timeout", "k2")
        code, out = run(self.ledger, "status")
        self.assertEqual(code, 0, out)
        for line in ("LIMIT 300 USD cents, owner steward", "HELD 150", "COMMITTED 0", "AVAILABLE 150",
                     "LOCALITY local", "WORKERS 2 of 2", "UNKNOWN k2 50 by w2 for k2: settle it from the meter"):
            self.assertIn(line, out)
        self.assertRegex(out, r"ELAPSED \d+ of 3600 seconds")


class InvalidInput(LedgerCase):
    def test_a_ledger_over_4_mib_is_refused_and_one_at_the_limit_is_read(self):
        self.init()
        text = self.ledger.read_text(encoding="utf-8")
        padded = text.rstrip() + " " * (budget.INPUT_LIMIT - len(text.rstrip().encode()))
        self.ledger.write_text(padded, encoding="utf-8", newline="\n")
        self.assertEqual(budget.load(self.ledger)["limit"], 300)
        self.ledger.write_text(padded + " ", encoding="utf-8", newline="\n")
        with self.assertRaisesRegex(budget.Invalid, "larger than 4 MiB"):
            budget.load(self.ledger)

    def test_init_never_replaces_a_ledger(self):
        self.init()
        code, out = run(self.ledger, "init", "--owner", "x", "--limit", 1, "--unit", "u", "--locality", "local",
                        "--max-elapsed", 1, "--max-workers", 1, "--max-attempts", 1)
        self.assertEqual(code, 2, out)
        self.assertIn("already exists", out)

    @unittest.skipUnless(hasattr(os, "fork"), "needs a second process from here")
    def test_a_crash_while_creating_the_ledger_leaves_none_and_init_can_run_again(self):
        values = {"owner": "o", "unit": "u", "limit": 10, "started_at": 0, "max_elapsed_seconds": 10,
                  "localities": ["local"], "max_workers": 1, "max_attempts": 1}
        pid = os.fork()
        if pid == 0:
            try:
                def crash(fd, data):
                    os.write(fd, data[:10])
                    os._exit(99)
                budget.write_all = crash
                budget.init(str(self.ledger), values)
            finally:
                os._exit(98)
        _, status = os.waitpid(pid, 0)
        self.assertEqual(os.waitstatus_to_exitcode(status), 99)
        self.assertFalse(self.ledger.exists())
        self.assertTrue(list(self.ledger.parent.glob(f".{self.ledger.name}.*.tmp")), "no partial file was left")
        budget.init(str(self.ledger), values)
        self.assertEqual(budget.load(self.ledger)["limit"], 10)

    def test_a_reservation_leaves_room_to_settle_every_open_one_within_the_size_limit(self):
        self.init(limit=10 ** 9, max_workers=1000)
        refused = None
        with mock.patch.object(budget, "INPUT_LIMIT", 12000):
            for i in range(100):
                op = {"op": "reserve", "key": f"k{i}", "step": f"s{i}", "worker": f"w{i}", "locality": "local",
                      "amount": 1}
                outcome = budget.transact(str(self.ledger), op)
                if outcome["status"] == "refused":
                    refused = outcome["message"]
                    break
            self.assertIn("too large for another reservation", refused)
            meter = "\U0001d11e" * 256  # the longest meter record, four bytes a character
            for key in self.states():
                outcome = budget.transact(str(self.ledger), {"op": "settle", "key": key,
                                                              "cost": 1,
                                                              "meter": meter})
                self.assertEqual(outcome["status"], "done", outcome)
            self.assertLessEqual(len(self.ledger.read_bytes()), 12000)
            self.assertEqual(set(budget.load(self.ledger)["entries"][0]), set(budget.ENTRY_FIELDS))

    def test_a_compact_ledger_written_elsewhere_stays_readable_after_a_settlement(self):
        self.init(limit=1, max_attempts=1)
        ledger = self.data()
        filler = {"step": "s", "worker": "w", "locality": "local", "amount": 1, "state": "released", "cost": None,
                  "meter": None}
        ledger["entries"] = [{**filler, "key": f"k{i}"} for i in range(400)]
        ledger["entries"].append({**filler, "key": "open", "state": "reserved"})
        text = json.dumps(ledger, separators=(",", ":"))
        edge = len(text.encode()) + 1 + budget.SETTLE_ROOM  # the room rule, with the newline encode adds
        with mock.patch.object(budget, "INPUT_LIMIT", edge):
            self.ledger.write_text(text, encoding="utf-8", newline="\n")
            budget.load(self.ledger)
            meter = "\U0001d11e" * 256
            outcome = budget.transact(str(self.ledger), {"op": "settle", "key": "open", "cost": 1, "meter": meter})
            self.assertEqual(outcome["status"], "done", outcome)
            self.assertEqual(budget.load(self.ledger)["entries"][-1]["state"], "settled")
            self.assertLessEqual(len(self.ledger.read_bytes()), edge)

    def test_a_ledger_without_room_to_settle_its_open_reservations_is_refused(self):
        self.init(limit=10)
        self.reserve("k1", 1)
        size = len(self.ledger.read_bytes())
        with mock.patch.object(budget, "INPUT_LIMIT", size + budget.SETTLE_ROOM - 1):
            with self.assertRaisesRegex(budget.Invalid, "too little room"):
                budget.load(self.ledger)
        with mock.patch.object(budget, "INPUT_LIMIT", size + budget.SETTLE_ROOM):
            budget.load(self.ledger)

    def test_a_folder_that_cannot_be_read_still_takes_a_reservation_and_reports_it(self):
        self.init()
        folder = self.ledger.parent
        folder.chmod(0o300)
        self.addCleanup(folder.chmod, 0o700)
        code, out = self.reserve("k1", 5)
        folder.chmod(0o700)
        self.assertEqual(code, 0, out)
        self.assertEqual(self.states(), {"k1": "reserved"})

    def test_malformed_ledgers_are_refused_and_left_alone(self):
        self.init()
        self.reserve("k1", 100)
        good = self.data()
        cases = {
            "not JSON": "{",
            "wrong version": {**good, "ledger": "ontology-budget/9"},
            "a negative limit": {**good, "limit": -1},
            "a boolean amount": {**good, "entries": [{**good["entries"][0], "amount": True}]},
            "an unknown state": {**good, "entries": [{**good["entries"][0], "state": "maybe"}]},
            "a key used twice": {**good, "entries": good["entries"] * 2},
            "more held than the limit": {**good, "limit": 50},
            "an unknown field": {**good, "extra": 1},
            "a non-integer number": {**good, "limit": 300.5},
            "an integer above the cap": {**good, "limit": budget.INTEGER_LIMIT + 1},
            "an entry outside the allowed localities": {**good, "entries": [{**good["entries"][0],
                                                                              "locality": "hosted"}]},
            "two open attempts at one step": {**good, "entries": [good["entries"][0],
                                                                   {**good["entries"][0], "key": "k9"}]},
            "more attempts than allowed": {**good, "max_attempts": 1, "entries": [
                {**good["entries"][0], "state": "settled", "cost": 1, "meter": "m"},
                {**good["entries"][0], "key": "k9", "state": "settled", "cost": 1, "meter": "m"}]},
            "more open workers than allowed": {**good, "max_workers": 1, "entries": [
                good["entries"][0], {**good["entries"][0], "key": "k9", "step": "s9", "worker": "w9"}]},
            "an attempt after an unknown one": {**good, "entries": [
                {**good["entries"][0], "state": "unknown"},
                {**good["entries"][0], "key": "k9", "state": "settled", "cost": 1, "meter": "m"}]},
            "a field given twice": json.dumps(good)[:-1] + ', "entries": []}',
            "an unpaired surrogate": json.dumps({**good, "owner": "\ud800"}),
        }
        for name, value in cases.items():
            with self.subTest(name):
                text = value if isinstance(value, str) else json.dumps(value)
                self.ledger.write_text(text, encoding="utf-8", newline="\n")
                code, out = self.reserve("k2", 1, worker="w2")
                self.assertEqual(code, 2, out)
                self.assertIn("ERROR", out)
                self.assertEqual(self.ledger.read_text(encoding="utf-8"), text)

    def test_a_ledger_reached_through_a_symbolic_link_is_refused(self):
        self.init()
        link = self.dir / "link.json"
        link.symlink_to(self.ledger)
        code, out = run(link, "status")
        self.assertEqual(code, 2, out)

    def test_bad_arguments_are_refused(self):
        self.init()
        for args in (("reserve", "k1", "--step", "s", "--worker", "w", "--locality", "local", "--amount", 0),
                     ("reserve", "k\n1", "--step", "s", "--worker", "w", "--locality", "local", "--amount", 5),
                     ("settle", "k1", "--cost", -1, "--meter", "m")):
            with self.subTest(args):
                code, out = run(self.ledger, *args)
                self.assertEqual(code, 2, out)


class Conduct(LedgerCase):
    def test_the_ledger_opens_no_network_connection(self):
        self.init()
        with mock.patch.object(socket, "socket", side_effect=AssertionError("network")):
            self.assertEqual(budget.transact(self.ledger, {"op": "reserve", "key": "k1", "step": "s",
                                                           "worker": "w1", "locality": "local",
                                                           "amount": 10})["status"], "done")

    def test_only_the_ledger_and_its_lock_are_written(self):
        self.init()
        self.reserve("k1", 10)
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), ["budget.json", "budget.json.lock"])


@unittest.skipUnless(os.environ.get("TLA2TOOLS") or os.environ.get("REQUIRE_TLC") == "1",
                     "TLC is not installed (set TLA2TOOLS); this is not a pass")
class Model(unittest.TestCase):
    """TLC checks Budget.tla: with an atomic reservation every invariant holds; without it, two workers overspend."""

    def tlc(self, config):
        if not os.environ.get("TLA2TOOLS"):
            self.fail("REQUIRE_TLC=1 needs TLA2TOOLS to name tla2tools.jar 1.7.4")
        work = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, work)
        jar = os.environ["TLA2TOOLS"]
        self.assertEqual(hashlib.sha256(Path(jar).read_bytes()).hexdigest(), TLC_SHA256,
                         f"{jar} is not tla2tools.jar 1.7.4")
        shutil.copy(FORMAL / "Budget.tla", work)
        shutil.copy(FORMAL / config, work)
        java = [os.environ.get("JAVA", "java"), f"-Djava.io.tmpdir={work}", "-XX:+UseParallelGC", "-cp", jar]
        r = subprocess.run([*java, "tlc2.TLC", "-config", config, "-workers", "1", "-deadlock", "Budget.tla"],
                           capture_output=True, text=True, cwd=work, timeout=600, encoding="utf-8")
        return r.returncode, r.stdout + r.stderr

    def test_the_atomic_model_keeps_every_invariant(self):
        code, out = self.tlc("Budget.cfg")
        self.assertEqual(code, 0, out)
        self.assertIn("No error has been found", out)

    def test_the_model_without_an_atomic_reservation_overspends(self):
        code, out = self.tlc("BudgetBroken.cfg")
        self.assertNotEqual(code, 0, out)
        self.assertIn("Invariant WithinLimit is violated", out)
        steps = re.findall(r"^State \d+: <(\w+)", out, re.M)
        self.assertEqual(steps, ["Initial", "ReadBudget", "ReadBudget", "WriteReserve", "WriteReserve"])


class TlcPin(unittest.TestCase):
    def test_the_model_check_and_the_source_record_pin_the_same_jar(self):
        rows = [line for line in (HERE.parent / "SOURCES.md").read_text(encoding="utf-8").splitlines()
                if line.startswith("| TLC,")]
        self.assertEqual(len(rows), 1, "SOURCES.md needs exactly one TLC row")
        self.assertEqual(re.findall(r"sha256 `([0-9a-f]{64})`", rows[0]), [TLC_SHA256])


# The arithmetic the rules rely on, checked by CrossHair from scripts/check.sh over every integer.

def reservation_arithmetic(limit: int, held: int, committed: int, amount: int) -> bool:
    """A reservation the admission rule accepts keeps a ledger within its limit, and holds a positive amount.

    pre: 0 <= held and 0 <= committed and held + committed <= limit
    post: not __return__ or (amount > 0 and held + amount + committed <= limit)
    """
    return budget.admit(limit, held, committed, amount)


def settlement_arithmetic(limit: int, held: int, committed: int, amount: int, cost: int) -> bool:
    """Settling a held reservation at a cost the rule accepts never raises held + committed.

    pre: 0 < amount <= held and 0 <= committed and held + committed <= limit
    post: not __return__ or ((held - amount) + (committed + cost) <= held + committed <= limit and cost >= 0)
    """
    return budget.settles(amount, cost)


def small_entries(key):
    """Every entry with amount 1 to 3 in every state, with every cost a settled entry may have."""
    for state in budget.STATES:
        for amount in (1, 2, 3):
            for cost in (range(amount + 1) if state == "settled" else (None,)):
                yield {"key": key, "step": "s" if key != "c" else "t", "worker": key, "locality": "local",
                       "amount": amount, "state": state, "cost": cost,
                       "meter": "m" if state == "settled" else None}


def small_ledgers():
    """Every valid ledger with up to two entries (two attempts at one step) and a limit of 0 to 6."""
    shapes = [[]] + [[a] for a in small_entries("a")] + [[a, b] for a in small_entries("a")
                                                         for b in small_entries("b")]
    for entries in shapes:
        for limit in range(7):
            ledger = {"ledger": budget.LEDGER_VERSION, "owner": "o", "unit": "u", "limit": limit, "started_at": 0,
                      "max_elapsed_seconds": 10, "localities": ["local"], "max_workers": 3, "max_attempts": 3,
                      "entries": entries}
            try:
                yield budget.check(copy.deepcopy(ledger))
            except budget.Invalid:
                pass


def small_operations():
    for key, step in (("a", "s"), ("b", "s"), ("c", "s"), ("d", "t")):
        for amount in range(-1, 5):
            yield {"op": "reserve", "key": key, "step": step, "worker": key, "locality": "local", "amount": amount}
    for key in ("a", "b", "z"):
        for cost in range(-1, 5):
            yield {"op": "settle", "key": key, "cost": cost, "meter": "m2"}
        yield {"op": "timeout", "key": key}
        yield {"op": "release", "key": key}


class Enumeration(unittest.TestCase):
    def test_every_operation_on_every_small_ledger_keeps_the_limit_and_one_attempt_at_a_time(self):
        cases = 0
        for ledger in small_ledgers():
            for op in small_operations():
                if op["op"] == "reserve" and op["amount"] < 1:
                    continue  # main refuses a non-positive amount before apply sees it
                before = copy.deepcopy(ledger)
                after, outcome = budget.apply(ledger, op, 0)
                cases += 1
                self.assertEqual(ledger, before)
                if outcome["status"] != "done":
                    self.assertEqual(after, before, (ledger, op))
                    continue
                budget.check(after)
                held, committed = budget.totals(after)
                self.assertLessEqual(held + committed, after["limit"], (ledger, op))
                for step in ("s", "t"):
                    live = [e for e in after["entries"] if e["step"] == step and e["state"] in budget.OPEN]
                    self.assertLessEqual(len(live), 1, (ledger, op))
        self.assertEqual(cases, 47160)


class Contracts(unittest.TestCase):
    def test_the_contracts_hold_on_sample_values(self):
        for args in ((10, 3, 3, 4), (10, 3, 3, 5), (0, 0, 0, 0), (5, 0, 0, -1)):
            self.assertTrue(reservation_arithmetic(*args) == budget.admit(*args))
        for args in ((10, 5, 0, 5, 5), (10, 5, 0, 5, 6), (10, 5, 0, 5, -1)):
            self.assertTrue(settlement_arithmetic(*args) == budget.settles(args[3], args[4]))


if __name__ == "__main__":
    unittest.main()
