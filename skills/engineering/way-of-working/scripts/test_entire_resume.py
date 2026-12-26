#!/usr/bin/env python3
"""Tests for entire-resume.sh: it sends Entire a new turn only when a tool of the main turn starts while Entire counts
the session as idle, and it never refuses a tool. A stand-in for `entire` writes down what it was sent."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parent / "entire-resume.sh"
SETTINGS = SCRIPT.parents[4] / ".claude" / "settings.json"
SESSION = "7dcbe419-e898-49c7-ab82-c76eb5af524f"


class Resume(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name).resolve()
        self.repo, self.bin, self.sent = base / "a repo", base / "bin", base / "sent"
        self.env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
        self.env["SENT"] = str(self.sent)
        self.bin.mkdir()
        for tool in ("sh", "cat", "tr", "sed", "grep", "git"):
            (self.bin / tool).symlink_to(shutil.which(tool))
        subprocess.run(["git", "init", "-q", str(self.repo)], env=self.env, check=True)
        self.state("idle")
        self.entire(0)

    def entire(self, status):
        program = self.bin / "entire"
        program.write_text(f'#!/bin/sh\necho "$*" >> "$SENT"\ncat >> "$SENT"\necho noise\necho noise >&2\nexit {status}\n', encoding="utf-8")
        program.chmod(0o755)

    def state(self, phase, session=SESSION, **more):
        folder = self.repo / ".git" / "entire-sessions"
        folder.mkdir(exist_ok=True)
        (folder / f"{session}.json").write_text(json.dumps({"session_id": session, "phase": phase, **more}, indent=2), encoding="utf-8")

    def tool(self, cwd=None, event=None, transcript="/a folder/t.jsonl", tool_input=None, **more):
        """Start the hook the way Claude Code does before a tool, and return what Entire was sent."""
        event = event or {"session_id": SESSION, "transcript_path": transcript, "cwd": str(self.repo), **more, "hook_event_name": "PreToolUse",
                          "tool_name": "Bash", "tool_input": tool_input or {"command": "git commit -m x"}, "tool_use_id": "t1"}
        p = subprocess.run(["sh", str(SCRIPT)], input=json.dumps(event, separators=(",", ":")), capture_output=True,
                           encoding="utf-8", cwd=cwd or self.repo, env={**self.env, "PATH": str(self.bin)}, timeout=60)
        self.assertEqual((p.returncode, p.stdout, p.stderr), (0, "", ""), "a tool must never notice this hook")
        return self.sent.read_text(encoding="utf-8") if self.sent.exists() else None

    def test_an_idle_session_gets_a_new_turn(self):
        command, event = self.tool().split("\n", 1)
        self.assertEqual(command, "hooks claude-code user-prompt-submit")
        self.assertEqual(json.loads(event), {"session_id": SESSION, "transcript_path": "/a folder/t.jsonl", "hook_event_name": "UserPromptSubmit",
                                             "prompt": "(The turn went on without a new prompt.)"})

    def test_a_path_with_special_characters_arrives_whole(self):
        for path in ('/a"b/t.jsonl', "C:\\Users\\new\\t.jsonl"):
            with self.subTest(path):
                self.sent.unlink(missing_ok=True)
                self.assertEqual(json.loads(self.tool(transcript=path).split("\n", 1)[1])["transcript_path"], path)

    def test_a_worktree_uses_the_state_of_its_repository(self):
        git = ["git", "-C", str(self.repo), "-c", "user.name=t", "-c", "user.email=t@example.com"]
        subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", "x"], env=self.env, check=True)
        subprocess.run([*git, "worktree", "add", "-q", str(self.repo.parent / "side")], env=self.env, check=True)
        self.assertIsNotNone(self.tool(cwd=self.repo.parent / "side"))

    def test_a_session_that_is_not_idle_is_left_alone(self):
        for phase in ("active", "ended"):
            with self.subTest(phase):
                self.state(phase, previous={"phase": "idle"})
                self.state("idle", session="another-session")
                self.assertIsNone(self.tool())

    def test_a_subagent_is_not_the_main_turn(self):
        self.assertIsNone(self.tool(agent_id="a1"))

    def test_the_input_of_a_tool_is_not_read_as_fields(self):
        fields = {"agent_id": "a1", "session_id": "another-session", "transcript_path": "/other", "last": 1}
        for value in (fields, {"command": json.dumps(fields, separators=(",", ":")) + "\necho two"}):
            with self.subTest(value):
                self.sent.unlink(missing_ok=True)
                event = json.loads(self.tool(tool_input=value).split("\n", 1)[1])
                self.assertEqual((event["session_id"], event["transcript_path"]), (SESSION, "/a folder/t.jsonl"))
        self.sent.unlink()
        self.state("idle", session="another-session")
        self.assertIsNone(self.tool(event={"tool_name": "Bash", "tool_input": fields}), "an event without its own session")

    def test_an_event_without_a_transcript_is_not_sent(self):
        self.assertIsNone(self.tool(transcript=""))
        self.assertIsNone(self.tool(event={"session_id": SESSION, "cwd": "/", "transcript_path": "/t", "tool_input": {}}), "another order")

    def test_without_entire_or_its_state_nothing_happens(self):
        (self.repo / ".git" / "entire-sessions" / f"{SESSION}.json").unlink()
        self.assertIsNone(self.tool(), "Entire does not know the session")
        self.state("idle")
        self.assertIsNone(self.tool(cwd=self.repo.parent), "not in a repository")
        (self.bin / "entire").unlink()
        self.assertIsNone(self.tool(), "Entire is not installed")

    def test_a_failure_of_entire_does_not_reach_the_tool(self):
        self.entire(1)
        self.assertIsNotNone(self.tool())

    @unittest.skipUnless(SETTINGS.is_file(), "the skill is installed outside its repository")
    def test_this_repository_starts_it_before_every_tool(self):
        entries = json.loads(SETTINGS.read_text(encoding="utf-8"))["hooks"]["PreToolUse"]
        ours = [entry for entry in entries if any("entire-resume.sh" in hook["command"] for hook in entry["hooks"])]
        self.assertEqual([entry["matcher"] for entry in ours], [""])
        command = ours[0]["hooks"][0]["command"]
        for root, sent in ((SETTINGS.parents[1], True), (self.repo, False)):  # the second has no such script
            with self.subTest(root=root):
                self.sent.unlink(missing_ok=True)
                p = subprocess.run(["sh", "-c", command], input=json.dumps({"session_id": SESSION, "transcript_path": "/t", "cwd": "/"}, separators=(",", ":")),
                                   capture_output=True, encoding="utf-8", cwd=self.repo, timeout=60,
                                   env={**self.env, "PATH": str(self.bin), "CLAUDE_PROJECT_DIR": str(root)})
                self.assertEqual((p.returncode, p.stdout, p.stderr, self.sent.exists()), (0, "", "", sent))


if __name__ == "__main__":
    unittest.main()
