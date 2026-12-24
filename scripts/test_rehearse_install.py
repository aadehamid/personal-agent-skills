#!/usr/bin/env python3
"""Tests for what rehearse_install.py decides before it installs or deletes anything. The rehearsal itself runs in the
install workflow. Nothing here calls the part that deletes."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import rehearse_install as ri  # noqa: E402


class Clones(unittest.TestCase):
    """--remove-source deletes the folders that this function lets through."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name).resolve()
        self.clone = self.dir / "clone"
        (self.clone / ".git").mkdir(parents=True)
        self.work = self.dir / "work"

    def refused(self, *values, words, work=None):
        with self.assertRaises(ri.CannotStart) as caught:
            ri.clones(values, work or self.work)
        self.assertIn(words, str(caught.exception))

    def test_a_clone_is_taken(self):
        self.assertEqual(ri.clones([f"cursor-plugins={self.clone}"], self.work), {"cursor-plugins": self.clone})
        self.assertEqual(ri.clones([], self.work), {})

    def test_a_wrong_or_repeated_name_is_refused(self):
        self.refused(f"cursor-plugin={self.clone}", words="each of these names once")
        self.refused(f"cursor-plugins={self.clone}", f"cursor-plugins={self.clone}", words="each of these names once")

    def test_a_link_and_a_folder_that_is_no_clone_are_refused(self):
        (self.dir / "link").symlink_to(self.clone)
        (self.dir / "shared").mkdir()
        (self.clone / "part").mkdir()
        (self.dir / "far/away").mkdir(parents=True)
        (self.dir / "far/clone/.git").mkdir(parents=True)
        (self.dir / "mount").symlink_to(self.dir / "far/away")     # mount/../clone is far/clone, not clone
        (self.dir / "nowhere").symlink_to(self.dir / "gone")
        for place in ("link", "shared", "clone/part", "nothing", "mount/../clone", "nowhere/../clone", "shared/../clone"):
            with self.subTest(place=place):
                self.refused(f"cursor-plugins={self.dir}/{place}", words="has to be the folder of a clone")
        self.refused("cursor-plugins=", words="has to be the folder of a clone")
        self.refused("cursor-plugins", words="has to be the folder of a clone")

    def test_a_clone_that_holds_something_else_is_refused(self):
        self.refused(f"cursor-plugins={self.clone}", words="must not hold", work=self.clone / "work")
        with mock.patch.object(ri, "ROOT", self.clone / "checkout"):
            self.refused(f"cursor-plugins={self.clone}", words="must not hold")
        with mock.patch.object(ri, "ROOT", self.clone):
            self.refused(f"cursor-plugins={self.clone}", words="must not hold")
        with mock.patch.object(ri, "ROOT", self.dir):
            self.refused(f"cursor-plugins={self.clone}", words="must not hold")
        for home in (self.clone, self.clone / "me"):
            with mock.patch.object(ri.Path, "home", return_value=home):
                self.refused(f"cursor-plugins={self.clone}", words="must not hold")


class KnownGaps(unittest.TestCase):
    """A suite may fail only for the package that the core leaves out."""

    def result(self, skill, out, code=1):
        with tempfile.TemporaryDirectory() as folder:
            args = mock.Mock(quick=False)
            with mock.patch.object(ri.Rehearsal, "__init__", return_value=None):
                rehearsal = ri.Rehearsal()
            rehearsal.args, rehearsal.results = args, []
            route = ri.Route("Git", Path(folder), {("new", "core"): Path(folder)})
            with mock.patch.object(ri.Rehearsal, "run", return_value=(code, out)), mock.patch.object(ri, "SKILLS", (skill,)), mock.patch("builtins.print"):
                rehearsal.suites(route)
            return rehearsal.results[0]["result"]

    def test_only_the_named_reason_counts(self):
        head, foot = "ERROR: test_guide (unittest.loader._FailedTest.test_guide)\n", "Ran 5 tests in 1s\n\nFAILED (errors=1)\n"
        skill = "ontology-visualization"
        self.assertEqual(self.result(skill, "ERROR guide.py needs markdown-it-py: run it\n" + head + foot), "PASSED")
        self.assertEqual(self.result(skill, head + "No module named 'guide'\n" + foot), "FAILED")
        self.assertEqual(self.result(skill, "guide.py needs markdown-it-py\n" + head + "FAIL: test_other (x)\n" + foot), "FAILED")
        for more in ("errors=2", "failures=1, errors=1", "errors=1, unexpected successes=1"):
            self.assertEqual(self.result(skill, "guide.py needs markdown-it-py\n" + head + foot.replace("errors=1", more)), "FAILED")
        self.assertEqual(self.result(skill, "guide.py needs markdown-it-py\n" + head + foot.replace("errors=1", "errors=1, skipped=3")), "PASSED")
        self.assertEqual(self.result("rdf-store", head + foot), "FAILED")
        self.assertEqual(self.result("rdf-store", "Ran 5 tests in 1s\n\nOK\n", code=0), "PASSED")
        self.assertEqual(self.result("rdf-store", "Ran 0 tests in 0s\n\nOK\n", code=0), "FAILED")
        self.assertEqual(self.result("rdf-store", "it crashed\n"), "FAILED")


if __name__ == "__main__":
    unittest.main()
