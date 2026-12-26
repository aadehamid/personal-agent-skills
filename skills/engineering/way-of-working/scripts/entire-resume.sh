#!/bin/sh
# Tell Entire that a Claude Code turn goes on after a stop hook, such as a goal, refused the stop.
#
# Entire marks the session idle at every stop. A refused stop sends no new prompt, so the session stays idle while
# Claude Code works on, and a commit made then gets no Entire-Checkpoint line. A tool of the main turn that starts
# while the session is idle shows that the turn goes on. This then sends Entire the event of a new prompt, through the
# command that Entire's own hook uses.
#
# .claude/settings.json starts it before every tool. It prints nothing and ends with 0, also without Entire, so it
# never refuses a tool. When it sends the event, the tool waits for Entire, at most the timeout in the settings.
# Several tools can start at once and each send the event; Entire 0.14.1 then keeps one turn.
# Written for Entire CLI 0.14.1. Remove it when Entire does this itself.
command -v entire >/dev/null 2>&1 || exit 0

# Read only what Claude Code puts before the tool's own input, so that no text in a tool call can look like a field.
event=$(tr -d '\n')
event=${event%%'"tool_input":'*}

# A subagent can work on after the main turn has ended, so its tools say nothing about the main turn.
case "$event" in *'"agent_id":'*) exit 0 ;; esac

session=$(printf '%s' "$event" | sed -nE 's/^\{"session_id":"([0-9A-Za-z-]+)",.*/\1/p')
transcript=$(printf '%s' "$event" | sed -nE 's/^\{"session_id":"[^"]*","transcript_path":"(([^"\\]|\\.)*)",.*/\1/p')
[ -n "$session" ] && [ -n "$transcript" ] || exit 0

# Entire indents its state file by two spaces, so this is the session's own phase and not one further inside.
common=$(git rev-parse --git-common-dir 2>/dev/null) || exit 0
grep -q '^  "phase": "idle"' "$common/entire-sessions/$session.json" 2>/dev/null || exit 0

printf '{"session_id":"%s","transcript_path":"%s","hook_event_name":"UserPromptSubmit","prompt":"%s"}' \
  "$session" "$transcript" "(The turn went on without a new prompt.)" |
  entire hooks claude-code user-prompt-submit >/dev/null 2>&1
exit 0
