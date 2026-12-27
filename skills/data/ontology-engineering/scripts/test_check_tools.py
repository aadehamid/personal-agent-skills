"""Tests for check_tools.py: real git checkouts and staged packages in temporary folders. Run from this folder:

    uv run --no-project --python=">=3.11" python -m unittest test_check_tools
"""
import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import check_tools  # noqa: E402

IDENTITY = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com", "GIT_COMMITTER_NAME": "t",
            "GIT_COMMITTER_EMAIL": "t@example.com", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull}


class Host(unittest.TestCase):
    """A checkout with two skills, and an agent's skills folder beside it."""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.dir, ignore_errors=True)
        self.repo = self.dir / "repo"
        self.git("init", "-q", str(self.repo), at=self.dir)
        for name in ("ontology", "ontology-validation"):
            self.put(f"skills/{name}/SKILL.md", f"# {name}\n")
        self.first = self.commit("Add two skills")
        self.skills = self.repo / "skills"

    def git(self, *args, at=None):
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")} | IDENTITY
        return subprocess.run(["git", "-C", str(at or self.repo), *args], check=True, capture_output=True, env=env).stdout.decode()

    def put(self, name, text):
        path = self.repo / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")

    def commit(self, subject):
        self.git("add", "-A")
        self.git("commit", "-q", "-m", subject)
        return self.git("rev-parse", "HEAD").strip()

    def profile(self, **versions):
        path = self.dir / "tools.toml"
        path.write_text("tools = 'ontology-tools/1'\n" + "".join(
            f"[[skill]]\nname = '{n.replace('_', '-')}'\nversion = '{v}'\n" for n, v in versions.items()), encoding="utf-8")
        return path

    def check(self, profile, skills=None):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = check_tools.main([str(profile), "--skills", str(skills or self.skills)])
        return code, out.getvalue().splitlines(), err.getvalue()


class Checkout(Host):
    def test_the_recorded_commit_is_the_installed_one(self):
        code, out, _ = self.check(self.profile(ontology=self.first, ontology_validation=self.first[:12]))
        self.assertEqual((code, out), (0, [f"SAME ontology: {self.first[:12]}", f"SAME ontology-validation: {self.first[:12]}"]))

    def test_a_change_to_one_skill_is_told_with_its_commits_and_the_other_only_moved(self):
        self.put("skills/ontology/SKILL.md", "# ontology\nA new rule.\n")
        self.put("skills/ontology/rule.md", "More.\n")
        now = self.commit("Ask for the targets of each grant")
        code, out, _ = self.check(self.profile(ontology=self.first, ontology_validation=self.first))
        self.assertEqual(code, 1)
        self.assertEqual(out[:3], [f"CHANGED ontology: recorded {self.first[:12]}, installed {now[:12]}; 2 files differ",
                                   "  Ask for the targets of each grant",
                                   f"MOVED ontology-validation: recorded {self.first[:12]}, installed {now[:12]}; "
                                   "the skill's files are the same"])
        self.assertTrue(out[-1].startswith("NEXT "))
        self.assertEqual(self.check(self.profile(ontology_validation=self.first))[0], 0)

    def test_work_that_is_not_committed_counts(self):
        for name, count in (("SKILL.md", 1), ("new.md", 2)):
            self.put(f"skills/ontology/{name}", "Edited.\n")
            code, out, _ = self.check(self.profile(ontology=self.first))
            self.assertEqual(code, 1)
            self.assertIn(f"{count} file{'s' * (count > 1)} differ{'s' * (count == 1)}, with changes that are not committed", out[0])

    def test_a_long_history_is_cut_and_says_so(self):
        for i in range(12):
            self.put("skills/ontology/SKILL.md", f"{i}\n")
            self.commit(f"Step {i}")
        out = self.check(self.profile(ontology=self.first))[1]
        self.assertEqual((out[1], out[10], out[11]), ("  Step 11", "  Step 2", "  ... and 2 more commits"))

    def test_a_link_in_the_agents_folder_leads_to_the_checkout(self):
        agent = self.dir / "agent"
        agent.mkdir()
        try:
            (agent / "ontology").symlink_to(self.skills / "ontology", target_is_directory=True)
        except OSError:
            self.skipTest("this account may not make links")
        self.assertEqual(self.check(self.profile(ontology=self.first), agent)[:2], (0, [f"SAME ontology: {self.first[:12]}"]))

    def test_a_hook_variable_does_not_lead_to_another_repository(self):
        other = self.dir / "other"
        self.git("init", "-q", str(other), at=self.dir)
        before = os.environ.get("GIT_DIR")
        os.environ["GIT_DIR"] = str(other / ".git")
        try:
            self.assertEqual(self.check(self.profile(ontology=self.first))[0], 0)
        finally:
            os.environ.pop("GIT_DIR") if before is None else os.environ.update(GIT_DIR=before)


class NotKnown(Host):
    def test_what_cannot_be_compared_is_unknown_and_never_the_same(self):
        for version in ("the commit you installed", "f" * 40, "1.2.0", "--help", "HEAD"):
            with self.subTest(version):
                code, out, _ = self.check(self.profile(ontology=version))
                self.assertEqual(code, 1)
                self.assertTrue(out[0].startswith("UNKNOWN ontology: "), out)

    def test_a_copied_skill_is_unknown_even_inside_another_repository(self):
        shutil.copytree(self.skills / "ontology", self.dir / "copies" / "ontology")
        shutil.copytree(self.skills / "ontology", self.repo / "agent" / "ontology")
        for skills in (self.dir / "copies", self.repo / "agent"):
            code, out, _ = self.check(self.profile(ontology=self.first), skills)
            self.assertEqual((code, out[0].split(":")[0]), (1, "UNKNOWN ontology"))

    def test_a_missing_skill_and_one_the_profile_leaves_out(self):
        code, out, _ = self.check(self.profile(ontology_change=self.first))
        self.assertEqual(code, 1)
        self.assertEqual(out[0], f"MISSING ontology-change: recorded {self.first}")
        self.assertIn("NOT LISTED ontology: installed, and the profile does not name it", out)

    def test_other_tools_are_named_as_not_checked(self):
        profile = self.profile(ontology=self.first)
        with profile.open("a", encoding="utf-8") as f:
            f.write("[[checker]]\nname = 'crosshair'\nversion = '0.0.118'\n")
        code, out, _ = self.check(profile)
        self.assertEqual((code, out[-1]), (0, "NOT CHECKED checker crosshair: recorded 0.0.118"))

    def test_a_profile_or_folder_that_cannot_be_used(self):
        good = self.profile(ontology=self.first)
        self.assertEqual(self.check(good, self.dir / "none")[0], 2)
        good.write_text("tools = 1\n", encoding="utf-8")
        code, out, err = self.check(good)
        self.assertEqual((code, out, err[:6]), (2, [], "ERROR "))


class Package(Host):
    def test_a_staged_package_gives_its_own_version(self):
        package = self.dir / "package"
        shutil.copytree(self.skills, package / "skills")
        (package / "candidate.json").write_text(json.dumps({"version": "1.4.0"}), encoding="utf-8")
        self.assertEqual(self.check(self.profile(ontology="1.4.0"), package / "skills")[:2], (0, ["SAME ontology: 1.4.0", "NOT LISTED ontology-validation: installed, and the profile does not name it"]))
        code, out, _ = self.check(self.profile(ontology="1.3.0"), package / "skills")
        self.assertEqual((code, out[0]), (1, "CHANGED ontology: recorded 1.3.0, installed 1.4.0"))


class Command(unittest.TestCase):
    def test_it_finds_the_skills_beside_its_own_and_writes_nothing(self):
        with tempfile.TemporaryDirectory() as folder:
            profile = Path(folder) / "tools.toml"
            profile.write_text("tools = 'ontology-tools/1'\n[[skill]]\nname = 'ontology'\nversion = 'x'\n", encoding="utf-8")
            r = subprocess.run([sys.executable, str(HERE / "check_tools.py"), "tools.toml"], cwd=folder, capture_output=True,
                               text=True, encoding="utf-8")
            self.assertEqual((r.returncode, r.stdout.split(":")[0], r.stderr), (1, "UNKNOWN ontology", ""))
            self.assertEqual(os.listdir(folder), ["tools.toml"])


if __name__ == "__main__":
    unittest.main()
