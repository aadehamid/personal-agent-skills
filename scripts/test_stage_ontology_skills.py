"""Exercise portable copying and drift checking against committed Git objects."""

from pathlib import Path, PurePosixPath
import os
import stat
import subprocess
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import sys
import unittest
from unittest import mock

import stage_ontology_skills as stage


class PortableSkills(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.source = self.root / "source"
        self.out = self.root / "release" / "skills"
        self.source.mkdir()
        stage.git(self.source, "init", "-q")
        stage.git(self.source, "config", "core.autocrlf", "false")
        for skill in stage.with_requirements(stage.DEFAULT_SKILLS):
            self.write(f"skills/data/{skill}/SKILL.md", b"# Skill\n")
        self.write("skills/data/rdf-store/docker/private.md", b"Optional file\n")
        self.write("skills/data/ontology-to-lpg/docker/compose.yaml", b"Optional recipe\n")
        self.write("skills/data/rdf-store/scripts/dockerish.py", b"# Still included\n")
        self.write("skills/data/rdf-store/README.md", b"Main text\r\nMore text\r\n")
        self.write("skills/writing/clear-writing/SKILL.md", b"# Writing\n")
        self.write("skills/data/ontology/scripts/check.py", b"#!/usr/bin/env python3\n")
        stage.git(self.source, "add", "--", "skills")
        stage.git(self.source, "update-index", "--chmod=+x", "skills/data/ontology/scripts/check.py")
        self.commit = self.commit_all()

    def write(self, relative, data):
        path = self.source / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def commit_all(self):
        stage.git(self.source, "-c", "user.name=fixture", "-c", "user.email=fixture@example.org",
                  "commit", "-qm", "Committed fixture")
        return stage.git(self.source, "rev-parse", "HEAD").decode().strip()

    def selected(self, commit=None):
        return stage.selection(self.source, commit or self.commit, stage.DEFAULT_SKILLS)

    def test_copies_only_the_pinned_projection_of_the_main_skills(self):
        self.write("skills/data/ontology/SKILL.md", b"Uncommitted change\n")
        files = self.selected()
        stage.copy(files, self.out)
        stage.check(files, self.out)
        self.assertEqual((self.out / "ontology/SKILL.md").read_bytes(), b"# Skill\n")
        self.assertEqual((self.out / "rdf-store/README.md").read_bytes(), b"Main text\r\nMore text\r\n")
        self.assertTrue((self.out / "rdf-store/scripts/dockerish.py").is_file())
        self.assertFalse((self.out / "rdf-store/docker").exists())
        self.assertFalse((self.out / "ontology-to-lpg/docker").exists())
        if os.name != "nt":
            self.assertTrue((self.out / "ontology/scripts/check.py").stat().st_mode & 0o100)
        with self.assertRaisesRegex(ValueError, "already exists"):
            stage.copy(files, self.out)

    def test_reports_extra_missing_and_changed_files(self):
        files = self.selected()
        stage.copy(files, self.out)
        unexpected = self.out / "unrecorded.py"
        unexpected.touch()
        with self.assertRaisesRegex(ValueError, "Extra files: unrecorded.py"):
            stage.check(files, self.out)
        unexpected.unlink()
        skill = self.out / "ontology/SKILL.md"
        skill.write_bytes(b"Changed")
        with self.assertRaisesRegex(ValueError, "File differs from the portable source"):
            stage.check(files, self.out)
        skill.unlink()
        with self.assertRaisesRegex(ValueError, "Missing files: ontology/SKILL.md"):
            stage.check(files, self.out)

    @unittest.skipIf(os.name == "nt", "Windows does not preserve Git executable modes on disk")
    def test_reports_a_changed_executable_mode_and_symlink(self):
        files = self.selected()
        stage.copy(files, self.out)
        script = self.out / "ontology/scripts/check.py"
        script.chmod(0o644)
        with self.assertRaisesRegex(ValueError, "Executable bit differs"):
            stage.check(files, self.out)
        script.chmod(0o755)
        (self.out / "ref").symlink_to(script)
        with self.assertRaisesRegex(ValueError, "Unexpected file type: ref"):
            stage.check(files, self.out)

    def test_a_skill_brings_along_the_skills_its_scripts_import(self):
        for skill in ("rdf-store", "ontology-to-lpg"):
            self.assertLessEqual({"ontology", "ontology-validation"}, set(stage.with_requirements([skill])), skill)
        self.assertEqual(set(stage.with_requirements(["ontology-visualization"])),
                         {"ontology-visualization", "ontology-engineering", "ontology-discovery"})

    def test_the_default_copy_of_this_repository_holds_what_the_viewer_loads(self):
        repo = Path(stage.__file__).resolve().parents[1]
        files = stage.selection(repo, stage.git(repo, "rev-parse", "HEAD").decode().strip(), stage.DEFAULT_SKILLS)
        self.assertIn("ontology-engineering/scripts/reader.py", files)      # claim_view.py imports it
        self.assertIn("ontology-discovery/scripts/trace_claim.py", files)   # and reader.py imports this one

    def test_cli_copies_the_named_skill_then_checks_for_drift(self):
        command = [sys.executable, str(Path(stage.__file__)), "--source", str(self.source),
                   "--out", str(self.out), "--commit", self.commit, "--skill", "clear-writing"]
        self.assertEqual(subprocess.run(command, capture_output=True).returncode, 0)
        self.assertEqual((self.out / "clear-writing/SKILL.md").read_bytes(), b"# Writing\n")
        self.assertEqual(subprocess.run(command + ["--check"], capture_output=True).returncode, 0)
        (self.out / "clear-writing" / "spare").mkdir()
        failed = subprocess.run(command + ["--check"], capture_output=True, text=True)
        self.assertEqual(failed.returncode, 1)
        self.assertIn("Extra directory: clear-writing/spare", failed.stderr)

    def test_directory_errors_do_not_pass_the_check(self):
        files = self.selected()
        stage.copy(files, self.out)
        with mock.patch.object(Path, "iterdir", side_effect=PermissionError):
            with self.assertRaises(PermissionError):
                stage.check(files, self.out)

    def test_git_repository_environment_cannot_override_selected_source(self):
        decoy = self.root / "decoy"
        decoy.mkdir()
        stage.git(decoy, "init", "-q")
        with mock.patch.dict(os.environ, {"GIT_DIR": str(decoy / ".git"), "GIT_WORK_TREE": str(decoy)}):
            self.assertIn("ontology/SKILL.md", self.selected())
            stage.git(self.source, "config", "fixture.only", "selected")
        self.assertEqual(stage.git(self.source, "config", "fixture.only").strip(), b"selected")
        self.assertNotIn(b"fixture", (decoy / ".git/config").read_bytes())

    def test_case_collision_and_windows_unsafe_path_are_refused(self):
        blob = stage.git(self.source, "rev-parse", f"{self.commit}:skills/data/ontology/SKILL.md").decode().strip()
        for path in ("Notes.md", "notes.md"):
            stage.git(self.source, "update-index", "--add", "--cacheinfo",
                      f"100644,{blob},skills/data/ontology/{path}")
        with self.assertRaisesRegex(ValueError, "case-insensitive"):
            self.selected(self.commit_all())
        stage.git(self.source, "update-index", "--force-remove", "skills/data/ontology/notes.md")
        stage.git(self.source, "update-index", "--add", "--cacheinfo",
                  f"100644,{blob},skills/data/ontology/AUX.txt")
        with self.assertRaisesRegex(ValueError, "Unsafe path"):
            self.selected(self.commit_all())

    def test_windows_device_names_and_unicode_aliases_are_refused(self):
        for name in ("CONIN$", "CONOUT$.txt", "AUX .txt", "COM².yaml"):
            with self.subTest(name=name):
                with self.assertRaisesRegex(ValueError, "Unsafe path"):
                    stage.check_source_path(PurePosixPath("ontology", name), {})
        seen = {}
        stage.check_source_path(PurePosixPath("ontology/\u0130\u0316.md"), seen)
        with self.assertRaisesRegex(ValueError, "case-insensitive"):
            stage.check_source_path(PurePosixPath("ontology/i\u0316\u0307.md"), seen)

    def test_windows_reparse_entries_are_rejected_before_traversal(self):
        files = self.selected()
        stage.copy(files, self.out)
        original = Path.lstat
        for junction, error in ((self.out, "existing skills directory"),
                                (self.out / "ontology", "Unexpected file type: ontology")):
            with self.subTest(junction=junction):
                def lstat(path):
                    if path == junction:
                        return SimpleNamespace(st_mode=stat.S_IFDIR, st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT)
                    return original(path)

                with mock.patch.object(Path, "lstat", lstat):
                    with self.assertRaisesRegex(ValueError, error):
                        stage.check(files, self.out)

    @unittest.skipUnless(os.name == "nt", "Requires an NTFS junction")
    def test_real_windows_junction_is_refused_as_copy_and_check_root(self):
        import _winapi

        target = self.root / "actual"
        files = self.selected()
        stage.copy(files, target)
        self.out.parent.mkdir()
        _winapi.CreateJunction(str(target), str(self.out))
        try:
            with self.assertRaisesRegex(ValueError, "existing skills directory"):
                stage.check(files, self.out)
            with self.assertRaisesRegex(ValueError, "already exists"):
                stage.copy(files, self.out)
        finally:
            self.out.rmdir()
        stage.check(files, target)

    def test_a_hex_named_ref_does_not_count_as_the_pinned_commit(self):
        name = "a" * 40
        stage.git(self.source, "update-ref", "refs/heads/" + name, self.commit)
        with self.assertRaisesRegex(ValueError, "must identify (a|the) commit"):
            self.selected(name)

    def test_selection_rejects_non_commit_objects_and_symlinks(self):
        tree = stage.git(self.source, "rev-parse", self.commit + "^{tree}").decode().strip()
        with self.assertRaisesRegex(ValueError, "must identify a commit"):
            self.selected(tree)
        if os.name == "nt":
            return
        path = self.source / "skills/data/ontology/link"
        path.symlink_to("SKILL.md")
        stage.git(self.source, "add", "--", str(path))
        with self.assertRaisesRegex(ValueError, "regular tracked skill file"):
            self.selected(self.commit_all())

    def test_invalid_destinations_fail_without_writing(self):
        files = self.selected()
        existing = self.root / "existing.txt"
        existing.write_bytes(b"keep")
        with self.assertRaisesRegex(ValueError, "already exists"):
            stage.copy(files, existing)
        self.assertEqual(existing.read_bytes(), b"keep")
        with self.assertRaisesRegex(ValueError, "existing skills directory"):
            stage.check(files, existing)
        with self.assertRaisesRegex(ValueError, "parent-directory"):
            stage.copy(files, self.root / "bad/../other")
        self.assertFalse((self.root / "bad").exists())

    def test_rejects_short_revisions_and_missing_skill_entry_points(self):
        with self.assertRaisesRegex(ValueError, "full source commit SHA"):
            self.selected(self.commit[:12])
        with self.assertRaisesRegex(ValueError, "Missing skill entry point"):
            stage.selection(self.source, self.commit, ("ontology-change",))

    def test_the_personal_calibration_is_never_copied(self):
        self.write("skills/writing/clear-writing/calibration.md", b"What I like\n")
        self.write("skills/writing/clear-writing/references/calibrate.md", b"How to calibrate\n")
        stage.git(self.source, "add", "--", "skills")
        files = stage.selection(self.source, self.commit_all(), ["clear-writing"])
        self.assertEqual(sorted(files), ["clear-writing/SKILL.md", "clear-writing/references/calibrate.md"])

    def test_ontology_change_brings_the_skills_it_links_into(self):
        self.write("skills/data/ontology-change/SKILL.md", b"# Change\n")
        stage.git(self.source, "add", "--", "skills")
        commit = self.commit_all()
        files = stage.selection(self.source, commit, ("ontology-change",))
        for skill in ("ontology-change", "ontology", "ontology-to-lpg", "ontology-validation", "rdf-store"):
            self.assertIn(f"{skill}/SKILL.md", files)
        self.assertNotIn("ontology-visualization/SKILL.md", files)
        self.assertEqual(stage.with_requirements(("ontology", "ontology-change")),
                         ("ontology", "ontology-change", "ontology-to-lpg", "ontology-validation", "rdf-store"))
        self.assertEqual(stage.with_requirements(("ontology-to-lpg",)),
                         ("ontology-to-lpg", "ontology", "ontology-validation"))
        self.assertEqual(stage.with_requirements(("rdf-store",)), ("rdf-store", "ontology-validation", "ontology"))
        self.assertEqual(set(stage.with_requirements(("ontology-lifecycle",))), {
            "ontology-lifecycle", "ontology-change", "ontology-discovery", "ontology", "ontology-to-lpg",
            "ontology-validation", "rdf-store"})
        files = stage.selection(self.source, commit, ("ontology-to-lpg",))
        self.assertEqual({path.split("/")[0] for path in files}, {"ontology-to-lpg", "ontology", "ontology-validation"})


if __name__ == "__main__":
    unittest.main()
