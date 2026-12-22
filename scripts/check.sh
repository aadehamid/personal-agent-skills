#!/usr/bin/env bash
# The repository's checks, in one place. CI runs this script; the pre-push hook
# runs it. Add a gate here, not in ci.yml and not in the hook, so a local run
# and a CI run always run the same things.
#
# Usage: scripts/check.sh
set -euo pipefail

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

before="$(tree_state)"

# Bytecode and the pytest cache are switched off so asking the question writes
# as little as possible into the repository. `uv` may still create .venv inside
# the CLI package; that path is ignored and outside the guard's scope.
export PYTHONDONTWRITEBYTECODE=1

echo "== knowledge-ingest CLI =="
(cd skills/research/knowledge-ingest/cli && uv run pytest -q -p no:cacheprovider)

check_contract() (
  cd "$1"
  local target="$2" report
  shift 2
  report=$(PYTHONDONTWRITEBYTECODE=1 uv run --no-project --with crosshair-tool==0.0.118 --with z3-solver==5.5.0.0 \
    "$@" python -m crosshair check --per_condition_timeout=10 --report_all "$target") || {
    printf '%s\n' "$report" >&2
    exit 1
  }
  printf '%s\n' "$report"
  awk '!/: info: Confirmed over all paths\.$/ { exit 1 } END { if (!NR) exit 1 }' <<<"$report"
)

echo "== clear-writing reply length =="
check_contract skills/writing/clear-writing/evals grade.shorter_reply
echo "== ontology-engineering stale results =="
check_contract skills/data/ontology-engineering/scripts test_resume.stale_up_to_three
echo "== ontology-engineering routing authority =="
for kind in new_work review change incident; do
  check_contract skills/data/ontology-engineering/scripts "test_route.${kind}_never_widens"
done
echo "== ontology-engineering spending arithmetic =="
for rule in reservation settlement; do
  check_contract skills/data/ontology-engineering/scripts "test_budget.${rule}_arithmetic"
done
echo "== ontology-discovery claim status and restricted lines =="
for rule in status overlap; do
  check_contract skills/data/ontology-discovery/scripts "test_trace_claim.${rule}_rule"
done
check_contract skills/data/ontology-discovery/scripts test_extract.permitted_rule
check_contract skills/data/ontology-discovery/scripts test_workbook.treatment_rule
check_contract skills/data/ontology-discovery/scripts test_reconcile.outcome_rule
check_contract skills/data/ontology-discovery/scripts test_reuse.standing_rule
check_contract skills/data/ontology-discovery/scripts test_terms.admitted_rule
check_contract skills/data/ontology-discovery/scripts test_views.standing_rule
check_contract skills/data/ontology-discovery/scripts test_qualifiers.days_rule
check_contract skills/data/ontology-discovery/scripts test_qualifiers.reading_rule
echo "== ontology-validation exact-answer verdict =="
check_contract skills/data/ontology-validation/scripts test_check_answer.judge_up_to_three --with rdflib
echo "== ontology-validation answer-set pairing =="
check_contract skills/data/ontology-validation/scripts test_answer_set.match_up_to_three --with rdflib
echo "== ontology-validation readiness verdict =="
check_contract skills/data/ontology-validation/scripts test_readiness.judge_up_to_two --with rdflib
echo "== ontology-validation readiness proof and its guards =="
(cd skills/data/ontology-validation/scripts && PYTHONDONTWRITEBYTECODE=1 uv run --no-project \
  --with crosshair-tool==0.0.118 --with z3-solver==5.5.0.0 --with rdflib python verify_guards.py)
echo "== ontology identity links =="
check_contract skills/data/ontology/scripts test_identities.link_rule
echo "== ontology conclusions =="
check_contract skills/data/ontology/scripts test_conclusions.answer_rule
echo "== ontology release gate =="
for rule in approval_rule issue_rule; do
  check_contract skills/data/ontology/scripts "test_release_gate.$rule" --with rdflib --with pyyaml --with pyshacl
done
echo "== rdf-store delivery state =="
check_contract skills/data/rdf-store/scripts test_deliver.state_rule --with pyoxigraph --with rdflib
echo "== ontology release date width =="
check_contract skills/data/ontology/scripts test_yaml_inputs.wrong_width_release_date \
  --with rdflib --with pyyaml --with pyshacl

echo
echo "== project-discovery validate =="
(cd skills/planning/project-discovery/scripts && python3 -m unittest test_validate test_subject_case)

echo
echo "== check guard and way-of-working scripts =="
# These suites spend their time starting processes (each case runs a script against stub programs), so they run
# in parallel: one worker per core, at most 8. Every case makes its own temporary folders, so order does not
# matter. Keep it so when adding a case. To run one file alone, use its documented dependencies.
suites=(
  scripts/test_tree_state.py
  scripts/test_shared_request.py
  scripts/test_pre_push_hook.py
  scripts/test_link_skills.py
  scripts/test_update_pstack.py
  scripts/test_update_ce.py
  scripts/test_stage_ontology_skills.py
  scripts/test_playbook_html.py
  scripts/test_playbook_guide.py
  scripts/test_skill_file_tables.py
  scripts/test_verification_guidance.py
  scripts/test_repitch.py
  scripts/test_skill_run_commands.py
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
    --with markdown-it-py==4.4.0 --with pyyaml==6.0.5 python -m pytest \
    -c /dev/null --rootdir . -q -p no:cacheprovider "$@"
}
# pytest fails only when all the files together hold no test. unittest failed each such file, so ask per file.
collected="$(run_pytest --collect-only "${suites[@]}")" || { printf '%s\n' "$collected" >&2; exit 1; }
for suite in "${suites[@]}"; do
  grep -q "^$suite::" <<<"$collected" || { echo "FAIL: $suite has no tests." >&2; exit 1; }
done
run_pytest -n auto --maxprocesses=8 "${suites[@]}"

echo
echo "== ontology skill scripts =="
(cd skills/data/ontology/scripts && uv run --no-project --with rdflib --with pyyaml --with pyshacl python3 -m unittest discover -q -p "test_*.py")
(cd skills/data/ontology && uv run --no-project --with pyyaml python3 scripts/check_sssom.py templates/mappings.sssom.tsv)
# The two tabular engines need different rdflib versions, so each runs in its own environment.
(cd skills/data/ontology/scripts && TABULAR_ENGINE=morph-kgc uv run --no-project --with morph-kgc==2.10.0 --with rdflib python3 -m unittest -q test_tabular)
(cd skills/data/ontology/scripts && TABULAR_ENGINE=maplib uv run --no-project --with maplib==0.20.26 --with polars --with rdflib python3 -m unittest -q test_tabular)

echo
echo "== ontology-engineering skill scripts =="
(cd skills/data/ontology-engineering/scripts && PYTHONDONTWRITEBYTECODE=1 uv run --no-project python -m unittest -q test_resume test_route test_budget test_compare_routes)
echo "== ontology-discovery skill scripts =="
(cd skills/data/ontology-discovery/scripts && PYTHONDONTWRITEBYTECODE=1 uv run --no-project python -m unittest -q test_trace_claim test_check_request test_extract test_workbook test_reconcile test_reuse test_terms test_views test_qualifiers)
# Local extraction again with its optional spaCy; REQUIRE_SPACY turns a missing spaCy into a failure, not a skip.
(cd skills/data/ontology-discovery/scripts && PYTHONDONTWRITEBYTECODE=1 REQUIRE_SPACY=1 uv run --no-project --with spacy==3.8.21 python -m unittest -q test_extract)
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
echo "== ontology-validation skill scripts =="
(cd skills/data/ontology-validation/scripts && uv run --no-project --with rdflib python3 -m unittest -q test_check_answer test_answer_set test_readiness test_check_request)

echo
echo "== ontology-to-lpg skill scripts =="
(cd skills/data/ontology-to-lpg/scripts && uv run --no-project --with rdflib --with pyshacl --with mcp-neo4j-data-modeling==0.8.2 python3 -m unittest -q test_projection test_engine_gate test_modeling test_explore test_release_record test_run_projection test_replay)
uv run --no-project --with rdflib --with pyshacl --with mcp-neo4j-data-modeling==0.8.2 python3 scripts/test_lpg_output_privacy.py -q
(cd skills/data/ontology-to-lpg/docker && uv run --no-project --with rdflib python3 -m unittest -q test_managed_projection)
# Once more with the neo4j driver, which run_projection.py installs for the scripts it runs: with it,
# load_verify.Timed wraps every statement in neo4j.Query, and the fakes must read that as the driver does.
(cd skills/data/ontology-to-lpg/scripts && uv run --no-project --with rdflib --with pyshacl --with neo4j --with mcp-neo4j-data-modeling==0.8.2 python3 -m unittest -q test_projection test_engine_gate test_modeling test_explore test_release_record test_run_projection test_replay)
uv run --no-project --with rdflib --with pyshacl --with neo4j --with mcp-neo4j-data-modeling==0.8.2 python3 scripts/test_lpg_output_privacy.py -q
echo "== ontology-to-lpg use result =="
check_contract skills/data/ontology-to-lpg/scripts test_replay.verdict_rule --with rdflib --with pyshacl --with mcp-neo4j-data-modeling==0.8.2
if command -v docker >/dev/null 2>&1 && docker compose version >/dev/null 2>&1; then
  (cd skills/data/ontology-to-lpg/docker && LPG_RUN=/tmp/lpg-run NEO4J_PASSWORD=check \
    docker compose --profile neo4j --profile fuseki config -q) && echo "  ok  ontology-to-lpg docker/compose.yaml parses"
else
  echo "  skip  docker compose not available; the pin tests above still read compose.yaml"
fi

echo
echo "== ontology-visualization fixtures =="
# The evaluation tasks build viewers from these Turtle files, so each must parse and hold triples. The skill's
# README lists the fixtures in its file table; a listed fixture that is missing fails, so a deleted file is caught.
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

echo
echo "== rdf-store skill scripts =="
(cd skills/data/rdf-store/scripts && uv run --no-project --with pyoxigraph python3 -m unittest -q test_rdf_store)
(cd skills/data/rdf-store/scripts && uv run --no-project --with pyoxigraph --with rdflib python3 -m unittest -q test_deliver)
(cd skills/data/rdf-store/docker && python3 -m unittest -q test_fuseki_image)
if command -v docker >/dev/null 2>&1 && docker compose version >/dev/null 2>&1; then
  (cd skills/data/rdf-store/docker && docker compose config -q) && echo "  ok  rdf-store docker/compose.yaml parses"
else
  echo "  skip  docker compose not available"
fi

echo
echo "== shell syntax =="
while IFS= read -r script; do
  bash -n "$script"
  echo "  ok  $script"
done < <(git ls-files 'scripts/*.sh' 'scripts/hooks/*' 'skills/*/*/scripts/*.sh' 'skills/*/*/templates/*.sh')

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
echo "All checks passed."
