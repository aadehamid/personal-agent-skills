# ontology-engineering

Keeps an ontology project resumable on any host. A portable project record links to the project's authoritative
files by relative path and sha256, and records its decisions, approvals, checks and next action. `resume.py`
hashes the files again and reports the approved baseline, the next action and whether it is ready, the open
decisions, the unresolved approvals, and every recorded result that a changed or missing file has made stale. It
needs only the Python standard library: no network, no memory store and no conversation history.

This version covers durable project state only. Routing a request to discovery, validation, change or lifecycle
work is not built yet.

## Files

| File | What it does |
|---|---|
| `SKILL.md` | The steps and rules an agent follows. |
| `README.md` | This file: what each file does, and the skill's status. |
| `scripts/resume.py` | Reads and checks the record (`ontology-project/1`), hashes every file it names, writes the report (`ontology-project-resume/1`) and the memory summary (`ontology-project-summary/1`), and compares a summary from a memory store with the records. Its docstring holds the formats and exit codes. |
| `scripts/project_state.py` | The pure assessment: which results are stale and why, the baseline, the next action's status, and the reconciliation of a memory summary. No file access, clock or network. |
| `scripts/test_resume.py` | The tests, and `stale_up_to_three`, the bounded contract CrossHair checks. |
| `templates/project.toml` | A commented record to copy into a project folder. |

## How staleness is decided

A check records the digest of each input it ran on. It is stale when an input's file now has another digest or
is missing, or when it runs after a stale check. A granted approval is stale when its file no longer has the
approved digest. An accepted decision whose evidence changed is flagged, never reopened. A failed or blocked
check, a pending approval and an open decision block the next action that needs them, but invalidate nothing.

CrossHair confirms over all paths, for three checks with every set of changed inputs and every `after` edge,
that a check is stale exactly when it is directly stale or runs after a stale check
(`test_resume.stale_up_to_three`, run by `scripts/check.sh`). A test checks the same rule against all 1,024 graphs
of four checks, another that the result does not depend on the order the record lists checks in, and another that
a chain of 5,000 checks does not reach Python's recursion limit.

## Status

- Added on 2026-12-21. Decided in `docs/decisions/2026-12-21-ontology-project-record.md`.
- The tests resume a copy of the project in another folder, with the original deleted, from a process whose
  environment holds only a `PATH` with Python on it and an empty home folder, and check that the report is
  identical and holds no absolute path. They cover a changed source, changed approved definitions, a missing file,
  a changed instance file, a check run on an older file than the one recorded, a failed check, a pending approval
  and an open decision; a stale memory summary, one that claims a blocked action is ready, a current one, and
  malformed ones; memory named as a check input, decision evidence or approval subject; approvals of evidence or
  instances; one file under two roles; 38 kinds of malformed record; text that is not a record; a path that leads
  out of the project folder through a link; and report paths that name an input.
- Open, each with what it needs:
  - A rehearsal on a second physical host: the tests change folder, environment and home; a run in a Linux
    container is recorded in the pull request that added this skill.
  - Writing the record: `resume.py` reads it; an agent writes it by hand from the template. A helper that records
    a check's input digests as it runs would remove the hand step.
  - Routing requests (discovery, validation, change, lifecycle) and the coordinator's other duties.
