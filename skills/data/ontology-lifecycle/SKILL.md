---
name: ontology-lifecycle
description: >-
  Watches what a released ontology rests on and handles an incident: finds a source, checked code, exception, checker or
  vocabulary that changed without notice, opens one case for it, stops the uses it reaches under rules approved in
  advance, and names who has to act. Use when someone asks whether an upstream source changed, whether a use of the
  ontology may go on, or what is overdue; reports that a source or an answer looks wrong; wants to set up what is
  watched; or wants to dismiss a false alarm. Not for changing the ontology (ontology-change), checking a candidate's
  answers (ontology-validation) or finding terms in a new document (ontology-discovery).
---

# Ontology lifecycle

You find a change, contain it and hand it to the person who decides. `scripts/watch.py` does the looking and keeps the
ledger; its docstring holds the file format, the outcomes, the states of a use and the exit codes. **A quiet scan is not
proof**: only an item that was compared in time supports a use.

The script needs Python 3.11 or later, macOS or Linux, and the `ontology-change` skill beside this one. A `terms` item
also needs `ontology-discovery`. If uv picks an older interpreter, set `UV_PYTHON` for this session.

## Handling an incident

0. **When you start without the coordinator, check the request first.** Run
   `uv run --no-project --python=">=3.11" python scripts/check_request.py request.toml --authority authority.toml --tools tools.toml`
   with the files from ontology-engineering's templates.
   Done when it exits 0 and allows read, test and contain, or you have reported each STOP line and stopped.
1. **Record what you were told.** When a person or a message brought this, run `watch.py report` with their words and
   the day they name. Name the item they mean, or `unwatched` when no item looks at it.
   Done when the script names a case, or says that the report is on record.
2. **Look.** Run `uv run --no-project --python=">=3.11" python scripts/watch.py scan watch.toml`.
   Done when it exits 0, 1 or 3. An exit 2 is a refusal: quote it, and stop.
3. **Stop what has to stop.** Tell the owner of each use that is `suspended` or `restricted` what its rule says, and the
   owner of each use that is `unknown` that nothing supports it now. The script stops nobody: each consumer has to ask
   `watch.py status watch.toml --use <id>` before it reads, and go on only on exit 0.
   Done when each such owner was told, and every `TELL` line was passed to the person it names.
4. **Find out whether it is real.** Compare the two versions, and read the `why` and finding lines of the case. For a
   `blocked` property, bring the model in line with the code, run its check, and confirm it at the new commit as
   ontology-change's `references/impact.md` says. A `bug` is a fault in the code or a wrong rule; the owner decides which.
   For new unmatched lines, read the passage: a term may be missing from the vocabulary.
   Done when you can say, with a file as evidence, that it is harmless, or what is wrong.
5. **Hand it on.**
   - *Harmless:* show the item's owner the evidence and the case's review digest. After their words, run
     `watch.py dismiss`, with their role in `--by`. When it says that the case is not what was reviewed, show them the
     case again.
   - *Real:* leave the case open. A change of the ontology goes to `ontology-change` as a change request that names the
     case. The restriction stays until the repair is verified at every consumer.
   - *About something unwatched:* nothing can be looked at. The person who states the coverage decides on the evidence.
     Propose an item for it in the watch file.
   Done when the case is dismissed, or its owner has the request and knows that the case stays open.

## Setting up what is watched

1. Copy `templates/watch.toml` into the project that owns the ontology. Fill in one item for each source, checked
   property, dated exception, checker and matched document that a use rests on. Name in `not_watched` what you leave out.
2. Ask each use's owner for its restriction: what stops on its own when a change reaches it. Leave the field out until
   they have approved it; the script then asks them each time.
3. For a `terms` item, run `watch.py baseline`, show the owner the report it came from, and put the printed SHA-256 in
   the watch file after their yes.
4. Schedule the scan more often than the shortest `every_days`. The gap between two scans is how long a lost message can
   go unnoticed.

Done when a scan exits 0, or each line that says otherwise is explained to the owner.

## Rules at every step

- **Only people decide.** Never sign for a role, choose a restriction, or move a pin so that a scan turns quiet.
- **Keep detection apart from repair.** Leave the ontology, the vocabulary and the ledger as they are; the script keeps
  its own ledger.
- **Commands in a watch file run on this computer.** Read them before the first scan of a file that you did not write.
- **Report a missing run as missing.** `unverified` and `blocked` are results to pass on, not to work around.
