#!/usr/bin/env python3
"""Tests for scripts/check_windows.sh: it takes its commands from check.sh, runs them side by side, runs every one
also after a failure, and its shards together run each command once. They run a copy of the script beside a small
check.sh, with a stand-in for uv, so they need neither Windows nor the data skills."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parent / "check_windows.sh"


def line(name, then):
    """A line of check.sh that the script takes for a test command of a data skill."""
    return f"(cd skills/data/{name} && : -m unittest x && {then})\n"


class CheckWindows(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name).resolve()
        self.root, self.out, self.bin = base / "a checkout", base / "out", base / "bin"
        for folder in (self.root / "scripts", self.out, self.bin):
            folder.mkdir(parents=True)
        shutil.copy2(SCRIPT, self.root / "scripts" / "check_windows.sh")
        uv = self.bin / "uv"
        uv.write_text('#!/bin/sh\necho "uv $*" >> "$OUT/uv-calls"\nexit "${UV_STATUS:-0}"\n', encoding="utf-8")
        uv.chmod(0o755)

    def check(self, lines, *args, **env):
        for name in {text.split()[1].rsplit("/", 1)[1] for text in lines if text.startswith("(cd skills/data/")}:
            (self.root / "skills" / "data" / name).mkdir(parents=True, exist_ok=True)
        (self.root / "scripts" / "check.sh").write_text("#!/usr/bin/env bash\necho not a test\n" + "".join(lines), encoding="utf-8")
        env = {"PATH": str(self.bin) + os.pathsep + os.environ["PATH"], "OUT": str(self.out), **env}
        return subprocess.run(["bash", "scripts/check_windows.sh", *args], cwd=self.root, capture_output=True,
                              encoding="utf-8", env=env, timeout=120)

    def ran(self):
        return sorted(p.name for p in self.out.iterdir() if p.name != "uv-calls")

    FIVE = [line(f"s{n}", f'echo out-{n} && touch "$OUT/{n}"') for n in range(1, 6)]

    def test_every_command_runs_and_its_output_comes_in_the_order_of_check_sh(self):
        for jobs in ("1", "2", "8"):
            with self.subTest(jobs=jobs):
                p = self.check(self.FIVE, CHECK_JOBS=jobs)
                self.assertEqual(p.returncode, 0, p)
                self.assertEqual(self.ran(), ["1", "2", "3", "4", "5"])
                self.assertEqual(p.stdout.splitlines()[-1], "5 of 5 test commands passed.")
                places = [p.stdout.index(f"\nout-{n}\n") for n in range(1, 6)]
                self.assertEqual(places, sorted(places))
                self.assertIn(f"with up to {jobs} at a time", p.stdout)

    def test_uv_is_called_once_alone_before_the_commands(self):
        p = self.check([line("a", 'cat "$OUT/uv-calls"')])
        self.assertEqual(p.returncode, 0, p)
        self.assertIn("== (cd skills/data/a && : -m unittest x && cat \"$OUT/uv-calls\")\nuv run --no-project python -c", p.stdout)
        p = self.check(self.FIVE[:1], UV_STATUS="1")
        self.assertEqual(p.returncode, 1, p)
        self.assertIn("FAILED: uv cannot start Python.", p.stdout)
        self.assertNotIn("test commands passed", p.stdout)

    def test_a_failed_command_fails_the_run_and_the_others_still_run(self):
        lines = [line("a", 'touch "$OUT/a"'), line("b", "echo from-b && exit 3"), line("c", 'touch "$OUT/c"')]
        for jobs in ("1", "3"):
            with self.subTest(jobs=jobs):
                p = self.check(lines, CHECK_JOBS=jobs)
                self.assertEqual(p.returncode, 1, p)
                self.assertEqual(self.ran(), ["a", "c"])
                self.assertIn("from-b\nFAILED: (cd skills/data/b && : -m unittest x && echo from-b && exit 3)\n-- status 3 after", p.stdout)
                self.assertEqual(p.stdout.splitlines()[-1], "2 of 3 test commands passed.")

    def test_a_command_whose_shell_is_killed_has_not_passed(self):
        """The shell around the command writes its status. Killed first, it writes none."""
        p = self.check([line("a", "echo fine"), line("b", "kill -KILL $PPID; sleep 0.3")])
        self.assertEqual(p.returncode, 1, p)
        self.assertIn("-- status unknown after", p.stdout)
        self.assertEqual(p.stdout.splitlines()[-1], "1 of 2 test commands passed.")

    def test_no_command_found_is_a_failure(self):
        p = self.check(["echo nothing that the pattern takes\n"])
        self.assertEqual(p.returncode, 1, p)
        self.assertEqual(p.stdout.splitlines()[-1], "0 of 0 test commands passed.")

    def test_the_other_kinds_of_line_are_taken_and_python3_becomes_python(self):
        python = self.bin / "python"
        python.write_text('#!/bin/sh\necho "python $*"\n', encoding="utf-8")
        python.chmod(0o755)
        (self.bin / "uv").write_text('#!/bin/sh\ncase "$*" in *" -c "*) exit 0 ;; esac\necho "uv $*"\n', encoding="utf-8")
        lines = ["(cd skills/data/a && python3 -m unittest -q test_x)\n",
                 "uv run --no-project python3 scripts/test_printed_commands.py -q\n",
                 "uv run --no-project --with rdflib python3 scripts/test_lpg_output_privacy.py -q\n",
                 "uv run --no-project python3 scripts/test_hook_chain.py -q\n",
                 "uv run --no-project python3 scripts/test_other.py\n",
                 "  (cd skills/data/a && python3 -m unittest -q indented)\n"]
        p = self.check(lines)
        self.assertEqual(p.returncode, 0, p)
        self.assertIn("\npython -m unittest -q test_x\n", p.stdout)
        self.assertIn("\nuv run --no-project python scripts/test_printed_commands.py -q\n", p.stdout)
        self.assertIn("\nuv run --no-project --with rdflib python scripts/test_lpg_output_privacy.py -q\n", p.stdout)
        self.assertIn("\nuv run --no-project python scripts/test_hook_chain.py -q\n", p.stdout)
        self.assertEqual(p.stdout.splitlines()[-1], "4 of 4 test commands passed.")

    def test_commands_run_at_the_same_time(self):
        """Each command waits for the other's file, so both pass only when they run at once."""
        wait = 'touch "$OUT/{a}" && for _ in $(seq {n}); do [ -e "$OUT/{b}" ] && exit 0; sleep 0.1; done; exit 1'
        p = self.check([line("a", wait.format(a="a", b="b", n=300)), line("b", wait.format(a="b", b="a", n=300))], CHECK_JOBS="2")
        self.assertEqual(p.returncode, 0, p)
        for path in self.out.iterdir():
            path.unlink()
        p = self.check([line("a", wait.format(a="a", b="b", n=10)), line("b", wait.format(a="b", b="a", n=10))], CHECK_JOBS="1")
        self.assertEqual(p.returncode, 1, p)
        self.assertEqual(p.stdout.splitlines()[-1], "1 of 2 test commands passed.")

    def test_the_shards_of_every_count_run_each_command_exactly_once(self):
        lines = [line(f"s{n}", f'echo x >> "$OUT/{n}"') for n in range(1, 8)]
        for count in range(1, 8):
            with self.subTest(shards=count):
                for path in self.out.iterdir():
                    path.unlink()
                for k in range(1, count + 1):
                    p = self.check(lines, "--shard", f"{k}/{count}")
                    self.assertEqual(p.returncode, 0, p)
                    if count > 1:
                        self.assertIn(f"This was shard {k} of {count}.", p.stdout)
                self.assertEqual(self.ran(), [str(n) for n in range(1, 8)])
                self.assertEqual({(self.out / str(n)).read_text() for n in range(1, 8)}, {"x\n"})

    def test_a_shard_without_a_command_is_a_failure(self):
        p = self.check(self.FIVE[:2], "--shard", "3/3")
        self.assertEqual(p.returncode, 1, p)
        self.assertEqual(self.ran(), [])

    def test_arguments_that_make_no_sense_are_refused(self):
        for args in (["--shard"], ["--shard", "0/2"], ["--shard", "3/2"], ["--shard", "1"], ["--shard", "a/2"],
                     ["--shard", "1/2", "more"], ["--all"], ["1/2"], ["--shard", "01/2"], ["--shard", "1/02"],
                     ["--shard", "08/10"], ["--shard", "010/10"]):
            with self.subTest(args=args):
                p = self.check(self.FIVE, *args)
                self.assertEqual(p.returncode, 2, p)
                self.assertEqual(self.ran(), [])
        for jobs in ("none", "0", "00", "08", "010"):
            with self.subTest(jobs=jobs):
                p = self.check(self.FIVE, CHECK_JOBS=jobs)
                self.assertEqual(p.returncode, 2, p)
                self.assertEqual(self.ran(), [])


if __name__ == "__main__":
    unittest.main()
