# Showing an ontology with made-up records that can be taken away again

Status: Decided  
Date: 2026-12-23  
Answers: [2026-12-23-demo-switch-answers.md](2026-12-23-demo-switch-answers.md)

## Context

An ontology often exists before there are records to ask about. The owner wants to show colleagues how it will work, with made-up records that can be turned off, turned on again and removed. Until now the only way was to load such records beside the real ontology and to clean up afterwards. Two things could go wrong unseen: a made-up number is taken for a real one, for instance when the connection to the real source fails, and a made-up rule or record ends up in a release or in project memory.

## Decision

The design below is the agent's, made under a standing delegation from the owner for this work; the owner can reverse it.

- **The demonstration is a pack of its own.** It lists every file with its digest, the version of the ontology it was made for, and the answers it must give. It may hold records in its own namespace only, and no class, property, concept, shape or hierarchy.
- **The switch is one small file beside the session file.** On writes it and off deletes it. The ontology and the pack are only read, and their digests are printed. To remove a demonstration, a person deletes the pack's folder; the tool deletes nothing but its own switch.
- **A switch is no proof.** Before each made-up answer the tool reads the pack, the ontology and the query again and checks that they fit and give the expected answers. The answer comes from exactly what was checked.
- **A made-up answer has to be asked for.** The switch alone changes nothing: the question must ask for the demonstration too. So a restart gets the ontology alone.
- **A session has a demonstration or a live source, never both.** A source that fails, or answers something else than was asked, is reported as unavailable. Nothing made up is there to take its place.
- **No records is an answer of its own.** It says "No operational data connected. This is not the answer zero."
- **Every made-up answer carries the label "Synthetic demonstration" with the name of its pack,** its version and the scenario, on the screen and in an export.
- **A scan finds what was copied.** It looks for the namespace, the label, the scenario, the wording of made-up rules and the pack's own texts in a release, a ZIP, an export or a copy of a memory. A file it cannot read counts as not clean.
- **It belongs to ontology-validation,** whose answer contracts already say what the right answer is.

## Consequences

- An export that somebody already has cannot be switched off. It carries the label.
- The scan does not find a paraphrase, a number on its own or encoded text. The person who makes up a rule has to write its wording in the pack.
- The words "synthetic demonstration" alone are no trace. A project's memory may well say that demonstrations exist; the first trial on a real memory did.
- A picture is reported as unread, so a release with pictures needs a person's look at each of them.
- A live source is taken at its word. The tool checks only that an answer has the shape the question asks for: its variables, values that fit their type, and one row with a number for a count. It cannot tell whether somebody loaded a demonstration into it, or which version of the ontology it holds.
- The tool has no viewer of its own. The viewers in the other skills show the ontology without records.
- The scan runs with the ontology that the pack was made for. With a later version, a text that somebody copied from the pack into the ontology would count as the ontology's own.
- An ontology file with an IRI that is not written in full is refused, because its meaning changes with its place.
- Checking before every answer costs a second reading of the pack and the ontology. For a demonstration that is small enough.

## Alternatives considered

- **Install a copy of the pack in a folder of its own.** This was built first. Two sessions could then use each other's copy, a changed query went unnoticed, and removing the copy could delete a person's notes that lay beside it.
- **Mark made-up records inside the ontology.** Every reader of the ontology would have to know the mark, and one that does not gives a made-up answer.
- **Fall back to the demonstration when the source fails.** The reader would see an answer when the truth is that there is none.
- **Delete the pack when it is switched off.** The next demonstration would then be another one, with nothing to compare it with.
