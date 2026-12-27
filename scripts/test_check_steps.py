#!/usr/bin/env python3
"""Tests for how scripts/check.sh runs its steps: side by side, one after another, and in shards.

The first class reads the real list of steps. The others run a copy of check.sh whose steps are replaced by small
ones, so what they exercise is the script's own code for running steps and for reporting them."""
import os
import re
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest

SCRIPTS = Path(__file__).resolve().parent
CHECK = SCRIPTS / "check.sh"
FIRST_STEP = 'step "knowledge-ingest CLI" <<\'SH\'\n'
AFTER_STEPS = "# The steps of this run:"


def clean_env(**more):
    # Leave Git's hook variables, CHECK_JOBS and shell startup files behind, as test_pre_push_hook.py does.
    return {"PATH": os.environ["PATH"], "PYTHONDONTWRITEBYTECODE": "1", **more}


def default_sigint():
    # Give the run under test the default for SIGINT, however these tests were started. A script ignores
    # SIGINT in what it starts with `&`, an ignored signal is inherited, and bash cannot give it its default
    # back. Without this, the whole check failed when it was started in the background.
    signal.signal(signal.SIGINT, signal.SIG_DFL)


def listed(*args):
    p = subprocess.run(["bash", str(CHECK), "--list", *args], capture_output=True, encoding="utf-8",
                       env=clean_env(), cwd=SCRIPTS.parent)
    assert p.returncode == 0, p
    return [line.split(None, 1) for line in p.stdout.splitlines()]


class RealSteps(unittest.TestCase):
    def test_the_shards_of_every_count_run_each_step_exactly_once(self):
        whole = listed()
        self.assertGreater(len(whole), 30)
        self.assertEqual([number for number, _ in whole], [str(n) for n in range(1, len(whole) + 1)])
        for count in range(1, 13):
            with self.subTest(shards=count):
                parts = [listed("--shard", f"{k}/{count}") for k in range(1, count + 1)]
                together = sorted((step for part in parts for step in part), key=lambda step: int(step[0]))
                self.assertEqual(together, whole)
                self.assertTrue(all(parts), "every shard has a step")

    def test_more_shards_than_steps_leave_no_shard_that_passes_with_nothing(self):
        steps = len(listed())
        for which in (f"{steps + 1}/{steps + 1}", f"{steps + 1}/100", "100/100"):
            for more in ([], ["--list"]):
                with self.subTest(shard=which, more=more):
                    p = subprocess.run(["bash", str(CHECK), "--shard", which, *more], capture_output=True,
                                       encoding="utf-8", env=clean_env(), cwd=SCRIPTS.parent)
                    self.assertEqual(p.returncode, 2, p)
                    self.assertEqual(p.stdout, "")
                    self.assertIn(f"has no step to run: there are {steps} steps.", p.stderr)

    def test_the_slowest_steps_go_to_different_shards(self):
        """The two CrossHair parts and the two slowest other steps of the seconds in check.sh. Two of them on one
        machine would set its time."""
        slowest = {"CrossHair contracts, part 1 of 2", "CrossHair contracts, part 2 of 2",
                   "check guard and way-of-working scripts", "ontology-discovery skill scripts #7"}
        for count in (4, 6):
            with self.subTest(shards=count):
                homes = [k for k in range(1, count + 1)
                         for _, name in listed("--shard", f"{k}/{count}") if name in slowest]
                self.assertEqual(len(homes), 4)
                self.assertEqual(len(set(homes)), 4, homes)

    def test_a_shard_or_a_number_of_jobs_that_makes_no_sense_is_refused(self):
        for args in (["--shard", "0/3"], ["--shard", "4/3"], ["--shard", "1"], ["--shard", "a/b"], ["--shard", "1/0"],
                     ["--shard", "-1/3"], ["--shard", "1/3/5"], ["--shard", "01/3"], ["--shard", "1/03"],
                     ["--shard", "08/10"], ["--shard", "010/10"], ["--shard"], ["--jobs", "0"], ["--jobs", "two"],
                     ["--jobs", "00"], ["--jobs", "08"], ["--jobs", "010"],
                     ["--jobs"], ["--everything"]):
            with self.subTest(args=args):
                p = subprocess.run(["bash", str(CHECK), *args], capture_output=True, encoding="utf-8",
                                   env=clean_env(), cwd=SCRIPTS.parent)
                self.assertEqual(p.returncode, 2, p)
                self.assertEqual(p.stdout, "")

    def test_every_step_that_runs_crosshair_is_a_step_alone(self):
        """CrossHair gives a condition 10 seconds by the clock, so its steps must not share a small machine."""
        text = CHECK.read_text(encoding="utf-8")
        blocks = re.findall(r"^(step|step_alone|step_per_line) [^\n]*<<'SH'\n(.*?)^SH$", text, re.S | re.M)
        self.assertGreater(len(blocks), 10)
        proving = [kind for kind, body in blocks if re.search(r"crosshair|check_contracts\.py", body)]
        self.assertEqual(proving, ["step_alone", "step_alone", "step_alone"])

    def test_a_number_of_cores_that_makes_no_sense_is_refused(self):
        for cores in ("0", "many", "-2", "00", "08", "010"):
            with self.subTest(cores=cores):
                p = subprocess.run(["bash", str(CHECK), "--list"], capture_output=True, encoding="utf-8",
                                   env=clean_env(CHECK_CORES=cores), cwd=SCRIPTS.parent)
                self.assertEqual(p.returncode, 2, p)
                self.assertEqual(p.stdout, "")

    def test_the_commands_for_windows_stay_one_line_each_at_the_left_margin(self):
        """check_windows.sh takes its commands from check.sh with this pattern; each must be a whole command."""
        text = (SCRIPTS / "check_windows.sh").read_text(encoding="utf-8")
        self.assertIn(r"'^\(cd skills/(data|engineering/rex-agent-coordinator)/[^ ]+ && .*-m unittest |^uv run .* scripts/test_(lpg_|printed_|hook_chain)'", text)
        commands = [line for line in CHECK.read_text(encoding="utf-8").splitlines()
                    if line.startswith(("(cd skills/data/", "(cd skills/engineering/rex-agent-coordinator/")) and "-m unittest " in line]
        self.assertGreater(len(commands), 20)
        self.assertEqual(sum("rex-agent-coordinator" in command for command in commands), 1)
        for command in commands:
            with self.subTest(command=command):
                self.assertTrue(command.endswith(")"), "the command continues on another line")
                self.assertEqual(command.count("("), command.count(")"))

    def test_the_windows_check_takes_the_test_of_the_git_hooks_once(self):
        """The pattern of check_windows.sh, used on check.sh as it is. An indented line would leave the test out."""
        text = (SCRIPTS / "check_windows.sh").read_text(encoding="utf-8")
        pattern = re.search(r"commands=\$\(grep -E '([^']+)' scripts/check\.sh", text)[1]
        taken = [line for line in CHECK.read_text(encoding="utf-8").splitlines() if re.search(pattern, line)]
        self.assertEqual([line for line in taken if "scripts/test_hook_chain.py" in line],
                         ["uv run --no-project python3 scripts/test_hook_chain.py -q"])


class Runs(unittest.TestCase):
    """check.sh with small steps in place of its own. Each step writes outside the checkout, into $OUT."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name).resolve()
        self.root = base / "test checkout"
        self.out = base / "out"
        self.out.mkdir()
        (self.root / "scripts").mkdir(parents=True)
        shutil.copy2(SCRIPTS / "tree-state.py", self.root / "scripts" / "tree-state.py")
        subprocess.run(["git", "init", "-q", str(self.root)], check=True, env=clean_env())

    def check(self, steps, *args, **env):
        text = CHECK.read_text(encoding="utf-8")
        start, end = text.index(FIRST_STEP), text.index(AFTER_STEPS)
        self.assertLess(start, end)
        path = self.root / "scripts" / "check.sh"
        path.write_text(text[:start] + steps + text[end:], encoding="utf-8")
        # The run has a line waiting on standard input, which no step may read.
        return subprocess.run(["bash", "scripts/check.sh", *args], cwd=self.root, capture_output=True,
                              input="a line that is not for the steps\n", preexec_fn=default_sigint,
                              encoding="utf-8", env=clean_env(OUT=str(self.out), **env), timeout=120)

    def ran(self):
        return sorted(p.name for p in self.out.iterdir())

    SIX = "".join(f"step 's{n}' <<'SH'\necho out-{n}\ntouch \"$OUT/{n}\"\nSH\n" for n in range(1, 7))

    def test_every_step_runs_and_the_run_passes(self):
        for jobs in ("1", "2", "4", "16"):
            with self.subTest(jobs=jobs):
                for p in self.out.iterdir():
                    p.unlink()
                p = self.check(self.SIX, "--jobs", jobs)
                self.assertEqual(p.returncode, 0, p)
                self.assertEqual(self.ran(), ["1", "2", "3", "4", "5", "6"])
                self.assertEqual(p.stdout.splitlines()[-1], "All checks passed.")
                for n in range(1, 7):
                    self.assertIn(f"== s{n} ==\nout-{n}\n", p.stdout)
                self.assertEqual(p.stderr, "")

    def test_the_default_number_of_jobs_and_CHECK_JOBS_both_run_every_step(self):
        self.assertEqual(self.check(self.SIX).returncode, 0)
        self.assertEqual(self.ran(), ["1", "2", "3", "4", "5", "6"])
        p = self.check(self.SIX, CHECK_JOBS="3")
        self.assertEqual(p.returncode, 0, p)
        self.assertIn("with up to 3 at a time", p.stdout)
        p = self.check(self.SIX, "--jobs", "2", CHECK_JOBS="3")
        self.assertIn("with up to 2 at a time", p.stdout)

    def test_steps_run_at_the_same_time(self):
        """Each step waits for the other's file, so the run passes only when both run at once."""
        wait = 'touch "$OUT/{a}"\nfor _ in $(seq 300); do [ -e "$OUT/{b}" ] && exit 0; sleep 0.1; done\nexit 1\n'
        steps = ("step 'a' <<'SH'\n" + wait.format(a="a", b="b") + "SH\n"
                 "step 'b' <<'SH'\n" + wait.format(a="b", b="a") + "SH\n")
        p = self.check(steps, "--jobs", "2")
        self.assertEqual(p.returncode, 0, p)
        for p in self.out.iterdir():
            p.unlink()
        p = self.check(steps.replace("seq 300", "seq 10"), "--jobs", "1")
        self.assertEqual(p.returncode, 1, p)
        self.assertEqual(self.ran(), ["a"])

    def test_one_step_per_line_and_comments_are_no_steps(self):
        steps = ("step_per_line 'lines' <<'SH'\n"
                 'touch "$OUT/1"\n\n# A comment between two commands.\ntouch "$OUT/2"\n(cd "$OUT" && touch 3)\nSH\n')
        p = self.check(steps, "--list")
        self.assertEqual(p.stdout.split("\n"), ["  1  lines #1", "  2  lines #2", "  3  lines #3", ""])
        self.assertEqual(self.ran(), [])
        p = self.check(steps, "--jobs", "2")
        self.assertEqual(p.returncode, 0, p)
        self.assertEqual(self.ran(), ["1", "2", "3"])
        self.assertIn('== lines #3 ==\n$ (cd "$OUT" && touch 3)\n', p.stdout)

    def test_a_failed_step_fails_the_run_and_shows_its_output(self):
        steps = ("step 'good' <<'SH'\necho fine\nSH\n"
                 "step 'bad' <<'SH'\necho to-stdout\necho to-stderr >&2\nexit 7\nSH\n")
        for jobs in ("1", "2"):
            with self.subTest(jobs=jobs):
                p = self.check(steps, "--jobs", jobs)
                self.assertEqual(p.returncode, 1, p)
                self.assertNotIn("All checks passed.", p.stdout + p.stderr)
                self.assertIn("to-stderr\n", p.stderr)
                self.assertIn("FAIL: bad\n", p.stderr)
                self.assertNotIn("FAIL: good", p.stderr)
                self.assertIn("to-stdout\n", p.stdout if jobs == "1" else p.stderr)

    def test_a_failed_command_ends_its_step_at_once(self):
        steps = "step 'two commands' <<'SH'\nfalse\ntouch \"$OUT/reached\"\nSH\n"
        for jobs in ("1", "2"):
            with self.subTest(jobs=jobs):
                p = self.check(steps, "--jobs", jobs)
                self.assertEqual(p.returncode, 1, p)
                self.assertEqual(self.ran(), [])

    def test_one_at_a_time_keeps_the_order_and_stops_at_the_first_failure(self):
        steps = "".join(f"step 's{n}' <<'SH'\ndate +%s%N > \"$OUT/{n}\"\n{'exit 1' if n == 3 else 'true'}\nSH\n"
                        for n in range(1, 6))
        p = self.check(steps, "--jobs", "1")
        self.assertEqual(p.returncode, 1, p)
        self.assertEqual(self.ran(), ["1", "2", "3"])
        self.assertEqual(p.stderr.splitlines()[-3:],
                         ["FAIL: s3", "not run after the failure: s4", "not run after the failure: s5"])
        self.assertLess(p.stdout.index("== s1 =="), p.stdout.index("== s2 =="))
        self.assertLess(p.stdout.index("== s2 =="), p.stdout.index("== s3 =="))

    def test_side_by_side_starts_no_step_after_a_failure(self):
        steps = ("step 'bad' <<'SH'\nexit 1\nSH\n"
                 "step 'slow' <<'SH'\nsleep 1\ntouch \"$OUT/slow\"\nSH\n"
                 "step 'late' <<'SH'\ntouch \"$OUT/late\"\nSH\n")
        p = self.check(steps, "--jobs", "2")
        self.assertEqual(p.returncode, 1, p)
        self.assertEqual(self.ran(), ["slow"])
        self.assertIn("-- passed in", p.stdout)
        self.assertEqual(p.stderr.splitlines()[-2:], ["FAIL: bad", "not run after the failure: late"])

    def test_a_step_whose_shell_is_killed_has_not_passed(self):
        """The step kills the shell that would write its status. The run must end, and it must fail."""
        steps = ("step 'killed' <<'SH'\nsh -c 'kill -9 \"$(ps -o ppid= -p \"$PPID\" | tr -d \" \")\"'\nsleep 3\nSH\n"
                 "step 'other' <<'SH'\ntouch \"$OUT/other\"\nSH\n")
        p = self.check(steps, "--jobs", "2")
        self.assertEqual(p.returncode, 1, p)
        self.assertIn("-- FAILED with status unknown after", p.stderr)
        self.assertIn("FAIL: killed\n", p.stderr)
        self.assertNotIn("All checks passed.", p.stdout + p.stderr)

    def test_a_step_keeps_the_default_for_ctrl_c(self):
        """A test that sends SIGINT to a program it starts needs the default. A background step without
        job control would ignore SIGINT, and so would everything it starts."""
        probe = ("import signal; "
                 "print('SIGINT', 'ignored' if signal.getsignal(signal.SIGINT) == signal.SIG_IGN else 'default')")
        steps = f"step 'probe' <<'SH'\n{sys.executable} -c \"{probe}\"\nSH\n"
        for jobs in ("1", "2"):
            with self.subTest(jobs=jobs):
                p = self.check(steps, "--jobs", jobs)
                self.assertEqual(p.returncode, 0, p)
                self.assertIn("SIGINT default\n", p.stdout)

    # Three steps leave a file while they run. The step alone fails if it sees one of their files.
    OTHER = "step 'other-{n}' <<'SH'\ntouch \"$OUT/running-{n}\"\nsleep 0.5\nmv \"$OUT/running-{n}\" \"$OUT/done-{n}\"\nSH\n"
    ALONE = ("step_alone 'alone' <<'SH'\nfor _ in $(seq 10); do\n"
             "  if ls \"$OUT\" | grep -q .; then echo not-alone; exit 1; fi\n  sleep 0.1\ndone\nSH\n")
    WITH_ALONE = OTHER.format(n=1) + OTHER.format(n=2) + ALONE + OTHER.format(n=3)

    def test_on_a_small_machine_a_step_alone_runs_first_with_nothing_beside_it(self):
        for cores in ("4", "7"):
            with self.subTest(cores=cores):
                for path in self.out.iterdir():
                    path.unlink()
                p = self.check(self.WITH_ALONE, "--jobs", "4", CHECK_CORES=cores)
                self.assertEqual(p.returncode, 0, p)
                self.assertEqual(self.ran(), ["done-1", "done-2", "done-3"])
                self.assertLess(p.stdout.index("== alone =="), p.stdout.index("== other-1 =="))
                self.assertIn("4 steps took", p.stdout)
                self.assertIn("with up to 4 at a time, after 1 that ran alone.\n", p.stdout)

    def test_with_two_cores_for_each_step_a_step_alone_runs_beside_the_others(self):
        p = self.check(self.WITH_ALONE, "--jobs", "4", CHECK_CORES="8")
        self.assertEqual(p.returncode, 1, p)
        self.assertIn("not-alone\n", p.stderr)
        self.assertNotIn("that ran alone", p.stdout)

    def test_the_number_of_cores_gives_the_number_of_steps_at_a_time(self):
        for cores, jobs in (("3", "3"), ("24", "8")):
            with self.subTest(cores=cores):
                p = self.check("step 'one' <<'SH'\ntrue\nSH\n", CHECK_CORES=cores)
                self.assertEqual(p.returncode, 0, p)
                self.assertIn(f"with up to {jobs} at a time.\n", p.stdout)

    def test_a_failed_step_alone_starts_no_other_step(self):
        steps = ("step 'other' <<'SH'\ntouch \"$OUT/other\"\nSH\n"
                 "step_alone 'alone' <<'SH'\nexit 1\nSH\n")
        p = self.check(steps, "--jobs", "4", CHECK_CORES="4")
        self.assertEqual(p.returncode, 1, p)
        self.assertEqual(self.ran(), [])
        self.assertEqual(p.stderr.splitlines()[-2:], ["FAIL: alone", "not run after the failure: other"])

    def test_one_at_a_time_runs_a_step_alone_in_its_place_in_the_file(self):
        steps = ("step 'other' <<'SH'\ntouch \"$OUT/other\"\nSH\n"
                 "step_alone 'alone' <<'SH'\n[ -e \"$OUT/other\" ]\nSH\n")
        p = self.check(steps, "--jobs", "1", CHECK_CORES="1")
        self.assertEqual(p.returncode, 0, p)
        self.assertLess(p.stdout.index("== other =="), p.stdout.index("== alone =="))

    def test_a_shard_runs_its_own_steps_only(self):
        p = self.check(self.SIX, "--shard", "2/3", "--jobs", "2")
        self.assertEqual(p.returncode, 0, p)
        self.assertEqual(self.ran(), ["2", "5"])
        self.assertIn("All checks passed. This was shard 2 of 3", p.stdout.splitlines()[-1])

    def test_a_shard_with_no_step_does_not_pass(self):
        """Six steps and seven shards: the seventh has nothing to run, and a run that checks nothing must fail."""
        for args in (["--shard", "7/7"], ["--shard", "7/7", "--jobs", "1"], ["--shard", "7/7", "--list"],
                     ["--shard", "100/100"]):
            with self.subTest(args=args):
                p = self.check(self.SIX, *args)
                self.assertEqual(p.returncode, 2, p)
                self.assertEqual(p.stdout, "")
                self.assertIn("shard", p.stderr)
                self.assertIn("has no step to run: there are 6 steps.", p.stderr)
                self.assertEqual(self.ran(), [])
        p = self.check("", "--jobs", "2")
        self.assertEqual(p.returncode, 2, p)
        self.assertIn("has no step to run: there are 0 steps.", p.stderr)
        self.assertNotIn("All checks passed.", p.stdout)

    FOUR = "".join(f"step '{n}' <<'SH'\ntouch \"$OUT/{n}\"\nSH\n" for n in "abcd")

    def shard(self, steps, which):
        for path in self.out.iterdir():
            path.unlink()
        p = self.check(steps, "--shard", which, "--jobs", "2")
        self.assertEqual(p.returncode, 0, p)
        return self.ran()

    def test_a_slow_step_has_a_shard_to_itself_when_the_others_are_quick(self):
        steps = self.FOUR + 'step_seconds="\n100 d\n"\n'
        self.assertEqual(self.shard(steps, "1/2"), ["d"])
        self.assertEqual(self.shard(steps, "2/2"), ["a", "b", "c"])

    def test_a_step_alone_adds_its_seconds_and_steps_side_by_side_share_theirs(self):
        """A step beside a longer one costs its machine nothing while a core is free. A step alone always costs."""
        steps = ("step_alone 'a' <<'SH'\ntouch \"$OUT/a\"\nSH\n"
                 "step 'b' <<'SH'\ntouch \"$OUT/b\"\nSH\nstep 'c' <<'SH'\ntouch \"$OUT/c\"\nSH\n"
                 'step_seconds="\n10 a\n10 b\n10 c\n"\n')
        self.assertEqual(self.shard(steps, "1/2"), ["a"])
        self.assertEqual(self.shard(steps, "2/2"), ["b", "c"])
        # g takes 100 seconds. The step alone and the three quick steps need 60 together, which is less than
        # g with one more step beside it would need, so all of them go to the other shard.
        steps = ("step 'g' <<'SH'\ntouch \"$OUT/g\"\nSH\nstep_alone 'r' <<'SH'\ntouch \"$OUT/r\"\nSH\n"
                 + "".join(f"step '{n}' <<'SH'\ntouch \"$OUT/{n}\"\nSH\n" for n in "abc")
                 + 'step_seconds="\n100 g\n30 r\n30 a\n30 b\n30 c\n"\n')
        self.assertEqual(self.shard(steps, "1/2"), ["g"])
        self.assertEqual(self.shard(steps, "2/2"), ["a", "b", "c", "r"])

    def test_many_steps_side_by_side_count_a_quarter_of_their_sum(self):
        """Seven steps of 40 seconds need 70 on four cores. An eighth would bring that to 80, as much as the
        step of 80 needs with others beside it, so the eighth and the ninth go to the shard of that step."""
        steps = ("step 'g' <<'SH'\ntouch \"$OUT/g\"\nSH\n"
                 + "".join(f"step 's{n}' <<'SH'\ntouch \"$OUT/s{n}\"\nSH\n" for n in range(1, 10))
                 + 'step_seconds="\n80 g\n' + "".join(f"40 s{n}\n" for n in range(1, 10)) + '"\n')
        self.assertEqual(self.shard(steps, "1/2"), ["g", "s8", "s9"])
        self.assertEqual(self.shard(steps, "2/2"), [f"s{n}" for n in range(1, 8)])

    def test_seconds_for_a_step_that_does_not_exist_are_refused(self):
        for table in ("100 e", "soon d", "100", "0 d", "08 d", "010 d", "00 d", "100000 d", "9223372036854775808 d"):
            with self.subTest(table=table):
                p = self.check(self.FOUR + f'step_seconds="\n{table}\n"\n', "--list")
                self.assertEqual(p.returncode, 2, p)
                self.assertEqual(p.stdout, "")
                self.assertIn("step_seconds needs whole seconds from 1 to 99999 and the name of a step", p.stderr)
        self.assertEqual(self.ran(), [])

    def test_a_step_that_writes_into_the_checkout_fails_the_run(self):
        steps = "step 'quiet' <<'SH'\ntrue\nSH\nstep 'writes' <<'SH'\necho x > written-by-a-check\nSH\n"
        for jobs in ("1", "2"):
            with self.subTest(jobs=jobs):
                (self.root / "written-by-a-check").unlink(missing_ok=True)
                p = self.check(steps, "--jobs", jobs)
                self.assertEqual(p.returncode, 1, p)
                self.assertIn("FAIL: the checks changed the working tree.", p.stderr)
                self.assertNotIn("All checks passed.", p.stdout)

    def test_a_step_reads_no_input_and_sees_the_variables_of_the_script(self):
        steps = ("greeting=hello\nshow() { echo \"$greeting from $1\"; }\n"
                 "step 'reads' <<'SH'\nif read -r line; then exit 1; fi\nshow a-function\nSH\n")
        for jobs in ("1", "2"):
            with self.subTest(jobs=jobs):
                p = self.check(steps, "--jobs", jobs)
                self.assertEqual(p.returncode, 0, p)
                self.assertIn("hello from a-function\n", p.stdout)

    def test_ending_the_run_ends_the_programs_its_steps_started(self):
        steps = ("step 'long' <<'SH'\nsleep 300 &\necho $! > \"$OUT/pid\"\nwait\nSH\n"
                 "step 'other' <<'SH'\nsleep 300\nSH\n")
        text = CHECK.read_text(encoding="utf-8")
        path = self.root / "scripts" / "check.sh"
        path.write_text(text[:text.index(FIRST_STEP)] + steps + text[text.index(AFTER_STEPS):], encoding="utf-8")
        run = subprocess.Popen(["bash", "scripts/check.sh", "--jobs", "2"], cwd=self.root, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, env=clean_env(OUT=str(self.out)))
        try:
            pid_file = self.out / "pid"
            for _ in range(300):
                if pid_file.exists() and pid_file.read_text().strip():
                    break
                time.sleep(0.1)
            pid = int(pid_file.read_text())
            os.kill(pid, 0)
            run.send_signal(signal.SIGTERM)
            self.assertEqual(run.wait(timeout=30), 143)
            for _ in range(100):
                try:
                    os.kill(pid, 0)
                except ProcessLookupError:
                    break
                time.sleep(0.1)
            else:
                os.kill(pid, signal.SIGKILL)
                self.fail("the step's program outlived the run")
        finally:
            if run.poll() is None:
                run.kill()


if __name__ == "__main__":
    unittest.main()
