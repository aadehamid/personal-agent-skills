# Moving a consumer to a new release and back

Status: Decided  
Date: 2026-12-23  
Answers: [2026-12-23-consumer-rollout-answers.md](2026-12-23-consumer-rollout-answers.md)

## Context

`deliver.py` of the `rdf-store` skill loads a release beside the one in use and switches to it when its answers are right. In a trial on Apache Jena Fuseki this was not enough for the consumer behind the store:

- A release that somebody changed after its approval was loaded, and the store said "current".
- After the switch, a tablet that had been offline still held the old release. After the way back it held the new one. The store said "current" both times.

The owner had approved that old and new answers are compared, that recovery is rehearsed, that stop conditions are set, that deployed versions are verified, that the time a change took effect is kept apart from the time it was recorded, and that an action nobody can undo is repaired separately from the software. The answers file quotes them.

## Decision

The design below is the agent's, made under a standing delegation from the owner for this work; the owner can reverse it.

- **One script on top of `deliver.py` moves one consumer.** `rollout.py` has four commands: `plan`, `move`, `back` and `status`. It loads nothing itself and restates no check of the store.
- **An approval binds one digest over everything it rests on:** the rollout file, both releases, the terms, the answer contracts and queries, the slots, every copy's files, the assessment and the rehearsal. `move` reads the files once, compares them with the approval, and loads what it read.
- **The way back needs no new approval, only the old side unchanged.** Asking again would cost time when it matters most.
- **The consumer's gate is `status`, and it looks at things, not at version numbers.** The store has to give the approved answers to the approved questions, whatever its own record says, and each copy has to be the approved file byte for byte. A copy that is old, foreign or unreadable stops the consumer and prevents the verdict "restored".
- **`status` looks twice.** Reading a store and several copies takes time. It reads what was done, and what was repaired, between the two looks. What was the same in both looks was so at that moment, and anything else counts as unknown.
- **The journal has a fixed place beside the rollout file, and that file may not change after the move.** Otherwise an edit could point `status` at an empty list of consequences.
- **The script writes to no copy.** It names who has to refresh it.
- **A live move needs a rehearsal of the same two releases that went there and came back,** on a record of its own.
- **A consequence is settled only by evidence.** The dated ledger gives the answer as known then and the answer now. If they agree, the action stands. If they differ, its owner's repair has to be on record. Someone states that the list is complete, as of the last step.
- **Safety and recovery are separate claims.** The model shows that the consumer never uses a mixed or unapproved release, whoever fails to act. It shows that the old release comes back in the end only if the operator repeats an interrupted step, each holder puts their copy back and each owner repairs.

## Consequences

- A consumer has to ask `status` before it reads. Nothing else stops it.
- A copy that nobody listed is not seen. That includes a page kept by somebody's browser.
- A rollout that was taken back is over. A second attempt needs a new plan and a new approval.
- It moves consumers of a triple store. A Neo4j copy is still checked by the `ontology-to-lpg` skill.

## Alternatives considered

- **Extend `deliver.py`.** It knows one store. Approvals, copies and payments are not its subject, and other callers do not need them.
- **Trust the version that a copy names.** A half-loaded store and an edited file both name the right version.
- **Let the script refresh the copies.** It would need access to devices and viewers that other people hold, and an offline device would still be old.
- **Call the rollback complete when the software is back.** An invoice that was held under the old limit stays held.
