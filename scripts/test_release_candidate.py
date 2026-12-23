"""Tests of release_candidate.py through its command line, on throwaway repositories.

The last class locks this repository's own core and local-nlp profiles at HEAD, so a change that brings in an
undeclared import, a broken path or something private fails here. discovery and formal need a clone of their
upstream; here only their declarations are read.

Run from the repository root: python3 -m unittest discover -s scripts -p test_release_candidate.py
"""

import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import tomllib
import unittest
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import release_candidate as rc  # noqa: E402

REPO = Path(__file__).resolve().parents[1]
TOOL = REPO / "scripts" / "release_candidate.py"
LICENCE = b"MIT License\n\nCopyright (c) someone\n"
HASH = "a" * 64
CORE = '''
format = "ontology-distribution/1"
profile = "core"
version = "1.0"
audience = "own-hosts"
requirements = "core.requirements.txt"
languages = ["en"]
[[source]]
name = "personal-agent-skills"
repository = "https://example.org/skills"
licence = "none"
holder = "the owner"
skill = [{ name = "ontology", path = "skills/data/ontology", omit = ["evals"] }]
[imports]
rdflib = "rdflib"
[licences]
rdflib = "BSD-3-Clause"
[[optional_package]]
name = "spacy"
version = "3.8.21"
licence = "MIT"
needed_for = "local rules"
[[tool]]
name = "git"
required = true
needed_for = "staging"
[[capability]]
name = "tested here"
tested = ["this computer"]
limits = "none"
[[capability]]
name = "Windows"
tested = []
limits = "not tested"
'''
OPTIONAL = '''
format = "ontology-distribution/1"
profile = "extra"
version = "1.0"
audience = "own-hosts"
[[source]]
name = "upstream"
repository = "https://example.org/upstream"
commit = "COMMIT"
licence = "MIT"
holder = "someone"
licence_sha256 = "LICENCE"
skill = [{ name = "map", path = "skills/map", sha256 = "MAP" }, { name = "ask", path = "skills/ask", sha256 = "ASK" }]
[[mode]]
name = "interview"
skills = ["ask"]
invoke = { any = "/ask" }
[[mode]]
name = "decisions"
skills = ["map", "ask"]
invoke = { any = "/map" }
left_out = { research = "look it up yourself" }
'''


# Contracts for CrossHair: the module's rules on every combination of their inputs.

def difference_rule(locked: bool, found: bool, same_mode: bool, same_bytes: bool) -> str:
    """One file, as the lock and the copy have it.

    post: (__return__ == "") == (locked == found and (not locked or (same_mode and same_bytes)))
    post: __return__.startswith("not in the lock") == (found and not locked)
    post: __return__.startswith("missing") == (locked and not found)
    """
    lines = rc.differences({"f": ("100644", "1")} if locked else {},
                           {"f": ("100644" if same_mode else "100755", "1" if same_bytes else "2")} if found else {})
    return "".join(lines)


def rights_rule(licence: int, own: bool, others: bool, bundled: bool) -> bool:
    """Whether work may be in a candidate: 0 no licence, 1 unknown, 2 may be passed on, 3 may only be used.

    pre: 0 <= licence <= 3
    post: __return__ == ((licence == 0 and own and not others) or licence == 2 or (licence == 3 and not bundled))
    """
    return rc.rights(("none", "unknown", "MIT", "MPL-2.0")[licence], own, others, bundled) == ""


def blocked_rule(required: bool, present: bool, other_required: bool, other_present: bool) -> bool:
    """A profile waits for what it requires, and for nothing optional.

    post: __return__ == ((required and not present) or (other_required and not other_present))
    """
    return rc.blocked([(required, present), (other_required, other_present)])


class Rules(unittest.TestCase):
    def test_every_combination(self):
        yes_no = (False, True)
        for a in yes_no:
            for b in yes_no:
                for c in yes_no:
                    for d in yes_no:
                        self.assertEqual(difference_rule(a, b, c, d) == "", a == b and (not a or (c and d)))
                        self.assertEqual(blocked_rule(a, b, c, d), (a and not b) or (c and not d))
                    for licence in range(4):
                        self.assertEqual(rights_rule(licence, a, b, c),
                                         (licence == 0 and a and not b) or licence == 2 or (licence == 3 and not c))


def git(folder, *args):
    done = subprocess.run(["git", "-C", str(folder), "-c", "user.name=t", "-c", "user.email=t@example.org", *args],
                          capture_output=True, text=True, check=True, stdin=subprocess.DEVNULL)
    return done.stdout.strip()


class Fixture(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name).resolve()
        self.repo, self.up = self.home / "repo", self.home / "upstream"
        for folder in (self.repo, self.up):
            folder.mkdir()
            git(folder, "init", "-q")
        self.write("skills/data/ontology/SKILL.md", "Read [the method](references/method.md). Run `scripts/tool.py`:\n"
                   "`uv run --with rdflib --with spacy==3.8.21 python scripts/tool.py`\n")
        self.write("skills/data/ontology/references/method.md", "# Method\n\nBack to [the start](../SKILL.md#top) and [the rest](../references/).\n")
        self.write("skills/data/ontology/scripts/tool.py", "import json\nimport rdflib\nimport helper\n")
        self.write("skills/data/ontology/scripts/helper.py", "import subprocess\nsubprocess.run(['git', 'status'])\n")
        self.write("skills/data/ontology/evals/draft.md", "A draft for the maintained checkout.\n")
        self.write("distribution/core.requirements.txt", f"rdflib==7.6.0 \\\n    --hash=sha256:{HASH}\n")
        self.write("distribution/core.toml", CORE)
        for name, text in (("ask", "Ask.\n"), ("map", 'Call the Skill tool with "ask" or "research".\n'),
                           ("research", "Look it up.\n")):
            self.write(f"skills/{name}/SKILL.md", text, self.up)
        self.write("LICENSE", LICENCE, self.up)
        git(self.up, "add", "-A")
        git(self.up, "commit", "-qm", "x")
        self.up_commit = git(self.up, "rev-parse", "HEAD")
        self.write("distribution/extra.toml", self.optional())
        self.terms = self.home / "terms.txt"
        self.terms.write_text("Widget Depot # our customer\nBluebird\n")

    def optional(self):
        found = {name: rc.folder_digest(rc.staging.skill_files(self.up, self.up_commit, name, f"skills/{name}", {}), name)
                 for name in ("ask", "map")}
        return (OPTIONAL.replace("COMMIT", self.up_commit).replace("MAP", found["map"]).replace("ASK", found["ask"])
                .replace('"LICENCE"', f'"{hashlib.sha256(LICENCE).hexdigest()}"'))

    def write(self, path, data, root=None):
        file = (root or self.repo) / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(data if isinstance(data, bytes) else data.encode())

    def edit(self, path, old, new):
        text = (self.repo / path).read_text()
        self.assertEqual(text.count(old), 1, old)
        self.write(path, text.replace(old, new))

    def run_tool(self, *args, env=None, tool=TOOL):
        done = subprocess.run([sys.executable, "-B", str(tool), *map(str, args)], capture_output=True, text=True,
                              stdin=subprocess.DEVNULL, env={**os.environ, **(env or {})}, cwd=self.home)
        self.assertNotIn("Traceback", done.stderr)
        return done.returncode, done.stdout + done.stderr

    def lock(self, profile="core", *more, out="candidate.json", terms=True):
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "x", "--allow-empty")
        self.commit = git(self.repo, "rev-parse", "HEAD")
        (self.home / out).unlink(missing_ok=True)
        code, said = self.run_tool("lock", profile, "--source", self.repo, "--commit", self.commit, "--out", self.home / out,
                                   *(["--private-terms", self.terms] if terms else ["--no-private-terms"]), *more)
        self.assertEqual((self.home / out).exists(), code == 0)
        return code, said

    def locked(self, *args, **more):
        code, said = self.lock(*args, **more)
        self.assertEqual(code, 0, said)
        return re.search(r"--reviewed ([a-f0-9]{64})", said)[1]

    def stage(self, reviewed, *more, lock="candidate.json"):
        return self.run_tool("stage", "--lock", self.home / lock, "--reviewed", reviewed, "--source", self.repo,
                             "--private-terms", self.terms, *more)

    def staged(self):
        reviewed = self.locked()
        code, said = self.stage(reviewed, "--out", self.home / "out", "--zip", self.home / "c.zip")
        self.assertEqual(code, 0, said)
        return reviewed

    def refused(self, reason, *args, **more):
        code, said = self.lock(*args, **more)
        self.assertEqual(code, 1, said)
        self.assertIn(reason, said)
        return said


class TwoRoutes(Fixture):
    def test_the_folder_and_the_unpacked_zip_are_the_reviewed_candidate(self):
        reviewed = self.staged()
        shutil.rmtree(self.repo)
        with zipfile.ZipFile(self.home / "c.zip") as archive:
            archive.extractall(self.home / "moved" / "elsewhere")
        for target in ("out", "c.zip", "moved/elsewhere"):
            code, said = self.run_tool("check", self.home / target, "--reviewed", reviewed)
            self.assertEqual(code, 0, said)
        self.assertEqual(self.run_tool("compare", self.home / "out", self.home / "c.zip")[0], 0)
        self.assertEqual(sorted(p.relative_to(self.home / "out").as_posix() for p in (self.home / "out").rglob("*") if p.is_file()),
                         ["candidate.json", "requirements.txt", "skills/ontology/SKILL.md", "skills/ontology/references/method.md",
                          "skills/ontology/scripts/helper.py", "skills/ontology/scripts/tool.py"])

    def test_the_lock_says_what_a_reviewer_has_to_know(self):
        self.locked()
        lock = json.loads((self.home / "candidate.json").read_text())
        self.assertIs(lock["certified"], False)
        self.assertEqual(lock["commit"], self.commit)
        self.assertEqual(lock["sources"][0]["licence"], "none")
        self.assertEqual(lock["packages"], [{"name": "rdflib", "versions": ["7.6.0"], "licence": "BSD-3-Clause"}])
        self.assertEqual(lock["packages_commands_leave_unpinned"], ["rdflib"])
        self.assertEqual([c["name"] for c in lock["capabilities"]], ["tested here"])
        self.assertEqual([c["name"] for c in lock["capabilities_not_offered"]], ["Windows"])
        self.assertEqual(lock["private_terms_checked"], 2)
        self.assertEqual(lock["files_that_stay_in_the_repository"], ["ontology/evals/draft.md"])
        self.locked(terms=False)
        self.assertEqual(json.loads((self.home / "candidate.json").read_text())["private_terms_checked"], "not checked")

    def test_a_copy_that_changed_is_named(self):
        reviewed = self.staged()
        tool = self.home / "out/skills/ontology/scripts/tool.py"
        original = tool.read_bytes()
        extra = self.home / "out/skills/ontology/patterns.toml"
        for change, undo, reason in (
                (lambda: tool.write_bytes(original + b"#"), lambda: tool.write_bytes(original), "changed: skills/ontology/scripts/tool.py"),
                (lambda: tool.chmod(0o755), lambda: tool.chmod(0o644), "executable bit changed"),
                (lambda: tool.unlink(), lambda: tool.write_bytes(original), "missing: skills/ontology/scripts/tool.py"),
                (lambda: extra.write_text("x"), extra.unlink, "not in the lock: skills/ontology/patterns.toml"),
                (lambda: extra.symlink_to(tool), extra.unlink, "not a regular file"),
                (extra.mkdir, extra.rmdir, "the empty folder")):
            change()
            code, said = self.run_tool("check", self.home / "out", "--reviewed", reviewed)
            self.assertEqual(self.run_tool("compare", self.home / "out", self.home / "out")[0], 1)
            undo()
            self.assertEqual((code, reason in said), (1, True), said)
        self.assertEqual(self.run_tool("check", self.home / "out", "--reviewed", reviewed)[0], 0)

    def test_a_changed_copy_with_a_lock_to_match_is_still_not_the_reviewed_one(self):
        reviewed = self.staged()
        tool, lock = self.home / "out/skills/ontology/scripts/tool.py", self.home / "out/candidate.json"
        old = hashlib.sha256(tool.read_bytes()).hexdigest()
        tool.write_text("import json\nimport rdflib\nimport helper # changed\n")
        lock.write_text(lock.read_text().replace(old, hashlib.sha256(tool.read_bytes()).hexdigest()))
        code, said = self.run_tool("check", self.home / "out", "--reviewed", reviewed)
        self.assertEqual((code, "not the reviewed one" in said), (1, True), said)

    def test_a_zip_that_stage_did_not_write_is_refused(self):
        reviewed = self.staged()
        raw = (self.home / "c.zip").read_bytes()

        def again(change):
            out = io.BytesIO()
            with zipfile.ZipFile(io.BytesIO(raw)) as old, zipfile.ZipFile(out, "w") as new:
                for entry in old.infolist():
                    new.writestr(entry, old.read(entry))
                change(new)
            return out.getvalue()

        def link(archive):
            info = zipfile.ZipInfo("skills/ontology/link.md", (1980, 1, 1, 0, 0, 0))
            info.create_system, info.external_attr = 3, 0o120777 << 16
            archive.writestr(info, "/etc/hosts")

        def deflated(archive):
            archive.writestr("skills/ontology/big.md", b"0" * 10_000_000, zipfile.ZIP_DEFLATED)

        for name, data in (("junk before", b"#!/bin/sh\n" + raw), ("junk after", raw + b"x"), ("cut", raw[:-40]),
                           ("comment", again(lambda a: setattr(a, "comment", b"hello"))),
                           ("two entries of one name", again(lambda a: a.writestr("skills/ontology/SKILL.md", "other"))),
                           ("above the folder", again(lambda a: a.writestr("../outside.md", "x"))),
                           ("a link", again(link)), ("a bomb", again(deflated))):
            with self.subTest(name):
                (self.home / "bad.zip").write_bytes(data)
                code, said = self.run_tool("check", self.home / "bad.zip", "--reviewed", reviewed)
                self.assertEqual((code, said.startswith("REFUSED")), (1, True), said)
                self.assertEqual("holds compressed files" in said, name == "a bomb", said)

    def test_stage_builds_only_what_was_reviewed_and_overwrites_nothing(self):
        reviewed = self.locked()
        code, said = self.stage("0" * 64, "--out", self.home / "out")
        self.assertEqual((code, "not the reviewed one" in said), (1, True), said)
        self.terms.write_text("Widget Depot\nBluebird\nAnother Name\n")
        code, said = self.stage(reviewed, "--out", self.home / "out")
        self.assertEqual((code, "private_terms_checked: 2 -> 3" in said), (1, True), said)
        self.terms.write_text("Widget Depot\nBluebird\n")
        (self.home / "out").mkdir()
        (self.home / "out/mine.txt").write_text("keep")
        code, said = self.stage(reviewed, "--out", self.home / "out", "--zip", self.home / "c.zip")
        self.assertEqual((code, "already exists" in said, (self.home / "c.zip").exists()), (1, True, False), said)
        self.assertEqual([p.name for p in (self.home / "out").iterdir()], ["mine.txt"])
        self.assertEqual(self.stage(reviewed)[0], 1)

    def test_compare_names_what_is_new_for_the_reviewer(self):
        self.locked(out="old.json")
        self.write("skills/data/ontology/references/new.md", "Facts.\n")
        self.edit("distribution/core.toml", 'version = "3.8.21"', 'version = "3.8.22"')
        self.edit("skills/data/ontology/SKILL.md", "spacy==3.8.21", "spacy==3.8.22")
        self.edit("distribution/core.toml", 'rdflib = "BSD-3-Clause"', 'rdflib = "MIT"')
        self.locked(out="new.json")
        code, said = self.run_tool("compare", self.home / "old.json", self.home / "new.json")
        self.assertEqual(code, 1)
        for line in ("files: new: skills/ontology/references/new.md", "files: changed: skills/ontology/SKILL.md",
                     "optional_packages: spacy: changed", "packages: rdflib: changed", "sources: personal-agent-skills: changed"):
            self.assertIn(line, said)
        self.assertNotIn("method.md", said)


class Refusals(Fixture):
    SKILL = "skills/data/ontology"

    def test_private_things_are_refused_and_not_repeated(self):
        for text, reason in (
                ("ghp_" + "a1B2" * 9, "a token"), ("sk-ant-" + "a1B2" * 9, "a token"), ("AKIA" + "ABCD1234" * 2, "a token"),
                ("-----BEGIN RSA PRIVATE KEY-----", "a private key"), ("/Users/someone/plant", "a home folder"),
                ("/home/someone/plant", "a home folder"), ("C:\\Users\\someone", "a home folder"),
                ("someone@company.com", "an email address"), ("bolt://neo4j:hunter22@db", "a password in an address"),
                ('PASSWORD = "hunter2222"', "a password"), ("made for Widget\n  Depot", "private term 1 in its text"),
                ("the BLUEBIRD plant", "private term 2 in its text"), ("Blue\u00adbird", "private term 2 in its text"),
                ("\uff22luebird", "private term 2 in its text")):
            with self.subTest(text):
                self.write(f"{self.SKILL}/references/note.md", f"one\n{text}\n")
                said = self.refused(reason)
                self.assertIn("references/note.md", said)
                self.assertNotIn(text, said)
        for text in ("mail t@example.org or t@sub.example.com", "git@github.com:owner/repo", "/Users/Shared/x", "PASSWORD = \"$SECRET\"",
                     "bolt://$USER:$PASSWORD@db"):
            with self.subTest(text):
                self.write(f"{self.SKILL}/references/note.md", text)
                self.locked()

    def test_files_of_a_private_kind_are_refused(self):
        for name in ("chat.jsonl", "store.relate", ".env", "calibration.md", "settings.local.toml", "id_ed25519", "model.bin",
                     "session.json", "references/transcript.md", "matcher.spacy"):
            with self.subTest(name):
                path = self.repo / self.SKILL / name
                self.write(f"{self.SKILL}/{name}", "x")
                self.refused("this kind of file does not go into a candidate")
                path.unlink()
        self.write(f"{self.SKILL}/references/bluebird.md", "x")
        self.refused("private term 2 in its name")
        self.write(f"{self.SKILL}/references/bluebird.md", b"\xff\xfe")
        self.refused("not UTF-8 text")
        self.write(f"{self.SKILL}/references/bluebird.md", "B\0l\0u\0e\0")
        self.refused("not UTF-8 text")

    def test_an_accepted_finding_covers_that_text_in_that_file_only(self):
        self.write(f"{self.SKILL}/scripts/helper.py", 'PASSWORD = "sample-word"\n')
        self.refused("a password")
        self.write("distribution/core.toml", CORE + '''
[[accepted]]
path = "skills/ontology/scripts/helper.py"
text = 'PASSWORD = "sample-word"'
reason = "made up"
''')
        self.locked()
        self.write(f"{self.SKILL}/scripts/tool.py", 'PASSWORD = "sample-word"\n')
        self.refused("skills/ontology/scripts/tool.py:1: a password")
        self.write(f"{self.SKILL}/scripts/tool.py", "")
        self.write(f"{self.SKILL}/scripts/helper.py", 'PASSWORD = "another-word"\n')
        said = self.refused("skills/ontology/scripts/helper.py:1: a password")
        self.assertIn("an accepted finding is no longer there", said)

    def test_a_private_term_in_the_declaration_is_refused_too(self):
        self.edit("distribution/core.toml", 'limits = "not tested"', 'limits = "not tested at Bluebird"')
        self.refused("candidate.json: private term 2")

    def test_undeclared_needs_are_refused(self):
        # A module of the same name in a folder that this skill does not reach is no help to it.
        self.write(f"{self.SKILL}/templates/far.py", "")
        for text, reason in (("import left_pad\n", "imports left_pad"), ("from left_pad import x\n", "imports left_pad"),
                             ("import subprocess\nsubprocess.run(['docker', 'ps'])\n", "runs docker"),
                             ("import shutil\nshutil.which('java')\n", "runs java"),
                             ("import urllib.request as u\nu.urlopen('x')\n", "can reach another computer"),
                             ("def broken(:\n", "is not Python"),
                             ("import far\n", "imports far"),
                             ("# uv run --with requests\n", "asks for the package requests"),
                             ("# uv run --with rdflib==7.5.0\n", "asks for rdflib==7.5.0, declared is 7.6.0"),
                             ("# uv run --with rdflib>=7.6.0\n", "asks for rdflib>=7.6.0"),
                             ("# uv run --with spacy==3.7.0\n", "asks for spacy==3.7.0")):
            with self.subTest(text):
                self.write(f"{self.SKILL}/scripts/tool.py", text)
                self.refused(reason)

    def test_missing_references_are_refused(self):
        for text, reason in (("[gone](references/gone.md)", "links to references/gone.md"),
                             ("[draft](evals/draft.md)", "links to evals/draft.md"),
                             ("[sibling](../rdf-store/SKILL.md)", "links to ../rdf-store/SKILL.md"),
                             ("Run `scripts/gone.py`.", "names scripts/gone.py")):
            with self.subTest(text):
                self.write(f"{self.SKILL}/references/method.md", text)
                self.refused(reason)
        self.write("distribution/core.toml", CORE + '[[companion]]\nname = "another skill"\nneeded_for = "x"\npaths = ["scripts/gone.py"]\n')
        self.locked()

    def test_a_skill_that_another_one_needs_must_be_there(self):
        self.write("skills/data/ontology-validation/SKILL.md", "Validate.\n")
        self.edit("distribution/core.toml", '{ name = "ontology", path = "skills/data/ontology", omit = ["evals"] }',
                  '{ name = "ontology-validation", path = "skills/data/ontology-validation" }')
        self.refused("the skills need ontology beside them")

    def test_requirements_and_their_licences(self):
        path = "distribution/core.requirements.txt"
        good = (self.repo / path).read_text()
        for text, reason in ((good.replace("==", ">="), "expected name==version"), ("rdflib==7.6.0\n", "has no sha256"),
                             (f"x @ https://example.org/x.whl \\\n --hash=sha256:{HASH}\n", "expected name==version"),
                             ("--index-url https://example.org\n" + good, "expected name==version"),
                             (good + f"zipp==4.1.2 \\\n    --hash=sha256:{HASH}\n", "the package zipp: it has no known licence"),
                             (good.replace("rdflib", "other"), "a licence is recorded for rdflib")):
            with self.subTest(text):
                self.write(path, text)
                self.refused(reason)
        self.write(path, good)
        self.edit("distribution/core.toml", 'rdflib = "BSD-3-Clause"', 'rdflib = "unknown"')
        self.refused("rights: the package rdflib")

    def test_a_rules_only_profile_holds_no_model_and_no_language_without_its_tokenizer(self):
        self.edit("distribution/core.toml", 'languages = ["en"]', 'languages = ["en"]\nrules_only = true')
        self.locked()
        for package in ("en-core-web-sm", "gliner", "openai", "spacy-transformers"):
            with self.subTest(package):
                self.write("distribution/core.requirements.txt", f"rdflib==7.6.0 \\\n --hash=sha256:{HASH}\n{package}==1.0 \\\n --hash=sha256:{HASH}\n")
                self.refused(f"{package} is a model or a remote service")
        self.write("distribution/core.requirements.txt", f"rdflib==7.6.0 \\\n --hash=sha256:{HASH}\n")
        self.edit("distribution/core.toml", 'languages = ["en"]', 'languages = ["en", "ja"]')
        self.refused("the language ja needs sudachipy")

    def test_the_owners_unlicensed_work_stays_on_own_hosts(self):
        self.edit("distribution/core.toml", 'audience = "own-hosts"', 'audience = "others"')
        self.refused("rights: personal-agent-skills: it has no licence")

    def test_a_declaration_with_an_unknown_word_is_refused(self):
        for old, new, reason in (('version = "1.0"', 'version = "1.0"\nforce = true', "not known force"),
                                 ('name = "git"\n', 'name = "rm"\n', "tool rm"),
                                 ('audience = "own-hosts"', 'audience = "all"', "audience must be"),
                                 ('holder = "the owner"\n', "", "missing holder"),
                                 ('rdflib = "rdflib"', 'rdflib = "other"', "the import rdflib stands for other"),
                                 ('name = "spacy"', 'name = "rdflib"', "rdflib is both pinned and optional"),
                                 ('licence = "MIT"', 'licence = "unknown"', "the package spacy: it has no known licence"),
                                 ("[[tool]]", "[[tool", "cannot be read")):
            with self.subTest(new):
                self.write("distribution/core.toml", CORE.replace(old, new, 1))
                self.refused(reason)

    def test_a_declared_fetch_that_is_gone_is_named(self):
        self.write("distribution/core.toml", CORE + '[[fetch]]\npath = "skills/ontology/scripts/tool.py"\nwhat = "a store"\n')
        self.refused("tool.py: a declared fetch is no longer there")

    def test_a_list_of_private_terms_without_a_term_is_refused(self):
        self.terms.write_text("# nothing yet\n\n")
        self.refused("names no term")

    def test_a_lock_is_not_overwritten_and_needs_the_full_commit(self):
        self.locked()
        before = (self.home / "candidate.json").read_bytes()
        again = ("lock", "core", "--source", self.repo, "--no-private-terms", "--out", self.home / "candidate.json", "--commit")
        code, said = self.run_tool(*again, self.commit)
        self.assertEqual((code, "already exists" in said), (1, True), said)
        self.assertEqual((self.home / "candidate.json").read_bytes(), before)
        # A profile without a source reads nothing else at the commit, so nothing else would notice a branch name.
        self.write("distribution/bare.toml", 'format = "ontology-distribution/1"\nprofile = "bare"\nversion = "1"\n'
                   'audience = "own-hosts"\nsource = []\n')
        self.locked("bare", out="bare.json")
        code, said = self.run_tool("lock", "bare", "--source", self.repo, "--no-private-terms", "--out", self.home / "b.json",
                                   "--commit", "HEAD")
        self.assertEqual((code, "full source commit SHA" in said), (1, True), said)

    def test_the_declaration_comes_from_the_commit(self):
        self.locked()
        self.write("distribution/core.toml", CORE.replace('version = "1.0"', 'version = "2.0"'))
        code, said = self.run_tool("lock", "core", "--source", self.repo, "--commit", self.commit, "--no-private-terms",
                                   "--out", self.home / "again.json")
        self.assertEqual((code, "core 1.0" in said), (0, True), said)
        self.assertEqual(self.run_tool("lock", "core", "--source", self.repo, "--commit", "HEAD", "--no-private-terms",
                                       "--out", self.home / "x.json")[0], 1)


class OptionalProfile(Fixture):
    def extra(self, *modes, out="extra.json", upstream=True):
        more = [word for mode in modes for word in ("--mode", mode)]
        return self.lock("extra", *more, *(["--upstream", f"upstream={self.up}"] if upstream else []), out=out)

    def test_only_the_skills_of_the_chosen_modes_come_along_with_their_notice(self):
        code, said = self.extra("interview")
        self.assertEqual(code, 0, said)
        lock = json.loads((self.home / "extra.json").read_text())
        self.assertEqual(sorted(lock["files"]), ["notices/upstream/LICENSE", "skills/ask/SKILL.md"])
        self.assertEqual(lock["skills_left_out"], {})
        self.assertEqual(lock["sources"][0]["commit"], self.up_commit)
        code, said = self.extra("interview", "decisions")
        self.assertEqual(code, 0, said)
        lock = json.loads((self.home / "extra.json").read_text())
        self.assertEqual((lock["skills"], list(lock["skills_left_out"])), (["ask", "map"], ["research"]))
        for modes in ((), ("other",), ("interview", "interview")):
            code, said = self.extra(*modes)
            self.assertEqual((code, "choose among the modes interview, decisions" in said), (1, True), said)

    def test_a_skill_that_calls_one_that_is_not_there_is_refused(self):
        self.edit("distribution/extra.toml", 'left_out = { research = "look it up yourself" }', "")
        code, said = self.extra("decisions")
        self.assertEqual((code, "map calls the skill research" in said), (1, True), said)

    def test_without_the_upstream_only_the_optional_profile_stops(self):
        code, said = self.extra("interview", upstream=False)
        self.assertEqual((code, "clone https://example.org/upstream yourself" in said), (1, True), said)
        self.locked()

    def test_drift_upstream_is_refused(self):
        self.write("skills/ask/SKILL.md", "Ask more.\n", self.up)
        git(self.up, "commit", "-qam", "y")
        code, said = self.extra("interview")
        self.assertEqual(code, 0, said)   # the pinned commit is still there and still the same
        moved = git(self.up, "rev-parse", "HEAD")
        self.edit("distribution/extra.toml", self.up_commit, moved)
        code, said = self.extra("interview")
        self.assertEqual((code, "drift: ask is not the folder that was pinned" in said), (1, True), said)
        git(self.up, "checkout", "-q", self.up_commit)
        (self.up / "skills/ask/SKILL.md").chmod(0o755)
        git(self.up, "commit", "-qam", "only the mode")
        only_mode = git(self.up, "rev-parse", "HEAD")
        self.edit("distribution/extra.toml", moved, only_mode)
        code, said = self.extra("interview")
        self.assertEqual((code, "drift: ask is not the folder that was pinned" in said), (1, True), said)
        moved = only_mode
        self.edit("distribution/extra.toml", moved, "0" * 40)
        code, said = self.extra("interview")
        self.assertEqual((code, "does not hold commit" in said), (1, True), said)

    def test_rights_upstream(self):
        text = (self.repo / "distribution/extra.toml").read_text()
        for old, new, reason in (('licence = "MIT"', 'licence = "unknown"', "it has no known licence"),
                                 ('licence = "MIT"', 'licence = "none"', "it has no known licence"),
                                 ('licence = "MIT"', 'licence = "MPL-2.0"', "set bundle = false"),
                                 ('licence_sha256 = "', 'licence_sha256 = "0', "licence text is not the one that was read")):
            with self.subTest(new):
                self.write("distribution/extra.toml", text.replace(old, new))
                code, said = self.extra("interview")
                self.assertEqual((code, reason in said), (1, True), said)

    def test_what_may_not_be_passed_on_is_checked_where_it_is_installed(self):
        self.edit("distribution/extra.toml", 'licence = "MIT"', 'licence = "MPL-2.0"\nbundle = false\nhow = "clone it yourself"')
        code, said = self.extra("interview")
        self.assertEqual(code, 0, said)
        reviewed = hashlib.sha256((self.home / "extra.json").read_bytes()).hexdigest()
        code, said = self.stage(reviewed, "--upstream", f"upstream={self.up}", "--out", self.home / "extra", lock="extra.json")
        self.assertEqual(code, 0, said)
        self.assertFalse((self.home / "extra/skills").exists())
        agent = self.home / "agent"
        agent.mkdir()
        (agent / "other-skill").mkdir()

        def check():
            return self.run_tool("check", self.home / "extra", "--reviewed", reviewed, "--installed", agent)
        code, said = check()
        self.assertEqual((code, "installed ask: missing: SKILL.md" in said), (1, True), said)
        (agent / "ask").symlink_to(self.up / "skills/ask")
        self.assertEqual(check()[0], 0)
        self.write("skills/ask/SKILL.md", "Changed.\n", self.up)
        code, said = check()
        self.assertEqual((code, "installed ask: changed: SKILL.md" in said), (1, True), said)

    def test_removing_the_profile_leaves_the_core_as_it_was(self):
        reviewed = self.staged()
        self.assertEqual(self.extra("interview")[0], 0)
        extra = hashlib.sha256((self.home / "extra.json").read_bytes()).hexdigest()
        self.assertEqual(self.stage(extra, "--upstream", f"upstream={self.up}", "--out", self.home / "extra", lock="extra.json")[0], 0)
        shutil.rmtree(self.home / "extra")
        self.assertEqual(self.run_tool("check", self.home / "out", "--reviewed", reviewed)[0], 0)


class Tools(Fixture):
    def bin(self, **programs):
        folder = self.home / "bin"
        shutil.rmtree(folder, ignore_errors=True)
        folder.mkdir()
        for name, text in programs.items():
            (folder / name).write_text(f"#!/bin/sh\necho '{text}'\n")
            (folder / name).chmod(0o755)
        return {"PATH": str(folder), "TLA2TOOLS": ""}

    def declared(self, *rows):
        self.write("distribution/core.toml", CORE + "".join(f"[[tool]]\n{row}\nneeded_for = 'charts'\n" for row in rows))
        self.staged()

    def test_a_missing_tool_is_named_before_installing_and_blocks_only_when_required(self):
        self.declared('name = "node"\nrequired = false\nat_least = "22.18"', 'name = "plannotator"\nrequired = false\nexactly = "0.29.19"')
        before = sorted(p for p in self.home.rglob("*") if ".git" not in p.parts)
        code, said = self.run_tool("tools", self.home / "out", env=(env := self.bin(git="git version 2.50.1")))
        self.assertEqual(code, 0, said)
        for line in ("OK: git: 2.50.1", "MISSING, optional: node: not found. Needed for charts", "NOT OFFERED: Windows: not tested",
                     "READY for core"):
            self.assertIn(line, said)
        code, said = self.run_tool("tools", self.home / "c.zip", env=self.bin(node="v22.9.0", plannotator="plannotator 0.30.0"))
        self.assertEqual(code, 3, said)
        for line in ("MISSING: git: not found", "node: 22.9.0 found, at least 22.18 is needed", "0.30.0 found, 0.29.19 is the tested version", "BLOCKED"):
            self.assertIn(line, said)
        code, said = self.run_tool("tools", self.home / "out", env=self.bin(git="hello", node="v22.18.0", plannotator="plannotator 0.29.19"))
        self.assertEqual((code, "git: did not give its version" in said, "OK: node: 22.18.0" in said, "OK: plannotator" in said), (3, True, True, True), said)
        self.assertEqual(env["PATH"], str(self.home / "bin"))
        after = sorted(p for p in self.home.rglob("*") if ".git" not in p.parts and p.parent != self.home / "bin")
        self.assertEqual([p for p in after if p != self.home / "bin"], before)

    def test_a_file_tool_must_be_the_pinned_file(self):
        jar = self.home / "tla.jar"
        jar.write_bytes(b"jar")
        self.declared(f'name = "tla2tools.jar"\nrequired = true\nenv = "TLA2TOOLS"\nsha256 = "{hashlib.sha256(b"jar").hexdigest()}"')
        env = self.bin(git="git version 2.50.1")
        self.assertEqual(self.run_tool("tools", self.home / "out", env=env)[0], 3)
        env["TLA2TOOLS"] = str(jar)
        self.assertEqual(self.run_tool("tools", self.home / "out", env=env)[0], 0)
        jar.write_bytes(b"another")
        code, said = self.run_tool("tools", self.home / "out", env=env)
        self.assertEqual((code, "another file than the pinned one" in said), (3, True), said)

    def test_the_packages_of_an_environment(self):
        self.staged()
        for answer, status, code, words in (("Would make no changes", 0, 0, "every pinned package is installed"),
                                            ("Would install 1 package", 0, 3, "not every pinned package is installed"),
                                            ("no version", 1, 3, "not every pinned package is installed")):
            env = self.bin(git="git version 2.50.1")
            (self.home / "bin/uv").write_text(f"#!/bin/sh\necho \"$@\" > {self.home}/asked\necho '{answer}' >&2\nexit {status}\n")
            (self.home / "bin/uv").chmod(0o755)
            got, said = self.run_tool("tools", self.home / "out", "--python", sys.executable, env=env)
            self.assertEqual((got, words in said), (code, True), said)
            asked = (self.home / "asked").read_text().split()
            self.assertLessEqual({"--dry-run", "--offline", "--require-hashes", "--no-build"}, set(asked))
        got, said = self.run_tool("tools", self.home / "out", "--wheels", self.home, env=env)
        self.assertEqual((got, "does not hold every pinned package" in said), (3, True), said)
        self.assertLessEqual({"--dry-run", "--no-index", "--find-links"}, set((self.home / "asked").read_text().split()))
        got, said = self.run_tool("tools", self.home / "out", "--python", sys.executable, env=self.bin(git="git version 2.50.1"))
        self.assertEqual((got, "uv is not there" in said), (3, True), said)


class ThisRepository(unittest.TestCase):
    def test_the_core_and_the_language_rules_can_be_staged_from_head(self):
        head = rc.staging.git(REPO, "rev-parse", "HEAD").decode().strip()
        for profile in ("core", "local-nlp"):
            with self.subTest(profile):
                try:
                    text, files = rc.build(profile, REPO, head, {}, [], None)
                except rc.Refused as refusal:
                    self.fail("\n".join(refusal.args))
                self.assertNotIn("skills/clear-writing/calibration.md", files)
                if profile == "core":
                    self.assertEqual(len(json.loads(text)["skills"]), 10)
                else:
                    self.assertEqual(sorted(files), ["candidate.json", "requirements.txt"])

    def test_the_upstream_profiles_are_declared_and_apart_from_the_core(self):
        core = tomllib.loads((REPO / "distribution/core.toml").read_text())
        ours = {skill["name"] for source in core["source"] for skill in source["skill"]}
        for profile in ("discovery", "formal"):
            data = rc.declaration((REPO / f"distribution/{profile}.toml").read_bytes(), profile)
            self.assertFalse(ours & {skill["name"] for source in data["source"] for skill in source["skill"]})


if __name__ == "__main__":
    unittest.main()
