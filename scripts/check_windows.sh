#!/usr/bin/env bash
# The tests of the data skills and rex-agent-coordinator, on Windows. It takes each test command from check.sh, so a
# unittest that is added there for a folder of one of them runs here too, and so do the tests scripts/test_lpg_*, scripts/test_printed_* and
# scripts/test_hook_chain.py. Everything else in check.sh (formal checks, containers, shell scripts) runs on Linux only.
#
# Usage: scripts/check_windows.sh [--shard K/N]
#
# The commands run side by side: as many at a time as CHECK_JOBS says, or one per core. Each one's output is printed
# whole, in the order of check.sh, when all of them have ended. With --shard K/N, only command K and every Nth after
# it run, so the N shards together run every command once and CI can give each shard its own machine.
# Every command runs, also after one has failed. Exit 0: all passed. Exit 1: at least one failed, or none was found.
set -u
cd "$(dirname "$0")/.." || exit 1
shard_index=1
shard_total=1
if [ "$#" -gt 0 ]; then
  shard="${2:-}"
  shard_index="${shard%%/*}"
  shard_total="${shard#*/}"
  case "$shard_index$shard_total" in ""|*[!0-9]*) shard_index=0; shard_total=0 ;; esac
  # A number with a zero in front is refused: bash would read 010 as 8, and 08 as no number at all.
  case "$shard_index/$shard_total" in 0?*|*/0?*) shard_index=0; shard_total=0 ;; esac
  if [ "$#" -ne 2 ] || [ "$1" != --shard ] || [ "$shard" != "$shard_index/$shard_total" ] \
    || [ "$shard_index" -lt 1 ] || [ "$shard_index" -gt "$shard_total" ]; then
    echo "Usage: scripts/check_windows.sh [--shard K/N], with K from 1 to N" >&2
    exit 2
  fi
fi
jobs="${CHECK_JOBS:-$(nproc 2>/dev/null || getconf _NPROCESSORS_ONLN 2>/dev/null || echo 2)}"
case "$jobs" in ""|*[!0-9]*|0*) echo "CHECK_JOBS must be a whole number above 0 with no zero in front, not '$jobs'." >&2; exit 2 ;; esac

commands=$(grep -E '^\(cd skills/(data|engineering/rex-agent-coordinator)/[^ ]+ && .*-m unittest |^uv run .* scripts/test_(lpg_|printed_|hook_chain)' scripts/check.sh | sed -E 's/python3 (-m unittest|scripts)/python \1/')

# One call of uv alone, before the others start side by side: on a machine without this Python, it is the call that
# installs it. It also says which Python the tests run on.
uv run --no-project python -c "import sys; print('Python', sys.version)" < /dev/null || { echo "FAILED: uv cannot start Python."; exit 1; }

work=$(mktemp -d "${TMPDIR:-/tmp}/check-windows.XXXXXX") || exit 1
trap 'rm -rf "$work"' EXIT
started=$SECONDS
count=0
number=0
while IFS= read -r command; do
  [ -n "$command" ] || continue
  number=$((number + 1))
  [ $(((number - 1) % shard_total)) -eq $((shard_index - 1)) ] || continue
  count=$((count + 1))
  while [ "$(jobs -pr | wc -l)" -ge "$jobs" ]; do sleep 0.5; done
  printf '%s\n' "$command" > "$work/$count.command"
  (
    began=$SECONDS
    bash -c "$command" < /dev/null > "$work/$count.log" 2>&1
    echo "$? $((SECONDS - began))" > "$work/$count.status"
  ) &
done <<< "$commands"
wait

failed=0
times=""
this=0
while [ "$this" -lt "$count" ]; do
  this=$((this + 1))
  command=$(cat "$work/$this.command")
  # A command whose shell ended without writing its status has not passed.
  read -r status seconds < "$work/$this.status" 2>/dev/null || { status=unknown; seconds=0; }
  echo "== $command"
  cat "$work/$this.log"
  if [ "$status" = 0 ]; then
    echo "-- passed in ${seconds}s"
  else
    failed=$((failed + 1))
    echo "FAILED: $command"
    echo "-- status $status after ${seconds}s"
  fi
  times="$times$seconds $command"$'\n'
done
echo "== the slowest commands, in seconds =="
printf '%s' "$times" | sort -rn | head -6 | cut -c1-150 | sed 's/^/  /'
echo "  $count commands took $((SECONDS - started))s, with up to $jobs at a time."
if [ "$shard_total" -gt 1 ]; then echo "This was shard $shard_index of $shard_total."; fi
echo "$((count - failed)) of $count test commands passed."
[ "$count" -gt 0 ] && [ "$failed" -eq 0 ]
