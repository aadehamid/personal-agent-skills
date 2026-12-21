---
name: ontology-engineering
description: >-
  Resume an ontology project from its portable project record, on any host, without the conversation that
  produced it or a memory store: the approved baseline, the next action and whether it is ready, the open
  decisions and who must answer them, the unresolved approvals, and every recorded result that a changed or
  missing file has made stale. Use when picking up ontology work after an interruption or on another machine,
  when writing or updating a project's record, or when checking a memory summary against the records. Not for
  checking answers or readiness (ontology-validation), building or releasing an ontology (ontology), or loading
  stores (rdf-store).
---

# Ontology engineering

You keep a project resumable. The **project record** (`project.toml`) links to the project's authoritative files
by path and digest; `scripts/resume.py` hashes them again and reports what still holds. The record is the source
of truth. Memory is a convenience: it points at decisions, never overrides them. The docstring of `resume.py`
holds the record format, the report format and the exit codes.

## The steps

1. **Keep the record current.** When work stops, or when a decision, approval or check lands, copy
   `templates/project.toml` to the project folder's root as `project.toml` (or open the one there) and update it.
   List each authoritative file once, with its role, relative path and sha256. Give each check the digest of every
   input it ran on and the checks it relies on. Give each approval the digest it approved and its intended use.
   Write the next action and what it needs.
   Done when `resume.py` exits 0 on the record and its next action is the one you would give a newcomer.
2. **Resume from the record, not from recall.** On any host, run
   `uv run --no-project python scripts/resume.py PATH/project.toml --report resume.json`. It needs only
   Python 3.11 or later and its standard library: no network, no memory store, no packages.
   Done when you can name the baseline digest, the next action and whether it is ready, each open decision and
   who must answer it, each unresolved approval, and each stale result with its reason.
3. **Redo what is stale before relying on it.** Exit 1 means a file's digest differs from the record's or the
   file is missing, or a check or approval was recorded on another digest of a file. A check is stale when an
   input's file no longer has the digest the check ran on, and so is every check that runs after it; an approval
   is stale when its file no longer has the approved digest. An accepted decision whose evidence changed is
   flagged for review, not reopened: only its decider can reopen it.
   Done when every stale check is rerun and recorded with its new input digests, every stale approval is granted
   again for the new digest or recorded as pending, and every changed file's entry carries its new digest.
4. **Check memory against the records.** If a memory store holds a summary of the project, pass it with
   `--memory SUMMARY.json`. Each field that disagrees, the record's digest included, is listed with both values;
   take the records' value, and then refresh the store with `--summary SUMMARY.json`, which writes what a store
   may keep.
   Done when the report says memory agrees with the records, or every disagreement is replaced in the store.

## Rules

- **One file, one role.** Evidence (sources), definitions (the ontology and candidates for approval), instances
  (operational facts) and memory (a pointer to a store) stay separate. A file listed twice, under another
  spelling, a link or a hard link, is refused.
- **Only artifacts are checked.** A decision's or approval's `recorded_in` and a check's `report` are locators for
  people; `resume.py` never opens them. To have a decision record checked, list it as an evidence artifact and
  name it in the decision's evidence.
- **Memory is never evidence.** A memory artifact is a locator. It cannot be a check input, an approval subject or
  a decision's evidence, and a memory summary changes no result and no exit code.
- **Approvals bind exact definitions.** An approval names one definitions file, the digest approved and one
  intended use. Changing the file makes it stale; the baseline digest still names what was approved, and the
  report says the baseline is no longer intact.
- **Reusable memory stays out of the project.** Memory that serves many projects lives in its own store; the
  record keeps only a pointer to it.
- **Change nothing while resuming.** `resume.py` writes only the report and summary paths you give it, after
  every check has passed, and refuses a path that is one of its inputs under any name. It writes no bytecode.
