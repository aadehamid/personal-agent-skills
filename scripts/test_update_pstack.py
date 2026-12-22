"""Run the updater only against a disposable home, fake Git and local fixtures."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().with_name("update-pstack.sh")


class Pstack(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.repo = self.home / "Projects/cursor-plugins"
        self.source = self.repo / "pstack/skills/plan"
        self.source.mkdir(parents=True)
        (self.source / "SKILL.md").write_text("plan")
        (self.repo / ".git").mkdir()
        plugin = self.repo / "pstack/.cursor-plugin"
        plugin.mkdir()
        (plugin / "plugin.json").write_text('{"version":"1.0"}')
        self.shared = self.home / ".agents/skills/plan"
        self.agent = self.home / ".claude/skills/plan"
        self.profile = self.home / ".hermes/profiles/work/skills/plan"
        self.profile.parent.mkdir(parents=True)
        git = self.home / "git"
        git.write_text('#!/bin/sh\necho "$*" >> "$HOME/git.log"\necho fixture\n')
        git.chmod(0o755)

    def sync(self, *args, check=True, ascii_locale=False):
        env = {"HOME": str(self.home), "PATH": f"{self.home}:{os.environ['PATH']}"}
        if ascii_locale:
            env.update(LC_ALL="C", PYTHONUTF8="0", PYTHONCOERCECLOCALE="0")
        return subprocess.run(["bash", str(SCRIPT), *args], env=env, check=check,
                              capture_output=True, encoding="utf-8")

    def test_preview_recognizes_utf8_cache_metadata_under_an_ascii_locale(self):
        alias = self.shared.parent / "unslop"
        alias.mkdir(parents=True)
        (alias / "SKILL.md").touch()
        cache = self.home / ".cursor/plugins/cache/vendor/123/1"
        original = cache / "skills/unslop"
        original.mkdir(parents=True)
        manifest = cache / ".cursor-plugin/plugin.json"
        manifest.parent.mkdir()
        for name in ("other", "pstack"):
            with self.subTest(name=name):
                manifest.write_text(f'{{"name":"{name}","description":"café"}}', encoding="utf-8")
                preview = self.sync("--dry-run", ascii_locale=True).stdout
                self.assertEqual(f"would: ln -s {alias} {original}" in preview, name == "pstack", preview)
                self.assertFalse(original.is_symlink())

    def test_bad_arguments_stop_before_git(self):
        for args in [("--dryrun",), ("--help",), ("--dry-run", "extra"), ("bad", "--dry-run")]:
            with self.subTest(args=args):
                self.assertEqual(self.sync(*args, check=False).returncode, 2)
        self.assertFalse((self.home / "git.log").exists())
        self.assertFalse(self.shared.is_symlink())

    def test_retire_when_only_notes_remain(self):
        self.sync("--dry-run")
        self.assertFalse(self.shared.is_symlink())
        self.sync()
        self.assertTrue((self.profile / "SKILL.md").is_file())
        (self.source / "SKILL.md").unlink()
        (self.source / "notes").touch()
        self.sync("--dry-run")
        self.assertTrue(self.agent.is_symlink())
        self.sync()
        for path in [self.shared, self.agent, self.profile]:
            self.assertFalse(path.is_symlink())

    def test_retry_after_agent_unlink_fails(self):
        self.sync()
        shutil.rmtree(self.source)
        blocker = self.home / "rm"
        blocker.write_text('#!/bin/sh\n[ "$1" != "$HOME/.claude/skills/plan" ] || exit 7\nexec /bin/rm "$@"\n')
        blocker.chmod(0o755)
        self.assertEqual(self.sync(check=False).returncode, 7)
        self.assertTrue(self.shared.is_symlink())
        blocker.unlink()
        self.sync()
        for path in [self.shared, self.agent, self.profile]:
            self.assertFalse(path.is_symlink())

    def test_foreign_links_and_real_folders_survive(self):
        self.shared.parent.mkdir(parents=True)
        self.shared.symlink_to(self.home / "foreign")
        self.sync()
        self.assertEqual(os.readlink(self.shared), str(self.home / "foreign"))
        self.assertFalse(self.agent.is_symlink())
        self.shared.unlink()
        self.agent.mkdir()
        self.profile.symlink_to(self.home / "other")
        self.sync()
        shutil.rmtree(self.source)
        self.sync()
        self.assertTrue(self.agent.is_dir())
        self.assertEqual(os.readlink(self.profile), str(self.home / "other"))

    def test_subagent_retirement_and_dry_run_output(self):
        source = self.repo / "pstack/agents/example.md"
        source.parent.mkdir()
        source.write_text("test")
        self.sync()
        link = self.home / ".claude/agents/example.md"
        self.assertTrue(link.samefile(source))
        source.unlink()
        preview = self.sync("--dry-run").stdout
        self.assertIn(f"would: rm {link}", preview)
        self.assertNotIn(f"removed {link}", preview)
        self.assertNotIn("linked 1 pstack", preview)
        self.assertTrue(link.is_symlink())
        source.mkdir()
        self.sync()
        self.assertFalse(link.is_symlink())

    def test_dangling_shared_alias_preview(self):
        self.agent.parent.parent.mkdir()
        self.agent.parent.symlink_to(self.shared.parent)
        preview = self.sync("--dry-run").stdout
        self.assertIn(str(self.shared), preview)
        self.assertNotIn(str(self.agent), preview)
        self.assertFalse(self.shared.parent.exists())

    def test_agent_sharing_the_same_folder_needs_no_second_link(self):
        self.shared.parent.mkdir(parents=True)
        self.agent.parent.parent.mkdir()
        self.agent.parent.symlink_to(self.shared.parent)
        self.assertNotIn(str(self.agent), self.sync("--dry-run").stdout)
        self.assertNotIn(f"skip {self.agent}", self.sync().stdout)
        self.assertTrue(self.agent.samefile(self.source))

    def test_missing_subagents_do_not_create_literal_glob(self):
        self.sync()
        self.assertFalse((self.home / ".claude/agents/*.md").is_symlink())


if __name__ == "__main__":
    unittest.main()
