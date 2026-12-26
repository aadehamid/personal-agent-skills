#!/bin/sh
# Tell Entire that a Claude Code turn goes on after a stop hook, such as a goal, refused the stop.
#
# Entire marks the session idle at every stop. A refused stop sends no new prompt, so the session stays idle while
# Claude Code works on, and a commit made then gets no Entire-Checkpoint line. A tool that starts while the session
# is idle shows that the turn goes on. This then sends Entire the event of a new prompt, through the command that
# Entire's own hook uses.
#
# .claude/settings.json starts it before every tool. It never holds a tool up: it prints nothing and ends with 0,
# also without Entire. Written for Entire CLI 0.14.1. Remove it when Entire does this itself.
input=$(cat | tr -d '\n')
command -v entire >/dev/null 2>&1 || exit 0

# A subagent can work on after the main turn has ended, so its tools say nothing about the main turn.
case "$input" in *'"agent_id":'*) exit 0 ;; esac

# Both values come first in the input. A quote inside a later value is escaped, so it cannot look like one of these.
session=$(printf '%s' "$input" | sed -n 's/^{ *"session_id" *: *"\([0-9A-Za-z-]*\)".*/\1/p')
transcript=$(printf '%s' "$input" | sed -n 's/^{ *"session_id" *: *"[^"]*" *, *"transcript_path" *: *"\([^"]*\)".*/\1/p')
[ -n "$session" ] && [ -n "$transcript" ] || exit 0

common=$(git rev-parse --git-common-dir 2>/dev/null) || exit 0
grep -Eq '"phase" *: *"idle"' "$common/entire-sessions/$session.json" 2>/dev/null || exit 0

printf '{"session_id":"%s","transcript_path":"%s","hook_event_name":"UserPromptSubmit","prompt":"%s"}' \
  "$session" "$transcript" "(The turn went on after a refused stop.)" |
  entire hooks claude-code user-prompt-submit >/dev/null 2>&1
exit 0
