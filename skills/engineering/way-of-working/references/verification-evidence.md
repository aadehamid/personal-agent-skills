# Check structured evidence

Use this optional format when a project needs a repeatable check of its
[verification record](formal-verification.md#record-evidence). Keep stronger
project rules, native reports and existing approval gates. Start with one
property. No change to the other checks is required.

## Keep three records

Use UTF-8 JSON and the [version 1 schema](../schemas/verification-evidence.json).
The [checker](../scripts/verification_evidence.py) rejects duplicate keys.
Keep large or sensitive logs in the project's evidence store.

1. **Plan.** Before execution, have the responsible owner or existing review
   process approve `verification-plan/1`. Give each property a stable ID,
   requirement, criticality and at least one required check. Give each check
   an ID, method, tool and version, runtime, configuration, scope, assumptions,
   inputs and control policy. State the bounds, exclusions and any fairness
   assumptions. List the implementation and harness files. Include the model
   for a model check. Also list applicable contracts, configuration, domain,
   environment, dependency locks, generated files and source requirements.
   Preserve the approved plan's SHA-256 separately.
2. **Results.** Use `describe` on the exact checkout you will run. Copy its
   full commit and check fingerprint into each `verification-results/1` run
   under `property/check`. Record the outcome and explain what happened.
   For executions, record the actual tool, version, runtime, configuration,
   command, whether the run was fresh and the artifacts. Preserve multiple
   observations as separate checks or artifacts. Keep contrary evidence.
   Do not fill in missing output from an expectation.
3. **Review.** Hand the plan, results, artifacts and proposed revision to
   an independent reviewer. Ask them to check the claims against the logs,
   the model against the implementation, the dependency list and every
   earlier run you propose to reuse. Obtain `verification-review/1` through
   the existing review process. It identifies the reviewer, current commit,
   exact plan and result digests, report, decision, correspondence, carried
   checks and unresolved findings. Obtain its digest from that process.

Each artifact has a `path` relative to the results folder and a `sha256`
of its exact bytes. Use nonempty regular files underneath that folder.
Use forward slashes and avoid links. Keep the review report separate
from the plan, results and run logs. A copy of the plan cannot serve as
execution evidence. Hash documents as stored, including line endings.
Changing whitespace in the plan requires a new approved digest.

## Interpret the outcome

| Method | Successful outcome | What it covers |
|---|---|---|
| `proof` | `PROVED` | A checked formal proof under the stated assumptions. |
| `symbolic`, `model` | `VERIFIED_WITHIN_BOUNDS` | All required checks completed within the stated scope. State which paths, states or inputs the tool covered. |
| `test`, `behavior`, `semantic` | `TESTED` | The observed examples met the oracle. |

- A `COUNTEREXAMPLE_FOUND` or `FAILED` result blocks eligibility even on
  an optional check. Investigate it. Record what the observation establishes
  before calling it a defect.
- `INCONCLUSIVE` covers incomplete searches. `TIMEOUT` and `UNSUPPORTED`
  retain the specific reason. Keep the execution output. All three leave
  a required claim open.
- `BLOCKED`, `NOT_RUN` and `NOT_APPLICABLE` describe a missing prerequisite,
  an unattempted check or a check outside its scope. Explain why. Supply no
  execution for these. A mandatory check still needs a result that satisfies
  it. An optional gap confers no assurance.
- For each successful formal check and any other check requiring a control,
  [test a fault and restore the original](formal-verification.md#test-the-control).
  Record the fault, detection and restoration. Retain distinct failure
  and rerun artifacts in addition to the original run.

## Check a candidate

Use a trusted, stable Git checkout at the proposed commit. Run from its root.
Set `skill` to this skill's directory and `records` to the local evidence
folder. Use the approved plan digest and the trusted review digest from
outside the candidate's control. Someone who can replace a file and its
trusted digest can substitute a different decision.

```sh
uv run --no-project --python=">=3.11" --with jsonschema==4.26.0 python \
  "$skill/scripts/verification_evidence.py" describe --plan "$records/plan.json"

uv run --no-project --python=">=3.11" --with jsonschema==4.26.0 python \
  "$skill/scripts/verification_evidence.py" check --plan "$records/plan.json" \
  --approved-plan "$approved_plan" --results "$records/results.json" \
  --review "$records/review.json" --trusted-review "$trusted_review"
```

Before review, omit both review options to see what remains open. Read
each field separately.

- `schema_valid` checks structure. A well-formed record can report a failure.
- `complete` requires a matching plan, all mandatory executions and intact,
  current evidence. A documented failure or timeout can be complete.
- `requirements_met` also requires acceptable outcomes. Check `unmet`,
  `problems` and each outcome. `MISSING` means no result was supplied.
- `eligible` additionally requires a matching trusted `ACCEPT` review with
  correspondence confirmed and no unresolved findings. Check `review_error`.
  Exit 0 from `check` clears this evidence check only. Exit 1 leaves it open.
  Exit 2 means the checker could not evaluate the input. Only proceed on
  exit 0 and a positive decision. Follow every remaining project gate.

## Reassess changes

The fingerprint covers one check, its property and the Git file identities
and modes of the declared inputs. The checker compares those files with
the working copy. It flags a missing, changed or unverifiable input in
`stale`. Treat that check as stale even when the saved outcome was positive.
Rerun affected checks. A change outside the listed dependencies can leave
an earlier success usable only if its full ancestor commit is available,
its fingerprint matches and the new review explicitly includes it in
`carried`. Record maintenance status separately.

The checker cannot discover omitted dependencies, authenticate people,
inspect the meaning of a report or establish what actually ran. Verify the
source of the pins and logs independently. Declare changes outside Git,
including new tools and environment assumptions, in the plan. If their
effect is unclear, block the claim pending review or a fresh run. Review
every changed or removed obligation before trusting a new plan.
