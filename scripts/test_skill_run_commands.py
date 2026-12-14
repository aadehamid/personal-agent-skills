"""Check that every Python command the data skills give runs through uv without the calling project.

The one form is `uv run --no-project [--with <package>]... python <script or -m/-c>`; uv's `-q`, `--with=` and
`--` spellings, options in any order and backslash-continued lines count as the same form. `--no-project` keeps uv
from installing a project the agent happens to stand in, and `python` is the name uv gives the interpreter on
every system, where `python3` does not exist on a default Windows install. The check reads every file Git
tracks under the data skills, so a SKILL.md, reference, README, template, docstring or test that brings back
another form fails here.

Run from the repository root: python3 -m unittest discover -s scripts -p test_skill_run_commands.py
"""
from pathlib import Path
import re
import subprocess
import unittest

REPO = Path(__file__).resolve().parent.parent
SKILLS = ("ontology", "ontology-change", "rdf-store", "ontology-to-lpg", "ontology-visualization")
TEXT = {".md", ".py", ".sh", ".yaml", ".yml", ".ttl", ".html", ".json", ".toml", ".txt"}

# uv's own options that may stand between `uv run` and the interpreter, in any order.
UV_OPTIONS = r"""(?:[ \t]+(?:-q|--quiet|--no-project|--with(?:=|[ \t]+)[^\s`'"]+))*"""
# A Python command: the interpreter at a word start, any interpreter flags, then a script, a module, inline
# code or a script read from standard input.
PYTHON = re.compile(r"(?<![\w/.\-])(python(?:3(?:\.\d+)?)?)[ \t]+"
                    r"(?:-[bBdEhiIOqsSuvVx]+[ \t]+|-[XW][ \t]*[^\s`'\"]+[ \t]+)*"
                    r"(?:-[mc]\b|[\w<>./{}$-]*\.py\b|-(?=[ \t]|$))")
# What must stand right before the interpreter: `uv run`, uv's options, an optional `--`, then a space.
UV_PREFIX = re.compile(r"\buv run(" + UV_OPTIONS + r")(?:[ \t]+--)?[ \t]+$")
# `uv run` used as a command (followed by a space or a tab), with its options.
UV_RUN = re.compile(r"\buv run(?=[ \t])(" + UV_OPTIONS + ")")


def logical_lines(text):
    """Each command line with its backslash-newline continuations joined, as (text, starts): starts maps each
    offset in the joined text where a physical line begins to that line's number, counted from 1."""
    joined, starts = "", []
    for number, line in enumerate(text.splitlines(), 1):
        starts.append((len(joined), number))
        if line.endswith("\\"):
            joined += line[:-1] + " "
            continue
        yield joined + line, starts
        joined, starts = "", []
    if starts:
        yield joined, starts


def line_at(starts, offset):
    return max(number for start, number in starts if start <= offset)


def problems(text):
    """Each physical line, numbered from 1, that gives a Python command in another form, with what is wrong."""
    found = []
    for line, starts in logical_lines(text):
        for match in PYTHON.finditer(line):
            name, at = match.group(1), line_at(starts, match.start())
            if name != "python":
                found.append((at, f"{name} instead of python"))
            else:
                prefix = UV_PREFIX.search(line[:match.start()])
                if not prefix or not re.search(r"(?<!\S)--no-project(?!\S)", prefix.group(1)):
                    found.append((at, "python without `uv run --no-project` before it"))
        for match in UV_RUN.finditer(line):
            if not re.search(r"(?<!\S)--no-project(?!\S)", match.group(1)):
                found.append((line_at(starts, match.start()), "uv run without --no-project"))
    return found


def tracked_files():
    listing = subprocess.run(["git", "ls-files", "-z", "--", *(f"skills/data/{s}" for s in SKILLS)], cwd=REPO,
                             stdin=subprocess.DEVNULL, capture_output=True, check=True)
    return [REPO / name for name in listing.stdout.decode().split("\0") if name]


class RunCommands(unittest.TestCase):
    def test_every_data_skill_command_uses_the_one_form(self):
        files = [p for p in tracked_files() if p.suffix in TEXT]
        self.assertTrue(files, "no data skill files found")
        report = [f"{p.relative_to(REPO)}:{n}: {why}"
                  for p in files for n, why in problems(p.read_text(encoding="utf-8"))]
        self.assertEqual(report, [], "\n" + "\n".join(report))

    def test_the_one_form_passes(self):
        for line in ("uv run --no-project --with rdflib python scripts/check_taxonomy.py x.ttl",
                     "`uv run --no-project python -m unittest test_docs`",
                     "uv run -q --no-project --with pyoxigraph --with x==1.2 python rdfstore.py pack",
                     "  uv run --no-project python - <<'PY'",
                     "#!/usr/bin/env python3",
                     "the interpreter is python on Windows",
                     'self.assertIn(pin, line) if "uv run" in line else None'):
            self.assertEqual(problems(line), [], line)

    def test_each_allowed_spelling_passes(self):
        for text in ("uv run --no-project --with=rdflib python x.py",
                     "uv run --no-project -q python x.py",
                     "uv run --quiet --no-project python x.py",
                     "uv run --with rdflib --no-project python x.py",
                     "uv run --no-project -- python x.py",
                     "uv run --no-project --with rdflib -- python -m unittest test_x",
                     "uv run\t--no-project\t--with rdflib\tpython\tx.py",
                     "uv run --no-project python -B x.py",
                     "uv run --no-project python -X utf8 -m unittest test_x",
                     "uv run --no-project \\\n  --with rdflib \\\n  python scripts/x.py \\\n  --config c.json"):
            self.assertEqual(problems(text), [], text)

    def test_each_other_form_fails(self):
        for line, why in (("python3 check_docs.py --releases r", "python3 instead of python"),
                          ("uv run --no-project --with rdflib python3 build.py", "python3 instead of python"),
                          ("curl -s url | python3 -c 'print(1)'", "python3 instead of python"),
                          ("python -m pytest tests/", "python without `uv run --no-project` before it"),
                          ("run `python scripts/x.py`", "python without `uv run --no-project` before it"),
                          ("uv run --with rdflib python x.py", "uv run without --no-project"),
                          ("uv run --with=rdflib python x.py", "uv run without --no-project"),
                          ("uv run -q python x.py", "uv run without --no-project"),
                          ("python3.11 scripts/x.py", "python3.11 instead of python"),
                          ("python3.12 -m pytest", "python3.12 instead of python"),
                          ("uv run --no-project python3.11 scripts/x.py", "python3.11 instead of python"),
                          ("python -B scripts/x.py", "python without `uv run --no-project` before it"),
                          ("python -O -m unittest", "python without `uv run --no-project` before it"),
                          ("python -X utf8 scripts/x.py", "python without `uv run --no-project` before it"),
                          ("python3 -X utf8 scripts/x.py", "python3 instead of python"),
                          ("python\tscripts/x.py", "python without `uv run --no-project` before it"),
                          ("python - <<'PY'", "python without `uv run --no-project` before it")):
            self.assertIn(why, [w for _, w in problems(line)], line)

    def test_a_continued_command_is_read_whole_and_reported_on_its_own_line(self):
        text = "intro\nuv run --with rdflib \\\n  python scripts/x.py \\\n  --config c.json\nafter\n"
        self.assertEqual(problems(text), [(3, "python without `uv run --no-project` before it"),
                                          (2, "uv run without --no-project")])
        text = "intro\n\nuv run --no-project \\\n  --with rdflib \\\n  python3 scripts/x.py\n"
        self.assertEqual(problems(text), [(5, "python3 instead of python")])
        self.assertEqual(problems("uv run --no-project \\\n  python3 x.py \\"), [(2, "python3 instead of python")])


if __name__ == "__main__":
    unittest.main()
