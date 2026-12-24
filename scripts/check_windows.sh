#!/usr/bin/env bash
# The tests of the data skills, on Windows. It takes each test command from check.sh, so a unittest that is added there
# for a folder of a data skill runs here too, and so do the tests scripts/test_lpg_* and scripts/test_printed_*. Everything else in check.sh
# (formal checks, containers, shell scripts) runs on Linux only.
# Every command runs, also after one has failed. Exit 0: all passed. Exit 1: at least one failed, or none was found.
set -u
cd "$(dirname "$0")/.." || exit 1
commands=$(grep -E '^\(cd skills/data/[^ ]+ && .*-m unittest |^uv run .* scripts/test_(lpg_|printed_)' scripts/check.sh | sed -E 's/python3 (-m unittest|scripts)/python \1/')
count=0
failed=0
while IFS= read -r command; do
  [ -n "$command" ] || continue
  count=$((count + 1))
  echo "== $command"
  bash -c "$command" < /dev/null 2>&1 || { failed=$((failed + 1)); echo "FAILED: $command"; }
done <<< "$commands"
echo "$((count - failed)) of $count test commands passed."
[ "$count" -gt 0 ] && [ "$failed" -eq 0 ]
