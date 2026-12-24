"""Start the scripts by the commands that their skills print, in the shell the reader has.

On Windows that is Windows PowerShell, elsewhere sh. Each command is taken from the skill's text as printed, up to the
name of the script, and run with --help from the skill's folder. This shows that the shell passes the quotes on, that uv
finds the named packages and that the script starts. It does not show what the script does with real arguments, or that
the command names every package: some scripts look for one only when they need it.

Run from the repository root: uv run --no-project python scripts/test_printed_commands.py
"""
import os
import re
import subprocess
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

SKILLS = Path(__file__).resolve().parent.parent / "skills/data"
COMMAND = re.compile(r"uv run [^`\n]*?python (scripts/\w+\.py)\b")
# A package here takes gigabytes, so the command that names it is not started.
HEAVY = ("torch==",)
# Python loads this by itself. It notes the main program's file at the moment that Python runs its code. A program that is
# not there never gets so far, and Python 3.14 has forgotten the name when the program ends.
WITNESS = '''import os, sys

def note(event, args):
    main = getattr(sys.modules.get("__main__"), "__file__", None)
    if event == "exec" and main and getattr(args[0], "co_filename", None) == main:
        with open(os.environ["WITNESS"], "w", encoding="utf-8", newline="\\n") as f:
            f.write(os.path.abspath(main))

sys.addaudithook(note)
'''


def printed():
    """Each different command, as (skill folder, script, command)."""
    found = {}
    pages = ("*/SKILL.md", "*/README.md", "*/references/*.md", "*/templates/*.*")
    for page in sorted(p for pattern in pages for p in SKILLS.glob(pattern)):
        skill = SKILLS / page.relative_to(SKILLS).parts[0]
        for match in COMMAND.finditer(page.read_text(encoding="utf-8").replace("\\\n", " ")):
            command = " ".join(match[0].split())
            if not any(name in command for name in HEAVY):
                found[skill, match[1], command] = None
    return list(found)


def start(skill, command, folder, number):
    """The finished process, and the file that Python ran, or None."""
    if os.name == "nt":
        shell = ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", f"{command} --help; exit $LASTEXITCODE"]
    else:
        shell = ["sh", "-c", f"{command} --help"]
    note = folder / f"ran-{number}.txt"
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1", "PYTHONPATH": str(folder), "WITNESS": str(note)}
    run = subprocess.run(shell, cwd=skill, env=env, stdin=subprocess.DEVNULL, capture_output=True, encoding="utf-8", errors="replace", timeout=600)
    return run, Path(note.read_text(encoding="utf-8")) if note.exists() else None


class PrintedCommands(unittest.TestCase):
    def test_each_one_starts_its_script(self):
        commands = printed()
        self.assertGreater(len(commands), 30)
        with tempfile.TemporaryDirectory() as folder, ThreadPoolExecutor(4) as pool:
            folder = Path(folder)
            (folder / "sitecustomize.py").write_text(WITNESS, encoding="utf-8", newline="\n")
            runs = list(pool.map(lambda n: start(commands[n][0], commands[n][2], folder, n), range(len(commands))))
        for (skill, script, command), (run, ran) in zip(commands, runs):
            with self.subTest(f"{skill.name}: {command}"):
                said = (run.stdout + run.stderr)[-800:]
                self.assertIsNotNone(ran, said)
                self.assertTrue(ran.samefile(skill / script), ran)
                # Some scripts know no --help and refuse it with 2. A missing package or a fault ends with 1.
                self.assertIn(run.returncode, (0, 2), said)


if __name__ == "__main__":
    unittest.main()
