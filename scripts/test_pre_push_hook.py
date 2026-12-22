#!/usr/bin/env python3
"""Tests for scripts/hooks/pre-push: a push that only deletes remote refs skips the checks; any other
push, and a run with no ref lines (`git hook run pre-push`), runs scripts/check.sh and keeps its status."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

HOOK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "hooks", "pre-push")
ZERO = "0" * 40
SHA = "1" * 40


def run(stdin, check_status=0):
    with tempfile.TemporaryDirectory() as repo:
        # Git sets GIT_DIR when it runs a hook; inherited, it would point git init at this repository.
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        subprocess.run(["git", "init", "-q", repo], env=env, check=True)
        os.makedirs(os.path.join(repo, "scripts", "hooks"))
        hook = os.path.join(repo, "scripts", "hooks", "pre-push")
        shutil.copy(HOOK, hook)
        check = os.path.join(repo, "scripts", "check.sh")
        with open(check, "w", encoding="utf-8") as f:
            f.write(f"#!/usr/bin/env bash\necho CHECKS RAN\nexit {check_status}\n")
        os.chmod(check, 0o755)
        p = subprocess.run(["bash", hook, "origin", "git@example:repo.git"], input=stdin, cwd=repo, env=env,
                           capture_output=True, encoding="utf-8")
        return p.returncode, p.stdout


CHECK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "check.sh")
HOOK_VARS = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_PREFIX")


class CheckScriptGuards(unittest.TestCase):
    """check.sh clears the variables Git sets for a hook before any test runs, and fails if core.bare ends
    up true: a test that inherited GIT_DIR from a hook in a linked worktree made the shared checkout bare."""

    def setUp(self):
        self.text = Path(CHECK).read_text(encoding="utf-8")

    def test_the_hook_variables_are_cleared_before_the_first_test(self):
        unset = next(line for line in self.text.splitlines() if line.startswith("unset GIT_"))
        self.assertEqual(set(unset.split()[1:]), set(HOOK_VARS))
        self.assertLess(self.text.index(unset), self.text.index("uv run pytest"))

    def test_a_bare_repository_after_the_checks_fails_them(self):
        self.assertIn('if [ "$(git config --get core.bare || true)" = "true" ]; then', self.text)
        self.assertLess(self.text.index("core.bare || true"), self.text.index("All checks passed."))


class SymbolicGate(unittest.TestCase):
    """Exercise the real check.sh through its first two symbolic targets.

    Supply verifier output at the uv boundary. The second target always stops
    the fixture, so reaching it means the gate accepted the first result.
    """

    def test_only_a_successful_confirmation_reaches_the_next_check(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
            subprocess.run(["git", "init", "-q", folder], check=True, env=env)
            for name in ("scripts", "skills/research/knowledge-ingest/cli",
                         "skills/writing/clear-writing/evals", "skills/data/ontology-engineering/scripts"):
                (root / name).mkdir(parents=True)
            for script in ("check.sh", "tree-state.py"):
                shutil.copy2(Path(CHECK).with_name(script), root / "scripts")
            uv = root / "uv"
            uv.write_text("""#!/bin/sh
case "$*" in
  "run pytest "*) exit 0 ;;
  *" crosshair check "*" --report_all grade.shorter_reply")
    echo FIRST >&2
    printf '%s' "$REPORT"
    printf '%s' "$WARNING" >&2
    exit "$CODE" ;;
  *" crosshair check "*" --report_all test_resume.stale_up_to_three")
    echo NEXT >&2
    exit 1 ;;
  *) echo "Unexpected uv call: $*" >&2; exit 99 ;;
esac
""", encoding="utf-8")
            uv.chmod(0o755)
            env["PATH"] = folder + os.pathsep + env["PATH"]
            confirmed = "sample.py:1: info: Confirmed over all paths.\n"
            timeout = "sample.py:2: info: Not confirmed.\n"
            warning = "WARNING: Targets found, but contain no checkable functions.\n"
            for code, report, error, accepted in (
                (0, confirmed, "", True),
                (0, "", "", False),
                (0, "", warning, False),
                (0, timeout, "", False),
                (0, confirmed + timeout, "", False),
                (1, confirmed, "", False),
            ):
                with self.subTest(code=code, report=report, error=error):
                    result = subprocess.run(["bash", "scripts/check.sh"], cwd=root,
                                            env=dict(env, REPORT=report, WARNING=error, CODE=str(code)),
                                            capture_output=True, encoding="utf-8")
                    self.assertEqual(result.returncode, 1, result)
                    self.assertNotIn("Unexpected uv call", result.stderr)
                    self.assertIn("FIRST", result.stderr.splitlines(), result)
                    self.assertEqual("NEXT" in result.stderr.splitlines(), accepted, result)


class PrePushHook(unittest.TestCase):
    def test_a_delete_only_push_skips_the_checks(self):
        status, out = run(f"(delete) {ZERO} refs/heads/a {SHA}\n(delete) {ZERO} refs/heads/b {SHA}\n")
        self.assertEqual(status, 0)
        self.assertNotIn("CHECKS RAN", out)

    def test_a_sha256_delete_skips_the_checks(self):
        status, out = run(f"(delete) {'0' * 64} refs/heads/a {'1' * 64}\n")
        self.assertEqual(status, 0)
        self.assertNotIn("CHECKS RAN", out)

    def test_a_push_with_commits_runs_the_checks(self):
        status, out = run(f"refs/heads/a {SHA} refs/heads/a {ZERO}\n")
        self.assertEqual(status, 0)
        self.assertIn("CHECKS RAN", out)

    def test_a_delete_with_an_update_runs_the_checks(self):
        _, out = run(f"(delete) {ZERO} refs/heads/a {SHA}\nrefs/heads/b {SHA} refs/heads/b {SHA}\n")
        self.assertIn("CHECKS RAN", out)

    def test_no_ref_lines_runs_the_checks(self):
        status, out = run("")
        self.assertEqual(status, 0)
        self.assertIn("CHECKS RAN", out)

    def test_a_failing_check_fails_the_push(self):
        status, out = run(f"refs/heads/a {SHA} refs/heads/a {ZERO}\n", check_status=1)
        self.assertEqual(status, 1)
        self.assertIn("CHECKS RAN", out)


if __name__ == "__main__":
    unittest.main()
