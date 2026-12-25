#!/usr/bin/env python3
"""Tests for scripts/link-skills.sh --global, run against a throwaway HOME: --dry-run changes nothing,
the snippet reaches GEMINI.md and .goosehints once, a real file where the split's link goes is kept, and an
install made before the markers existed is not appended again."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(REPO, "scripts", "link-skills.sh")
SNIPPET = os.path.join(REPO, "config", "global-snippet.md")
MARKERS = [line.strip() for line in Path(SNIPPET).read_text().splitlines() if line.startswith("<!-- way-of-working-snippet:")]


def run(home, *args, glob=True, tools=None):
    env = {k: v for k, v in os.environ.items() if k not in ("BASH_ENV", "ENV")}
    env["HOME"] = home
    if tools:
        env["PATH"] = str(tools) + os.pathsep + env["PATH"]
    return subprocess.run(["bash", SCRIPT, *(["--global"] if glob else []), *args], env=env, capture_output=True, text=True,
                          stdin=subprocess.DEVNULL, check=True).stdout


def tree(home):
    out = []
    for root, dirs, files in os.walk(home):
        for name in dirs + files:
            path = os.path.join(root, name)
            if os.path.islink(path):
                state = ("link", os.readlink(path))
            elif os.path.isfile(path):
                state = ("file", Path(path).read_bytes(), os.stat(path).st_mode)
            else:
                state = ("dir", os.stat(path).st_mode)
            out.append((os.path.relpath(path, home), state))
    return sorted(out)


def agent_root(home, root, filename, text=""):
    """An agent folder as npx skills leaves it: a skills folder holding a link into ~/.agents/skills."""
    skills = os.path.join(home, root, "skills")
    os.makedirs(skills)
    os.symlink(os.path.relpath(os.path.join(home, ".agents", "skills", "x"), skills), os.path.join(skills, "x"))
    path = os.path.join(home, root, filename)
    with open(path, "w") as f:
        f.write(text)
    return path


class LinkSkillsGlobal(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = os.path.realpath(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_link_uses_physical_parents_but_keeps_shared_link(self):
        home = Path(self.home)
        physical = home / "storage/deep/agent"
        physical.mkdir(parents=True)
        (home / ".claude").symlink_to(physical)
        (home / ".agents").symlink_to(home / "storage")
        run(self.home)
        link = physical / "skills/clear-writing"
        self.assertTrue((link / "SKILL.md").is_file())
        self.assertEqual(os.readlink(link), "../../../skills/clear-writing")
        self.assertTrue((home / ".agents/poteto-mode-split.md").samefile(
            Path(REPO) / "config/poteto-mode-split.md"))

    def test_agent_is_rediscovered_after_linking_through_an_alias(self):
        home = Path(self.home)
        (home / "storage").mkdir()
        (home / ".agents").symlink_to(home / "storage")
        agent = home / ".gemini/skills"
        agent.mkdir(parents=True)
        target = agent.parent / "GEMINI.md"
        target.touch()
        (agent / "clear-writing").symlink_to("../../.agents/skills/clear-writing")
        run(self.home, glob=False)
        run(self.home)
        self.assertIn(MARKERS[0], target.read_text())

    def test_agent_and_shared_folder_can_be_the_same_directory(self):
        home = Path(self.home)
        shared = home / ".agents/skills"
        shared.mkdir(parents=True)
        (home / ".claude").mkdir()
        (home / ".claude/skills").symlink_to(shared)
        run(self.home, glob=False)
        self.assertTrue((shared / "clear-writing/SKILL.md").is_file())

    def test_case_alias_cannot_overwrite_shared_link(self):
        home = Path(self.home)
        shared = home / ".agents/skills"
        shared.mkdir(parents=True)
        alias = home / ".AGENTS/skills"
        if not alias.exists():
            alias.parent.symlink_to(shared.parent)
        (home / ".claude").mkdir()
        (home / ".claude/skills").symlink_to(alias)
        run(self.home, glob=False)
        self.assertTrue((shared / "clear-writing/SKILL.md").is_file())

    def test_real_agent_target_discovered_only_once(self):
        home = Path(self.home)
        agent_root(self.home, "elsewhere", "AGENTS.md")
        (home / ".claude").symlink_to(home / "elsewhere")
        self.assertIn("agent folders: 1\n", run(self.home, "--dry-run", glob=False))

    def test_non_searchable_subfolder_does_not_abort_discovery(self):
        folder = Path(self.home) / "private"
        folder.mkdir()
        (folder / "file").touch()
        folder.chmod(0o400)
        try:
            self.assertIn("agent folders: 1\n", run(self.home, "--dry-run", glob=False))
        finally:
            folder.chmod(0o700)

    def test_shared_directory_link_does_not_make_parent_an_agent(self):
        home = Path(self.home)
        shared = home / ".agents/skills"
        shared.mkdir(parents=True)
        (home / ".claude").mkdir()
        (home / ".claude/skills").symlink_to(str(shared) + "/")
        (home / "AGENTS.md").write_text("unrelated")
        run(self.home)
        self.assertEqual((home / "AGENTS.md").read_text(), "unrelated")
        self.assertFalse((home / ".claude/clear-writing").is_symlink())

    def test_trailing_slash_on_a_skill_link_still_identifies_an_agent(self):
        home = Path(self.home)
        agent = home / ".test/skills"
        agent.mkdir(parents=True)
        (agent / "clear-writing").symlink_to("../../.agents/skills/clear-writing/")
        run(self.home, glob=False)
        self.assertTrue((agent / "ontology/SKILL.md").is_file())

    def test_internal_alias_is_not_an_agent(self):
        home = Path(self.home)
        (home / ".agents").symlink_to(home / "storage")
        shared = home / "storage/skills"
        shared.mkdir(parents=True)
        (shared / "alias").symlink_to("clear-writing")
        (home / "storage/AGENTS.md").write_text("unrelated")
        run(self.home)
        self.assertEqual((home / "storage/AGENTS.md").read_text(), "unrelated")

    def test_discovered_folder_with_spaces_is_one_path(self):
        target = Path(agent_root(self.home, ".agent profile", "AGENTS.md"))
        unrelated = Path(self.home) / "AGENTS.md"
        unrelated.write_text("leave alone")
        run(self.home)
        self.assertEqual(unrelated.read_text(), "leave alone")
        self.assertIn(MARKERS[0], target.read_text())

    def test_dry_run_on_an_empty_home_changes_nothing(self):
        for glob in (True, False):
            with tempfile.TemporaryDirectory() as tools:
                uv = Path(tools) / "uv"
                uv.write_text("#!/bin/sh\nexit 99\n")
                uv.chmod(0o755)
                output = run(self.home, "--dry-run", "--tools", glob=glob, tools=tools)
            self.assertIn("would: uv tool install", output)
            self.assertNotIn("installed tool", output)
            self.assertNotIn("linked clear-writing", output)
            self.assertEqual(tree(self.home), [], f"--global={glob}")

    def test_dry_run_on_a_configured_home_changes_nothing(self):
        agent_root(self.home, ".gemini", "GEMINI.md", "# Mine\n")
        before = tree(self.home)
        for glob in (True, False):
            run(self.home, "--dry-run", glob=glob)
            self.assertEqual(tree(self.home), before, f"--global={glob}")

    def test_gemini_and_goose_get_each_section_once(self):
        gemini = agent_root(self.home, ".gemini", "GEMINI.md")
        goose = agent_root(self.home, os.path.join(".config", "goose"), ".goosehints")
        run(self.home)
        run(self.home)
        for path in (gemini, goose):
            text = Path(path).read_text()
            for marker in MARKERS:
                self.assertEqual(text.count(marker), 1, f"{marker} in {path}")

    def test_an_agents_md_reachable_by_two_spellings_gets_each_section_once(self):
        path = agent_root(self.home, os.path.join(".pi", "agent"), "AGENTS.md")
        run(self.home)
        text = Path(path).read_text()
        for marker in MARKERS:
            self.assertEqual(text.count(marker), 1, marker)

    def test_the_split_is_linked_and_a_real_file_there_is_kept(self):
        run(self.home)
        link = os.path.join(self.home, ".agents", "poteto-mode-split.md")
        self.assertEqual(os.path.realpath(link), os.path.realpath(os.path.join(REPO, "config", "poteto-mode-split.md")))

        os.remove(link)
        with open(link, "w") as f:
            f.write("mine\n")
        run(self.home)
        self.assertFalse(os.path.islink(link))
        self.assertEqual(Path(link).read_text(), "mine\n")

    def test_an_install_without_markers_is_not_appended_again(self):
        sections = Path(SNIPPET).read_text()
        unmarked = "\n".join(line for line in sections.splitlines() if not line.startswith("<!-- way-of-working-snippet:"))
        path = agent_root(self.home, ".gemini", "GEMINI.md", unmarked + "\n")
        run(self.home)
        self.assertEqual(Path(path).read_text(), unmarked + "\n")


if __name__ == "__main__":
    unittest.main()
