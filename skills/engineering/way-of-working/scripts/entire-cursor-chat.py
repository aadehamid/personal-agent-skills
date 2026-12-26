#!/usr/bin/env python3
"""Keep a record of a Cursor app chat where Entire looks for it.

Entire 0.14.1 reads ~/.cursor/projects/<project>/agent-transcripts/<chat>.jsonl when a commit is made. The Cursor app
was seen to write its conversation somewhere else, and only when the turn ended, after the commit. Entire then waited
5 seconds for each chat, several times, saved no conversation, and could link the commit to an older chat.

.cursor/hooks.json starts this for each prompt and tool call. It adds one line for each, in Cursor's own format. The
record holds the prompts and the tool calls, without results or replies. It stays outside the repository. A prompt also
empties each record that has not changed for a week. The empty lines stay, because Entire counts the lines it has read.

It prints nothing and ends with 0, whatever happens, so that it never refuses a prompt or a tool. It does nothing
without Entire, or when Cursor keeps the chat's file itself. Remove it when Entire finds these conversations itself.
"""
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time

# Ends every line, so that this script knows its own file from one that Cursor wrote.
MARK = '"recorder": "entire-cursor-chat"}\n'
KEEP_SECONDS = 7 * 24 * 3600


def git(*args):
    return subprocess.run(["git", "rev-parse", *args], capture_output=True, text=True, check=True).stdout.strip()


def written(role, *blocks):
    return json.dumps({"role": role, "message": {"content": blocks}})[:-1] + ", " + MARK


def line_for(event):
    """The line in Cursor's format for one hook event, or None."""
    name = event.get("hook_event_name")
    if name == "beforeSubmitPrompt" and event.get("prompt"):
        role, block = "user", {"type": "text", "text": event["prompt"]}
    elif name == "preToolUse" and event.get("tool_name"):
        given = event.get("tool_input")
        given = dict(given) if isinstance(given, dict) else {}
        if "path" not in given and "file_path" in given:
            given["path"] = given["file_path"]  # Entire reads the changed file from "path".
        role, block = "assistant", {"type": "tool_use", "name": event["tool_name"], "input": given}
    else:
        return None
    return written(role, block)


def is_ours(lines):
    lines = list(lines)
    return bool(lines) and all(line.endswith(MARK) for line in lines)


def add(record, line):
    """Add the line to a new file or to a record of this script. Return whether it did. Never follow a link."""
    flags = os.O_RDWR | os.O_APPEND | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    try:
        handle, new = os.open(record, flags | os.O_CREAT | os.O_EXCL, 0o600), True
    except FileExistsError:
        handle, new = os.open(record, flags), False
    with open(handle, "r+b", buffering=0) as file:
        if not new and not is_ours(part.decode("utf-8") for part in file.readall().splitlines(keepends=True)):
            return False
        file.write(line.encode("utf-8"))  # One write, because tool calls can start together.
    return True


def empty_old(record):
    """Empty the lines of a record that has not changed for a week, and keep their number."""
    before = record.lstat()
    if not stat.S_ISREG(before.st_mode) or before.st_mtime > time.time() - KEEP_SECONDS:
        return
    lines = record.read_bytes().decode("utf-8", "replace").splitlines(keepends=True)
    if not is_ours(lines):
        return
    emptied = [written(json.loads(line)["role"]) for line in lines]
    if emptied == lines:
        return
    handle, part = tempfile.mkstemp(suffix=".part", dir=record.parent)  # A new file that only its owner can read.
    try:
        with open(handle, "wb") as file:
            file.write("".join(emptied).encode("utf-8"))
        now = record.lstat()
        if (now.st_mtime_ns, now.st_size) == (before.st_mtime_ns, before.st_size):  # Its chat did not go on meanwhile.
            os.replace(part, record)
    finally:
        if os.path.exists(part):
            os.unlink(part)


def main():
    event = json.loads(sys.stdin.buffer.read().decode("utf-8"))
    chat = event.get("conversation_id") or ""
    line = line_for(event)
    if not line or not re.fullmatch(r"[0-9A-Za-z-]+", chat) or not shutil.which("entire"):
        return

    # The same folder name as Entire's SanitizePathForCursor.
    project = re.sub(r"[^a-zA-Z0-9]", "-", git("--show-toplevel").lstrip("/"))
    projects = Path.home() / ".cursor" / "projects"
    folder = projects / project / "agent-transcripts"
    record = folder / f"{chat}.jsonl"
    # Cursor names no file for a new chat. Once the record exists, Cursor names the record in the chat's later events.
    named = event.get("transcript_path")
    if named and not (record.is_file() and os.path.samefile(record, named)):
        return
    if (folder / chat).is_dir():
        return  # Cursor keeps this chat's file here itself.
    folder.mkdir(parents=True, exist_ok=True)
    if event["hook_event_name"] == "beforeSubmitPrompt":
        for old in projects.glob("*/agent-transcripts/*.jsonl"):  # Before the new line, which makes this record new.
            try:
                empty_old(old)
            except (OSError, ValueError):
                pass  # The next one can still be emptied.
    if not add(record, line) or event["hook_event_name"] != "preToolUse":
        return

    # Cursor also starts the Claude Code hooks. When those come first, Entire knows the chat without a file.
    state = Path(git("--git-common-dir"), "entire-sessions", f"{chat}.json")
    if state.is_file() and not json.loads(state.read_text(encoding="utf-8")).get("transcript_path"):
        again = {"conversation_id": chat, "hook_event_name": "beforeSubmitPrompt", "transcript_path": str(record)}
        subprocess.run(["entire", "hooks", "cursor", "before-submit-prompt"], input=json.dumps(again), text=True,
                       capture_output=True, timeout=10)


if __name__ == "__main__":
    try:
        main()
    except Exception:  # noqa: BLE001 - a recorder must never stop the user's work.
        pass
