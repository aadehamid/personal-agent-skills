"""Check that each data skill's README lists every file the skill ships.

A file is listed when the README's "## Files" section names it in backticks, by its path from the skill
folder or by a folder that holds it (written with a trailing slash, as `docker/`). The files a skill ships
are the ones Git tracks under its folder.

Run from the repository root: python3 -m unittest discover -s scripts -p test_skill_file_tables.py
"""
from pathlib import Path
import re
import subprocess
import unittest

REPO = Path(__file__).resolve().parent.parent
DATA_SKILLS = REPO / "skills" / "data"


def files_section(readme):
    """The text of the README's "## Files" section, or None when it has none."""
    match = re.search(r"^## Files[ \t]*\n(.*?)(?=^## |\Z)", readme, re.M | re.S)
    return match.group(1) if match else None


def unlisted(readme, files):
    """The files, in order, that the Files section names neither directly nor by a folder that holds them."""
    section = files_section(readme)
    if section is None:
        return list(files)
    named = set(re.findall(r"`([^`\n]+)`", section))
    missing = []
    for path in files:
        parts = path.split("/")
        folders = {"/".join(parts[:i]) + "/" for i in range(1, len(parts))}
        if path not in named and not folders & named:
            missing.append(path)
    return missing


def shipped(skill):
    """The skill's tracked files, as paths from the skill folder."""
    out = subprocess.run(["git", "-C", str(REPO), "ls-files", "-z", "--", str(skill.relative_to(REPO))],
                         capture_output=True, check=True, stdin=subprocess.DEVNULL).stdout
    prefix = skill.relative_to(REPO).as_posix() + "/"
    return sorted(p.decode()[len(prefix):] for p in out.split(b"\0") if p)


class UnlistedTest(unittest.TestCase):
    README = "# skill\n\n## Files\n\n| Path | What |\n|---|---|\n| `SKILL.md` | steps |\n| `docker/` | recipes |\n\n## Status\n\n`scripts/x.py` is planned.\n"

    def test_a_named_file_and_a_file_in_a_named_folder_are_listed(self):
        self.assertEqual(unlisted(self.README, ["SKILL.md", "docker/compose.yaml", "docker/fuseki/Dockerfile"]), [])

    def test_a_file_named_only_outside_the_files_section_is_unlisted(self):
        self.assertEqual(unlisted(self.README, ["SKILL.md", "scripts/x.py"]), ["scripts/x.py"])

    def test_a_folder_named_without_a_trailing_slash_lists_nothing(self):
        self.assertEqual(unlisted(self.README.replace("`docker/`", "`docker`"), ["docker/compose.yaml"]),
                         ["docker/compose.yaml"])

    def test_a_readme_without_a_files_section_lists_nothing(self):
        self.assertEqual(unlisted("# skill\n\n`SKILL.md`\n", ["SKILL.md"]), ["SKILL.md"])


class DataSkillReadmeTest(unittest.TestCase):
    def test_every_data_skill_readme_lists_every_shipped_file(self):
        skills = sorted(p.parent for p in DATA_SKILLS.glob("*/SKILL.md"))
        self.assertTrue(skills, f"no skills found under {DATA_SKILLS}")
        for skill in skills:
            with self.subTest(skill=skill.name):
                files = shipped(skill)
                self.assertTrue(files, f"Git tracks no files under {skill}")
                missing = unlisted((skill / "README.md").read_text(encoding="utf-8"), files)
                self.assertEqual(missing, [], f"{skill.name}/README.md does not list these files in its Files section")


if __name__ == "__main__":
    unittest.main()
