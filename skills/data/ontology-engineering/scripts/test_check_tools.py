"""Tests for check_tools.py: real git checkouts and staged packages in temporary folders. Run from this folder:

    uv run --no-project --python=">=3.11" python -m unittest test_check_tools
"""
import contextlib
import hashlib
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

    def link(self, path, to):
        try:
            path.symlink_to(to, target_is_directory=to.is_dir())
        except OSError:
            self.skipTest("this account may not make links")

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

    def test_no_setting_of_the_checkout_hides_a_change(self):
        self.put("skills/ontology/rule.py", "pass\n")
        now = self.commit("Add a rule")
        for what in ("assumed", "absent", "replaced"):
            with self.subTest(what):
                if what == "assumed":
                    self.git("update-index", "--assume-unchanged", "skills/ontology/SKILL.md")
                    self.put("skills/ontology/SKILL.md", "Edited.\n")
                elif what == "absent":
                    self.git("update-index", "--skip-worktree", "skills/ontology/rule.py")
                    (self.skills / "ontology" / "rule.py").unlink()
                else:
                    self.git("replace", now, self.first)
                    self.put("skills/ontology/rule.py", "Edited.\n")
                code, out, _ = self.check(self.profile(ontology=now))
                self.assertEqual((code, "; 1 file differs, with changes that are not committed" in out[0]), (1, True), out)
                self.put("skills/ontology/SKILL.md", "# ontology\n")
                self.put("skills/ontology/rule.py", "pass\n")
                self.assertEqual(self.check(self.profile(ontology=now))[0], 0)

    def test_files_that_git_ignores_are_named_and_are_no_change(self):
        self.put(".gitignore", "licensed/\n")
        self.put("skills/ontology/licensed/a.md", "x\n")
        self.assertEqual(self.check(self.profile(ontology=self.first))[1][0], f"SAME ontology: {self.first[:12]}; 1 local file that git ignores")
        self.put("skills/ontology/licensed/b.md", "x\n")
        self.put("skills/ontology/SKILL.md", "Newer.\n")
        out = self.check(self.profile(ontology=self.first))[1]
        self.assertTrue(out[0].endswith("; 1 file differs, with changes that are not committed; 2 local files that git ignores"), out)

    def test_no_program_that_the_checkout_names_is_run(self):
        ran = self.dir / "ran"
        self.put(".gitattributes", "SKILL.md filter=mark diff=mark\n")
        for key in ("core.fsmonitor", "filter.mark.clean", "filter.mark.smudge", "diff.mark.command", "diff.external", "gpg.program", "core.pager"):
            self.git("config", key, f"touch '{ran}'; cat")
        self.git("config", "log.showSignature", "true")
        self.put("skills/ontology/SKILL.md", "Edited.\n")
        code, out, _ = self.check(self.profile(ontology=self.first))
        self.assertEqual((code, out[0].split(";")[1], ran.exists()), (1, " 1 file differs, with changes that are not committed", False))

    def test_a_partial_clone_fetches_nothing(self):
        self.put("skills/ontology/SKILL.md", "Newer.\n")
        now = self.commit("Newer")
        clone = self.dir / "clone"
        self.git("clone", "-q", "--no-hardlinks", str(self.repo), str(clone), at=self.dir)
        self.git("config", "remote.origin.promisor", "true", at=clone)
        self.git("config", "remote.origin.partialclonefilter", "blob:none", at=clone)
        lost = clone / ".git" / "objects" / self.first[:2] / self.first[2:]
        if not lost.exists():       # this git packed the clone
            pack = next((clone / ".git" / "objects" / "pack").glob("*.pack"))
            data = pack.read_bytes()
            for old in pack.parent.glob("pack-*"):
                old.chmod(0o600)
                old.unlink()
            subprocess.run(["git", "-C", str(clone), "unpack-objects", "-q"], input=data, check=True)
        lost.chmod(0o600)
        lost.unlink()
        before = sorted(str(p) for p in (clone / ".git").rglob("*"))
        code, out, _ = self.check(self.profile(ontology=self.first), clone / "skills")
        self.assertEqual((code, out[0]), (1, f"UNKNOWN ontology: installed {now[:12]}; the recorded version names no single commit of that checkout"))
        self.assertEqual(sorted(str(p) for p in (clone / ".git").rglob("*")), before)

    def test_a_branch_or_tag_with_the_name_of_a_commit_does_not_count(self):
        self.git("branch", "cafe1234")
        self.assertEqual(self.check(self.profile(ontology="cafe1234"))[1][0].split(" ")[0], "UNKNOWN")
        self.put("skills/ontology/SKILL.md", "Newer.\n")
        self.commit("Newer")
        self.git("tag", self.first[:7])
        self.assertEqual(self.check(self.profile(ontology=self.first[:7]))[1][0].split(" ")[0], "CHANGED")

    def test_files_as_they_were_recorded_are_the_same_whatever_git_says_of_them(self):
        self.put("skills/ontology/rule.py", "pass\n")
        old = self.commit("Add a rule")
        self.git("rm", "-q", "skills/ontology/rule.py")
        self.commit("Drop the rule")
        self.put("skills/ontology/rule.py", "pass\n")          # not staged
        self.put("skills/ontology/scripts/__pycache__/x.pyc", "x")
        self.put("skills/ontology/.DS_Store", "x")
        self.assertEqual(self.check(self.profile(ontology=old))[1][0].split(" ")[0], "MOVED")
        self.put("skills/ontology/rule.py", "pass\r\n")
        self.assertEqual(self.check(self.profile(ontology=old))[1][0].split(" ")[0], "CHANGED")

    def test_a_skill_that_is_a_checkout_of_its_own(self):
        own = self.dir / "own" / "ontology"
        shutil.copytree(self.skills / "ontology", own)
        self.git("init", "-q", at=own)
        self.git("add", "-A", at=own)
        self.git("commit", "-q", "-m", "One skill", at=own)
        now = self.git("rev-parse", "HEAD", at=own).strip()
        self.assertEqual(self.check(self.profile(ontology=now), own.parent)[:2], (0, [f"SAME ontology: {now[:12]}"]))

    def test_a_link_in_place_of_a_file_is_a_change(self):
        self.put("skills/ontology/rule.md", "../../elsewhere.md")
        now = self.commit("Add a rule")
        rule = self.skills / "ontology" / "rule.md"
        rule.unlink()
        try:
            rule.symlink_to("../../elsewhere.md")
        except OSError:
            self.skipTest("this account may not make links")
        self.assertEqual(self.check(self.profile(ontology=now))[1][0].split(" ")[0], "CHANGED")

    @unittest.skipUnless(hasattr(os, "mkfifo"), "needs a system with named pipes")
    def test_a_pipe_does_not_keep_the_check_waiting(self):
        self.put("skills/ontology/rule.md", "x")
        now = self.commit("Add a rule")
        (self.skills / "ontology" / "rule.md").unlink()
        os.mkfifo(self.skills / "ontology" / "rule.md")
        self.assertEqual(self.check(self.profile(ontology=now))[1][0], "UNKNOWN ontology: a file of the installed copy cannot be read")

    def test_a_folder_that_holds_another_skill_is_not_the_same(self):
        self.put("skills/ontology/SKILL.md", "---\nname: ontology-validation\n---\n")
        now = self.commit("Put another skill there")
        self.assertEqual(self.check(self.profile(ontology=now))[1][0], "UNKNOWN ontology: its SKILL.md gives the name of another skill")
        self.put("skills/ontology/SKILL.md", "---\ndescription: x\nname: 'ontology'\n---\n")
        self.assertEqual(self.check(self.profile(ontology=self.commit("Put it back")))[1][0].split(" ")[0], "SAME")

    def test_a_link_to_another_skill_is_not_the_same(self):
        for text in ("# ontology-validation\n", '---\n"name": ontology-validation\n---\n', "---\nname: >\n  x\n---\n",
                     "---\ndescription: x\n---\nname: ontology\n"):
            with self.subTest(text):
                self.put("skills/ontology-validation/SKILL.md", text)
                self.git("commit", "-q", "--allow-empty", "-am", "x")
                now = self.git("rev-parse", "HEAD").strip()
                agent = Path(tempfile.mkdtemp(dir=self.dir))
                self.link(agent / "ontology", self.skills / "ontology-validation")
                code, out, _ = self.check(self.profile(ontology=now), agent)
                self.assertEqual((code, out[0].split(":")[0]), (1, "UNKNOWN ontology"), out)

    def test_a_link_to_the_skill_under_another_folder_name_is_the_same(self):
        self.put("skills/store/SKILL.md", "---\nname: ontology   # ours\n---\n")
        now = self.commit("Add a store")
        agent = self.dir / "agent"
        agent.mkdir()
        self.link(agent / "ontology", self.skills / "store")
        code, out, _ = self.check(self.profile(ontology=now), agent)
        self.assertEqual((code, out[0]), (0, f"SAME ontology: {now[:12]}"))

    def test_only_the_header_names_a_skill_and_no_word_of_the_file_is_shown(self):
        for text, state in (("---\ndescription: x\n---\nname: private-token\n", "SAME"), ("---\nname: private-token\n---\n", "UNKNOWN"),
                            ("---\nmetadata:\n  name: private-token\n---\n", "SAME"), ("---\r\nname: \"ontology\"\r\n---\r\n", "SAME")):
            with self.subTest(text):
                (self.skills / "ontology" / "SKILL.md").write_bytes(text.encode())
                out = self.check(self.profile(ontology=self.commit("x")))[1]
                self.assertEqual(out[0].split(" ")[0], state, out)
                self.assertNotIn("private", "".join(out))

    def test_a_name_with_an_underscore_is_read_whole(self):
        self.put("skills/my_skill/SKILL.md", "---\nname: my_skill\n---\n")
        now = self.commit("Add a skill")
        path = self.profile()
        path.write_text(f"tools = 'ontology-tools/1'\n[[skill]]\nname = 'my_skill'\nversion = '{now}'\n", encoding="utf-8")
        self.assertEqual(self.check(path)[1][0], f"SAME my_skill: {now[:12]}")

    def test_an_ignored_checkout_inside_the_skill_is_no_change(self):
        self.put(".gitignore", "local/\n")
        now = self.commit("Ignore local files")
        self.put("skills/ontology/local/a", "x")
        self.git("init", "-q", at=self.skills / "ontology" / "local")
        code, out, _ = self.check(self.profile(ontology=now))
        self.assertEqual((code, out[0]), (0, f"SAME ontology: {now[:12]}; 1 local file that git ignores"))

    def test_an_odd_name_does_not_hide_which_files_git_ignores(self):
        self.put(".gitignore", "local/\n")
        now = self.commit("Ignore local files")
        for name in ("[x", "ordinary"):
            self.put(f"skills/ontology/local/{name}", "x")
        if os.name != "nt":
            self.put("skills/ontology/local/:(literal)foo", "x")
        code, out, _ = self.check(self.profile(ontology=now))
        self.assertEqual((code, out[0].split(";")[0].split(" ")[0]), (0, "SAME"), out)

    def test_a_commit_subject_gives_no_advice(self):
        self.put("skills/ontology/SKILL.md", "Newer.\n")
        self.commit("Differ from the package's own list, with changes that are not committed")
        self.assertEqual([line[:9] for line in self.check(self.profile(ontology=self.first))[1] if line.startswith("NEXT")], ["NEXT read"])

    def test_an_edit_that_is_not_committed_has_no_version_to_record(self):
        self.put("skills/ontology/SKILL.md", "Edited.\n")
        out = self.check(self.profile(ontology=self.first))[1]
        self.assertEqual(out[-2], "NEXT commit or undo the changes that are not committed: they have no version to record")
        self.commit("Edit")
        self.put("skills/ontology/SKILL.md", "# ontology\n")
        code, out, _ = self.check(self.profile(ontology=self.first))
        self.assertIn("; the skill's files are the same, with changes that are not committed", out[0])
        self.assertEqual((code, out[-1].split(":")[0]), (0, "NEXT commit or undo the changes that are not committed"))

    @unittest.skipIf(os.name == "nt" or not hasattr(os, "geteuid") or os.geteuid() == 0, "needs a file that this account may not read")
    def test_a_file_that_does_not_count_is_not_read(self):
        self.put("skills/ontology/__pycache__/x.pyc", "x")
        (self.skills / "ontology" / "__pycache__" / "x.pyc").chmod(0)
        self.assertEqual(self.check(self.profile(ontology=self.first))[0], 0)
        closed = self.skills / "ontology" / "__pycache__"
        closed.chmod(0)
        self.addCleanup(closed.chmod, 0o700)
        self.skills.chmod(0)
        try:
            self.assertEqual(self.check(self.profile(ontology=self.first))[0], 2)
        finally:
            self.skills.chmod(0o700)
        self.put(".gitignore", "licensed/\n")
        self.put("skills/ontology/licensed/a.md", "x")
        (self.skills / "ontology" / "licensed" / "a.md").chmod(0)
        self.assertEqual(self.check(self.profile(ontology=self.first))[1][0], f"SAME ontology: {self.first[:12]}; 1 local file that git ignores")
        self.put("skills/ontology/note.md", "x")
        (self.skills / "ontology" / "note.md").chmod(0)
        self.assertEqual(self.check(self.profile(ontology=self.first))[1][0], "UNKNOWN ontology: a file of the installed copy cannot be read")

    def test_an_older_installed_copy_names_what_it_lacks(self):
        self.put("skills/ontology/SKILL.md", "Newer.\n")
        now = self.commit("A newer rule")
        self.git("checkout", "-q", self.first)
        self.assertEqual(self.check(self.profile(ontology=now))[1][1], "  not in the installed copy: A newer rule")

    def test_a_change_made_in_a_merge_is_named(self):
        branch = self.git("branch", "--show-current").strip()
        self.git("checkout", "-q", "-b", "side")
        self.put("skills/ontology/side.md", "x\n")
        self.commit("Side work")
        self.git("checkout", "-q", branch)
        self.put("other.md", "x\n")
        self.commit("Other work")
        self.git("merge", "-q", "--no-commit", "side")
        self.put("skills/ontology/SKILL.md", "Merged.\n")
        self.commit("Merge the side work")
        self.assertEqual(self.check(self.profile(ontology=self.first))[1][1:3], ["  Merge the side work", "  Side work"])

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
    THIS = "1.4.0 from commit cccccccccccc"

    def test_a_staged_package_gives_its_own_version(self):
        package = self.package()
        self.assertEqual(self.check(self.profile(ontology="c" * 40), package / "skills")[:2], (0, [f"SAME ontology: {self.THIS}", "NOT LISTED ontology-validation: installed, and the profile does not name it"]))
        code, out, _ = self.check(self.profile(ontology="d" * 40), package / "skills")
        self.assertEqual((code, out[0]), (1, f"CHANGED ontology: recorded {'d' * 40}, installed {self.THIS}"))
        for version in ("1.4.0", "1.3.0", "main", "--help", "c" * 12):
            code, out, _ = self.check(self.profile(ontology=version), package / "skills")
            self.assertEqual((code, out[0]), (1, f"UNKNOWN ontology: installed {self.THIS}; another package may have the same version, so record the whole commit"))
        (package / "skills" / "ontology" / "SKILL.md").write_text("Edited.\n", encoding="utf-8")
        code, out, _ = self.check(self.profile(ontology="c" * 40), package / "skills")
        self.assertTrue(out[-2].startswith("NEXT install the package again"), out)
        self.assertEqual((code, out[0]), (1, f"CHANGED ontology: installed {self.THIS}; 1 file differs from the package's own list"))
        code, out, _ = self.check(self.profile(ontology="c" * 12), package / "skills")
        self.assertEqual((code, out[0]), (1, f"UNKNOWN ontology: installed {self.THIS}; 1 file differs from the package's own list"))
        self.assertTrue(out[-2].startswith("NEXT install the package again"), out)

    def test_a_link_to_the_package_record_is_followed(self):
        package = self.package()
        (package / "candidate.json").rename(package / "manifest")
        self.link(package / "candidate.json", package / "manifest")
        self.assertEqual(self.check(self.profile(ontology="c" * 40), package / "skills")[1][0], f"SAME ontology: {self.THIS}")

    def package(self, **changes):
        package = self.dir / "package"
        shutil.copytree(self.skills, package / "skills", dirs_exist_ok=True)
        files = {p.relative_to(package).as_posix(): {"sha256": hashlib.sha256(p.read_bytes()).hexdigest()}
                 for p in package.rglob("*") if p.is_file() and p.name != "candidate.json"}
        lock = {"format": "ontology-candidate/1", "version": "1.4.0", "commit": "c" * 40, "skills": ["ontology", "ontology-validation"], "files": files,
                "external_files": {}, **changes}
        (package / "candidate.json").write_text(json.dumps(lock), encoding="utf-8")
        return package

    def test_a_copy_beside_a_package_record_has_no_version(self):
        package = self.package()
        shutil.copytree(package / "skills", self.dir / "alone" / "other")
        shutil.copy(package / "candidate.json", self.dir / "alone")
        self.assertTrue(self.check(self.profile(ontology="c" * 40), self.dir / "alone" / "other")[1][0].startswith("UNKNOWN ontology: "))

    def test_the_words_of_a_version_give_no_advice(self):
        package = self.package(version="with changes that are not committed")
        code, out, _ = self.check(self.profile(ontology="c" * 40), package / "skills")
        self.assertEqual((code, [line for line in out if line.startswith("NEXT")]), (0, []))

    @unittest.skipUnless(hasattr(os, "mkfifo"), "needs a system with named pipes")
    def test_a_pipe_in_place_of_the_record_does_not_keep_the_check_waiting(self):
        package = self.package()
        (package / "candidate.json").unlink()
        os.mkfifo(package / "candidate.json")
        self.assertTrue(self.check(self.profile(ontology="c" * 40), package / "skills")[1][0].startswith("UNKNOWN ontology: "))

    def test_a_record_that_does_not_list_the_skill_or_cannot_be_read_is_no_version(self):
        for changes in ({"skills": []}, {"format": "x"}, {"version": 1}, {"files": []}, {"commit": 1}, {"commit": "main"}):
            out = self.check(self.profile(ontology="1.4.0"), self.package(**changes) / "skills")[1]
            self.assertTrue(out[0].startswith("UNKNOWN ontology: "), out)
        (self.dir / "package" / "candidate.json").write_text("[" * 100000, encoding="utf-8")
        self.assertTrue(self.check(self.profile(ontology="1.4.0"), self.dir / "package" / "skills")[1][0].startswith("UNKNOWN "))
        out = self.check(self.profile(ontology="d" * 40), self.package(version="1.0\nSAME ontology: 1.4.0") / "skills")[1]
        self.assertEqual(out[0], f"CHANGED ontology: recorded {'d' * 40}, installed 1.0?SAME ontology: 1.4.0 from commit cccccccccccc")

    def test_a_record_beside_a_checkout_does_not_stand_for_it(self):
        self.put("skills/ontology/SKILL.md", "Edited.\n")
        self.put("candidate.json", json.dumps({"format": "ontology-candidate/1", "version": "1", "commit": self.first, "skills": ["ontology"], "files": {},
                                               "external_files": {}}))
        self.assertEqual(self.check(self.profile(ontology=self.first))[0], 1)


class Command(unittest.TestCase):
    def test_it_writes_nothing_and_asks_for_the_skills_folder(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "tools.toml").write_text("tools = 'ontology-tools/1'\n[[skill]]\nname = 'ontology'\nversion = 'x'\n", encoding="utf-8")
            for name in ("check_tools.py", "request.py"):
                shutil.copy(HERE / name, folder)
            env = {k: v for k, v in os.environ.items() if k != "PYTHONDONTWRITEBYTECODE"}

            def run(*more):
                return subprocess.run([sys.executable, "check_tools.py", "tools.toml", *more], cwd=folder, capture_output=True,
                                      text=True, encoding="utf-8", env=env)
            r = run("--skills", str(HERE.parents[1]))
            self.assertEqual((r.returncode, r.stdout.split(":")[0], r.stderr), (1, "UNKNOWN ontology", ""))
            self.assertEqual((run().returncode, run().stdout), (2, ""))
            self.assertEqual(sorted(os.listdir(folder)), ["check_tools.py", "request.py", "tools.toml"])


if __name__ == "__main__":
    unittest.main()
