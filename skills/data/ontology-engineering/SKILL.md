---
name: ontology-engineering
description: >-
  Resume an ontology project from its portable project record, on any POSIX host, without the conversation that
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
   input it ran on, and, for each check it relies on, the run digest of the run it relied on (the resume report
   prints each check's run digest). Give each decision the digest of each piece of evidence it was made on, and
   each approval the digest it approved and its intended use. Write the next action and what it needs.
   Done when `resume.py` exits 0 on the record and its next action is the one you would give a newcomer.
2. **Resume from the record, not from recall.** On any host, run
   `uv run --no-project python scripts/resume.py PATH/project.toml --report resume.json`. It needs only a POSIX
   host (Linux or macOS) with Python 3.11 or later and its standard library: no network, no memory store, no
   packages.
   Done when you can name the baseline digest, the next action and whether it is ready, each open decision and
   who must answer it, each unresolved approval, and each stale result with its reason.
3. **Redo what is stale before relying on it.** Exit 1 means a file's digest differs from the record's or the
   file is missing, a check or approval is stale, or an accepted decision's evidence has changed. A check is
   stale when an input's file no longer has the digest the check ran on, or when a check it ran after has
   another run digest now (it was run again with other inputs, another result or after other runs); every check
   that runs after a stale check is stale too. An approval is stale when its file no
   longer has the approved digest. An accepted decision whose evidence no longer has the digest it was made on is
   flagged for its decider to review, and blocks a next action that needs it; it is never reopened for them.
   Done when every stale check is rerun in order and recorded with its new input digests and the new runs it
   ran after, every stale approval is granted again for the new digest or recorded as pending, every changed
   file's entry carries its new digest, and every flagged decision is reviewed by its decider, who records the
   evidence digests it now rests on.
4. **Check memory against the records.** If a memory store holds a summary of the project, pass it with
   `--memory SUMMARY.json`. Each field that disagrees, the record's digest included, is listed with both values;
   take the records' value, and then refresh the store with `--summary SUMMARY.json`, which writes what a store
   may keep.
   Done when the report says memory agrees with the records, or every disagreement is replaced in the store.

## Rules

- **One file, one role.** Evidence (sources), definitions (the ontology and candidates for approval), instances
  (operational facts) and memory (a pointer to a store) stay separate. A file listed twice, or listed again
  under another name through a hard link, is refused.
- **Only artifacts are checked.** A decision's or approval's `recorded_in` and a check's `report` are locators for
  people; `resume.py` never opens them. To have a decision record checked, list it as an evidence artifact and
  name it in the decision's evidence.
- **Memory is never evidence.** A memory artifact is a locator. It cannot be a check input, an approval subject or
  a decision's evidence. `resume.py` refuses an artifact that is the file passed with `--memory`, or a report or
  summary it wrote (recognized by its contract, written as the first key, at any size; a copy re-serialized with
  the contract elsewhere is recognized up to 1 MiB). It cannot tell where other files came from, so list a file
  from a memory store only as a memory pointer. A well-formed memory summary changes no result and no exit code; a malformed one is refused
  with exit 2.
- **Approvals bind exact definitions.** An approval names one definitions file, the digest approved and one
  intended use. Changing the file makes it stale; the baseline digest still names what was approved, and the
  report says the baseline is no longer intact.
- **Reusable memory stays out of the project.** Memory that serves many projects lives in its own store; the
  record keeps only a pointer to it.
- **Change nothing while resuming.** `resume.py` writes only the report and summary paths you give it. It writes
  them only after the record, the files and the paths have all been checked, writes both or neither, and refuses
  a path that is one of its inputs, under that name or another. It expects the project and output folders to
  hold still while it runs: it guards against mistakes, not against another process renaming files meanwhile.
  If a failed write cannot be undone, the error names the file that keeps the earlier content and any output
  still in place. It writes no bytecode.
- **Spell paths as they are on disk.** A name that matches only in another case or Unicode form reads as missing
  on every host, so a record behaves the same on a folder that ignores case and one that does not.
- **List each file by its own path.** A link anywhere on an artifact path is refused: where a link leads depends
  on the host, and a link can be changed while the record is read.
