"""Test the navigation a reader gets in a standalone copy of way-of-working.

The interface here is the skill metadata, relative links, section anchors and
evaluation inputs. Only a separate reading exercise tests an agent's choices.

Run the suite from the repository root with the same dependencies as check.sh.
uv run --no-project --with markdown-it-py==4.4.0 --with pyyaml==6.0.5 python scripts/test_verification_guidance.py
"""
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from urllib.parse import unquote, urlsplit

from markdown_it import MarkdownIt
import yaml

from build_playbook_html import slug
from test_skill_file_tables import REPO, shipped, unlisted


SKILL = REPO / "skills/engineering/way-of-working"
METHOD = "references/formal-verification.md"
GUARDS = "references/guardrails.md"
CASES = "evals/verification.json"

# Published destinations. The surrounding prose and link labels can change.
ROUTES = {
    "SKILL.md": {f"{METHOD}#choose-a-method", f"{METHOD}#record-evidence"},
    "references/before-push.md": {f"{METHOD}#test-the-control", f"{METHOD}#check-correspondence"},
    "references/changing.md": {f"{METHOD}#maintain-coverage", f"{METHOD}#record-evidence"},
    "references/tools.md": {f"{METHOD}#choose-a-method", f"{METHOD}#check-retries-locks-and-progress"},
    GUARDS: {f"{METHOD}#choose-a-method"},
    METHOD: {f"{METHOD}#record-evidence",
             f"{GUARDS}#symbolic-checks-for-pure-python-crosshair",
             f"{GUARDS}#formal-verification-skills-pstack-optional",
             "references/tools.md#pstack-optional", CASES},
}


class VerificationGuide(unittest.TestCase):
    def stage(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve() / "standalone skill"
        for name in shipped(SKILL):
            source = SKILL / name
            self.assertEqual(source.resolve(), source, name)
            target = root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
        return root

    def test_one_skill_with_an_inventory(self):
        files = shipped(SKILL)
        self.assertEqual([f for f in files if Path(f).name == "SKILL.md"], ["SKILL.md"])
        self.assertFalse([f for f in files if {"pstack", ".cursor-plugin", "upstream"} & set(Path(f).parts)])
        self.assertEqual(unlisted((SKILL / "README.md").read_text(), files), [])

    def test_identity_and_invocation(self):
        start, metadata, body = (self.stage() / "SKILL.md").read_text().split("---\n", 2)
        self.assertEqual(start, "")
        fields = yaml.safe_load(metadata)
        self.assertEqual(set(fields), {"name", "description"})
        self.assertEqual(fields["name"], "way-of-working")
        self.assertTrue(fields["description"].strip())
        self.assertTrue(body.strip())

    def check_navigation(self, root):
        parser = MarkdownIt().enable("table")
        pages = [*root.glob("*.md"), *(root / "references").glob("*.md")]
        links = {}
        headings = {}
        for page in pages:
            name = page.relative_to(root).as_posix()
            tokens = parser.parse(page.read_text())
            headings[name] = {slug(tokens[i + 1].content) for i, t in enumerate(tokens) if t.type == "heading_open"}
            links[name] = set()
            for token in tokens:
                for child in token.children or ():
                    if child.type != "link_open":
                        continue
                    url = urlsplit(child.attrGet("href"))
                    if url.scheme == "https":
                        continue
                    self.assertFalse(url.scheme or url.netloc or url.path.startswith("/"), url)
                    target = (page.parent / unquote(url.path)).resolve() if url.path else page
                    self.assertTrue(target.is_relative_to(root) and target.is_file(),
                                    f"{name} links outside the copy or to a missing file: {url}")
                    fragment = "#" + unquote(url.fragment) if url.fragment else ""
                    links[name].add(target.relative_to(root).as_posix() + fragment)
        for name, expected in ROUTES.items():
            self.assertIn(name, links)
            self.assertFalse(expected - links[name], f"{name} lacks routes to {expected - links[name]}")
        for name, destinations in links.items():
            for link in destinations:
                target, _, fragment = link.partition("#")
                if fragment:
                    self.assertIn(fragment, headings[target], f"{name} links to missing anchor {link}")

    def test_navigation_in_checkout_and_standalone_copy(self):
        for root in (SKILL, self.stage()):
            with self.subTest(root=root):
                self.check_navigation(root)

    def test_broken_reference(self):
        root = self.stage()
        (root / METHOD).unlink()
        with self.assertRaisesRegex(AssertionError, "missing file.*formal-verification"):
            self.check_navigation(root)

    def test_missing_anchor(self):
        root = self.stage()
        method = root / METHOD
        method.write_text(method.read_text().replace("## Test the control\n", "## Other checks\n"))
        with self.assertRaisesRegex(AssertionError, "missing anchor .*test-the-control"):
            self.check_navigation(root)

    def test_missing_restoration_step(self):
        # Remove the whole instruction that routes the reader from rerunning
        # the control to recording both results. Leave its heading intact.
        root = self.stage()
        method = root / METHOD
        text = method.read_text()
        step, = [token for token in MarkdownIt().parse(text)
                 if any(child.type == "link_open" and child.attrGet("href") == "#record-evidence"
                        for child in token.children or ())]
        start, end = step.map
        lines = text.splitlines(keepends=True)
        del lines[start:end]
        method.write_text("".join(lines))
        with self.assertRaisesRegex(AssertionError, "lacks routes to .*#record-evidence"):
            self.check_navigation(root)

    def test_reading_cases_have_distinct_tasks_and_held_out_expectations(self):
        cases = json.loads((self.stage() / CASES).read_text())
        self.assertCountEqual([case["id"] for case in cases], [f"{i:02}" for i in range(1, 23)] + ["13b"])
        self.assertEqual(len({case["task"].strip() for case in cases}), len(cases))
        for case in cases:
            self.assertTrue(case["task"].strip() and case["expect"].strip(), case["id"])


if __name__ == "__main__":
    unittest.main()
