"""Exercise the coverage check independently of the CrossHair reports it reads."""
import ast
from itertools import product
from pathlib import Path
import re
import subprocess
import tempfile
import tomllib
import unittest
from unittest.mock import patch

import check_contracts
from contract_report import Target, classify, covers, targets, verdict


def coverage_pair(a: int, b: int, x: int, y: int, n: int) -> bool:
    """Two expected lines, zero to three observations, arbitrary line numbers.

    pre: 0 <= n <= 3
    post: __return__ == (n == 2 and a != b and ((a == x and b == y) or (a == y and b == x)))
    """
    return covers((a, b), [x, y, x][:n])


def declared_contracts(path):
    """Count owners independently, even if an unsupported form has no explicit post."""
    header = re.compile(r":?(pre|post|inv|raises)\s*[:\[]|:raises\s+[\w.]+:")
    for node in ast.walk(ast.parse(path.read_bytes(), filename=str(path))):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            continue
        doc = ast.get_docstring(node, clean=False) or ""
        clauses = [(line, match[1]) for line, raw in enumerate(doc.splitlines(), node.body[0].lineno)
                   if (match := header.match(raw.strip()))]
        if clauses:
            yield node.name, tuple(line for line, kind in clauses if kind == "post")


class Coverage(unittest.TestCase):
    def test_tracked_postconditions_have_reviewed_entries(self):
        # A precondition alone makes CrossHair check a function, even
        # without an explicit postcondition. Compare both owner and lines.
        root = check_contracts.ROOT
        tracked = subprocess.check_output(["git", "ls-files", "-z", "--", "*.py"], cwd=root)
        found = [(name, function, lines)
                 for name in tracked.decode().split("\0") if name
                 for function, lines in declared_contracts(root / name)]
        registered = [(t.source.relative_to(root).as_posix(), t.function, t.posts)
                      for base, path in check_contracts.INVENTORIES
                      for t in targets(base, path)]
        self.maxDiff = None
        self.assertCountEqual(registered, found)

    def test_new_clauses_are_found_even_outside_the_supported_inventory_syntax(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "new.py"
            for header in ("post:", ":post:", "post[]:", "post[x]:", ":post[x]::", "post :", "post [x]:"):
                with self.subTest(header=header):
                    path.write_text(f'def f(x):\n    """{header} __return__ == x"""\n    return x\n')
                    self.assertEqual(list(declared_contracts(path)), [("f", (2,))])
            for clause in ("pre: x > 0", ":pre: True", "pre::\n        x > 0",
                           "raises: ValueError", ":raises: ValueError", ":raises ValueError: negative"):
                with self.subTest(clause=clause):
                    path.write_text(f'def f(x):\n    """{clause}"""\n    return x\n')
                    self.assertEqual(list(declared_contracts(path)), [("f", ())])
            for header in ("inv:", "inv :"):
                path.write_text(f'class C:\n    """{header} True"""\n    async def f(self):\n        """post: True"""\n')
                self.assertEqual(list(declared_contracts(path)), [("C", ()), ("f", (4,))])
            path.write_text('def f(x):\n    """post an invoice.\n    pre-releases are allowed."""\n    return x\n')
            self.assertEqual(list(declared_contracts(path)), [])

    def test_small_reports_match_an_independent_oracle(self):
        # Include missing, repeated, reordered, substituted and surplus rows.
        for size in range(5):
            for expected in product((1, 2, 3), repeat=size):
                unique = all(expected.count(line) == 1 for line in expected)
                ordered = sorted(expected)
                for length in range(5):
                    for seen in product((1, 2, 3, 4), repeat=length):
                        want = bool(expected) and unique and ordered == sorted(seen)
                        self.assertEqual(covers(expected, list(seen)), want, (expected, seen))

    def test_exit_status_cannot_substitute_for_a_complete_report(self):
        state = {(0, False, True, False): "holds", (1, False, True, True): "counterexample"}
        for code in (-9, 0, 1, 2, 124):
            for flags in product((False, True), repeat=3):
                self.assertEqual(verdict(code, *flags), state.get((code, *flags), "unclear"))

    def test_every_row_matters(self):
        target, = [t for root, manifest in check_contracts.INVENTORIES for t in targets(root, manifest)
                   if t.name == "test_check_answer.judge_up_to_three"]
        self.assertEqual(len(target.posts), 9)
        rows = [f"{target.source}:{line}: info: Confirmed over all paths.\n" for line in target.posts]

        def holds(report):
            return classify(target, 0, "".join(report), "")[0] == "holds"

        self.assertTrue(holds(rows))
        for i, row in enumerate(rows):
            for replacement in ("", row + row, rows[i - 1], row.replace(".py:", ".py:0"),
                                row.replace("Confirmed", "Not confirmed"), row.replace(".py:", "2.py:")):
                self.assertFalse(holds(rows[:i] + [replacement] + rows[i + 1:]), (i, replacement))
        report = "".join(rows)
        for length in range(len(report)):
            self.assertFalse(holds(report[:length]), length)
        self.assertTrue(holds(reversed(rows)))

    def test_failed_launch_or_expired_process_cannot_pass(self):
        target = Target(check_contracts.ROOT / "test_sample.py", "f", (5,), ("int",), "int")
        for error in (FileNotFoundError("uv"), subprocess.TimeoutExpired("uv", 600)):
            with patch.object(subprocess, "run", side_effect=error), self.assertRaises(type(error)):
                check_contracts.check(target)


def declarations(*clauses):
    doc = "\n    ".join(clauses)
    source = f'''def f(n: int) -> int:
    """{doc}
    """
    return n
'''
    table = f"['t.py']\nf = {['(n: int) -> int', *clauses]!r}\n"
    return source, table


class Inventory(unittest.TestCase):
    source, table = declarations("pre: n > 0", "post: __return__ > 0")

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.path = self.root / "t.py"
        self.path.write_text(self.source)
        self.manifest = self.root / "expected.toml"
        self.manifest.write_text(self.table)

    def read(self):
        return list(targets(self.root, self.manifest))

    def test_unreviewed_or_ambiguous_declarations_stop_before_execution(self):
        expected = [Target(self.path, "f", (3,), ("int",), "int")]
        self.assertEqual(self.read(), expected)
        for reason, change in (
            ("expected one function", ""),
            ("expected one function", self.source * 2),
            ("signature changed", "@decorator\n" + self.source),
            ("unsupported contract", self.source.replace("post:", "post[]:")),
            ("expected a plain triple-quoted docstring", self.source.replace("post: ", r"po\x73t: ")),
            ("expected a plain triple-quoted docstring", self.source.replace("post: ", '""" """post: ')),
            ("signature changed", self.source.replace("int) -> int", "int) -> bool")),
            ("unsupported contract", self.source.replace("pre: ", ":pre: ")),
            ("missing, changed or repeated conditions", self.source.replace("> 0", "> 1")),
        ):
            self.path.write_text(change)
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, "^" + reason):
                self.read()
        self.path.write_text(self.source.replace("post: ", "post:\n        "))
        with self.assertRaises(SyntaxError):
            self.read()
        self.path.write_text(self.source)
        self.assertEqual(self.read(), expected)

    def test_matching_inventories_still_need_distinct_clauses_and_a_postcondition(self):
        # Keep source and inventory in agreement so a mismatch cannot mask the defect.
        pre, post = "pre: n > 0", "post: __return__ > 0"
        for clauses in ((pre,), (pre, "pre: n>0", post), (pre, post, post)):
            source, table = declarations(*clauses)
            self.path.write_text(source)
            self.manifest.write_text(table)
            with self.subTest(clauses=clauses), self.assertRaisesRegex(ValueError, "^missing, changed or repeated"):
                self.read()

    def test_no_extra_lines_even_in_a_comment(self):
        for mark in "\v\f\x1c\x1d\x1e\x85\u2028\u2029":
            hidden = f" # comment{mark}pre: False"
            for end in ("n > 0", "__return__ > 0"):
                self.path.write_text(self.source.replace(end, end + hidden))
                with self.subTest(mark=mark, clause=end, file="source"):
                    with self.assertRaisesRegex(ValueError, "^missing contract or ambiguous line breaks"):
                        self.read()
                self.path.write_text(self.source)
                self.manifest.write_text(self.table.replace(end, end + hidden))
                with self.subTest(mark=mark, clause=end, file="inventory"):
                    if ord(mark) < 32:
                        with self.assertRaises(tomllib.TOMLDecodeError):
                            self.read()
                    else:
                        with self.assertRaisesRegex(ValueError, "^unsupported contract"):
                            self.read()
                self.manifest.write_text(self.table)

    def test_invalid_inventories(self):
        (self.root / "link.py").symlink_to(self.path)
        self.manifest.write_text(self.table * 2)
        with self.assertRaises(tomllib.TOMLDecodeError):
            self.read()
        for reason, table in (
            ("empty inventory", ""),
            ("invalid target file or table", "['t.py']"),
            ("invalid target file or table", self.table.replace("t.py", "link.py")),
            ("invalid target file or table", self.table.replace("t.py", "../t.py")),
            ("expected one function", self.table.replace("f =", "g =")),
            ("expected one function", self.table.replace("f =", "f = 0\nx =")),
            ("missing, changed or repeated conditions", self.table.split(", 'post")[0] + "]"),
        ):
            self.manifest.write_text(table)
            with self.subTest(table=table), self.assertRaisesRegex(ValueError, "^" + reason):
                self.read()
        self.manifest.write_text(self.table)
        self.assertEqual(self.read(), [Target(self.path, "f", (3,), ("int",), "int")])
