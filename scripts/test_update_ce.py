"""Exercise CE sync against a fake clone, fake git and disposable agent roots."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


SCRIPT = Path(__file__).with_name("update-ce.sh").resolve()


class UpdateCE(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.src = self.home / "Projects/compound-engineering-plugin/skills"
        self.src.mkdir(parents=True)
        (self.src.parent / ".git").mkdir()
        (self.src.parent / "package.json").write_text('{"version":"1.0"}')
        self.shared = self.home / ".agents/skills"
        self.agent = self.home / ".claude/skills"
        self.shared.mkdir(parents=True)
        self.agent.mkdir(parents=True)
        git = self.home / "git"
        git.write_text("#!/bin/sh\necho fixture\n")
        git.chmod(0o755)
        self.skill(self.src, "ce-plan")

    @staticmethod
    def skill(root, name):
        folder = root / name
        folder.mkdir()
        (folder / "SKILL.md").write_text(f"---\nname: {name}\n---\nOriginal\n")
        return folder

    def sync(self, *args):
        env = {"HOME": str(self.home), "PATH": f"{self.home}:{os.environ['PATH']}"}
        return subprocess.run(["bash", str(SCRIPT), *args], env=env, check=True,
                              capture_output=True, text=True).stdout

    def test_unmanaged_collisions_are_never_replaced_or_linked(self):
        for name in ("ce-plan", "ce-other", "ce-missing"):
            if name != "ce-plan":
                self.skill(self.src, name)
            local = self.skill(self.shared, name)
            (local / "notes").write_text("keep")
        (self.shared / "ce-other/SKILL.md").write_text("---\nname: mine\n---\n")
        (self.shared / "ce-missing/SKILL.md").unlink()
        self.sync()
        for name in ("ce-plan", "ce-other", "ce-missing"):
            self.assertEqual((self.shared / name / "notes").read_text(), "keep")
            self.assertFalse((self.agent / name).is_symlink())

    def test_unmanaged_retired_names_survive(self):
        for name in ("ce-local", "lfg", "wtf"):
            self.skill(self.shared, name)
            (self.agent / name).symlink_to(self.shared / name)
        self.sync()
        for name in ("ce-local", "lfg", "wtf"):
            self.assertTrue((self.agent / name / "SKILL.md").is_file())

    def test_agent_sharing_the_same_folder_needs_no_second_link(self):
        self.agent.rmdir()
        self.agent.symlink_to(self.shared)
        self.assertNotIn(f"would link {self.agent}/ce-plan", self.sync("--dry-run"))
        self.assertNotIn(f"skip {self.agent}/ce-plan", self.sync())
        self.assertTrue((self.agent / "ce-plan/SKILL.md").is_file())

    def test_managed_copy_updated_then_retired(self):
        self.sync("--dry-run")
        self.assertFalse((self.shared / "ce-plan").exists())
        self.sync()
        source = self.src / "ce-plan"
        (source / "new").write_text("new")
        self.sync()
        self.assertEqual((self.agent / "ce-plan/new").read_text(), "new")
        shutil.rmtree(source)
        self.sync("--dry-run")
        self.assertTrue((self.agent / "ce-plan/new").exists())
        self.sync()
        self.assertFalse((self.shared / "ce-plan").exists())
        self.assertFalse((self.agent / "ce-plan").is_symlink())

    def test_local_changes_survive_refresh_and_retirement(self):
        self.skill(self.src, "ce-edit")
        self.sync()
        note = self.shared / "ce-plan/notes"
        note.write_text("local")
        edited = self.shared / "ce-edit/SKILL.md"
        edited.write_text("custom")
        self.sync()
        self.assertEqual(note.read_text(), "local")
        self.assertEqual(edited.read_text(), "custom")
        for name in ("ce-plan", "ce-edit"):
            shutil.rmtree(self.src / name)
        self.sync()
        self.assertEqual(note.read_text(), "local")
        self.assertEqual(edited.read_text(), "custom")

    def test_non_skill_entry_retires_managed_copy(self):
        self.sync()
        (self.src / "ce-plan/SKILL.md").unlink()
        (self.src / "ce-plan/DEPRECATED.md").touch()
        self.sync()
        self.assertFalse((self.shared / "ce-plan").exists())
        self.assertFalse((self.agent / "ce-plan").is_symlink())

    def test_links_stay_relative_to_real_home(self):
        alias = self.home / "alias"
        alias.symlink_to(self.home)
        self.home = alias
        self.sync()
        self.assertEqual(os.readlink(self.agent / "ce-plan"), "../../.agents/skills/ce-plan")

    def test_reject_unknown_arguments_before_sync(self):
        for args in [("--dryrun",), ("--help",), ("bad", "--dry-run"), ("--dry-run", "bad")]:
            with self.subTest(args=args), self.assertRaises(subprocess.CalledProcessError):
                self.sync(*args)
        self.assertFalse((self.shared / "ce-plan").exists())

    def test_restore_on_rename_error_or_interrupt(self):
        from unittest.mock import patch
        from ce_sync import install
        self.sync()
        dest = self.shared / "ce-plan"
        source = self.src / "ce-plan"
        before = (dest / "SKILL.md").read_bytes()
        (source / "SKILL.md").write_text("replacement")
        original = Path.rename
        for name, failure in [("new", OSError), ("new", KeyboardInterrupt), ("ce-plan", OSError), ("new", SystemExit)]:
            def fail_once(path, target):
                if path.name == name:
                    raise failure("injected")
                return original(path, target)

            with self.subTest(name=name, failure=failure):
                with patch.object(Path, "rename", fail_once), self.assertRaisesRegex(failure, "injected"):
                    install(source, dest)
                self.assertEqual(list(self.shared.iterdir()), [dest])
                self.assertEqual((dest / "SKILL.md").read_bytes(), before)

    def test_interrupted_unlink_can_retry_retirement(self):
        from unittest.mock import patch
        from ce_sync import sync
        self.sync()
        shutil.rmtree(self.src / "ce-plan")
        with patch.object(Path, "unlink", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            sync(self.src, self.shared, False, [self.agent])
        self.assertTrue((self.agent / "ce-plan/SKILL.md").is_file())
        self.sync()
        self.assertFalse((self.agent / "ce-plan").is_symlink())

    def test_partial_removal_never_blocks_reinstall(self):
        from unittest.mock import patch
        from ce_sync import sync, RECEIPT
        self.sync()
        shutil.rmtree(self.src / "ce-plan")

        def interrupt(path):
            for receipt in Path(path).rglob(RECEIPT):
                receipt.unlink()
            raise KeyboardInterrupt

        with patch.object(shutil, "rmtree", interrupt), self.assertRaises(KeyboardInterrupt):
            sync(self.src, self.shared, False, [self.agent])
        self.assertFalse((self.shared / "ce-plan").exists())
        self.assertFalse((self.agent / "ce-plan").is_symlink())
        (self.skill(self.src, "ce-plan") / "new").touch()
        self.sync()
        self.assertTrue((self.agent / "ce-plan/new").is_file())

    def test_failed_swap_keeps_recoverable_copy(self):
        from unittest.mock import patch
        from ce_sync import install
        self.sync()
        original = Path.rename

        def fail_after_backup(path, target):
            if path.name in ("new", "old"):
                raise OSError("simulated rename failure")
            return original(path, target)

        before = (self.shared / "ce-plan/SKILL.md").read_bytes()
        (self.src / "ce-plan/SKILL.md").write_text("replacement")
        with patch.object(Path, "rename", fail_after_backup), self.assertRaises(OSError):
            install(self.src / "ce-plan", self.shared / "ce-plan")
        saved, = self.shared.glob(".ce-backup-*/old/SKILL.md")
        self.assertEqual(saved.read_bytes(), before)

    def test_foreign_links_are_not_replaced_or_propagated(self):
        (self.shared / "ce-plan").symlink_to(self.home / "elsewhere")
        self.skill(self.src, "ce-second")
        (self.agent / "ce-second").symlink_to(self.home / "missing")
        self.sync()
        self.assertFalse((self.agent / "ce-plan").is_symlink())
        self.assertEqual(os.readlink(self.agent / "ce-second"), str(self.home / "missing"))


if __name__ == "__main__":
    unittest.main()
