# Retiring a term or a release without losing its history

Status: Decided  
Date: 2026-12-23  
Answers: [2026-12-23-retirement-answers.md](2026-12-23-retirement-answers.md)

## Context

The `ontology` skill says how to deprecate a term. Nothing said when support may end, when a term or a release may leave active use, or who still relied on it. A usage log that had been quiet for a year looked like permission.

The owner had approved three separate stages, with a replacement or the reason why there is none, notice, migration or an accepted risk, dependency checks and a test that the history can be read. The answers file quotes this.

## Decision

The design below is the agent's, made under a standing delegation from the owner for this work; the owner can reverse it.

- **One read-only script, `retire.py`, answers one question.** May this stage be in force today, and what is missing? It keeps no state, so the question can be asked again on every scan after the retirement.
- **A quiet log is never the only ground.** It may stand beside another one.
- **An identifier keeps its meaning for good.** Every later release has to keep every statement that the old release made about the term, mark it as deprecated and name the same successor.
- **Whoever may still use it comes from the consumer register, not from a log.** A user is gone when its record, attested after the notice, no longer names the term. Otherwise its owner has to accept the risk, until a stated day. A register that nobody calls complete stops the retirement.
- **The packages count too.** The newest release of each module, and every release that an active consumer runs, may not use the term. A release that a consumer runs and nobody can look at stops the retirement too. The owner of a consumer can accept the risk of what that consumer runs, and not of a newest release.
- **History has to answer.** Agreed questions run on the old release, and for each term one of them has to fail when the term is taken out.
- **Each stage has its own approval, given for exactly what the stage rests on,** the evidence files included. Notices and accepted risks come later than the deprecation, so they leave its approval as it is. A changed ground makes every approval stale.

## Consequences

- A consumer that comes back, or a risk that was accepted until yesterday, makes the check fail. As a `checker` item of the watch file it then opens a case, and the use that it guards is unknown.
- The script cannot find a consumer that nobody registered. It relies on the person who states that the register is complete.
- Retention is recorded with who allowed it. The script deletes nothing and does not check the rule.

## Alternatives considered

- **Read usage logs and retire after a quiet period.** The owner ruled this out: silence does not show that nobody relies on it.
- **Keep the stage as a flag in a file.** It could say "retired" while a consumer had come back.
- **Delete the term from the next release.** Old records would point at nothing.
