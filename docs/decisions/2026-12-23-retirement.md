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
- **An identifier keeps its meaning for good.** Every release after the old one has to keep every statement that the old one made about the term, and may add only the marks of the deprecation and notes. Values are compared as they are written. An axiom that holds both ways, such as an equivalence, belongs to both terms. What a reasoner concludes from other terms is not compared: that would freeze every term that a retired one is linked to. The successor has to be in a newest release, and no newest release may deprecate it. A release candidate counts for neither the old release, nor the present one, nor the successor. From the present release on, each has to mark it as deprecated and name the same successor.
- **Whoever may still use it comes from the consumer register, not from a log.** Everyone who runs the module or relies on the subject is told, unless they had left when support ended. Whoever was told stays in the check. A consumer no longer stands in the way when its record was attested after the notice and neither its terms, nor its questions, nor what it runs rest on the subject. Otherwise its owner has to accept exactly those reasons for exactly this subject, until a stated day. When the reasons change, the acceptance ends. A register that nobody calls complete stops the retirement.
- **The packages count too, with everything that they lead to.** Neither the newest release of a module nor a package that its manifest leads to may name the term, unless the ontology owner let that stay. The same holds for what a consumer runs, where the owner can accept the risk. Every RDF file of a package counts, and a shape is read with the packages that are loaded beside it, because its prefixes can come from them. A package, a query or a question that nobody can look at stops the end of support already, and nobody can accept that.
- **Every statement that names the term is a use until the ontology owner says otherwise.** Only marks, pointers and the term's own description are left out. The check lists each other one with a digest of what its package says there. The owner may let it stay, and says whether it passes a use on: whoever uses a property that is defined by the term uses the term. The owner's word holds for one thing and exactly that content, in whatever release.
- **History has to answer.** Agreed questions run on the old release with the packages that it selects, and for each term one of them has to fail when the term is taken out. Naming the term is not enough.
- **Each stage has its own approval, given for exactly what the stage rests on,** the evidence files included. Notices and accepted risks come later than the deprecation, so they leave its approval as it is. A changed ground makes every approval stale.

## Consequences

- A consumer that comes back, or a risk that was accepted until yesterday, makes the check fail. As a `checker` item of the watch file it then opens a case, and the use that it guards is unknown.
- The script cannot find a consumer that nobody registered. It relies on the person who states that the register is complete.
- A retired consumer keeps its record and needs no new attestation. If it comes back unrecorded, the statement that the register is complete is wrong.
- Retention is recorded with who allowed it. The script deletes nothing and does not check the rule.

## Alternatives considered

- **Read usage logs and retire after a quiet period.** The owner ruled this out: silence does not show that nobody relies on it.
- **Keep the stage as a flag in a file.** It could say "retired" while a consumer had come back.
- **Let the script decide which statements are harmless.** Four designs did this, with a longer list of exceptions each time: deprecated terms, axioms of OWL, shapes that are switched off. Each review found a harmful statement that passed as harmless, such as a record that calls itself an `owl:Thing`. What a statement does depends on its meaning, so a person decides.
- **Delete the term from the next release.** Old records would point at nothing.
