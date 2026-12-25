#!/usr/bin/env python3
"""Tests for the git hooks in scripts/hooks, with Entire and without it.

Entire wrote scripts/hooks/pre-push and the four hooks beside it. Its pre-push hook calls Entire, when
Entire is installed, and then runs scripts/hooks/pre-push.pre-entire, which is this repository's gate.
The gate still has to decide the push: these tests run the hooks in a repository of their own, with a
check script that only says that it ran, and with a stand-in for the `entire` command. Hooks starts
each hook with sh and chooses what the hook reads. StartedByGit makes real pushes, so Git starts the
hook."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

HOOKS = Path(__file__).resolve().parent / "hooks"
REPO = HOOKS.parent.parent
ZERO = "0" * 40
SHA = "1" * 40
PUSH = f"refs/heads/a {SHA} refs/heads/a {ZERO}\n"
DELETE = f"(delete) {ZERO} refs/heads/a {SHA}\n"
OTHER_HOOKS = ("commit-msg", "post-commit", "post-rewrite", "prepare-commit-msg")
# The stand-in writes what it was called with and what it read, then ends with the status it was told.
ENTIRE = """#!/bin/sh
printf '%s\\n' "$*" >> "$ENTIRE_CALLS"
cat >> "$ENTIRE_READ"
echo ENTIRE RAN
exit "${ENTIRE_STATUS:-0}"
"""


def path_without_entire():
    """PATH without any folder that holds an `entire` command, so a test decides whether there is one."""
    return os.pathsep.join(folder for folder in os.environ["PATH"].split(os.pathsep)
                           if folder and not any(shutil.which(name, path=folder) for name in ("entire", "entire.exe")))


class Fixture(unittest.TestCase):
    """A repository with a copy of the hooks, and a check script that only says that it ran."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.repo = self.root / "repo"
        self.calls = self.root / "calls"
        self.read = self.root / "read"
        # Only PATH is passed on. Git sets GIT_DIR for a hook, and Entire's hook sets
        # ENTIRE_CHAINING_PRE_PUSH for what it starts: with either one inherited, a test would act on the
        # repository that is being pushed, or would not reach the gate at all.
        self.env = {"PATH": path_without_entire(), "ENTIRE_CALLS": str(self.calls), "ENTIRE_READ": str(self.read)}
        for name in ("SYSTEMROOT", "TMPDIR", "TEMP", "TMP"):
            if name in os.environ:
                self.env[name] = os.environ[name]
        subprocess.run(["git", "init", "-q", str(self.repo)], env=self.env, check=True)
        shutil.copytree(HOOKS, self.repo / "scripts" / "hooks")
        self.check_script(0)

    def check_script(self, status, before=""):
        check = self.repo / "scripts" / "check.sh"
        check.write_text(f"#!/usr/bin/env bash\necho CHECKS RAN\n{before}exit {status}\n", encoding="utf-8",
                         newline="\n")
        check.chmod(0o755)

    def with_entire(self, status=0):
        folder = self.root / "bin"
        folder.mkdir(exist_ok=True)
        stand_in = folder / "entire"
        stand_in.write_text(ENTIRE, encoding="utf-8", newline="\n")
        stand_in.chmod(0o755)
        self.env["PATH"] = str(folder) + os.pathsep + path_without_entire()
        self.env["ENTIRE_STATUS"] = str(status)


class Hooks(Fixture):
    def hook(self, name, *args, stdin=""):
        return subprocess.run([shutil.which("sh"), str(self.repo / "scripts" / "hooks" / name), *args], input=stdin,
                              cwd=self.repo, env=self.env, capture_output=True, encoding="utf-8")

    def push(self, stdin):
        return self.hook("pre-push", "origin", "git@example.invalid:repo.git", stdin=stdin)

    def test_the_gate_decides_the_push_with_entire_and_without_it(self):
        for entire in (False, True):
            if entire:
                self.with_entire()
            for name, stdin, check_status, ran in (("a push with commits", PUSH, 0, True),
                                                   ("a failing check", PUSH, 7, True),
                                                   ("no ref lines", "", 0, True),
                                                   ("a delete with an update", DELETE + PUSH, 0, True),
                                                   ("a push that only deletes", DELETE, 7, False)):
                with self.subTest(entire=entire, case=name):
                    self.check_script(check_status)
                    p = self.push(stdin)
                    self.assertEqual("CHECKS RAN" in p.stdout, ran, p)
                    self.assertEqual(p.returncode, check_status if ran else 0, p)
                    self.assertEqual("ENTIRE RAN" in p.stdout, entire, p)

    def test_entire_and_the_gate_both_read_the_refs_and_entire_runs_first(self):
        self.with_entire()
        p = self.push(DELETE + PUSH)
        self.assertEqual(self.calls.read_text(encoding="utf-8"), "hooks git pre-push origin\n")
        self.assertEqual(self.read.read_text(encoding="utf-8"), DELETE + PUSH)
        self.assertLess(p.stdout.index("ENTIRE RAN"), p.stdout.index("CHECKS RAN"), p)
        self.read.unlink()
        p = self.push(DELETE)
        self.assertEqual(self.read.read_text(encoding="utf-8"), DELETE)
        self.assertIn("only deletes remote refs", p.stdout)

    def test_a_failure_of_entire_stops_the_push_before_the_gate(self):
        self.with_entire(status=3)
        p = self.push(PUSH)
        self.assertEqual(p.returncode, 3, p)
        self.assertNotIn("CHECKS RAN", p.stdout)

    def test_the_other_hooks_never_stop_a_commit(self):
        message = self.root / "message"
        message.write_text("A commit\n", encoding="utf-8")
        for status in (None, 0, 3):
            if status is not None:
                self.with_entire(status=status)
            for name in OTHER_HOOKS:
                with self.subTest(hook=name, entire=status):
                    self.calls.write_text("", encoding="utf-8")
                    p = self.hook(name, str(message), "message")
                    self.assertEqual(p.returncode, 0, p)
                    called = self.calls.read_text(encoding="utf-8")
                    if status is None:
                        self.assertEqual(called, "")
                    else:
                        self.assertTrue(called.startswith(f"hooks git {name}"), called)


class StartedByGit(Fixture):
    """Real pushes to a repository next door. Git reads the hook's first line and its mode, and writes the refs."""

    def setUp(self):
        super().setUp()
        self.remote = self.root / "remote.git"
        self.git("init", "-q", "--bare", str(self.remote), cwd=self.root)
        # The commit is made without these hooks: only the push is under test.
        self.git("-c", "user.name=test", "-c", "user.email=test@example.invalid", "-c", "core.hooksPath=.git/none",
                 "commit", "-q", "--allow-empty", "-m", "one")

    def git(self, *args, cwd=None, **more):
        p = subprocess.run(["git", *args], cwd=cwd or self.repo, env={**self.env, **more},
                           capture_output=True, encoding="utf-8")
        return p

    def push(self, *refs, **more):
        return self.git("-c", "core.hooksPath=scripts/hooks", "push", str(self.remote), *refs, **more)

    def branches(self):
        return self.git("for-each-ref", "--format=%(refname)", cwd=self.remote).stdout.split()

    def test_git_starts_the_hook_and_the_gate_decides_the_push(self):
        for entire in (False, True):
            if entire:
                self.with_entire()
            with self.subTest(entire=entire):
                self.check_script(7)
                p = self.push("HEAD:refs/heads/held")
                self.assertNotEqual(p.returncode, 0, p)
                self.assertIn("CHECKS RAN", p.stdout + p.stderr)
                self.assertEqual(self.branches(), [])
                self.check_script(0)
                p = self.push("HEAD:refs/heads/a", "HEAD:refs/heads/b")
                self.assertEqual(p.returncode, 0, p)
                self.assertIn("CHECKS RAN", p.stdout + p.stderr)
                self.assertEqual("ENTIRE RAN" in p.stdout + p.stderr, entire, p)
                self.assertEqual(self.branches(), ["refs/heads/a", "refs/heads/b"])
                self.check_script(7)
                p = self.push(":refs/heads/a", "HEAD:refs/heads/c")
                self.assertNotEqual(p.returncode, 0, p)
                self.assertEqual(self.branches(), ["refs/heads/a", "refs/heads/b"])
                p = self.push(":refs/heads/a", ":refs/heads/b")
                self.assertEqual(p.returncode, 0, p)
                self.assertNotIn("CHECKS RAN", p.stdout + p.stderr)
                self.assertEqual(self.branches(), [])

    def test_only_a_value_in_entires_guard_leaves_the_gate_out(self):
        """Entire's hook starts the gate when ENTIRE_CHAINING_PRE_PUSH is unset or empty, and leaves it out,
        without a word, for any other value. This repository cannot change that file (the README says why),
        so the test records the rule. The README section on Entire states it."""
        self.check_script(7)
        for value in ("", "0", "1"):
            with self.subTest(value=value):
                p = self.push(f"HEAD:refs/heads/value{value}", ENTIRE_CHAINING_PRE_PUSH=value)
                self.assertEqual(p.returncode == 0, bool(value), p)
                self.assertEqual("CHECKS RAN" in p.stdout + p.stderr, not value, p)
        self.assertEqual(self.branches(), ["refs/heads/value0", "refs/heads/value1"])

    def test_a_push_made_by_the_gate_is_not_checked_again(self):
        """The hook sets its guard to 1 for the gate. So the gate runs once, and a push that it makes goes through."""
        # Without the guard the gate would push from inside itself without end, so a second run stops at once.
        nested = 'echo "GUARD ${ENTIRE_CHAINING_PRE_PUSH:-unset}"\n' \
                 'if [ -e "$ONCE" ]; then exit 9; fi\n: > "$ONCE"\n' \
                 'git -c core.hooksPath=scripts/hooks push "$REMOTE" HEAD:refs/heads/nested\n'
        self.check_script(7, before=nested)
        p = self.push("HEAD:refs/heads/outer", REMOTE=str(self.remote), ONCE=str(self.root / "once"))
        output = p.stdout + p.stderr
        self.assertNotEqual(p.returncode, 0, p)
        self.assertEqual((output.count("CHECKS RAN"), output.count("GUARD 1"), output.count("GUARD")), (1, 1, 1), p)
        self.assertEqual(self.branches(), ["refs/heads/nested"])


class Tracked(unittest.TestCase):
    def test_every_hook_is_tracked_as_a_program(self):
        # Git skips a hook that is missing or not executable without a word, and Entire's pre-push hook
        # skips a gate that is not executable the same way. So a wrong mode here means no check at all.
        listed = subprocess.run(["git", "ls-files", "-s", "--", "scripts/hooks"], cwd=REPO, check=True,
                                capture_output=True, encoding="utf-8").stdout.splitlines()
        modes = {line.split("\t")[1]: line.split()[0] for line in listed}
        expected = {f"scripts/hooks/{name}" for name in ("pre-push", "pre-push.pre-entire", *OTHER_HOOKS)}
        self.assertEqual(set(modes), expected)
        self.assertEqual(set(modes.values()), {"100755"})

    def test_the_gate_is_the_file_that_entire_runs(self):
        gate = (HOOKS / "pre-push.pre-entire").read_text(encoding="utf-8")
        self.assertIn('exec "$(git rev-parse --show-toplevel)/scripts/check.sh"', gate)
        self.assertIn('"$_entire_hook_dir/pre-push.pre-entire" "$@"', (HOOKS / "pre-push").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
