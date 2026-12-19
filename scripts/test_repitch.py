"""Exercise the real clear-writing grader at the original message's word limit."""
import json
import runpy
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


EVALS = Path(__file__).resolve().parents[1] / "skills/writing/clear-writing/evals"


class Repitch(unittest.TestCase):
    def test_grader_matches_eval_assertions(self):
        graders = runpy.run_path(str(EVALS / "grade.py"))["GRADERS"]
        cases = json.loads((EVALS / "evals.json").read_text())["evals"]
        with tempfile.TemporaryDirectory() as tmp:
            for case, grade in zip(cases, graders.values(), strict=True):
                with self.subTest(case=case["id"]):
                    self.assertCountEqual([label for label, _, _ in grade(tmp)], case["assertions"])

    def test_reply_must_be_shorter(self):
        context = (EVALS / "inputs/repitch_context.md").read_text()
        _, turn = context.split("**Claude (previous message):**")
        message, _ = turn.split("**User:**")
        original = len(message.split())
        cases = [("", False), ("  \n\t ", False), ("word", True), ("word " * (original - 1), True),
                 ("word " * original, False), ("word " * (original + 1), False),
                 ("word " * (original + original // 5), False)]
        for reply, expected in cases:
            with self.subTest(reply=repr(reply[:10]), words=len(reply.split())), tempfile.TemporaryDirectory() as tmp:
                run = Path(tmp) / "eval-4-wait-what-repitch/with_skill/run-1"
                (run / "outputs").mkdir(parents=True)
                (run / "outputs/reply.md").write_text(reply)
                subprocess.run([sys.executable, str(EVALS / "grade.py"), tmp], check=True, capture_output=True)
                results = json.loads((run / "grading.json").read_text())["expectations"]
                limit, = [r for r in results if r["text"] == "Reply is shorter than the original message"]
                self.assertEqual(limit["evidence"], f"{len(reply.split())} words vs {original}")
                self.assertEqual(limit["passed"], expected)


if __name__ == "__main__":
    unittest.main()
