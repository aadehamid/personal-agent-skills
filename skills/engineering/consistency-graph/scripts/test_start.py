#!/usr/bin/env python3
"""Tests for start.py: it copies the template under a new name, and the copy's own tests pass."""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
START = os.path.join(HERE, "start.py")
EXPECTED_TESTS = 25  # tests in templates/test_graph_tool.py


def git_env():
    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}


class Start(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.repo = os.path.join(self.tmp.name, "repo")
        subprocess.run(["git", "init", "-q", self.repo], env=git_env(), check=True)

    def tearDown(self):
        self.tmp.cleanup()

    def start(self, *args):
        return subprocess.run([sys.executable, START, self.repo, *args], capture_output=True, text=True, timeout=60)

    def test_copies_renames_and_the_copy_passes_its_own_tests(self):
        p = self.start("twin_graph")
        self.assertEqual(p.returncode, 0, p.stderr)
        tool = os.path.join(self.repo, "scripts", "twin_graph.py")
        with open(tool) as fh:
            text = fh.read()
        self.assertNotIn("graph_tool", text)
        self.assertIn("TWIN_GRAPH_ROOT", text)
        self.assertTrue(os.access(tool, os.X_OK))
        env = dict(git_env(), PYTHONDONTWRITEBYTECODE="1")
        t = subprocess.run([sys.executable, "-m", "unittest", "-q", "test_twin_graph"], cwd=os.path.join(self.repo, "scripts"),
                           env=env, capture_output=True, text=True, timeout=300)
        self.assertEqual(t.returncode, 0, t.stderr[-3000:])
        ran = re.search(r"^Ran (\d+) tests?", t.stderr, re.MULTILINE)
        self.assertEqual(int(ran.group(1)), EXPECTED_TESTS, t.stderr[-500:])
        if shutil.which("relate"):
            self.assertNotIn("skipped", t.stderr, "relate is installed, so no test may skip")

    def test_refuses_to_overwrite_and_bad_names(self):
        self.assertEqual(self.start("plant_graph").returncode, 0)
        p = self.start("plant_graph")
        self.assertEqual(p.returncode, 1)
        self.assertIn("the project owns it now", p.stderr)
        for name in ("Plant", "graph_tool", "1x", "bad-name"):
            with self.subTest(name):
                self.assertEqual(self.start(name).returncode, 2)

    def test_custom_folder_and_root_found_at_any_depth(self):
        self.assertEqual(self.start("adr_graph", "--dir", "tools/graphs").returncode, 0)
        tool = os.path.join(self.repo, "tools", "graphs", "adr_graph.py")
        os.makedirs(os.path.join(self.repo, "docs"))
        with open(os.path.join(self.repo, "docs", "decisions.md"), "w") as fh:
            fh.write("| Decision | Title |\n|---|---|\n| D1 | One |\n")
        with open(os.path.join(self.repo, "docs", "components.md"), "w") as fh:
            fh.write("**1 components**\n\n| Component | Depends on | Decision | Owner |\n|---|---|---|---|\n| a | - | D1 | x |\n")
        env = {k: v for k, v in git_env().items() if not k.endswith("_ROOT")}
        p = subprocess.run([sys.executable, tool, "summary"], env=env, capture_output=True, text=True, timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn('"Component": 1', p.stdout)

    def test_folder_must_stay_inside_the_repo_and_be_real(self):
        os.symlink(self.tmp.name, os.path.join(self.repo, "link"))
        for folder in ("/tmp/elsewhere", "../elsewhere", "a/../../b", "link", "link/sub"):
            with self.subTest(folder):
                self.assertEqual(self.start("plant_graph", "--dir", folder).returncode, 2)

    def tree(self):
        found = {}
        for root, dirs, files in os.walk(self.repo):
            dirs[:] = [d for d in dirs if d != ".git"]
            for name in dirs + files:
                path = os.path.join(root, name)
                found[os.path.relpath(path, self.repo)] = None if os.path.isdir(path) else open(path, "rb").read()
        return found

    def test_dry_run_writes_nothing(self):
        for folder in ("scripts", "tools/graphs"):
            with self.subTest(folder):
                before = self.tree()
                p = self.start("plant_graph", "--dry-run", "--dir", folder)
                self.assertEqual(p.returncode, 0, p.stderr)
                self.assertEqual(p.stdout.splitlines(), [f"would write {folder}/plant_graph.py",
                                                         f"would write {folder}/test_plant_graph.py"])
                self.assertEqual(self.tree(), before)

    def test_dry_run_refuses_like_a_real_run(self):
        os.makedirs(os.path.join(self.repo, "scripts"))
        for target in ("plant_graph.py", "test_plant_graph.py"):
            with self.subTest(target):
                path = os.path.join(self.repo, "scripts", target)
                with open(path, "w") as fh:
                    fh.write("mine\n")
                before = self.tree()
                for args in (("--dry-run",), ()):
                    p = self.start("plant_graph", *args)
                    self.assertEqual(p.returncode, 1, args)
                    self.assertEqual(p.stdout, "", args)
                    self.assertIn(target, p.stderr)
                    self.assertEqual(self.tree(), before, args)
                os.remove(path)

    def test_folder_that_is_a_file_is_refused(self):
        with open(os.path.join(self.repo, "tools"), "w") as fh:
            fh.write("not a folder\n")
        for folder in ("tools", "tools/graphs"):
            for args in (("--dry-run",), ()):
                with self.subTest(folder=folder, args=args):
                    self.assertEqual(self.start("plant_graph", "--dir", folder, *args).returncode, 2)

    def test_keywords_are_not_names(self):
        for name in ("class", "import", "lambda"):
            with self.subTest(name):
                self.assertEqual(self.start(name).returncode, 2)


if __name__ == "__main__":
    unittest.main()
