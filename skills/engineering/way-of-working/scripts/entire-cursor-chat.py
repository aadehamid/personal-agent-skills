#!/usr/bin/env python3
"""Keep a record of a Cursor app chat where Entire looks for it.

Entire 0.14.1 reads ~/.cursor/projects/<project>/agent-transcripts/<chat>.jsonl when a commit is made. The Cursor app
was seen to write its conversation somewhere else, and only when the turn ended, after the commit. Entire then waited
5 seconds for each chat, several times, saved no conversation, and could link the commit to an older chat.

.cursor/hooks.json starts this for each prompt and tool call, and it adds one line for each, in Cursor's own format. The
record holds the prompts and the tool calls, without results or replies. It stays outside the repository. After
a command, it empties the lines that Entire has saved with a commit. A prompt also empties each record that has not
changed for a week. The empty lines stay, because Entire counts the lines it has read.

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
    return bool(lines) and all(line.endswith(MARK.encode()) for line in lines)


def opened(record, flags):
    """Open a file without following a link, readable by its owner only when it is new."""
    flags |= os.O_RDWR | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    return open(os.open(record, flags, 0o600), "r+b", buffering=0)


def add(record, line):
    """Add the line to a new file or to a record of this script. Return whether it did."""
    try:
        file, new = opened(record, os.O_APPEND | os.O_CREAT | os.O_EXCL), True
    except FileExistsError:
        file, new = opened(record, os.O_APPEND), False
    with file:
        if not new and not is_ours(file.readall().splitlines(keepends=True)):
            return False
        file.write(line.encode("utf-8"))  # One write, because tool calls can start together.
    return True


def emptied(line):
    """The line without its content, filled up with spaces to the same length."""
    start = written(json.loads(line)["role"])[:-len(MARK)].encode()
    return start.ljust(len(line) - len(MARK)) + MARK.encode()


def empty(record, count=None, size=None):
    """Empty the first lines of a record where they stand, or all of them if it has not changed for a week.

    The number of lines and bytes stays, because Entire remembers both, and a line that is added meanwhile is not lost.
    """
    with opened(record, 0) as file:
        lines = file.readall().splitlines(keepends=True)
        if not is_ours(lines) or (count is None and not is_old(os.fstat(file.fileno()))):  # The age after the reading.
            return
        before, after = b"".join(lines[:count]), b"".join(map(emptied, lines[:count]))
        if after != before and size in (None, len(before)):  # Another size: Entire saved an earlier file of this name.
            file.seek(0)
            file.write(after)


def entire_state(chat):
    file = Path(git("--git-common-dir"), "entire-sessions", f"{chat}.json")
    return json.loads(file.read_text(encoding="utf-8")) if file.is_file() else {}


def is_old(about):
    return stat.S_ISREG(about.st_mode) and about.st_mtime < time.time() - KEEP_SECONDS


def main():
    event = json.loads(sys.stdin.buffer.read().decode("utf-8"))
    name = event.get("hook_event_name")
    chat = event.get("conversation_id") or ""
    line = line_for(event)
    if not (line or name == "afterShellExecution") or not re.fullmatch(r"[0-9A-Za-z-]+", chat) or not shutil.which("entire"):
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
    if name == "afterShellExecution":
        state = entire_state(chat)
        # The command can be a commit. Entire then counts the lines it saved, or 0 while the chat has uncommitted files.
        saved = state.get("checkpoint_transcript_start", 0)
        if saved > 0 and state.get("transcript_path") == str(record):
            empty(record, saved, state["checkpoint_transcript_size"])
        return
    folder.mkdir(parents=True, exist_ok=True)
    if name == "beforeSubmitPrompt":
        for old in projects.glob("*/agent-transcripts/*.jsonl"):  # Before the new line, which makes this record new.
            try:
                if is_old(old.lstat()):
                    empty(old)
            except (OSError, ValueError):
                pass  # The next one can still be emptied.
    if not add(record, line) or name != "preToolUse":
        return

    # Cursor also starts the Claude Code hooks. When those come first, Entire knows the chat without a file.
    state = entire_state(chat)
    if state and not state.get("transcript_path"):
        again = {"conversation_id": chat, "hook_event_name": "beforeSubmitPrompt", "transcript_path": str(record)}
        subprocess.run(["entire", "hooks", "cursor", "before-submit-prompt"], input=json.dumps(again), text=True,
                       capture_output=True, timeout=10)


if __name__ == "__main__":
    try:
        main()
    except Exception:  # noqa: BLE001 - a recorder must never stop the user's work.
        pass
