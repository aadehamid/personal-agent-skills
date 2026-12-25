#!/usr/bin/env bash
# Print the ID of the Rex session that holds this terminal, or nothing outside Rex.
#
# Usage: rex-session.sh
#   REX_SESSION, where it is set, is the answer. A pane of Rex 1.0.1 had only REX_BLOCK
#   (2026-12-25), so without it this asks Rex which session holds that block. The answer counts
#   only when Rex names the same block: a REX_BLOCK left over from a closed pane, or from another
#   server, is no session. It never starts a Rex server, and it waits at most 8 seconds
#   (REX_SESSION_WAIT, for the tests).
# Always exits 0; the caller decides what no session means.
# Tests: test_rex_review.py, run by the repository's scripts/check.sh.
if [ -n "${REX_SESSION:-}" ]; then echo "$REX_SESSION"; exit 0; fi
[ -n "${REX_BLOCK:-}" ] && command -v rex > /dev/null 2>&1 || exit 0
# The answer goes to a file and not a pipe, so nothing here waits longer than the limit.
python3 -c '
import json, os, subprocess, sys, tempfile
with tempfile.TemporaryFile() as answer:
    asked = subprocess.Popen(["rex", "whoami", "--json", "--autostart=false", "--timeout", "5s"],
                             stdin=subprocess.DEVNULL, stdout=answer, stderr=subprocess.DEVNULL)
    try:
        failed = asked.wait(timeout=float(os.environ.get("REX_SESSION_WAIT") or 8))
    except subprocess.TimeoutExpired:
        asked.kill()
        sys.exit()
    if failed:
        sys.exit()
    answer.seek(0)
    d = json.loads(answer.read())
if isinstance(d, dict) and d.get("block_id") == os.environ["REX_BLOCK"] and isinstance(d.get("session_id"), str):
    print(d["session_id"])' 2>/dev/null
exit 0
