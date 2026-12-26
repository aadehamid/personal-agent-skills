#!/usr/bin/env python3
"""Tests for entire-cursor-chat.py: it writes a chat's prompts and tool calls where Entire looks for them, leaves a file
that Cursor wrote alone, and never refuses a prompt or a tool. A stand-in for `entire` writes down what it was sent."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parent / "entire-cursor-chat.py"
ROOT = SCRIPT.parents[4]
CHAT = "693f4a7f-31ad-4b20-abbe-80abd5c119c4"


class Recorder(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name).resolve()
        self.repo, self.bin, self.home, self.sent = base / "a repo", base / "bin", base / "home", base / "sent"
        self.env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
        self.env.update(SENT=str(self.sent), HOME=str(self.home), PATH=str(self.bin))
        self.bin.mkdir()
        self.home.mkdir()
        for tool in ("sh", "cat", "git"):
            (self.bin / tool).symlink_to(shutil.which(tool))
        subprocess.run(["git", "init", "-q", str(self.repo)], env=self.env, check=True)
        program = self.bin / "entire"
        program.write_text('#!/bin/sh\necho "$*" >> "$SENT"\ncat >> "$SENT"\necho noise\nexit 1\n', encoding="utf-8")
        program.chmod(0o755)
        project = re.sub(r"[^a-zA-Z0-9]", "-", str(self.repo).lstrip("/"))
        self.folder = self.home / ".cursor" / "projects" / project / "agent-transcripts"
        self.record = self.folder / f"{CHAT}.jsonl"

    def send(self, name, transcript="as the app", chat=CHAT, raw=None, **more):
        """Start the recorder as the Cursor app does: the event names the chat's file once that file exists."""
        if transcript == "as the app":
            transcript = str(self.record) if self.record.exists() else None
        event = {"conversation_id": chat, "hook_event_name": name, "transcript_path": transcript, **more}
        p = subprocess.run([sys.executable, str(SCRIPT), name], input=raw or json.dumps(event).encode(), capture_output=True,
                           cwd=self.repo, env=self.env, timeout=60)
        self.assertEqual((p.returncode, p.stdout, p.stderr), (0, b"", b""), "Cursor must never notice this hook")

    def prompt(self, text="make a file", **more):
        self.send("beforeSubmitPrompt", prompt=text, **more)

    def tool(self, name="Write", tool_input=None, **more):
        self.send("preToolUse", tool_name=name, tool_input=tool_input or {"file_path": "/r/a.txt", "contents": "x"}, **more)

    def lines(self):
        lines = [json.loads(line) for line in self.record.read_text(encoding="utf-8").splitlines()]
        return [(line["role"], line["message"]["content"][0]) for line in lines]

    def test_the_tools_after_the_prompt_are_recorded_too(self):
        """The app names the record in the events that follow. A version that stopped there linked commits wrongly."""
        self.prompt("naïve “file”")
        self.tool()
        self.tool("Shell", {"command": "git commit"})
        self.prompt("and another")
        self.assertEqual(self.lines(), [
            ("user", {"type": "text", "text": "naïve “file”"}),
            ("assistant", {"type": "tool_use", "name": "Write",
                           "input": {"file_path": "/r/a.txt", "path": "/r/a.txt", "contents": "x"}}),
            ("assistant", {"type": "tool_use", "name": "Shell", "input": {"command": "git commit"}}),
            ("user", {"type": "text", "text": "and another"})])

    def test_only_the_owner_can_read_the_record(self):
        self.prompt()
        self.assertEqual(self.record.stat().st_mode & 0o777, 0o600)

    def test_a_file_that_cursor_wrote_is_left_alone(self):
        self.folder.mkdir(parents=True)
        for text in ('{"role":"user","message":{"content":[]}}\n', "", "not JSON\n"):
            for transcript in (None, str(self.record)):
                with self.subTest(text=text, transcript=transcript):
                    self.record.write_text(text, encoding="utf-8")
                    self.prompt(transcript=transcript)
                    self.tool(transcript=transcript)
                    self.assertEqual(self.record.read_text(encoding="utf-8"), text)

    def test_nothing_is_written_when_cursor_keeps_the_file_elsewhere(self):
        self.prompt(transcript="/somewhere/else.jsonl")
        self.assertFalse(self.record.exists())
        (self.folder / CHAT).mkdir(parents=True)
        self.prompt()
        self.assertFalse(self.record.exists())

    def test_nothing_is_written_without_entire(self):
        (self.bin / "entire").unlink()
        self.prompt()
        self.assertFalse((self.home / ".cursor").exists())

    def test_an_event_that_makes_no_sense_changes_nothing(self):
        self.prompt(chat="../../escape")
        self.prompt(chat=None)
        self.send("stop")
        self.send("preToolUse")
        for raw in (b"not JSON", b"[]", b"\xff"):
            self.send("preToolUse", raw=raw)
        self.assertFalse((self.home / ".cursor").exists())

    def state(self, **fields):
        folder = self.repo / ".git" / "entire-sessions"
        folder.mkdir(exist_ok=True)
        (folder / f"{CHAT}.json").write_text(json.dumps({"session_id": CHAT, **fields}), encoding="utf-8")

    def test_entire_is_told_the_file_when_it_knows_the_chat_without_one(self):
        self.prompt()
        self.state()
        self.tool()
        command, event = self.sent.read_text(encoding="utf-8").split("\n", 1)
        self.assertEqual(command, "hooks cursor before-submit-prompt")
        self.assertEqual(json.loads(event), {"conversation_id": CHAT, "hook_event_name": "beforeSubmitPrompt",
                                             "transcript_path": str(self.record)})

    def test_entire_is_not_told_twice(self):
        self.prompt()
        self.tool()
        self.state(transcript_path=str(self.record))
        self.tool()
        self.assertFalse(self.sent.exists())


class Wiring(unittest.TestCase):
    """The entries in .cursor/hooks.json."""

    def setUp(self):
        self.hooks = json.loads((ROOT / ".cursor" / "hooks.json").read_text(encoding="utf-8"))["hooks"]
        self.ours = {name: self.hooks[name][0]["command"] for name in ("beforeSubmitPrompt", "preToolUse")}

    def test_each_event_starts_the_recorder_before_entire(self):
        path = SCRIPT.relative_to(ROOT).as_posix()
        for name, command in self.ours.items():
            self.assertIn(f"python3 {path} {name}", command)
        # Cursor's agent host starts one of two hooks that have the same command.
        self.assertEqual(len(set(self.ours.values())), len(self.ours))

    def test_a_recorder_that_fails_does_not_refuse_anything(self):
        """Cursor takes exit 2 as a refusal, and python3 gives it for a script that is missing."""
        with tempfile.TemporaryDirectory() as empty:
            for name, command in self.ours.items():
                with self.subTest(name):
                    p = subprocess.run(command, shell=True, cwd=empty, input=b"{}", capture_output=True, timeout=60)
                    self.assertEqual((p.returncode, p.stdout), (0, b""))


if __name__ == "__main__":
    unittest.main()
