"""Tests for assurance.py, on a small checkout with two tills that write to one order book.

RealModel runs TLC when TLA2TOOLS names tla2tools.jar (and JAVA a java binary, default java); without them it is
skipped, which is not a pass. With REQUIRE_TLC=1, as CI sets it, a missing TLA2TOOLS fails instead.
"""

import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import unittest.mock

import assurance

TEMPLATE = Path(__file__).resolve().parents[1] / "templates" / "verified.toml"
CODE = '''"""Orders."""
import threading


class Book:
    def __init__(self):
        self._rows, self._lock = [], threading.Lock()

    def add(self, order):
        with self._lock:
            rows = list(self._rows)
            self._rows = rows + [order]

    def count(self):
        return len(self._rows)
'''
# The lock is gone, so another till can write between the two steps. The model below still takes them as one.
SPLIT = CODE.replace(
    """        with self._lock:
            rows = list(self._rows)
            self._rows = rows + [order]
""",
    """        rows = list(self._rows)
        self._rows = rows + [order]
""",
)
MODEL = r"""---- MODULE Orders ----
EXTENDS Naturals, FiniteSets
CONSTANTS Tills, MaxOrders
VARIABLES book, written
Init == book = {} /\ written = 0
Add(t) == /\ written < MaxOrders
          /\ book' = book \cup {<<t, written>>}
          /\ written' = written + 1
Next == \E t \in Tills : Add(t)
NoLostOrder == written = Cardinality(book)
====
"""
BOUNDS = """CONSTANTS
  Tills = {a, b}
  MaxOrders = 3
INIT Init
NEXT Next
INVARIANT NoLostOrder
CHECK_DEADLOCK FALSE
"""


def state_rule(stale: bool, unknown: bool) -> str:
    """
    post: (__return__ == "current") == (not stale and not unknown)
    post: (__return__ == "stale") == stale
    post: __return__ in ("stale", "unknown", "current")
    """
    return assurance.state(stale, unknown)


class Checkout(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.home = Path(folder.name).resolve()
        self.root = self.home / "project"
        for name, text in (
            ("src/orders.py", CODE),
            ("src/screen.py", "WIDTH = 80\n"),
            ("model/Orders.tla", MODEL),
            ("model/Orders.cfg", BOUNDS),
            ("notes.md", "Notes\n"),
            (".gitignore", "made.py\n*.log\n"),
        ):
            self.write(name, text)
        self.git("init", "-q")
        self.commit = self.save()
        (self.home / "evidence").mkdir()
        (self.home / "evidence/orders-tlc.txt").write_text("Model checking completed. No error has been found.\n", encoding="utf-8", newline="\n")
        self.map = self.fill()

    def git(self, *args):
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        return subprocess.run(
            [
                "git",
                "-c",
                "user.name=t",
                "-c",
                "user.email=t@example.org",
                "-c",
                "commit.gpgsign=false",
                "-c",
                "core.autocrlf=false",
                "-C",
                str(self.root),
                *args,
            ],
            env=env,
            check=True,
            capture_output=True,
            text=True, encoding="utf-8"
        ).stdout.strip()

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")

    def save(self):
        self.git("add", "-A")
        self.git("commit", "-qm", "x", "--allow-empty")
        return self.git("rev-parse", "HEAD")

    def fill(self, **changes):
        """The template with this checkout's commit and evidence, and any field written anew."""
        pin = hashlib.sha256((self.home / "evidence/orders-tlc.txt").read_bytes()).hexdigest()
        out = []
        for line in (
            TEMPLATE.read_text(encoding="utf-8").replace("0" * 64, pin).replace("0" * 40, self.commit).splitlines()
        ):
            key = line.partition(" = ")[0]
            out.append(f"{key} = {changes.pop(key)}" if key in changes else line)
        self.assertEqual(changes, {})
        return "\n".join(out).encode()

    def assess(self, data=None):
        [found] = assurance.assess(data or self.map, "verified.toml", self.root, self.home)[0]
        return found

    def assertStale(self, *parts, data=None):
        found = self.assess(data)
        self.assertEqual(found["state"], "stale", found)
        for part in parts:
            self.assertTrue(any(part in reason for reason in found["stale"]), (part, found["stale"]))
        return found

    def assertUnknown(self, part, data=None):
        found = self.assess(data)
        self.assertEqual((found["state"], found["stale"]), ("unknown", []))
        self.assertTrue(any(part in reason for reason in found["unknown"]), (part, found["unknown"]))


class States(Checkout):
    def test_nothing_changed_is_current(self):
        found = self.assess()
        self.assertEqual((found["state"], found["stale"], found["unknown"]), ("current", [], []))

    def test_a_change_outside_the_scope_leaves_it_current(self):
        self.write("notes.md", "Other notes\n")
        self.save()
        self.assertEqual(self.assess()["state"], "current")

    def test_a_changed_step_is_stale_whether_it_is_committed_or_not(self):
        self.write("src/orders.py", SPLIT)
        self.assertStale("src/orders.py::Book.add changed", "with self._lock")
        self.save()
        self.assertStale("src/orders.py::Book.add changed")

    def test_a_changed_decorator_or_contract_comment_is_a_changed_step(self):
        for old, new in (
            ("    def add(", "    @staticmethod\n    def add("),
            ("            rows = list", "            # post: rows\n            rows = list"),
        ):
            self.write("src/orders.py", CODE.replace(old, new))
            self.assertStale("src/orders.py::Book.add changed")

    def test_a_renamed_function_is_found_under_its_new_name(self):
        self.write("src/orders.py", CODE.replace("def add(", "def append("))
        self.assertStale("Book.add is gone; src/orders.py::Book.append has the same steps")

    def test_a_moved_function_is_found_in_another_file(self):
        self.write("src/orders.py", "")
        self.write("src/book.py", CODE)
        self.assertStale("Book.add is gone; src/book.py::Book.add has the same steps")

    def test_a_deleted_function_or_file_is_gone(self):
        self.write("src/orders.py", CODE.replace("def add(", "def other(").replace("rows + [order]", "[order]"))
        self.assertEqual(
            [r for r in self.assertStale()["stale"] if "is gone" in r], ["src/orders.py::Book.add is gone"]
        )
        (self.root / "src/orders.py").unlink()
        self.assertStale("src/orders.py::Book.add is gone")

    def test_a_new_writer_is_found_in_any_file_of_the_scope(self):
        for text in (
            "def wipe(book):\n    book._rows.clear()\n",
            "def wipe(book):\n    setattr(book, '_rows', [])\n",
            "async def wipe(book):\n    del book._rows\n",
            "wipe = lambda book: book._rows.pop()\n",
            "from orders import _rows\n",
        ):
            with self.subTest(text):
                self.write("src/admin.py", text)
                owner = "wipe" if "def" in text else "<module>"
                self.assertStale(f"src/admin.py::{owner} now uses _rows")

    def test_a_known_user_of_one_name_that_takes_up_another_is_a_new_user(self):
        both = self.fill(touches='["_rows", "_lock"]')
        self.assertEqual(self.assess(both)["state"], "current")
        text = "with self._lock:\n            return len(self._rows)"
        self.write("src/orders.py", CODE.replace("return len(self._rows)", text))
        self.assertStale("src/orders.py::Book.count now uses _lock", data=both)
        self.write("src/orders.py", CODE)
        self.assertUnknown("nothing in scope used _lines", self.fill(touches='["_rows", "_lines"]'))

    def test_a_user_of_the_state_that_stops_is_stale(self):
        self.write("src/orders.py", CODE.replace("len(self._rows)", "0"))
        self.assertStale("src/orders.py::Book.count no longer uses _rows")

    def test_altered_bounds_are_quoted(self):
        self.write("model/Orders.cfg", BOUNDS.replace("MaxOrders = 3", "MaxOrders = 1"))
        self.assertStale("model/Orders.cfg changed: -  MaxOrders = 3; +  MaxOrders = 1")

    def test_a_rewritten_invariant_goes_to_the_owner(self):
        self.write("model/Orders.tla", MODEL.replace("NoLostOrder == written = Card", "NoLostOrder == written >= Card"))
        self.assertStale("no longer states the approved invariant", "docs/decisions/0007-orders.md: the owner decides")
        # Nor does it help to write the new text into the map as well: the confirmed revision did not hold it.
        self.assertStale(
            "nothing confirmed it", data=self.fill(invariant='"NoLostOrder == written >= Cardinality(book)"')
        )

    def test_an_invariant_with_something_added_goes_to_the_owner(self):
        line = "NoLostOrder == written = Cardinality(book)"
        for more in (" \\/ TRUE", "\n  \\/ TRUE", "\n\n  \\/ TRUE"):
            self.write("model/Orders.tla", MODEL.replace(line, line + more))
            self.assertStale("docs/decisions/0007-orders.md: the owner decides")
            self.write("model/Orders.tla", MODEL)
        self.assertStale("nothing confirmed it", data=self.fill(invariant='"NoLostOrder == written"'))

    @unittest.skipIf(sys.platform == "win32", "Windows files have no execute bit")
    def test_a_changed_mode_is_a_change(self):
        for name, scope in (("src/orders.py", '["src"]'), ("model/Orders.cfg", '["src", "model"]')):
            (self.root / name).chmod(0o755)
            self.assertUnknown(f"{name} changed in scope", self.fill(scope=scope))
            # A disk without modes shows any mode, so the recorded one counts there.
            self.git("config", "core.filemode", "false")
            self.assertEqual(self.assess(self.fill(scope=scope))["state"], "current")
            self.git("update-index", "--chmod=+x", name)
            self.assertUnknown(f"{name} changed in scope", self.fill(scope=scope))
            self.git("update-index", "--chmod=-x", name)
            self.git("config", "core.filemode", "true")
            (self.root / name).chmod(0o644)

    def test_a_link_in_scope_is_never_current(self):
        (self.root / "same.py").write_bytes((self.root / "src/screen.py").read_bytes())
        for target in ("../same.py", "../none.py", "../model"):
            (self.root / "src/screen.py").unlink()
            (self.root / "src/screen.py").symlink_to(target)
            self.assertUnknown("src/screen.py is a link in scope, and what it points to is not compared")
        self.commit = self.save()
        self.assertUnknown("src/screen.py is a link in scope", self.fill())

    def test_another_change_in_scope_is_unknown_and_never_current(self):
        for name, text in (
            ("src/screen.py", "WIDTH = 90\n"),
            ("src/new.py", "X = 1\n"),
            ("src/table.csv", "a\n"),
            ("src/orders.py", CODE + "\n\nLIMIT = 3\n"),
        ):
            with self.subTest(name):
                before = (self.root / name).read_bytes() if (self.root / name).exists() else None
                self.write(name, text)
                self.assertUnknown(f"{name} changed in scope")
                (self.root / name).unlink() if before is None else (self.root / name).write_bytes(before)
        (self.root / "src/screen.py").unlink()
        self.assertUnknown("src/screen.py was removed from the scope")

    def test_what_cannot_be_compared_is_unknown(self):
        self.write("src/made.py", "X = 1\n")
        self.assertUnknown("src/made.py is in scope but ignored by git")
        (self.root / "src/made.py").unlink()
        self.write("src/__pycache__/orders.log", "bytecode\n")
        self.assertEqual(self.assess()["state"], "current")
        for number in range(8):
            self.write(f"src/limit{number}.log", "MaxOrders=1\n")
        self.assertUnknown("src/limit0.log is in scope but ignored by git")
        self.assertUnknown("2 more files in scope are ignored by git")
        for number in range(8):
            (self.root / f"src/limit{number}.log").unlink()
        self.write("src/broken.py", "def (\n")
        self.assertUnknown("src/broken.py cannot be read as Python")
        (self.root / "src/broken.py").unlink()
        self.assertUnknown("nothing in scope used _lines", self.fill(touches='["_lines"]'))
        self.assertUnknown("is not in this checkout's history", self.fill(revision=f'"{"a" * 40}"'))

    def test_a_revision_of_another_branch_is_unknown(self):
        self.git("checkout", "-qb", "side")
        side = self.save()
        self.git("checkout", "-q", "-")
        self.git("commit", "-qm", "y", "--allow-empty")
        self.assertUnknown("is not in this checkout's history", self.fill(revision=f'"{side}"'))

    def test_evidence_that_is_missing_or_changed_is_unknown(self):
        (self.home / "evidence/orders-tlc.txt").write_text("other\n", encoding="utf-8", newline="\n")
        self.assertUnknown("is not the one that was recorded")
        (self.home / "evidence/orders-tlc.txt").unlink()
        self.assertUnknown("cannot be read")

    def test_a_check_that_did_not_succeed_confirms_nothing(self):
        for outcome in ("INCONCLUSIVE", "NOT_RUN", "COUNTEREXAMPLE_FOUND"):
            self.assertStale("confirms nothing", data=self.fill(outcome=f'"{outcome}"'))

    def test_a_symbol_or_input_that_was_never_there_is_stale(self):
        self.assertStale("was not there", data=self.fill(symbols='["src/orders.py::Book.remove"]'))
        self.assertStale("was not there", data=self.fill(inputs='["model/Other.cfg"]'))

    def test_the_run_changes_no_file(self):
        def files():
            return {p: p.read_bytes() for p in self.home.rglob("*") if p.is_file()}

        self.write("src/orders.py", SPLIT)
        before = files()
        self.assess()
        self.assertEqual(files(), before)


class Input(Checkout):
    def test_a_path_with_a_root_or_a_drive_is_outside_on_every_host(self):
        for name in ("src", "src/orders.py", "src/a:b.py"):
            self.assertTrue(assurance.inside(name), name)
        for name in ("C:src", "1:src", "notes:1.py", "C:/src", "/src", "//host/share/src", "../src", "src\\orders.py"):
            self.assertFalse(assurance.inside(name), name)

    def test_a_saved_output_is_named_from_the_folder_of_the_map_on_every_host(self):
        pin = "a" * 64
        for name in ("/x", "\\x", "saved\\x", "C:/x", "C:x", "1:x", "notes:1.md"):
            with self.subTest(name), self.assertRaisesRegex(assurance.BadInput, "relative to the map"):
                self.assess(self.fill(evidence=f"{{ '{name}' = '{pin}' }}"))
        for name in ("saved/x", "../saved/x", "saved/a:b"):
            with self.subTest(name):
                self.assertUnknown("cannot be read", self.fill(evidence=f"{{ '{name}' = '{pin}' }}"))
        # Windows resolves saved/a:b to drive A:, and no relative path leads there
        with unittest.mock.patch.object(os.path, "relpath", side_effect=ValueError("path is on mount 'A:'")):
            self.assertUnknown("cannot be read", self.fill(evidence=f"{{ 'saved/a:b' = '{pin}' }}"))

    def test_a_map_that_is_not_valid_is_refused(self):
        for changes in (
            {"symbols": '["src/orders.py"]'},
            {"symbols": '["model/x.py::f"]'},
            {"scope": "[]"},
            {"scope": '["../src"]'},
            {"scope": '["/src"]'},
            {"scope": '["C:src"]'},   # a drive leaves the root too, and is refused on every host
            {"scope": '["C:/src"]'},
            {"inputs": '["/etc/hosts"]'},
            {"touches": '["self._rows"]'},
            {"revision": '"abc"'},
            {"evidence": "{}"},
            {"says": '" "'},
            {"check": "3"},
            {"symbols": "[]\nextra = 1"},
            {"symbols": '["src/orders.py::Book.add", "src/orders.py::Book.add"]'},
        ):
            with self.subTest(changes), self.assertRaises(assurance.BadInput):
                self.assess(self.fill(**changes))
        text = self.fill().decode()
        for bad in (
            text.replace("properties/1", "properties/2"),
            text + text[text.index("[[property]]") :],
            text[: text.index("[[property]]")],
            text.replace('id = "no', 'name = "no'),
            "x = ",
        ):
            with self.subTest(bad[:40]), self.assertRaises(assurance.BadInput):
                self.assess(bad.encode())

    def test_the_whole_checkout_can_be_the_scope(self):
        self.write("notes.md", "Other\n")
        self.assertUnknown("notes.md changed in scope", self.fill(scope='["."]'))

    def test_the_command_gives_a_code_for_each_state(self):
        path = self.home / "verified.toml"
        path.write_bytes(self.map)

        def run(*args):
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                return assurance.main([str(path), "--repository", str(self.root), *args]), out.getvalue()

        self.assertEqual(run()[0], 0)
        self.write("src/screen.py", "WIDTH = 90\n")
        self.assertEqual(run()[0], 3)
        self.write("src/orders.py", SPLIT)
        code, said = run()
        self.assertEqual(code, 1)
        self.assertIn("bring the model in line with the code, then run: java -jar", said)
        self.assertEqual(json.loads(run("--json")[1])["properties"][0]["state"], "stale")
        self.assertEqual(assurance_quiet([str(path), "--repository", str(self.root / "src")]), 2)
        self.assertEqual(assurance_quiet([str(self.home / "none.toml"), "--repository", str(self.root)]), 2)


def assurance_quiet(args):
    with contextlib.redirect_stderr(io.StringIO()):
        return assurance.main(args)


@unittest.skipUnless(
    os.environ.get("TLA2TOOLS") or os.environ.get("REQUIRE_TLC") == "1",
    "TLC is not installed (set TLA2TOOLS); this is not a pass",
)
class RealModel(Checkout):
    def tlc(self):
        if not os.environ.get("TLA2TOOLS"):
            self.fail("REQUIRE_TLC=1 needs TLA2TOOLS to name tla2tools.jar 1.7.4")
        with tempfile.TemporaryDirectory() as states:
            done = subprocess.run(
                [
                    os.environ.get("JAVA", "java"),
                    f"-Djava.io.tmpdir={states}",
                    "-XX:+UseParallelGC",
                    "-jar",
                    os.environ["TLA2TOOLS"],
                    "-metadir",
                    states,
                    "-config",
                    "Orders.cfg",
                    "Orders.tla",
                ],
                cwd=self.root / "model",
                capture_output=True,
                text=True, encoding="utf-8"
            )
        return done.returncode == 0 and "No error has been found" in done.stdout

    def test_a_model_that_still_passes_is_stale_once_its_code_has_changed(self):
        self.assertTrue(self.tlc())
        self.assertEqual(self.assess()["state"], "current")
        self.write("src/orders.py", SPLIT)
        self.assertTrue(self.tlc(), "the model knows nothing of the code, so it passes as before")
        self.assertStale("src/orders.py::Book.add changed")
        self.write("model/Orders.tla", MODEL.replace("book \\cup {<<t, written>>}", "{<<t, written>>}"))
        self.assertFalse(self.tlc(), "the check can fail")


if __name__ == "__main__":
    unittest.main()
