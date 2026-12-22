# Showing one item in several classifications

Status: Decided  
Date: 2026-12-22  
Answers: [2026-12-22-ontology-classification-views-answers.md](2026-12-22-ontology-classification-views-answers.md)

## Context

People file the same thing in different ways. A finance team looks for invoice approval under a department, and an operations team under a process. Three mistakes follow. One view wins and the other is lost. The item is entered twice and becomes two things. Or it gets two parents in a hierarchy that allows one.

On 19 December the owner approved the agent's recommendations to compare several views, to keep every supported classification with its evidence, to keep competing definitions, and to judge readiness for each scope. The answers file quotes them.

## Decision

The design below is the agent's, made under a standing delegation from the owner for this work; the owner can reverse it.

- **`ontology-discovery/scripts/views.py` reads one record in which each thing has one entry.** Its places, meanings and uses point to that entry. The format has no field for saying that two items are the same, so a merge cannot be recorded here by accident.
- **A view has one criterion.** Each place in it gives the parent, the relation and quoted evidence, opened by the claim tracer's rules. A domain, a module or a release is a different kind of entry. It lists what it holds, and the tool refuses it as a view or a parent.
- **A strict view rejects a second parent.** Both parents stay in the report, and the tool picks neither. In a view that is not strict, several parents wait for the steward's review. The ontology skill's taxonomy check, which wants exactly one parent, is unchanged.
- **What is missing must be explained.** An item without a place in a view needs an omission with a reason and what brings it back. An exclusion on purpose is only shown. Scope that nobody covered is listed for review and blocks the uses it affects. A parent, such as a department, belongs to its own view and needs no omission; the report names the views it is not in.
- **Readiness is judged for each use, never for the whole.** A use is blocked by a place that does not stand, a place or definition that was not read or rests only on an interview, a term record that is open, unlinked or without a counterexample, a shared label, an unread definition of an item that shares the label or the term record, an exception that is open or settled on words that were not found, or uncovered scope. Other uses can go ahead. Ready to model is not permission to release.
- **Two meanings of one word are two items.** The term record links the glossary entry and the decision, and adds the workshop's counterexamples and exceptions. The definition stays with the item, and a decision record that repeats it is listed.
- **A later session is compared with the earlier report.** Every difference is listed, except an item, view, boundary, use or phrase that is only new. A phrase that stands for another item now is listed. The terms found in a document are not compared. A source in another version is a difference too, even when the quoted words are still there. A difference blocks each use that rests on it in either report, until a person has confirmed it and the next comparison starts from the newer report. The tool cannot check that a person did.
- **An overlap of phrases is shown, never settled.** "Secured loan agreement" holds "secured loan" and "loan agreement", and each may be an item of its own. With `extract.py`'s candidates, the report keeps every phrase with its item and its place in the text. Keeping only the longest match would lose the two inside. The overlap changes no place and no use, because words that overlap do not show how things are related. An older candidates report is refused when a line it quotes has been restricted since, also when only another source restricts the same words. `extract.py --replay` and `reconcile.py` follow the same rule.
- **A record that rests on restricted evidence is refused.** The other tools show such evidence as a count. Here an item's label and its place would tell what the evidence says, so the author leaves it out or records it for an audience that may read it.
- The rule for what a place is worth is a pure function, confirmed with CrossHair. A test also covers every combination of its facts.

## Consequences

- The tool checks that quoted words are in their source. A person judges whether they support the place, whether two items are truly different, and whether a decision record says what the term record claims.
- A department or a process step is an item too, so it needs a definition or a reason for having none. A use that relies on it waits until its definition was read.
- What a boundary holds is the author's word: it cites no evidence.
- A workshop or a decision over several sessions can use `grill-with-docs` and `wayfinder`. The record works the same when it is written by hand.

## Alternatives considered

- **One main hierarchy with tags.** It makes one team's view the real one and hides the evidence for the others.
- **Allow several parents everywhere.** The hierarchy could no longer be loaded by consumers that expect one parent, and a different relation could pass as a parent.
- **Write SKOS files directly.** Two schemes could hold the views, but not the evidence, the omissions, the open exceptions or the readiness of each use. Formal construction comes later, with the ontology skill.
- **One completeness score.** It would hide the one unresolved definition that changes an answer.
