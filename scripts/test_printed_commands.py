"""Start every script by the command that its skill prints, in the shell its reader has.

On Windows that is Windows PowerShell, elsewhere sh. Each command is taken from the skill's text as printed, up to the
name of the script, and run with --help from the skill's folder. This shows that the shell passes the quotes on, that uv
finds the packages and that the script starts. It does not show what the script does with real arguments.

Run from the repository root: uv run --no-project python scripts/test_printed_commands.py
"""
import os
import re
import subprocess
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

SKILLS = Path(__file__).resolve().parent.parent / "skills/data"
COMMAND = re.compile(r"uv run [^`\n]*?python (scripts/\w+\.py)\b")
# Some scripts know no --help and refuse it with exit 2. Python and uv, too, exit with 2, when they find no script or
# cannot read an option. So the script's own words have to be there as well.
STARTED = r"(?m)^'?(?:usage: {0}\b|ERROR )"
# A package here takes gigabytes, so the command that names it is not started.
HEAVY = ("torch==",)


def printed():
    """Each different command, as (skill folder, script, command)."""
    found = {}
    for page in sorted(p for pattern in ("*/SKILL.md", "*/README.md", "*/references/*.md", "*/templates/*.*") for p in SKILLS.glob(pattern)):
        skill = SKILLS / page.relative_to(SKILLS).parts[0]
        for match in COMMAND.finditer(page.read_text(encoding="utf-8").replace("\\\n", " ")):
            command = " ".join(match[0].split())
            if not any(name in command for name in HEAVY):
                found[skill, match[1], command] = None
    return list(found)


def start(skill, command):
    if os.name == "nt":
        shell = ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", f"{command} --help; exit $LASTEXITCODE"]
    else:
        shell = ["sh", "-c", f"{command} --help"]
    return subprocess.run(shell, cwd=skill, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}, stdin=subprocess.DEVNULL,
                          capture_output=True, encoding="utf-8", errors="replace", timeout=600)


class PrintedCommands(unittest.TestCase):
    def test_each_one_starts_its_script(self):
        commands = printed()
        self.assertGreater(len(commands), 30)
        with ThreadPoolExecutor(4) as pool:
            runs = list(pool.map(lambda c: start(c[0], c[2]), commands))
        for (skill, script, command), run in zip(commands, runs):
            with self.subTest(f"{skill.name}: {command}"):
                said = run.stdout + run.stderr
                self.assertIn(run.returncode, (0, 2), said[-800:])
                self.assertNotIn("can't open file", said)
                self.assertRegex(said, STARTED.format(re.escape(Path(script).name)))


if __name__ == "__main__":
    unittest.main()
