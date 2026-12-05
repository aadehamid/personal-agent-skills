"""Exercise portable copying and drift checking against committed Git objects."""

from pathlib import Path
import os
import subprocess
from tempfile import TemporaryDirectory
import unittest

import stage_ontology_skills as stage


class PortableSkills(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.source = self.root / "source"
        self.out = self.root / "release" / "skills"
        subprocess.run(["git", "init", "-q", str(self.source)], check=True)
        stage.git(self.source, "config", "core.autocrlf", "false")
        for skill in stage.DEFAULT_SKILLS:
            self.write(f"skills/data/{skill}/SKILL.md", b"# Skill\n")
        self.write("skills/data/rdf-store/docker/private.md", b"Optional file\n")
        self.write("skills/data/ontology-to-lpg/docker/compose.yaml", b"Optional recipe\n")
        self.write("skills/data/rdf-store/scripts/dockerish.py", b"# Still included\n")
        self.write("skills/data/rdf-store/README.md", b"Main text\r\n"
                   + stage.SECTION_START + b"\r\nOptional reference\r\n"
                   + stage.SECTION_END + b"\r\nMore text\r\n")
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

    def test_rejects_an_incomplete_provisioning_section(self):
        path = "skills/data/ontology-to-lpg/references/run-config.md"
        self.write(path, b"Text\n" + stage.SECTION_START + b"\nTruncated section\n")
        stage.git(self.source, "add", "--", path)
        with self.assertRaisesRegex(ValueError, "one complete provisioning section"):
            self.selected(self.commit_all())

    def test_rejects_short_revisions_and_missing_skill_entry_points(self):
        with self.assertRaisesRegex(ValueError, "full source commit SHA"):
            self.selected(self.commit[:12])
        with self.assertRaisesRegex(ValueError, "Missing skill entry point"):
            stage.selection(self.source, self.commit, ("ontology-change",))


if __name__ == "__main__":
    unittest.main()
