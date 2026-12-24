"""The data skills' scripts read, write and print the same text on every computer.

Without a named encoding Python uses the computer's own, and without a named line ending it writes two bytes for one on
Windows. Both change digests and reports. These tests read the code of each script, so a new one is covered as well.
"""
import ast
import unittest
from pathlib import Path

DATA = Path(__file__).resolve().parents[1] / "skills" / "data"
SCRIPTS = [p for folder in ("scripts", "docker", "references/diagrams") for p in sorted(DATA.glob(f"*/{folder}/*.py")) if not p.name.startswith("test_")]
MODE_AT = {"open": 1, "fdopen": 1, "NamedTemporaryFile": 0, "TemporaryFile": 0}   # which argument is the mode
RUNS = ("run", "Popen", "check_output")


def says(node, *allowed):
    """Whether an argument is one of these values. One that is no plain text in the code cannot be judged here."""
    return not isinstance(node, ast.Constant) or node.value in allowed


def problems(source):
    """(line, what is wrong) for each text that is opened, read or written without UTF-8 or without "\\n" at its line ends."""
    found = []
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Call):
            continue
        name = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
        owner = ast.unparse(node.func.value) if isinstance(node.func, ast.Attribute) else ""
        given = {k.arg: k.value for k in node.keywords}
        first = node.args[0].value if node.args and isinstance(node.args[0], ast.Constant) else None
        method = name == "open" and (owner.startswith("Path(") or isinstance(first, str) and first and set(first) <= set("rwaxbt+") or "encoding" in given)
        if name in MODE_AT and owner != "os" and (owner in ("", "io", "tempfile") or method) or name == "fdopen":   # not a file in a ZIP
            at = 0 if name == "open" and owner not in ("", "io") else MODE_AT[name]
            mode = given.get("mode") or (node.args[at] if len(node.args) > at else None)
            mode = mode.value if isinstance(mode, ast.Constant) else "r" if mode is None and name in ("open", "fdopen") else "b" if mode is None else "?"
            if "b" not in mode and "encoding" not in given:
                found.append((node.lineno, f"{name} without encoding"))
            if set(mode) & set("wax+") and "b" not in mode and "newline" not in given:
                found.append((node.lineno, f"{name} to write without newline"))
        if name in ("read_text", "write_text"):
            if "encoding" not in given and len(node.args) < (1 if name == "read_text" else 2):
                found.append((node.lineno, f"{name} without encoding"))
            if name == "write_text" and "newline" not in given:
                found.append((node.lineno, "write_text without newline"))
        opens = name in MODE_AT or name in ("read_text", "write_text") or name in RUNS and owner == "subprocess"
        if opens and "encoding" in given and not says(given["encoding"], "utf-8", "utf-8-sig"):
            found.append((node.lineno, f"{name} in another encoding"))
        if opens and "newline" in given and not says(given["newline"], "", "\n"):
            found.append((node.lineno, f"{name} with another line ending"))
        if name in RUNS and owner == "subprocess" and {"text", "universal_newlines"} & given.keys() and "encoding" not in given:
            found.append((node.lineno, f"{name} reads text without encoding"))
    return found


def streams(source):
    """The standard streams that the script sets to UTF-8, and "late" when a function does it after reading its arguments."""
    tree = ast.parse(source)
    loops = [n for n in ast.walk(tree) if isinstance(n, ast.For) and "reconfigure(encoding='utf-8'" in ast.unparse(n)]
    late = {"late" for f in ast.walk(tree) if isinstance(f, ast.FunctionDef) for n in ast.walk(f) if n in loops
            for c in ast.walk(f) if isinstance(c, ast.Call) and getattr(c.func, "attr", "") == "parse_args" and c.lineno < n.lineno}
    return late | {s for s in ("stdout", "stderr") if any(f"sys.{s}" in ast.unparse(n) for n in loops)}


class TextFiles(unittest.TestCase):
    def test_every_script_says_how_it_reads_and_writes_a_text(self):
        self.assertGreater(len(SCRIPTS), 50)
        for path in SCRIPTS:
            with self.subTest(path.relative_to(DATA).as_posix()):
                self.assertEqual(problems(path.read_text(encoding="utf-8")), [])

    def test_every_program_prints_in_utf_8(self):
        for path in SCRIPTS:
            source = path.read_text(encoding="utf-8")
            if ('__name__ == "__main__"' in source or path.parent.name == "diagrams") and "print(" in source:
                with self.subTest(path.relative_to(DATA).as_posix()):
                    self.assertEqual(streams(source), {"stdout", "stderr"})

    def test_what_the_tests_above_look_for(self):
        for good in ("open(p, 'rb')", "open(p, encoding='utf-8')", "open(p, 'w', encoding='utf-8', newline='')", "os.open(p, 1)", "os.fdopen(f, 'wb')",
                     "p.read_text('utf-8')", "tempfile.NamedTemporaryFile()", "subprocess.run(c)", "subprocess.run(c, text=True, encoding='utf-8')", "self.archive.open(n)", "Path(p).open('rb')", "p.open('rb')", "open(p, encoding=e)"):
            self.assertEqual(problems(good), [], good)
        for bad, count in (("open(p)", 1), ("open(p, 'w')", 2), ("os.fdopen(f, 'w', encoding='utf-8')", 1), ("open(p, mode='a', encoding='utf-8')", 1), ("p.read_text()", 1), ("Path(p).open('w')", 2),
                           ("p.write_text(t)", 2), ("p.open('w')", 2), ("open(p, 'r+', encoding='utf-8')", 1), ("p.write_text(t, encoding='cp1252', newline='\\r\\n')", 2), ("p.write_text(t, encoding='utf-8')", 1), ("tempfile.NamedTemporaryFile('w', encoding='utf-8')", 1), ("subprocess.run(c, text=True)", 1)):
            self.assertEqual(len(problems(bad)), count, bad)
        self.assertEqual(streams("for s in (sys.stdout, sys.stderr):\n    s.reconfigure(encoding='utf-8')"), {"stdout", "stderr"})
        for none in ("sys.stdout.reconfigure(line_buffering=True)", "for s in (sys.stdout, sys.stderr):\n    s.reconfigure(encoding='cp1252')"):
            self.assertEqual(streams(none), set())
        loop = "    for s in (sys.stdout, sys.stderr):\n        s.reconfigure(encoding='utf-8')\n"
        self.assertEqual(streams("def main():\n    a = p.parse_args()\n" + loop), {"stdout", "stderr", "late"})
        self.assertEqual(streams("def main():\n" + loop + "    a = p.parse_args()\n"), {"stdout", "stderr"})


if __name__ == "__main__":
    unittest.main()
