"""Check that every Python command the data skills give runs through uv without the calling project.

The one form is `uv run --no-project [--with <package>]... python <script or -m/-c>`. `--no-project` keeps uv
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

# A Python command: the interpreter at a word start, then a script, a module or inline code.
PYTHON = re.compile(r"(?<![\w/.\-])python3? +(?:-[mc]\b|[\w<>./{}$-]*\.py\b|- )")
# What must stand right before it on the same line.
UV_PREFIX = re.compile(r"uv run (?:-q )?--no-project(?: --with [^\s`'\"]+)* $")
UV_RUN = re.compile(r"\buv run (?!(?:-q )?--no-project\b)")


def problems(text):
    """Each line, numbered from 1, that gives a Python command in another form, with what is wrong."""
    found = []
    for number, line in enumerate(text.splitlines(), 1):
        for match in PYTHON.finditer(line):
            command = match.group(0).split()[0]
            if command == "python3":
                found.append((number, "python3 instead of python"))
            elif not UV_PREFIX.search(line[:match.start()]):
                found.append((number, "python without `uv run --no-project` before it"))
        if UV_RUN.search(line):
            found.append((number, "uv run without --no-project"))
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
                     "the interpreter is python on Windows"):
            self.assertEqual(problems(line), [], line)

    def test_each_other_form_fails(self):
        for line, why in (("python3 check_docs.py --releases r", "python3 instead of python"),
                          ("uv run --no-project --with rdflib python3 build.py", "python3 instead of python"),
                          ("curl -s url | python3 -c 'print(1)'", "python3 instead of python"),
                          ("python -m pytest tests/", "python without `uv run --no-project` before it"),
                          ("run `python scripts/x.py`", "python without `uv run --no-project` before it"),
                          ("uv run --with rdflib python x.py", "uv run without --no-project")):
            self.assertIn(why, [w for _, w in problems(line)], line)


if __name__ == "__main__":
    unittest.main()
