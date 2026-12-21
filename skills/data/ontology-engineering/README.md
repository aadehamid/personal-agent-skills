# ontology-engineering

Keeps an ontology project resumable on any POSIX host (Linux or macOS). A portable project record links to the project's authoritative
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
| `scripts/resume.py` | Reads and checks the record (`ontology-project/1`), hashes every artifact it names, writes the report (`ontology-project-resume/1`) and the memory summary (`ontology-project-summary/1`), and compares a summary from a memory store with the records. Its docstring holds the formats and exit codes. |
| `scripts/project_state.py` | The pure assessment: which results are stale and why, the baseline, the next action's status, and the reconciliation of a memory summary. No file access, clock or network. |
| `scripts/test_resume.py` | The tests, and `stale_up_to_three`, the bounded contract CrossHair checks. |
| `templates/project.toml` | A commented record to copy into a project folder. |

## How staleness is decided

A check records the digest of each input it ran on and, for each check it runs after, the run digest of the run
it relied on. A run digest identifies the recorded state of a run, which identical runs share: its id,
input digests, result and the runs it ran after. A check is directly stale when an input's file now has another digest or is missing, or when a check it
ran after has another run digest now: it was run again with other inputs, another result or after other runs.
A rerun that changes none of these keeps its run digest, since nothing a later check relied on changed. It is stale when it is directly stale or runs after
a stale check. A granted approval is stale when its file no longer has the approved digest. An accepted decision
records the digest of each piece of evidence it was made on; when one no longer matches, the decision is flagged
for review and blocks a next action that needs it, and is never reopened. A failed or blocked check, a pending
approval and an open decision block the next action that needs them, but invalidate nothing.

CrossHair confirms over all paths, for three checks with every set of directly stale checks and every `after`
edge to an earlier check, that a check is stale exactly when it is directly stale or runs after a stale check
(`test_resume.stale_up_to_three`, run by `scripts/check.sh`). A test checks the same rule in 1,024 cases: every set
of directly stale checks on each of the 64 graphs of four checks whose `after` edges point to an earlier check.
Another checks that the result does not depend on the order the record lists checks in, and another that a chain
of 5,000 checks does not reach Python's recursion limit.

## Status

- Added on 2026-12-21. Decided in `docs/decisions/2026-12-21-ontology-project-record.md`.
- The tests resume a copy of the project in another folder, with the original deleted, from a process whose
  environment holds only a `PATH` with Python on it and an empty home folder, and check that the report is
  identical and holds no absolute path. They cover a changed source, changed approved definitions, a missing file,
  a changed instance file, a missing approved file, a check run on an older file
  than the one recorded, a check run on the current file while the record's entry lags, an upstream check run
  again before the checks after it, an approval of a digest the record has moved past, a decision whose evidence
  changed and whose artifact entry was then updated, a failed check, a pending approval and an open decision; a
  stale memory summary, one that claims a blocked action is ready, one from a record changed only in a comment, a
  current one, and 14 kinds of malformed one; memory named as a check input, decision evidence or approval
  subject, and a memory summary or report listed as evidence, with or without `--memory`, over 1 MiB
  or re-serialized, also behind a byte order mark; approvals of evidence or instances; one file under two roles, also through a hard link;
  names that match only in another case or Unicode form, which read as missing, including a misspelled name
  that is a link; an identical rerun and a rerun with a new result; 57 kinds of malformed record; text that is
  not a record, and values too large or too deep to print; a name too long, an unreadable folder and a folder
  that cannot be searched; a named pipe as the record or the memory summary; links on artifact paths (absolute,
  climbing out, inside the project, missing, to themselves, to a folder), all refused; a file or folder replaced
  by a link during the walk, and the project folder replaced after the record is read; the same path listed
  twice; empty arguments; output paths that name an input (directly, through a hard link, a
  case variant, a missing folder or a missing input) or each other, and pairs of names a folder may treat as one
  file, which never overwrite each other; output paths read as the operating system reads them (a trailing `/`,
  `..` after a link); an output folder changed after the check; an input moved onto an output's name, before
  or after the output's earlier content is moved aside, which is never overwritten; a write that fails part way, which leaves every
  output as it was, and a rollback that fails too (a link, a removal or a lookup), which keeps the earlier
  content and names where and which output is still in place; the same console report whichever name reaches
  the record, whatever the console's encoding, whatever encoding the locale gives file names, and on every
  Python version; and no bytecode written.
- Cross-host: the reviewed branch's lookups were compared on macOS and two Linux containers over 300 random
  project trees (10,140 lookups of names in other cases and Unicode forms), with identical answers.
- Open, each with what it needs:
  - A rehearsal on a second physical host: the tests change folder, environment and home; a run in a Linux
    container is recorded in the pull request that added this skill.
  - Writing the record: `resume.py` reads it; an agent writes it by hand from the template. A helper that records
    a check's input digests as it runs would remove the hand step.
  - Routing requests (discovery, validation, change, lifecycle) and the coordinator's other duties.
