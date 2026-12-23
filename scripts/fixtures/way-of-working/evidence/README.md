# Try the evidence checker

This local demonstration runs real checks on this repository. The
[plan](plan.json) declares what to run. It carries no approval. Keep any
output private. The repository's full check and review process still apply.

| Check | Demonstration and limit |
|---|---|
| `REPLY/symbolic` | CrossHair checks the reply length contract. Allowing equality breaks it in a temporary copy. The original runs again. This covers the declared integer property on the paths analyzed. |
| `REPLY/boundary` | Two tests compare grader labels with the evaluation and check seven sample replies against the original message length. Both reply checks track these two source files. |
| `BUDGET/state` | TLC checks the finite state machine with two workers, two attempts, amount two and limit three. Splitting the reservation violates `WithinLimit`. The atomic configuration runs again. Deadlock checking is off. This gives no progress or fairness guarantee. |
| `BUDGET/process` | Three process tests check contention, blocking and the overspend without a lock. They sample local schedules. |
| `ANSWER/terms` | Three ontology tests compare integer ten, integer eleven and string ten against the expected RDF term. They do not validate the whole ontology. |

## Capture fresh evidence

Start at a clean, committed checkout on macOS or Linux. Use the approved
TLC 1.7.4 jar with `TLA2TOOLS` set to its absolute path. Use Java 21 on
`PATH` or set `JAVA` to its executable. Use Python 3.12 and the packages
below. Check availability and permission before fetching dependencies.
Stop if a prerequisite is missing. The runner checks the tool versions,
CrossHair options and model settings against the plan. The broken
configuration must change only the atomic reservation. Use a new
directory outside the checkout.

```sh
out=$(mktemp -d)
export PYTHONPYCACHEPREFIX="$out/cache"
uv run --no-project --python=3.12 --with jsonschema==4.26.0 \
  --with crosshair-tool==0.0.118 --with z3-solver==5.5.0.0 --with rdflib==7.6.0 \
  python scripts/verification_example.py "$out/runs"
```

Inspect `results.json` and the logs in `"$out/runs"`. A failure stops
capture. Keep the diagnostics and investigate before starting again with
a new folder. Never infer that a missing run succeeded.

## Exercise the decisions

The digest below is local to this exercise. Only the project's own review
process can supply the independently approved plan and review digests
for a real decision. See the
[checker guide](../../../../skills/engineering/way-of-working/references/verification-evidence.md#check-a-candidate).

```sh
cases=scripts/fixtures/way-of-working/evidence
checker=skills/engineering/way-of-working/scripts/verification_evidence.py
pin=$(shasum -a 256 "$cases/plan.json" | cut -d' ' -f1)
uv run --no-project --python=">=3.11" --with jsonschema==4.26.0 python \
  "$checker" check --plan "$cases/plan.json" --approved-plan "$pin" \
  --results "$out/runs/results.json"
```

Expect exit 1. The successful demonstration satisfies the checks but has
no independent review. Change only the results argument to exercise these
failures, then restore the original argument and compare the output.

| Results file | Expected observation |
|---|---|
| `"$cases/incomplete.json"` | Exit 1. The schema accepts the file. All required results are missing. |
| `"$cases/invalid.json"` | Exit 2. An assertion of proof lacks a revision and fingerprint. |
| The original `results.json` with a changed or missing log | Exit 1. The evidence is incomplete. Try this in a copy. |

Run the [regression tests](../../../test_verification_evidence.py) to
exercise changes to Git inputs, the plan, controls, review binding and
earlier runs. Their synthetic review records serve only as test inputs.

```sh
uv run --no-project --python=">=3.11" --with jsonschema==4.26.0 python scripts/test_verification_evidence.py
```
