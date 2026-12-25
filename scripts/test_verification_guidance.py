"""Test verification links in way-of-working and its night-run companion.

Check metadata, direct Markdown links, playbook heading anchors and evaluation
inputs. Only a separate reading exercise tests an agent's choices.

Run the suite from the repository root with the same dependencies as check.sh.
uv run --no-project --with markdown-it-py==4.4.0 --with pyyaml==6.0.5 python scripts/test_verification_guidance.py
"""
import json
from pathlib import Path
import posixpath
import shutil
import tempfile
import unittest
from urllib.parse import quote, unquote, urlsplit

from markdown_it import MarkdownIt
import yaml

from build_playbook_html import slug
from test_skill_file_tables import REPO, shipped, unlisted


SKILL = REPO / "skills/engineering/way-of-working"
NIGHT_RUN = SKILL.parent / "night-run"
METHOD = "references/formal-verification.md"
GUARDS = "references/guardrails.md"
FIXTURES = REPO / "scripts/fixtures/way-of-working"
CHECKPOINT = "SKILL.md#verification-checkpoint"

# Published destinations. The surrounding prose and link labels can change.
ROUTES = {
    "SKILL.md": {CHECKPOINT, f"{METHOD}#choose-a-pstack-workflow", f"{METHOD}#maintain-coverage",
                 f"{GUARDS}#symbolic-checks-for-pure-python-crosshair", f"{METHOD}#choose-a-method", f"{METHOD}#record-evidence",
                 "references/before-push.md#before-every-push"},
    "references/before-push.md": {CHECKPOINT, f"{METHOD}#test-the-control", f"{METHOD}#check-correspondence",
                                  "references/changing.md#watching-a-pull-request",
                                  "references/changing.md#rules-that-save-review-rounds",
                                  "references/before-push.md#verify-a-conflict-resolution",
                                  "references/before-push.md#before-every-push"},
    "references/changing.md": {f"{METHOD}#maintain-coverage", f"{METHOD}#record-evidence",
                               "references/before-push.md#verify-a-conflict-resolution",
                               "references/before-push.md#before-every-push"},
    "references/tools.md": {f"{METHOD}#choose-a-pstack-workflow", f"{METHOD}#check-retries-locks-and-progress"},
    "references/fast-path.md": {CHECKPOINT, "references/before-push.md#before-every-push",
                                "references/changing.md#what-the-body-says",
                                "references/changing.md#watching-a-pull-request"},
    GUARDS: {f"{METHOD}#choose-a-method", f"{METHOD}#choose-a-pstack-workflow"},
    "references/verification-evidence.md": {f"{METHOD}#record-evidence", f"{METHOD}#test-the-control",
                                           "schemas/verification-evidence.json", "scripts/verification_evidence.py"},
    METHOD: {"references/verification-evidence.md#check-a-candidate", CHECKPOINT, f"{METHOD}#record-evidence", f"{METHOD}#choose-a-pstack-workflow",
             f"{GUARDS}#symbolic-checks-for-pure-python-crosshair",
             f"{GUARDS}#formal-verification-skills-pstack-optional",
             "references/tools.md#pstack-optional"},
}

REPLAY = "references/loop.md#rebase-a-branch"
RESOLUTION = "references/loop.md#verify-a-conflict-resolution"
NIGHT_ROUTES = {
    "SKILL.md": {"references/loop.md#verification-while-the-owner-is-away", "references/loop.md", "references/hazards.md"},
    "references/loop.md": {REPLAY, RESOLUTION},
    "references/hazards.md": {REPLAY, RESOLUTION},
}


class VerificationGuide(unittest.TestCase):
    def stage(self, skill=SKILL):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve() / "standalone skill"
        for name in shipped(skill):
            source = skill / name
            self.assertEqual(source.resolve(), source, name)
            target = root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
        return root

    def test_one_skill_with_an_inventory(self):
        files = shipped(SKILL)
        self.assertEqual([f for f in files if Path(f).name == "SKILL.md"], ["SKILL.md"])
        self.assertFalse([f for f in files if {"pstack", ".cursor-plugin", "upstream"} & set(Path(f).parts)])
        self.assertEqual(unlisted((SKILL / "README.md").read_text(encoding="utf-8"), files), [])

    def test_identity_and_invocation(self):
        start, metadata, body = (self.stage() / "SKILL.md").read_text(encoding="utf-8").split("---\n", 2)
        self.assertEqual(start, "")
        fields = yaml.safe_load(metadata)
        self.assertEqual(set(fields), {"name", "description"})
        self.assertEqual(fields["name"], "way-of-working")
        self.assertTrue(fields["description"].strip())
        self.assertTrue(body.strip())

    def test_standalone_overview_and_brief_keep_permission_stops(self):
        night = self.stage(NIGHT_RUN)
        # Match the permission clauses. "Where installed" is a different instruction.
        stops = {
            "SKILL.md": ("the host requires the user to invoke a workflow",
                         "this includes local installs and elevated privileges outside the delegation"),
            "references/brief.md": ("missing authorization, including for a local install or elevated privileges",
                                    "a workflow that requires the user to invoke it"),
            "references/loop.md": ("leave it for the user to invoke",
                                   "stop before an unapproved install, charge or use of elevated privileges"),
        }
        for path, clauses in stops.items():
            text = " ".join((night / path).read_text(encoding="utf-8").lower().split())
            for clause in clauses:
                with self.subTest(path=path, clause=clause):
                    self.assertIn(clause, text)
        for page in (REPO / "README.md", *night.rglob("*.md")):
            with self.subTest(page=page):
                text = " ".join(page.read_text(encoding="utf-8").lower().split())
                self.assertNotRegex(text, r"nothing wait(?:s|ing) on (?:you|the owner)")

    def test_invalid_navigation_links(self):
        root = self.stage()
        self.check_navigation(root)
        page = root / "SKILL.md"
        original = page.read_text(encoding="utf-8")
        for href in ("", "#", METHOD + "#", "https:", "https:../outside.md", "https://",
                     "https:///outside.md", METHOD + "?bad",
                     "references/Formal-Verification.md", "/SKILL.md", "../SKILL.md",
                     "//outside.example/doc", "ftp://outside.example/doc", "%2Fguide.md",
                     METHOD + "/", METHOD + "/#choose-a-method", METHOD + "/.",
                     "SKILL.md/../" + METHOD, "references/missing/../formal-verification.md",
                     "references//formal-verification.md", "references%2Fformal-verification.md"):
            with self.subTest(href=href):
                page.write_text(original + f"\n\n[probe]({href})\n", encoding="utf-8")
                with self.assertRaisesRegex(AssertionError, "invalid link|missing file"):
                    self.check_navigation(root)

    def test_nested_links_use_real_directories(self):
        root = self.stage()
        page = root / "scripts/fixtures/README.md"
        original = page.read_text(encoding="utf-8")
        for href in ("../../SKILL.md", "..%2F..%2FSKILL.md", "missing.md"):
            with self.subTest(href=href):
                page.write_text(original + f"\n\n[probe]({href})\n", encoding="utf-8")
                if href == "../../SKILL.md":
                    self.check_navigation(root)
                else:
                    with self.assertRaisesRegex(AssertionError, "invalid link|missing file"):
                        self.check_navigation(root)

    def test_workflow_selector_names_every_entry_point(self):
        tokens = MarkdownIt().parse((SKILL / METHOD).read_text(encoding="utf-8"))
        choices = set()
        in_selector = False
        for i, token in enumerate(tokens):
            if token.type == "heading_open" and token.tag == "h2":
                in_selector = slug(tokens[i + 1].content) == "choose-a-pstack-workflow"
            elif in_selector:
                choices.update(child.content for child in token.children or () if child.type == "code_inline")
        required = {"create-verification-skill", "maintain-verification-skill", "statechart",
                    "create-formal-verification-skill", "maintain-formal-verification-skill"}
        self.assertFalse(required - choices, f"missing pstack workflows: {required - choices}")

    def destination(self, name, href, targets):
        """Match the rendered link to a known package path, without repairing it."""
        problem = f"{name} has an invalid link: {href!r}"
        if href.startswith("https://"):
            self.assertTrue(urlsplit(href).hostname, problem)
            return None
        path, mark, fragment = href.partition("#")
        self.assertTrue(href and not href.endswith("#"), problem)
        self.assertIn(path, targets, f"{problem} (indirect path or missing file)")
        return targets[path] + mark + unquote(fragment, errors="strict")

    def check_navigation(self, root, skill=SKILL, routes=ROUTES):
        parser = MarkdownIt().enable("table")
        files = [f for f in shipped(skill) if (root / f).is_file()]
        links = {}
        headings = {}
        for name in files:
            if not name.endswith(".md"):
                continue
            # Build direct relative links from the inventory. Decoding or
            # normalizing an input path can make a broken link look valid.
            folder = posixpath.dirname(name) or "."
            targets = {quote(posixpath.relpath(f, folder)): f for f in files}
            targets[""] = name  # Fragment on the current page.
            tokens = parser.parse((root / name).read_text(encoding="utf-8"))
            headings[name] = {slug(tokens[i + 1].content) for i, t in enumerate(tokens) if t.type == "heading_open"}
            links[name] = set()
            for token in tokens:
                for child in token.children or ():
                    if child.type != "link_open":
                        continue
                    link = self.destination(name, child.attrGet("href"), targets)
                    if link is not None:
                        links[name].add(link)
        for name, expected in routes.items():
            self.assertIn(name, links)
            self.assertFalse(expected - links[name], f"{name} lacks routes to {expected - links[name]}")
        for name, destinations in links.items():
            for link in destinations:
                target, _, fragment = link.partition("#")
                if fragment:
                    self.assertIn(fragment, headings.get(target, set()), f"{name} links to missing anchor {link}")

    def test_navigation_in_checkout_and_standalone_copy(self):
        for skill, routes in ((SKILL, ROUTES), (NIGHT_RUN, NIGHT_ROUTES)):
            for root in (skill, self.stage(skill)):
                with self.subTest(skill=skill.name, root=root):
                    self.check_navigation(root, skill, routes)

    def test_broken_reference(self):
        root = self.stage()
        (root / METHOD).unlink()
        with self.assertRaisesRegex(AssertionError, "formal-verification.*missing file"):
            self.check_navigation(root)

    def test_missing_anchor(self):
        root = self.stage()
        method = root / METHOD
        text = method.read_text(encoding="utf-8")
        method.write_text(text.replace("## Test the control\n", "## Other checks\n"), encoding="utf-8")
        with self.assertRaisesRegex(AssertionError, "missing anchor .*test-the-control"):
            self.check_navigation(root)

    def test_missing_restoration_step(self):
        # Remove the whole instruction that routes the reader from rerunning
        # the control to recording both results. Leave its heading intact.
        root = self.stage()
        method = root / METHOD
        text = method.read_text(encoding="utf-8")
        step, = [token for token in MarkdownIt().parse(text)
                 if any(child.type == "link_open" and child.attrGet("href") == "#record-evidence"
                        for child in token.children or ())]
        start, end = step.map
        lines = text.splitlines(keepends=True)
        del lines[start:end]
        method.write_text("".join(lines), encoding="utf-8")
        with self.assertRaisesRegex(AssertionError, "lacks routes to .*#record-evidence"):
            self.check_navigation(root)

    def test_reading_cases_have_distinct_tasks_and_separate_expectations(self):
        self.assertFalse(FIXTURES.resolve().is_relative_to(SKILL))
        original = json.loads((FIXTURES / "verification.json").read_text(encoding="utf-8"))
        added = json.loads((FIXTURES / "verification-hardening.json").read_text(encoding="utf-8"))
        self.assertCountEqual([case["id"] for case in original], [f"{i:02}" for i in range(1, 23)] + ["13b"])
        self.assertCountEqual([case["id"] for case in added], [str(i) for i in range(23, 45)])
        cases = original + added
        self.assertEqual(len({case["task"].strip() for case in cases}), len(cases))
        for case in cases:
            self.assertEqual(set(case), {"id", "task", "expect"})
            self.assertTrue(case["task"].strip() and case["expect"].strip(), case["id"])
        for skill in (SKILL, NIGHT_RUN):
            self.check_separation(self.stage(skill), cases)

    def test_escaped_answers_are_still_visible_to_a_reader(self):
        root = self.stage()
        probe = root / "sample.json"
        probe.write_text(r'{"case": ["\u0044efinite answer"]}', encoding="utf-8")
        with self.assertRaisesRegex(AssertionError, "answer 01"):
            self.check_separation(root, [{"id": "01", "expect": "Definite answer"}])
        probe.unlink()
        self.check_separation(root, [{"id": "01", "expect": "Definite answer"}])

    def check_separation(self, root, cases):
        for path in root.rglob("*"):
            if path.is_file():
                data = path.read_bytes()
                # JSON escapes can hide an answer from a byte search.
                decoded = json.dumps(json.loads(data), ensure_ascii=False) if path.suffix == ".json" else ""
                for case in cases:
                    detail = f"answer {case['id']} in {path}"
                    self.assertNotIn(case["expect"].encode(), data, detail)
                    self.assertNotIn(json.dumps(case["expect"], ensure_ascii=False)[1:-1], decoded, detail)


if __name__ == "__main__":
    unittest.main()
