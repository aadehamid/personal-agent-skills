#!/usr/bin/env bash
# Print the ID of the Rex session that holds this terminal, or nothing outside Rex.
#
# Usage: rex-session.sh
#   REX_SESSION, where it is set, is the answer. A pane of Rex 1.0.1 had only REX_BLOCK
#   (2026-12-25), so without it this asks Rex which session holds that block. The answer counts
#   only when Rex names the same block: a REX_BLOCK left over from a closed pane, or from another
#   server, is no session. It never starts a Rex server.
# Always exits 0; the caller decides what no session means.
# Tests: test_rex_review.py, run by the repository's scripts/check.sh.
if [ -n "${REX_SESSION:-}" ]; then echo "$REX_SESSION"; exit 0; fi
[ -n "${REX_BLOCK:-}" ] && command -v rex > /dev/null 2>&1 || exit 0
rex whoami --json --autostart=false --timeout 5s 2>/dev/null | python3 -c '
import json, os, sys
try:
    d = json.load(sys.stdin)
except ValueError:
    sys.exit()
if isinstance(d, dict) and d.get("block_id") == os.environ["REX_BLOCK"] and isinstance(d.get("session_id"), str):
    print(d["session_id"])' 2>/dev/null
exit 0
