---
name: ontology-lifecycle
description: >-
  Watches what a released ontology rests on and handles an incident: finds a source, checked code, exception, checker or
  vocabulary that changed without notice, opens one case for it, stops the uses it reaches under rules approved in
  advance, names who has to act, and closes the case once every consumer holds the repair. Also checks whether a term or
  a release may be deprecated, lose support or be retired. Use when someone asks whether an upstream source changed, whether a use of the
  ontology may go on, or what is overdue; reports that a source or an answer looks wrong; wants to set up what is
  watched; or wants to dismiss a false alarm, close a case or open one again; or asks whether a term or an old release can be retired. Not for changing the ontology (ontology-change), checking a candidate's
  answers (ontology-validation) or finding terms in a new document (ontology-discovery).
---

# Ontology lifecycle

You find a change, contain it, hand it to the person who decides, and prove the repair before the case closes. `scripts/watch.py` does the looking and keeps the
ledger; its docstring holds the file format, the outcomes, the states of a use and the exit codes. **A quiet scan is not
proof**: only an item that was compared in time supports a use.

The script needs Python 3.11 or later on macOS, Linux or Windows, and the `ontology-change` skill beside this one. A `terms` item
also needs `ontology-discovery`. A `rollout` item needs `rdf-store` and `ontology-validation`, and
`--with rdflib --with pyoxigraph` in each command below. `retire.py` needs `ontology` and `ontology-validation`. If uv picks an older interpreter, set `UV_PYTHON` for this session.

## Handling an incident

0. **When you start without the coordinator, check the request first.** Run
   `uv run --no-project --python=">=3.11" python scripts/check_request.py request.toml --authority authority.toml --tools tools.toml`
   with the files from ontology-engineering's templates.
   A `NOTE` names a holder whose reach the roster does not state: ask the owner, record the answer there and run again.
   When a request has several targets and a grant names none, a `NOTE` says how to correct it: take the targets from the giver's recorded words,
   or write `targets = 'none'` when they meant work that uses no target, such as opening web pages.
   A `LIMIT` names a target that must stay out of an allowed action: nothing taken from it goes into that action.
   Done when it exits 0 without a `NOTE` and allows read, test and contain, or you have reported each STOP line and stopped.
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

## Closing a case after the repair

1. **Read what is missing.** Run a scan. The case shows a `to close` line for each thing that still has to be shown. A
   line with `--gone` names a use, or an item that looked at one, that left the watch file: ask its holder whether that
   copy ended, and pass `--gone` to `watch.py close` only after they say so. For a use without `served_by`, propose the items that look at what it really reads: its store, each copy, each printed
   form.
   Done when each `to close` line has a person who will provide it.
2. **Renew the pins.** The items' owner approves what each one has to hold now: the new source, the new release, the new
   text of a copy.
   Done when a scan finds the case's item and every item of `served_by` the same. A consumer that still differs has the
   old answer, so it needs the repair and not a new pin.
3. **Get each owner's acceptance.** Show the owner of each use what was found and the review digest. After their words, run
   `watch.py accept`. When the script says that an item is compared with what it was compared with before, find out
   whether that consumer was forgotten. Pass `--unchanged` only after its holder says that it needed no change. Each
   acceptance changes the digest, so run `watch.py status` before you show the case to the next owner.
   Done when no `to close` line speaks of an acceptance.
4. **Observe, then close.** Keep scanning for the agreed days. Then ask one of the people accountable for the item, show
   them the evidence of the repair, and run `watch.py close`.
   Done when the script says that the case is closed.
5. **Open it again when something contradicts it.** A scan does this on its own when a consumer is found wrong. For what a
   person saw, run `watch.py report --case <id>`.
   Done when `status` shows the case with a `reopened` line. Go back to *Stop what has to stop*.

A lesson about the method, such as a scan that ran too seldom, is a separate proposal to this skill. Keep names, texts
and evidence of the project out of it.

## Retiring a term or a release

*Deprecated* discourages new use, *unsupported* ends maintenance, *retired* ends active use. Each stage has its own
approval. **A quiet usage log is never the only ground**: it shows that nobody was seen.

1. **Write the plan.** Copy `templates/retirement.toml` into the project and fill it in with the owner's words: the
   grounds with evidence, the replacement or why there is none, the days, and what may be kept.
   Done when `retire.py digest retirement.toml --stage deprecated` prints a digest.
2. **Deprecate.** The new release marks the term and keeps every statement about it. `ontology-change` builds it.
3. **Settle what still names the term.** Run the check of step 5 for `retired`. It lists each statement in a newest
   release that names the term. Remove it in a new release, or show it to the approver. When they let it stay, write
   their words, the digest of the line and whether it passes a use on into `[[still_named]]`.
   Done when no `NO` line speaks of `still_named`.
4. **Tell everyone who runs the module or relies on the subject,** also who moved already, and add a `[[notice]]` for each one with the day.
5. **Ask before each stage.** Run
   `uv run --no-project --python=">=3.11" --with rdflib --with pyshacl python scripts/retire.py check retirement.toml --stage <stage> --approvals approvals.toml`.
   Each `NO` line names what is missing. For a consumer that still relies on the subject, show its owner the reasons in
   that line. They move away, or accept those reasons until a last day; then write the digest of the line into `covers`.
   Then show the approver the plan and what `retire.py digest` prints for the stage, and write down their
   approval.
   Done when the check exits 0 for the stage.
6. **Keep asking.** Add a `checker` item to the watch file that runs this check for `retired` and looks for
   `may be retired`. A consumer that comes back then opens a case.
   Done when a scan finds the item the same.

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

- **Only people decide.** Never sign for a role, write a receipt for its holder, choose a restriction, or move a pin so
  that a scan turns quiet.
- **Keep detection apart from repair.** Leave the ontology, the vocabulary and the ledger as they are; the script keeps
  its own ledger.
- **Commands in a watch file run on this computer.** Read them before the first scan of a file that you did not write.
- **Report a missing run as missing.** `unverified` and `blocked` are results to pass on, not to work around.
