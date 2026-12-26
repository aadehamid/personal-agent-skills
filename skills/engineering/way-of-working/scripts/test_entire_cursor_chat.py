#!/usr/bin/env python3
"""Tests for entire-cursor-chat.py: it writes a chat's prompts and tool calls where Entire looks for them, leaves a file
that Cursor wrote alone, and never refuses a prompt or a tool. A stand-in for `entire` writes down what it was sent."""
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

SCRIPT = Path(__file__).resolve().parent / "entire-cursor-chat.py"
ROOT = SCRIPT.parents[4]
CHAT = "693f4a7f-31ad-4b20-abbe-80abd5c119c4"
HOOKS = json.loads((ROOT / ".cursor" / "hooks.json").read_text(encoding="utf-8"))["hooks"]
OURS = ("beforeSubmitPrompt", "preToolUse", "afterShellExecution")
CURSORS = '{"role":"user","message":{"content":[]}}\n'  # A line that Cursor wrote.


class Recorder(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name).resolve()
        self.repo, self.bin, self.home, self.sent = base / "a repo", base / "bin", base / "home", base / "sent"
        self.env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
        self.env.update(SENT=str(self.sent), HOME=str(self.home), PATH=str(self.bin), PYTHONDONTWRITEBYTECODE="1")
        self.bin.mkdir()
        self.home.mkdir()
        for tool in ("sh", "cat", "git"):
            (self.bin / tool).symlink_to(shutil.which(tool))
        python = self.bin / "python3"  # Not a link: a link to a virtual environment's Python loses its place.
        python.write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n', encoding="utf-8")
        python.chmod(0o755)
        (self.repo / SCRIPT.relative_to(ROOT)).parent.mkdir(parents=True)
        shutil.copy(SCRIPT, self.repo / SCRIPT.relative_to(ROOT))
        subprocess.run(["git", "init", "-q", str(self.repo)], env=self.env, check=True)
        program = self.bin / "entire"
        program.write_text('#!/bin/sh\necho "$*" >> "$SENT"\ncat >> "$SENT"\necho noise\nexit 1\n', encoding="utf-8")
        program.chmod(0o755)
        project = re.sub(r"[^a-zA-Z0-9]", "-", str(self.repo).lstrip("/"))
        self.folder = self.home / ".cursor" / "projects" / project / "agent-transcripts"
        self.record = self.folder / f"{CHAT}.jsonl"

    def send(self, name, transcript="as the app", chat=CHAT, raw=None, **more):
        """Start the hook as the Cursor app does: the event names the chat's file once that file exists."""
        if transcript == "as the app":
            record = self.folder / f"{chat}.jsonl"
            transcript = str(record) if record.exists() else None
        event = {"conversation_id": chat, "hook_event_name": name, "transcript_path": transcript, **more}
        command = HOOKS[name if name in OURS else "preToolUse"][0]["command"]
        p = subprocess.run(command, shell=True, input=raw or json.dumps(event).encode(), capture_output=True,
                           cwd=self.repo, env=self.env, timeout=60)
        self.assertEqual((p.returncode, p.stdout, p.stderr), (0, b"", b""), "Cursor must never notice this hook")

    def prompt(self, text="make a file", **more):
        self.send("beforeSubmitPrompt", prompt=text, **more)

    def tool(self, name="Write", tool_input=None, **more):
        self.send("preToolUse", tool_name=name, tool_input=tool_input or {"file_path": "/r/a.txt", "contents": "x"}, **more)

    def files(self):
        """Every file under the home folder and the test's other folders, with its content."""
        return {path: path.read_bytes() for path in self.home.parent.rglob("*") if path.is_file() and self.bin not in path.parents}

    def leaves_everything(self, **more):
        before = self.files()
        self.prompt(**more)
        self.tool(**more)
        self.send("afterShellExecution", **more)
        self.assertEqual(self.files(), before)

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
        self.assertEqual([path for path in self.home.rglob("*") if path.is_file()], [self.record], "no other copy")

    def test_only_the_owner_can_read_the_record(self):
        self.prompt()
        self.assertEqual(self.record.stat().st_mode & 0o777, 0o600)

    def test_a_file_that_cursor_wrote_is_left_alone(self):
        self.folder.mkdir(parents=True)
        self.prompt()
        ours = self.record.read_text(encoding="utf-8")
        for text in (CURSORS, "", "not JSON\n", ours + CURSORS, ours + CURSORS + ours):
            for transcript in (None, str(self.record)):
                with self.subTest(text=text, transcript=transcript):
                    self.record.write_text(text, encoding="utf-8")
                    self.leaves_everything(transcript=transcript)

    def test_nothing_is_written_when_cursor_keeps_the_file_elsewhere(self):
        other = self.home / "other.jsonl"
        other.write_text(CURSORS, encoding="utf-8")
        for transcript in ("/somewhere/else.jsonl", str(other)):
            self.leaves_everything(transcript=transcript)
        self.prompt()
        self.leaves_everything(transcript=str(other))
        self.record.unlink()
        (self.folder / CHAT).mkdir(parents=True)
        (self.folder / CHAT / f"{CHAT}.jsonl").write_text(CURSORS, encoding="utf-8")
        self.leaves_everything()

    def test_a_link_is_not_followed(self):
        self.folder.mkdir(parents=True)
        target = self.home / "target"
        self.record.symlink_to(target)
        self.leaves_everything(transcript=None)
        self.prompt(chat="another")
        target.write_bytes((self.folder / "another.jsonl").read_bytes())
        self.leaves_everything()

    def old(self, name, days, text=None, project="another-project"):
        folder = self.folder.parents[1] / project / "agent-transcripts"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{name}.jsonl"
        path.write_text(text or self.record.read_text(encoding="utf-8"), encoding="utf-8")
        os.utime(path, (time.time() - days * 86400,) * 2)
        return path

    def test_a_prompt_empties_the_records_of_a_week_ago(self):
        self.prompt("a secret")
        self.tool()
        ours = self.record.read_text(encoding="utf-8")
        old, new = self.old("old", 8), self.old("new", 6)
        cursors, mixed = self.old("cursors", 30, CURSORS), self.old("mixed", 30, ours + CURSORS)
        link = self.old("linked", 30)
        target = link.rename(self.home / "target")
        link.symlink_to(target)
        os.utime(link, (time.time() - 30 * 86400,) * 2, follow_symlinks=False)
        self.tool()
        self.assertEqual(old.read_text(encoding="utf-8"), ours, "only a prompt looks for old records")
        self.prompt()
        lines = [json.loads(line) for line in old.read_text(encoding="utf-8").splitlines()]
        self.assertEqual([(line["role"], line["message"]) for line in lines], [("user", {"content": []}), ("assistant", {"content": []})])
        self.assertTrue(link.is_symlink())
        self.assertEqual([p.read_text(encoding="utf-8") for p in (new, cursors, mixed, target)], [ours, CURSORS, ours + CURSORS, ours])
        self.assertEqual(len(self.lines()), 4, "the chat in use keeps its record")
        self.assertEqual(sorted(p.name for p in old.parent.iterdir()), sorted(p.name for p in (old, new, cursors, mixed, link)))

    def test_a_prompt_in_the_old_chat_itself_empties_what_came_before(self):
        self.prompt("a secret")
        self.tool()
        os.utime(self.record, (time.time() - 8 * 86400,) * 2)
        self.prompt("later")
        self.assertNotIn("secret", self.record.read_text(encoding="utf-8"))
        self.assertEqual([len(json.loads(line)["message"]["content"]) for line in self.record.read_text(encoding="utf-8").splitlines()], [0, 0, 1])

    @unittest.skipIf(os.geteuid() == 0, "root can read every file")
    def test_a_record_that_cannot_be_read_does_not_stop_the_others(self):
        self.prompt("a secret")
        shut, others = [self.old(name, 8) for name in "bdf"], [self.old(name, 8) for name in "aceg"]
        for path in shut:
            path.chmod(0)
        self.prompt()
        for path in others:
            self.assertNotIn("secret", path.read_text(encoding="utf-8"))

    def test_a_line_that_is_added_meanwhile_is_not_lost(self):
        self.prompt("a secret")
        old = self.old("old", 8)
        spec = importlib.util.spec_from_file_location("recorder", SCRIPT)
        recorder = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(recorder)
        real, line = recorder.emptied, recorder.written("assistant", {"type": "text", "text": "new"})

        def meanwhile(first):
            recorder.add(old, line)
            return real(first)

        with mock.patch.object(recorder, "emptied", meanwhile):
            recorder.empty(old)
        text = old.read_text(encoding="utf-8")
        self.assertNotIn("secret", text)
        self.assertEqual(text.splitlines(keepends=True)[1:], [line])

        # The chat goes on after the cleanup chose its record and before it reads it.
        woken = self.old("woken", 8)
        recorder.add(woken, line)
        text = woken.read_text(encoding="utf-8")
        recorder.empty(woken)
        self.assertEqual(woken.read_text(encoding="utf-8"), text)

    def command(self, **more):
        self.send("afterShellExecution", command="git commit -m x", **more)

    def test_the_lines_that_entire_saved_are_emptied_after_a_command(self):
        self.prompt("naïve “secret”")
        self.tool()
        self.tool("Shell", {"command": "git commit"})
        before = self.record.read_bytes().splitlines(keepends=True)
        self.state(transcript_path=str(self.record), checkpoint_transcript_start=2, checkpoint_transcript_size=len(b"".join(before[:2])))
        self.command()
        after = self.record.read_bytes().splitlines(keepends=True)
        self.assertEqual([len(line) for line in after], [len(line) for line in before], "Entire remembers lines and bytes")
        self.assertEqual([(json.loads(line)["role"], json.loads(line)["message"]) for line in after[:2]],
                         [("user", {"content": []}), ("assistant", {"content": []})])
        self.assertEqual(after[2:], before[2:], "Entire has not saved this line")
        self.tool()
        self.assertEqual(len(self.record.read_bytes().splitlines()), 4, "the chat goes on")

    def test_a_command_empties_nothing_that_entire_has_not_saved(self):
        self.prompt()
        self.tool()
        size = self.record.stat().st_size
        everything = {"transcript_path": str(self.record), "checkpoint_transcript_start": 2, "checkpoint_transcript_size": size}
        for state in ({}, {**everything, "checkpoint_transcript_start": 0}, {**everything, "checkpoint_transcript_start": -1},
                      {**everything, "transcript_path": "/another.jsonl"},
                      {**everything, "checkpoint_transcript_size": size + 1}):  # An earlier file of this name.
            with self.subTest(state):
                self.state(**state)
                before = self.files()
                self.command()
                self.assertEqual(self.files(), before)
        self.state(**everything)
        with self.record.open("a", encoding="utf-8") as file:
            file.write(CURSORS)
        before = self.files()
        self.command()
        self.assertEqual(self.files(), before, "Cursor wrote in this file too")

    def test_a_tool_is_recorded_when_the_state_of_entire_cannot_be_read(self):
        self.prompt()
        self.state()
        (self.repo / ".git" / "entire-sessions" / f"{CHAT}.json").write_text("{", encoding="utf-8")
        self.tool()
        self.assertEqual(len(self.lines()), 2)

    def test_a_chat_goes_on_after_its_record_was_emptied(self):
        self.prompt("a secret")
        os.utime(self.record, (time.time() - 30 * 86400,) * 2)
        self.prompt("later", chat="another")
        self.assertNotIn("secret", self.record.read_text(encoding="utf-8"))
        self.tool()
        self.assertEqual(len(self.record.read_text(encoding="utf-8").splitlines()), 2)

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

    def test_the_script_itself_is_silent(self):
        for raw in (b"not JSON", b"[]"):
            p = subprocess.run([sys.executable, str(SCRIPT)], input=raw, capture_output=True, cwd=self.repo, env=self.env, timeout=60)
            self.assertEqual((p.returncode, p.stdout, p.stderr), (0, b"", b""))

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
        self.ours = {name: HOOKS[name][0]["command"] for name in OURS}

    def test_each_event_starts_the_recorder_before_entire(self):
        path = SCRIPT.relative_to(ROOT).as_posix()
        for name, command in self.ours.items():
            self.assertIn(f"python3 {path} {name}", command)
        self.assertIn("exec entire hooks cursor before-submit-prompt", HOOKS["beforeSubmitPrompt"][1]["command"])
        # Cursor's agent host starts one of two hooks that have the same command.
        self.assertEqual(len(set(self.ours.values())), len(self.ours))

    def test_a_recorder_that_fails_does_not_refuse_anything(self):
        """Cursor takes exit 2 as a refusal, and python3 gives it for a script that is missing."""
        with tempfile.TemporaryDirectory() as empty:
            for name, command in self.ours.items():
                with self.subTest(name):
                    p = subprocess.run(command, shell=True, cwd=empty, input=b"{}", capture_output=True, timeout=60)
                    self.assertEqual((p.returncode, p.stdout, p.stderr), (0, b"", b""))


if __name__ == "__main__":
    unittest.main()
