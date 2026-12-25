#!/usr/bin/env python3
"""Tests for this repository's pre-push gate, scripts/hooks/pre-push.pre-entire: a push that only deletes
remote refs skips the checks; any other push, and a run with no ref lines (`git hook run pre-push`), runs
scripts/check.sh and keeps its status. Git starts scripts/hooks/pre-push, which Entire wrote and which runs
this gate; scripts/test_hook_chain.py tests the two together."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

HOOK = os.path.join(os.path.dirname(os.path.abspath(__file__)), "hooks", "pre-push.pre-entire")
ZERO = "0" * 40
SHA = "1" * 40


def hook_env():
    # Leave Git's hook variables and noninteractive shell startup files behind.
    # In particular, BASH_ENV can reset PATH after the fixture selects its stub.
    return {"PATH": os.environ["PATH"], "PYTHONDONTWRITEBYTECODE": "1"}


def run(stdin, check_status=0):
    with tempfile.TemporaryDirectory() as repo:
        # Git sets GIT_DIR when it runs a hook; inherited, it would point git init at this repository.
        env = hook_env()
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
    """Run the gate until the second target. It is the one target of the second inventory, and the gate's
    second part checks it. The uv stub records the calls outside the reports."""

    grade = "skills/writing/clear-writing/evals/grade.py"
    resume = "skills/data/ontology-validation/scripts/test_resume.py"
    lib = "skills/data/ontology-validation/scripts/contract_report.py"
    source = '''def shorter_reply(words: int) -> bool:
    """Small rule.
    pre: words >= 0
    post: __return__ == (words > 0)
    post: __return__ or words == 0
    """
    return words > 0
'''
    manifest = f"""['{grade}']
shorter_reply = ['(words: int) -> bool', 'pre: words >= 0', 'post: __return__ == (words > 0)',
                 'post: __return__ or words == 0']
"""
    second_manifest = "['test_resume.py']\nstale_up_to_three = ['(n: int) -> bool', 'post: __return__']\n"

    @classmethod
    def setUpClass(cls):
        # Select once, before installing the stub or stripping the environment.
        # The suite normally already runs under the gate's Python.
        cls.python = sys.executable
        if sys.version_info < (3, 11):
            cls.python = subprocess.check_output(
                ["uv", "python", "find", "--offline", "--no-project", ">=3.11"], text=True
            ).strip()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = root = Path(tmp.name).resolve() / "test checkout"
        self.path = root / self.grade
        self.trace = root / "calls"
        self.baseline = root / "scripts/crosshair.toml"
        for name in (self.grade, self.resume, self.lib, "scripts/check.sh", "skills/research/knowledge-ingest/cli/x"):
            (root / name).parent.mkdir(parents=True, exist_ok=True)
        repo = Path(CHECK).resolve().parent.parent
        for name in ("scripts/check.sh", "scripts/tree-state.py", "scripts/check_contracts.py", self.lib):
            shutil.copy2(repo / name, root / name)
        self.path.write_text(self.source)
        (root / self.resume).write_text('def stale_up_to_three(n: int) -> bool:\n    """post: __return__"""\n    return True\n')
        self.baseline.write_text(self.manifest)
        (root / self.resume).with_name("readiness-contracts.toml").write_text(self.second_manifest)
        subprocess.run(["git", "init", "-q", root], check=True, env=hook_env())
        stub = root / "uv"
        stub.write_text("""#!/bin/sh
case "$*" in
  "run pytest "*) echo START >> "$TRACE"; exit 0 ;;
  "run --no-project python scripts/check_contracts.py --part "[12]/2)
    [ "$UV_PYTHON" = ">=3.11" ] || exit 98
    echo DRIVER >> "$TRACE"
    exec "$DRIVER_PYTHON" scripts/check_contracts.py --part "$6" ;;
  *" crosshair check "*" --report_all grade.shorter_reply")
    echo FIRST >> "$TRACE"
    printf '%s' "$REPORT"
    printf '%s' "$WARNING" >&2
    if [ "$CODE" = signal ]; then kill -TERM $$; fi
    exit "$CODE" ;;
  *" crosshair check "*" --report_all test_resume.stale_up_to_three")
    echo NEXT >> "$TRACE"; exit 1 ;;
  *) echo "Unexpected uv call: $*" >&2; exit 99 ;;
esac
""")
        stub.chmod(0o755)

    def line(self, number):
        return f"{self.path}:{number}: info: Confirmed over all paths.\n"

    def check_gate(self, report, calls, code=0, warning=""):
        self.trace.write_text("")
        env = hook_env()
        # One step at a time: the gate's two parts are the second and third steps, and the calls below are
        # counted in order. A part that fails starts no later step.
        env.update(DRIVER_PYTHON=self.python, CHECK_JOBS="1",
                   PATH=str(self.root) + os.pathsep + env["PATH"], REPORT=report,
                   WARNING=warning, CODE=str(code), TRACE=str(self.trace))
        p = subprocess.run(["bash", "scripts/check.sh"], cwd=self.root, env=env,
                           capture_output=True, encoding="utf-8")
        self.assertEqual(self.trace.read_text().split(), ["START", "DRIVER", *calls], p)
        self.assertEqual(p.returncode, 1, p)
        self.assertNotIn("Unexpected uv call", p.stderr)
        return p.stderr

    def test_only_a_successful_confirmation_reaches_the_next_check(self):
        a, b = self.line(4), self.line(5)
        ok = a + b
        for name, stream, code, warning in (
            ("one missing", a, 0, ""),
            ("empty", "", 0, ""),
            ("no contracts", "", 0, "WARNING: Targets found, but contain no checkable functions.\n"),
            ("duplicate", ok + a, 0, ""),
            ("substituted", b + b, 0, ""),
            ("other line", a + self.line(3), 0, ""),
            ("extra", ok + self.line(6), 0, ""),
            ("other file", ok.replace(str(self.path), str(self.root / "grade.py")), 0, ""),
            ("unqualified", ok.replace(str(self.path), "grade.py"), 0, ""),
            ("timeout", b.replace("Confirmed over all paths.", "Not confirmed."), 0, ""),
            ("partial timeout", a + b.replace("Confirmed over all paths.", "Not confirmed."), 0, ""),
            ("warning", ok, 0, "unsupported operation\n"),
            ("incomplete refutation", a + b.replace("info: Confirmed over all paths.",
                                                   "error: false when calling shorter_reply(1)"), 1, ""),
            ("counterexample", a + b.replace("info: Confirmed over all paths.",
                                             "error: false when calling shorter_reply(1) (which returns False)"), 1, ""),
            ("failure", ok, 1, ""),
            ("execution error", ok, 2, ""),
            ("signal", ok, "signal", ""),
            ("bare carriage return", ok[:-1] + "\r", 0, ""),
            ("missing newline", ok[:-1], 0, ""),
            ("truncated", ok[:-6], 0, ""),
            ("blank line", ok + "\n", 0, ""),
            ("malformed", a + "wrong: info: Confirmed over all paths.\n", 0, ""),
        ):
            with self.subTest(case=name):
                error = self.check_gate(stream, ["FIRST"], code, warning)
                reason = "counterexample" if name == "counterexample" else "unclear"
                self.assertIn(f"({reason}):", error)
        self.check_gate(ok, ["FIRST", "DRIVER", "NEXT"])
        self.check_gate(b + a, ["FIRST", "DRIVER", "NEXT"])
        self.check_gate(ok.replace("\n", "\r\n"), ["FIRST", "DRIVER", "NEXT"])

    def test_changed_contract_requires_a_reviewed_update(self):
        a, b = self.line(4), self.line(5)
        for change in (self.source.replace("    post: __return__ or words == 0\n", ""),
                       self.source.replace("or words == 0", "or words < 1"),
                       self.source.replace("words >= 0", "words >= 2"),
                       self.source.replace("words: int", "words: bool"),
                       self.source.replace("pre:", "raises: ValueError\n    pre:")):
            with self.subTest(source=change):
                self.path.write_text(change)
                self.check_gate(a + b if "or words" in change else a, [])
        self.path.write_text(self.source.replace("or words == 0", "or words < 1"))
        self.baseline.write_text(self.manifest.replace("or words == 0", "or words < 1"))
        self.check_gate(a + b, ["FIRST", "DRIVER", "NEXT"])
        self.baseline.write_text(self.manifest)
        self.path.write_text(self.source)
        self.check_gate(a + b, ["FIRST", "DRIVER", "NEXT"])

    def test_relocation_and_spacing_use_the_current_lines(self):
        self.path.write_text("\n\n" + self.source.replace("words > 0", "words>0"))
        self.check_gate(self.line(4) + self.line(5), ["FIRST"])
        self.check_gate(self.line(6) + self.line(7), ["FIRST", "DRIVER", "NEXT"])

    def test_inherited_shell_startup_cannot_run_in_the_fixture(self):
        startup = self.root / "startup"
        startup.write_text('echo STARTUP >> "$TRACE"\nPATH=/usr/bin:/bin\n')
        with patch.dict(os.environ, {"BASH_ENV": str(startup), "ENV": str(startup), "UV_PYTHON": "invalid"}):
            self.check_gate(self.line(4) + self.line(5), ["FIRST", "DRIVER", "NEXT"])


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
