"""Exercise the real clear-writing grader at the original message's word limit."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


EVALS = Path(__file__).resolve().parents[1] / "skills/writing/clear-writing/evals"


class Repitch(unittest.TestCase):
    def test_reply_must_be_shorter(self):
        for size, expected in [(0, False), (124, True), (125, False), (126, False), (150, False)]:
            with self.subTest(words=size), tempfile.TemporaryDirectory() as tmp:
                run = Path(tmp) / "eval-4-wait-what-repitch/with_skill/run-1"
                (run / "outputs").mkdir(parents=True)
                (run / "outputs/reply.md").write_text("word " * size)
                subprocess.run([sys.executable, str(EVALS / "grade.py"), tmp], check=True, capture_output=True)
                results = json.loads((run / "grading.json").read_text())["expectations"]
                limit, = [r for r in results if "words vs" in r["evidence"]]
                self.assertEqual(limit["passed"], expected)


if __name__ == "__main__":
    unittest.main()
