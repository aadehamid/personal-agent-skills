#!/usr/bin/env bash
# The repository's checks, in one place. CI runs this script; the pre-push hook
# runs it. Add a gate here, not in ci.yml and not in the hook, so a local run
# and a CI run always run the same things.
#
# Usage: scripts/check.sh [--jobs N] [--shard K/N] [--list]
#
#   --jobs N     Run up to N steps at the same time. The default is CHECK_JOBS, or one step per core, at
#                most 8. With 1, the steps run one after another in the order of this file, with their
#                output as it comes, and the first failure ends the run.
#   --shard K/N  Run shard K of N. The N shards together run every step once, and they take about the
#                same time, so CI can give each shard its own machine. The default is every step. A
#                shard that has no step ends with exit 2: a run that checks nothing must not pass.
#   --list       Print the numbered steps this run would take, and stop.
#
# A step is one command or one block below. Every step must be able to run beside every other one:
# it makes its own temporary folders and writes nothing into the repository.
#
# A step declared with step_alone proves things within a time limit, so it needs a core that nothing
# else uses. On a machine with fewer than two cores for each step that runs at the same time, it runs
# before the others, with nothing beside it. CHECK_CORES replaces the number of cores the machine reports.
set -euo pipefail

jobs="${CHECK_JOBS:-}"
shard=""
list=0
usage() {
  echo "Usage: scripts/check.sh [--jobs N] [--shard K/N] [--list]" >&2
  exit 2
}
while [ "$#" -gt 0 ]; do
  case "$1" in
    --jobs) [ "$#" -ge 2 ] || usage; jobs="$2"; shift 2 ;;
    --shard) [ "$#" -ge 2 ] || usage; shard="$2"; shift 2 ;;
    --list) list=1; shift ;;
    *) usage ;;
  esac
done
cores="${CHECK_CORES:-$(getconf _NPROCESSORS_ONLN 2>/dev/null || echo 2)}"
case "$cores" in
  ""|*[!0-9]*|0*) echo "check.sh: CHECK_CORES takes a whole number above 0 with no zero in front, not '$cores'." >&2; exit 2 ;;
esac
if [ -z "$jobs" ]; then
  jobs="$cores"
  [ "$jobs" -le 8 ] || jobs=8
fi
case "$jobs" in
  ""|*[!0-9]*|0*) echo "check.sh: --jobs takes a whole number above 0 with no zero in front, not '$jobs'." >&2; exit 2 ;;
esac
shard_index=1
shard_total=1
if [ -n "$shard" ]; then
  shard_index="${shard%%/*}"
  shard_total="${shard#*/}"
  case "$shard_index$shard_total" in ""|*[!0-9]*) shard_index=0; shard_total=0 ;; esac
  # A number with a zero in front is refused: bash would read 010 as 8, and 08 as no number at all.
  case "$shard_index/$shard_total" in 0?*|*/0?*) shard_index=0; shard_total=0 ;; esac
  if [ "$shard" != "$shard_index/$shard_total" ] || [ "$shard_index" -lt 1 ] || [ "$shard_index" -gt "$shard_total" ]; then
    echo "check.sh: --shard takes K/N with K from 1 to N, not '$shard'." >&2
    exit 2
  fi
fi

cd "$(git rev-parse --show-toplevel)"

# Git sets these when it runs a hook. Inherited by a test that runs `git init`, they re-initialised this
# repository instead of the test's folder: from a linked worktree that set core.bare=true on the shared
# checkout (retro of 2026-10-26). No check needs them once the working directory is the top level.
unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE GIT_COMMON_DIR GIT_PREFIX

# A check that writes to the repo is a bug: a local run and a CI run would then
# disagree about what the repo contains, and a gate could pass by editing the
# thing it is supposed to be checking.
#
# Four snapshots, because each misses something the others catch:
#   contents          an edit to any file, tracked or untracked
#   type and mode     an untracked script that loses its execute bit changes
#                     neither its contents nor git's status
#   symlink targets   the content hash follows a link, so a link retargeted to
#                     a file with identical contents is otherwise invisible
#   status and index  a staged blob can change while the working file and the
#                     status wording stay the same
#
# Scope: this covers tracked and non-ignored files. Build output the repository
# ignores — .venv/, __pycache__/, .pytest_cache/, workspaces/ — is outside it,
# which is why the test commands below are run with bytecode and the pytest
# cache switched off. Anything the checks still write there is not covered.
#
# The snapshot is Python, not GNU coreutils, so it runs the same on Linux and
# macOS. It opens each path itself, so a file named '-' is never read as stdin.
tree_state() {
  # A failed read or stat raises, so the snapshot aborts instead of dropping the
  # path from both sides and comparing equal. Tests: scripts/test_tree_state.py.
  python3 scripts/tree-state.py
}

# The steps. `step NAME` takes its whole text as one step. `step_per_line NAME` makes one step of every
# line that is neither blank nor a comment, so each such line is a complete command. Nothing runs here:
# the steps run further down, after the first snapshot of the tree.
#
# scripts/check_windows.sh reads this file for the test commands of the data skills. It takes the lines
# that start with `(cd skills/data/` or `uv run` at the left margin, so keep those commands on one line
# each, at the left margin.
step_names=()
step_bodies=()
runs_alone=()
step_seconds=""
step() {
  step_names+=("$1")
  step_bodies+=("$(cat)")
  runs_alone+=(0)
}
step_alone() {
  step "$1"
  runs_alone[$((${#runs_alone[@]} - 1))]=1
}
step_per_line() {
  local line number=0
  while IFS= read -r line; do
    case "$line" in ''|'#'*) continue ;; esac
    number=$((number + 1))
    step_names+=("$1 #$number")
    step_bodies+=("$line")
    runs_alone+=(0)
  done
}

# Bytecode and the pytest cache are switched off so asking the question writes
# as little as possible into the repository. `uv` may still create .venv inside
# the CLI package; that path is ignored and outside the guard's scope.
export PYTHONDONTWRITEBYTECODE=1

# The no-project checks use tomllib. Keep an explicit interpreter request
# (for example, a CI matrix) and give older hosts a compatible default.
uv_python_from_caller="${UV_PYTHON:-}"
export UV_PYTHON="${UV_PYTHON:->=3.11}"

step "knowledge-ingest CLI" <<'SH'
# This project names its own Python, so the default for the no-project checks does not apply to it.
[ -n "$uv_python_from_caller" ] || unset UV_PYTHON
(cd skills/research/knowledge-ingest/cli && uv run pytest -q -p no:cacheprovider)
SH

# CrossHair gives each condition 10 seconds by the clock (CHECK_ARGS in contract_report.py). On a CI machine
# with 4 cores and 4 steps running, a condition that holds ran out of time: "Not confirmed" (shard 3 of run
# 51694894761). So the steps that run CrossHair are step_alone. The contracts are in two parts, so that
# two CI machines share them: part K takes target K and every second one after it. Each part is the whole
# body of its step, one line. scripts/test_check_contracts.py holds that, and that the parts here are 1
# to N of one N, so keep any other command out of these steps.
step_alone "CrossHair contracts, part 1 of 2" <<'SH'
uv run --no-project python scripts/check_contracts.py --part 1/2
SH

step_alone "CrossHair contracts, part 2 of 2" <<'SH'
uv run --no-project python scripts/check_contracts.py --part 2/2
SH

step_alone "ontology-validation readiness proof and its guards" <<'SH'
(cd skills/data/ontology-validation/scripts && PYTHONDONTWRITEBYTECODE=1 uv run --no-project \
  --with crosshair-tool==0.0.118 --with z3-solver==5.5.0.0 --with rdflib python verify_guards.py)
SH

step_per_line "project-discovery validate" <<'SH'
(cd skills/planning/project-discovery/scripts && python3 -m unittest test_validate test_subject_case)
SH

# These suites spend their time starting processes (each case runs a script against stub programs), so they run
# in parallel: one worker per core, at most 8. Every case makes its own temporary folders, so order does not
# matter. Keep it so when adding a case. To run one file alone, use its documented dependencies.
suites=(
  scripts/test_tree_state.py
  scripts/test_shared_request.py
  scripts/test_text_files.py
  scripts/test_pre_push_hook.py
  scripts/test_check_steps.py
  scripts/test_check_contracts.py
  scripts/test_link_skills.py
  scripts/test_update_pstack.py
  scripts/test_update_ce.py
  scripts/test_stage_ontology_skills.py
  scripts/test_release_candidate.py
  scripts/test_rehearse_install.py
  scripts/test_playbook_html.py
  scripts/test_playbook_guide.py
  scripts/test_skill_file_tables.py
  scripts/test_verification_guidance.py
  scripts/test_verification_results.py
  scripts/test_verification_evidence.py
  scripts/test_repitch.py
  scripts/test_skill_run_commands.py
  scripts/test_check_windows.py
  skills/engineering/way-of-working/scripts/test_herdr_review.py
  skills/engineering/way-of-working/scripts/test_rex_review.py
  skills/engineering/way-of-working/scripts/test_hc_review.py
  skills/engineering/way-of-working/scripts/test_pi_review.py
  skills/engineering/way-of-working/scripts/test_agy_review.py
  skills/engineering/way-of-working/scripts/test_review_evidence.py
  skills/engineering/way-of-working/scripts/test_pr_scripts.py
  skills/engineering/way-of-working/scripts/test_stop_cursor_review.py
  skills/engineering/way-of-working/scripts/test_guard_check_running.py
  skills/engineering/way-of-working/scripts/test_path_ledger.py
  skills/engineering/relate-project-memory/scripts/test_install.py
  skills/engineering/consistency-graph/scripts/test_start.py
)
# No config file and no PYTEST_ADDOPTS: either could leave tests out without failing.
# These suites and their subprocesses exchange UTF-8 documents and terminal output.
run_pytest() {
  PYTHONUTF8=1 PYTEST_ADDOPTS= uv run --no-project --with pytest==9.2.0 --with pytest-xdist==3.8.0 \
    --with markdown-it-py==4.4.0 --with pyyaml==6.0.5 --with jsonschema==4.26.0 python -m pytest \
    -c /dev/null --rootdir . -q -p no:cacheprovider "$@"
}
step "check guard and way-of-working scripts" <<'SH'
# pytest fails only when all the files together hold no test. unittest failed each such file, so ask per file.
collected="$(run_pytest --collect-only "${suites[@]}")" || { printf '%s\n' "$collected" >&2; exit 1; }
for suite in "${suites[@]}"; do
  grep -q "^$suite::" <<<"$collected" || { echo "FAIL: $suite has no tests." >&2; exit 1; }
done
run_pytest -n auto --maxprocesses=8 "${suites[@]}"
SH

step_per_line "ontology skill scripts" <<'SH'
(cd skills/data/ontology/scripts && uv run --no-project --with rdflib --with pyyaml --with pyshacl python3 -m unittest discover -q -p "test_*.py")
(cd skills/data/ontology && uv run --no-project --with pyyaml python3 scripts/check_sssom.py templates/mappings.sssom.tsv)
# The two tabular engines need different rdflib versions, so each runs in its own environment.
(cd skills/data/ontology/scripts && TABULAR_ENGINE=morph-kgc uv run --no-project --with morph-kgc==2.10.0 --with rdflib python3 -m unittest -q test_tabular)
(cd skills/data/ontology/scripts && TABULAR_ENGINE=maplib uv run --no-project --with maplib==0.20.26 --with polars --with rdflib python3 -m unittest -q test_tabular)
SH

step_per_line "ontology-engineering skill scripts" <<'SH'
(cd skills/data/ontology-engineering/scripts && PYTHONDONTWRITEBYTECODE=1 uv run --no-project python -m unittest -q test_portable test_resume test_route test_budget test_compare_routes)
(cd skills/data/ontology-engineering/scripts && PYTHONDONTWRITEBYTECODE=1 uv run --no-project --with rdflib --with owlrl python -m unittest -q test_reader)
SH

step_per_line "ontology-discovery skill scripts" <<'SH'
(cd skills/data/ontology-discovery/scripts && PYTHONDONTWRITEBYTECODE=1 uv run --no-project python -m unittest -q test_trace_claim test_check_request test_extract test_workbook test_reconcile test_reuse test_terms test_views test_qualifiers test_score test_documents test_find_exceptions)
# Documents again with the optional pypdf and spaCy: quotes from a PDF, and extraction from a Word file.
(cd skills/data/ontology-discovery/scripts && PYTHONDONTWRITEBYTECODE=1 REQUIRE_PYPDF=1 REQUIRE_SPACY=1 uv run --no-project --with pypdf==7.4.2 --with spacy==3.8.21 python -m unittest -q test_documents)
# The exception finder again with its optional spaCy. A small server and a made-up module stand in for the two models.
(cd skills/data/ontology-discovery/scripts && PYTHONDONTWRITEBYTECODE=1 REQUIRE_SPACY=1 uv run --no-project --with spacy==3.8.21 python -m unittest -q test_find_exceptions)
# Local extraction again with its optional spaCy; REQUIRE_SPACY turns a missing spaCy into a failure, not a skip.
(cd skills/data/ontology-discovery/scripts && PYTHONDONTWRITEBYTECODE=1 REQUIRE_SPACY=1 uv run --no-project --with spacy==3.8.21 python -m unittest -q test_extract test_score.Real)
# Overlapping phrases again with spaCy, compared with its longest-match filter.
(cd skills/data/ontology-discovery/scripts && PYTHONDONTWRITEBYTECODE=1 REQUIRE_SPACY=1 uv run --no-project --with spacy==3.8.21 python -m unittest -q test_views.Phrases)
# What limits a claim, once more on a real extraction.
(cd skills/data/ontology-discovery/scripts && PYTHONDONTWRITEBYTECODE=1 REQUIRE_SPACY=1 uv run --no-project --with spacy==3.8.21 python -m unittest -q test_qualifiers.Input.test_a_real_extraction_is_read)
# The terminology matcher again with its optional rdflib and spaCy.
(cd skills/data/ontology-discovery/scripts && PYTHONDONTWRITEBYTECODE=1 REQUIRE_RDFLIB=1 REQUIRE_SPACY=1 uv run --no-project --with rdflib --with spacy==3.8.21 python -m unittest -q test_terms)
# Workbook intake again with its optional openpyxl, for the same reason.
(cd skills/data/ontology-discovery/scripts && PYTHONDONTWRITEBYTECODE=1 REQUIRE_OPENPYXL=1 uv run --no-project --with openpyxl==3.1.5 --with et-xmlfile==2.0.0 python -m unittest -q test_workbook)
# Reconciliation uses both.
(cd skills/data/ontology-discovery/scripts && PYTHONDONTWRITEBYTECODE=1 REQUIRE_OPENPYXL=1 REQUIRE_SPACY=1 uv run --no-project --with openpyxl==3.1.5 --with et-xmlfile==2.0.0 --with spacy==3.8.21 python -m unittest -q test_reconcile)
SH

step_per_line "ontology-validation skill scripts" <<'SH'
(cd skills/data/ontology-validation/scripts && uv run --no-project --with rdflib python -m unittest -q test_check_answer test_answer_set test_readiness test_check_request test_demo)
(cd skills/data/ontology-validation/scripts && PYTHONDONTWRITEBYTECODE=1 REQUIRE_SPACY=1 uv run --no-project --with rdflib --with spacy==3.8.21 python -m unittest -q test_receipts)
SH

step_per_line "ontology-change skill scripts" <<'SH'
(cd skills/data/ontology-change/scripts && PYTHONDONTWRITEBYTECODE=1 uv run --no-project --with rdflib --with pyshacl --with pyoxigraph python -m unittest -q test_impact test_assurance test_rollout)
SH

step_per_line "ontology-lifecycle skill scripts" <<'SH'
(cd skills/data/ontology-lifecycle/scripts && PYTHONDONTWRITEBYTECODE=1 REQUIRE_RDFLIB=1 REQUIRE_SPACY=1 uv run --no-project --with rdflib --with spacy==3.8.21 python -m unittest -q test_watch)
(cd skills/data/ontology-lifecycle/scripts && PYTHONDONTWRITEBYTECODE=1 REQUIRE_STORE=1 uv run --no-project --with rdflib --with pyshacl --with pyoxigraph python -m unittest -q test_closing test_retire test_rehearsal)
SH

step_per_line "every command that a data skill prints starts its script" <<'SH'
uv run --no-project python3 scripts/test_printed_commands.py -q
SH

# Entire's pre-push hook runs before this repository's gate (scripts/hooks/pre-push.pre-entire). The
# Windows check takes this line too: Git for Windows starts the same hooks.
step "git hooks, with Entire and without it" <<'SH'
uv run --no-project python3 scripts/test_hook_chain.py -q
SH

step_per_line "ontology-to-lpg skill scripts" <<'SH'
(cd skills/data/ontology-to-lpg/scripts && uv run --no-project --with rdflib --with pyshacl --with mcp-neo4j-data-modeling==0.8.2 python3 -m unittest -q test_projection test_engine_gate test_modeling test_explore test_release_record test_run_projection test_replay test_measure)
uv run --no-project --with rdflib --with pyshacl --with mcp-neo4j-data-modeling==0.8.2 python3 scripts/test_lpg_output_privacy.py -q
(cd skills/data/ontology-to-lpg/docker && uv run --no-project --with rdflib python3 -m unittest -q test_managed_projection)
# Once more with the neo4j driver, which run_projection.py installs for the scripts it runs: with it,
# load_verify.Timed wraps every statement in neo4j.Query, and the fakes must read that as the driver does.
(cd skills/data/ontology-to-lpg/scripts && uv run --no-project --with rdflib --with pyshacl --with neo4j --with mcp-neo4j-data-modeling==0.8.2 python3 -m unittest -q test_projection test_engine_gate test_modeling test_explore test_release_record test_run_projection test_replay test_measure)
uv run --no-project --with rdflib --with pyshacl --with neo4j --with mcp-neo4j-data-modeling==0.8.2 python3 scripts/test_lpg_output_privacy.py -q
SH

step "ontology-to-lpg docker/compose.yaml" <<'SH'
if command -v docker >/dev/null 2>&1 && docker compose version >/dev/null 2>&1; then
  (cd skills/data/ontology-to-lpg/docker && LPG_RUN=/tmp/lpg-run NEO4J_PASSWORD=check \
    docker compose --profile neo4j --profile fuseki config -q) && echo "  ok  ontology-to-lpg docker/compose.yaml parses"
else
  echo "  skip  docker compose not available; the pin tests above still read compose.yaml"
fi
SH

step_per_line "ontology-visualization skill scripts" <<'SH'
(cd skills/data/ontology-visualization/scripts && PYTHONDONTWRITEBYTECODE=1 uv run --no-project --with rdflib --with owlrl --with markdown-it-py==4.4.0 python -m unittest -q test_claim_view test_guide)
SH

# The evaluation tasks build viewers from these Turtle files, so each must parse and hold triples. The skill's
# README lists the fixtures in its file table; a listed fixture that is missing fails, so a deleted file is caught.
step "ontology-visualization fixtures" <<'SH'
(cd skills/data/ontology-visualization/evals/fixtures/v1 && uv run --no-project --with rdflib python3 - <<'PY'
import pathlib
import re
import sys
from rdflib import Graph

listed = set(re.findall(r"`evals/fixtures/v1/([^`/]+\.ttl)`", pathlib.Path("../../../README.md").read_text(encoding="utf-8")))
if not listed:
    sys.exit("FAIL: the ontology-visualization README lists no fixtures under evals/fixtures/v1/.")
missing = sorted(listed - {p.name for p in pathlib.Path(".").glob("*.ttl")})
if missing:
    sys.exit(f"FAIL: fixtures listed in the README are missing: {', '.join(missing)}")
for path in sorted(pathlib.Path(".").glob("*.ttl")):
    triples = len(Graph().parse(path, format="turtle"))
    if not triples:
        sys.exit(f"FAIL: {path} holds no triples.")
    print(f"  ok  {path} ({triples} triples)")
PY
)
SH

step_per_line "rdf-store skill scripts" <<'SH'
(cd skills/data/rdf-store/scripts && uv run --no-project --with pyoxigraph python3 -m unittest -q test_rdf_store)
(cd skills/data/rdf-store/scripts && uv run --no-project --with pyoxigraph --with rdflib python3 -m unittest -q test_deliver)
(cd skills/data/rdf-store/docker && python3 -m unittest -q test_fuseki_image)
SH

step "rdf-store docker/compose.yaml" <<'SH'
if command -v docker >/dev/null 2>&1 && docker compose version >/dev/null 2>&1; then
  (cd skills/data/rdf-store/docker && docker compose config -q) && echo "  ok  rdf-store docker/compose.yaml parses"
else
  echo "  skip  docker compose not available"
fi
SH

step "shell syntax" <<'SH'
while IFS= read -r script; do
  bash -n "$script"
  echo "  ok  $script"
done < <(git ls-files 'scripts/*.sh' 'scripts/hooks/*' 'skills/*/*/scripts/*.sh' 'skills/*/*/templates/*.sh')
SH

# The seconds that the slow steps take in CI, on a machine with 4 cores. A step's time changes from run
# to run: "ontology-discovery skill scripts #1" took 111 seconds in run 51709237320, on a machine with
# six steps, and 197 in runs 51752664603 and 51753249063, on a machine with twelve. So each number is the
# least that the step took in four runs (those three and 51749753275; the two CrossHair parts ran in the
# last two only). No run
# measured a step with every core free, so these are the best numbers the runs give, and no more.
# --shard uses them to give every shard about the same time. A step that is not listed counts as 5 seconds. The
# numbers need not be exact: a wrong one makes the shards uneven, and every step still runs once.
# After a step gets slow, or a slow step is added, put its seconds here.
step_seconds="
126 ontology-lifecycle skill scripts #1
111 ontology-discovery skill scripts #1
109 ontology-discovery skill scripts #7
107 check guard and way-of-working scripts
81 ontology-lifecycle skill scripts #2
77 ontology-change skill scripts #1
73 ontology-discovery skill scripts #9
70 CrossHair contracts, part 1 of 2
66 ontology-discovery skill scripts #4
63 CrossHair contracts, part 2 of 2
60 ontology skill scripts #1
56 ontology skill scripts #3
41 ontology-validation readiness proof and its guards
37 ontology-validation skill scripts #1
37 ontology-validation skill scripts #2
36 ontology-discovery skill scripts #8
34 ontology-engineering skill scripts #1
27 ontology-discovery skill scripts #3
25 rdf-store skill scripts #2
21 ontology-engineering skill scripts #2
18 rdf-store skill scripts #1
14 ontology-to-lpg skill scripts #1
14 ontology-to-lpg skill scripts #4
13 ontology-visualization skill scripts #1
"

# The steps of this run: all of them, or one shard. Every step goes to one shard, so the N shards together
# run every step once. To make the shards, take the steps slowest first, a step_alone step as if it took
# twice its seconds, and give each one to the shard that needs the least time with it.
#
# The time a shard needs is an estimate for a CI machine, which has 4 cores and runs up to 4 steps at a time.
# Such a machine runs its step_alone steps one after another with nothing beside them, and then its
# other steps side by side. So the estimate is the seconds of the step_alone steps, plus the longest of
# the other steps, or half of the sum of those, rounded up, if that is more. (With two steps at a time
# on 4 cores, a step_alone step runs beside another step. The estimate adds its seconds all the same.)
# The half comes from shards 5 and 6 of runs 51752664603 and 51753249063. Those machines had twelve and
# thirteen steps and none that ran alone. They took 166 to 197 seconds for steps whose least seconds in
# the four runs sum to 438 and 446, which is 2.2 to 2.7 of those seconds in a second.
#
# Between shards that need the same time, the step goes to the one with the least seconds in all.
# Without seconds and without step_alone steps, shard K has step K and every Nth step after it. For any
# step, an empty shard needs no more time than a shard that has a step, and it has the least seconds in
# all. So it gets the step, and with no more shards than steps, every shard gets a step.
step_weight=()
index=0
while [ "$index" -lt "${#step_names[@]}" ]; do
  step_weight[$index]=5
  index=$((index + 1))
done
while read -r seconds name; do
  [ -n "$seconds" ] || continue
  index=0
  while [ "$index" -lt "${#step_names[@]}" ] && [ "${step_names[$index]}" != "$name" ]; do index=$((index + 1)); done
  # No zero in front, which bash would read as an octal number, and at most five digits.
  case "$seconds" in *[!0-9]*|0*|??????*) index="${#step_names[@]}" ;; esac
  if [ "$index" -eq "${#step_names[@]}" ]; then
    echo "check.sh: step_seconds needs whole seconds from 1 to 99999 and the name of a step, not '$seconds $name'." >&2
    exit 2
  fi
  step_weight[$index]="$seconds"
done <<< "$step_seconds"
shard_of=()
shard_alone=()    # seconds of the shard's step_alone steps
shard_longest=()  # its longest other step
shard_side=()     # the sum of its other steps
index=0
while [ "$index" -lt "$shard_total" ]; do
  shard_alone[$index]=0; shard_longest[$index]=0; shard_side[$index]=0
  index=$((index + 1))
done
while read -r weight index; do
  [ -n "$weight" ] || continue
  seconds="${step_weight[$index]}"
  best=-1
  this=0
  while [ "$this" -lt "$shard_total" ]; do
    alone="${shard_alone[$this]}"; longest="${shard_longest[$this]}"; side="${shard_side[$this]}"
    if [ "${runs_alone[$index]}" -eq 1 ]; then
      alone=$((alone + seconds))
    else
      side=$((side + seconds))
      [ "$seconds" -le "$longest" ] || longest="$seconds"
    fi
    needs=$(((side + 1) / 2))
    [ "$needs" -ge "$longest" ] || needs="$longest"
    needs=$((alone + needs))
    in_all=$((shard_alone[this] + shard_side[this]))
    if [ "$best" -lt 0 ] || [ "$needs" -lt "$best_needs" ] \
      || { [ "$needs" -eq "$best_needs" ] && [ "$in_all" -lt "$best_in_all" ]; }; then
      best="$this"; best_needs="$needs"; best_in_all="$in_all"
      best_alone="$alone"; best_longest="$longest"; best_side="$side"
    fi
    this=$((this + 1))
  done
  shard_of[$index]="$best"
  shard_alone[$best]="$best_alone"; shard_longest[$best]="$best_longest"; shard_side[$best]="$best_side"
done <<< "$(
  index=0
  while [ "$index" -lt "${#step_names[@]}" ]; do
    echo "$((step_weight[index] * (1 + runs_alone[index]))) $index"
    index=$((index + 1))
  done | LC_ALL=C sort -k1,1nr -k2,2n
)"
selected=()
index=0
while [ "$index" -lt "${#step_names[@]}" ]; do
  if [ "${shard_of[$index]}" -eq $((shard_index - 1)) ]; then selected+=("$index"); fi
  index=$((index + 1))
done
# A run that checks nothing must not pass: a shard past the last step, or a script with no step.
if [ "${#selected[@]}" -eq 0 ]; then
  echo "check.sh: shard $shard_index of $shard_total has no step to run: there are ${#step_names[@]} steps." >&2
  exit 2
fi
if [ "$list" -eq 1 ]; then
  for index in ${selected[@]+"${selected[@]}"}; do
    printf '%3d  %s\n' "$((index + 1))" "${step_names[$index]}"
  done
  exit 0
fi

before="$(tree_state)"

# One step, in a shell of its own, so a failed command ends that step and nothing else.
run_step() {
  ( set -e; eval "${step_bodies[$1]}" ) </dev/null
}
# A one-line step shows its command, because its name alone does not say which command it is.
show_step() {
  echo "== ${step_names[$1]} =="
  case "${step_bodies[$1]}" in *$'\n'*) ;; *) echo "\$ ${step_bodies[$1]}" ;; esac
}

failed=()
skipped=()
times=""
alone_note=""
started=$SECONDS

if [ "$jobs" -eq 1 ]; then
  for index in ${selected[@]+"${selected[@]}"}; do
    if [ "${#failed[@]}" -gt 0 ]; then skipped+=("${step_names[$index]}"); continue; fi
    echo
    show_step "$index"
    step_started=$SECONDS
    set +e
    run_step "$index"
    status=$?
    set -e
    times="$times$((SECONDS - step_started)) ${step_names[$index]}"$'\n'
    [ "$status" -eq 0 ] || failed+=("${step_names[$index]}")
  done
else
  # run_side_by_side CAPACITY STEP...: each running step writes its output to a file, and its exit status
  # to another when it ends. The loop starts a waiting step whenever a place is free, and prints a step's
  # output whole when the step ends: on standard output if it passed, on standard error if it failed.
  # After a failure it starts no further step and waits for the running ones.
  work="$(mktemp -d "${TMPDIR:-/tmp}/check.XXXXXX")"
  slot_pid=()
  slot_step=()
  slot_start=()
  stop_steps() {
    local pid
    for pid in ${slot_pid[@]+"${slot_pid[@]}"}; do
      # Every step is a process group of its own (set -m below), so this reaches the programs it started.
      # If the group is not there, end the step's shell alone.
      [ -z "$pid" ] || kill -TERM -- "-$pid" 2>/dev/null || kill -TERM "$pid" 2>/dev/null || true
    done
    rm -rf "$work"
  }
  trap stop_steps EXIT
  trap 'exit 130' INT
  trap 'exit 143' TERM
  run_side_by_side() {
    local capacity="$1" slot index status seconds next=0 active=0
    shift
    local waiting=("$@")
    slot=0
    while [ "$slot" -lt "$capacity" ]; do slot_pid[$slot]=""; slot_step[$slot]=""; slot=$((slot + 1)); done
    while :; do
      slot=0
      while [ "$slot" -lt "$capacity" ]; do
        index="${slot_step[$slot]}"
        if [ -n "${slot_pid[$slot]}" ] && [ ! -f "$work/$index.status" ] && ! kill -0 "${slot_pid[$slot]}" 2>/dev/null; then
          # The step's shell is gone. It writes its status before it ends, so look once more. If there
          # is still none, something killed the shell or it could not write: the step has not passed.
          [ -f "$work/$index.status" ] || echo unknown >"$work/$index.status"
        fi
        if [ -n "${slot_pid[$slot]}" ] && [ -f "$work/$index.status" ]; then
          wait "${slot_pid[$slot]}" 2>/dev/null || true
          status="$(cat "$work/$index.status")"
          seconds=$((SECONDS - slot_start[slot]))
          times="$times$seconds ${step_names[$index]}"$'\n'
          if [ "$status" = 0 ]; then
            { echo; show_step "$index"; cat "$work/$index.log"; echo "-- passed in ${seconds}s: ${step_names[$index]}"; }
          else
            failed+=("${step_names[$index]}")
            { echo; show_step "$index"; cat "$work/$index.log"
              echo "-- FAILED with status $status after ${seconds}s: ${step_names[$index]}"; } >&2
          fi
          slot_pid[$slot]=""
          active=$((active - 1))
        fi
        if [ -z "${slot_pid[$slot]}" ] && [ "${#failed[@]}" -eq 0 ] && [ "$next" -lt "${#waiting[@]}" ]; then
          index="${waiting[$next]}"
          next=$((next + 1))
          # set -m gives the step a process group of its own, and leaves SIGINT at its default in it: a
          # background step without job control would ignore SIGINT, and so would every test it runs.
          # The step's shell has no standard error of its own, because bash on macOS now and then prints
          # "child setpgid: Operation not permitted" there as it starts, and the step runs all the same.
          # A step's own output goes to its log. A shell that cannot write its status counts as failed.
          set -m
          { (
            # No job control inside the step: what it starts stays in the step's process group.
            set +m
            set +e
            run_step "$index" >"$work/$index.log" 2>&1
            echo "$?" >"$work/$index.status.part"
            mv "$work/$index.status.part" "$work/$index.status"
          ) & } 2>/dev/null
          slot_pid[$slot]=$!
          set +m
          slot_step[$slot]="$index"
          slot_start[$slot]=$SECONDS
          active=$((active + 1))
        fi
        slot=$((slot + 1))
      done
      [ "$active" -gt 0 ] || break
      sleep 0.2
    done
    while [ "$next" -lt "${#waiting[@]}" ]; do
      skipped+=("${step_names[${waiting[$next]}]}")
      next=$((next + 1))
    done
  }
  # A step_alone step needs a core that nothing else uses. With fewer than two cores for each step that
  # runs at the same time, the machine cannot promise that, so these steps go first, one at a time.
  first=()
  rest=()
  for index in ${selected[@]+"${selected[@]}"}; do
    if [ "${runs_alone[$index]}" -eq 1 ] && [ $((jobs * 2)) -gt "$cores" ]; then first+=("$index"); else rest+=("$index"); fi
  done
  run_side_by_side 1 ${first[@]+"${first[@]}"}
  run_side_by_side "$jobs" ${rest[@]+"${rest[@]}"}
  [ "${#first[@]}" -eq 0 ] || alone_note=", after ${#first[@]} that ran alone"
  trap - EXIT INT TERM
  rm -rf "$work"
fi

echo
echo "== the slowest steps, in seconds =="
printf '%s' "$times" | sort -rn | head -8 | sed 's/^/  /'
echo "  ${#selected[@]} steps took $((SECONDS - started))s, with up to $jobs at a time$alone_note."

if [ "${#failed[@]}" -gt 0 ]; then
  echo >&2
  for name in "${failed[@]}"; do echo "FAIL: $name" >&2; done
  for name in ${skipped[@]+"${skipped[@]}"}; do echo "not run after the failure: $name" >&2; done
  exit 1
fi

if [ "$(git config --get core.bare || true)" = "true" ]; then
  echo >&2
  echo "FAIL: core.bare is true after the checks: a test re-initialised this repository. Reset it with" >&2
  echo "      git config core.bare false, then find the git call that inherited the hook's variables." >&2
  exit 1
fi

after="$(tree_state)"
if [ "$before" != "$after" ]; then
  echo >&2
  echo "FAIL: the checks changed the working tree." >&2
  git status --short >&2
  exit 1
fi

echo
if [ "$shard_total" -gt 1 ]; then
  echo "All checks passed. This was shard $shard_index of $shard_total: the $shard_total shards together are the whole check."
else
  echo "All checks passed."
fi
