# Checking for an existing term before making a new one

Status: Decided  
Date: 2026-12-22

## Context

Before a team adds a term, someone must check whether one already exists. Two mistakes are common. A term with the same label but another scope is taken for the same thing. A source nobody could open is reported as "nothing found".

The owner decided earlier that discovery compares definitions, scope, licensing and version, and recommends reuse, mapping or a new term with reasons:

> Yes. Compare definitions, scope, licensing and version. Recommend reuse, mapping or a new term with reasons. A label match is not enough.

## Decision

The design below is the agent's, made under a standing delegation from the owner for this work; the owner can reverse it.

- **`ontology-discovery/scripts/reuse.py` checks one question about one term.** The question file lists the term, each place searched and each existing term found. Every definition and licence is a passage in a recorded source, opened at its lines by the claim tracer's rules, so the version comes from the source that was read.
- **A person compares meanings; the tool checks what the comparison rests on.** An exact match stands only when both definitions were read, the scopes are the same and the two are the same kind of thing. The report shows that two labels are the same, and gives it no weight.
- **A registry's listing is a lead.** It is never ground for a ruling until its publisher's own copy is read.
- **Unread is blocked, not absent.** A source nobody could read, a search that was not run, or one with no saved record of what it returned blocks a gap, and it blocks the decision while nobody has ruled. A person may still map to a term that was read; the report then lists what was not.
- **A shared label with another meaning needs a conflict record.** It links a local record of the open decision and the research it waits for. A ruling waits until that research is done.
- **Only an authorized expert's ruling settles the question.** The authority roster must let the person approve. Who ruled and when come from a recorded transcript that names its speaker, and the words must give the ruling in a fixed form, such as "R1 map 1 3f2a9c1b", so that words about one thing cannot support another. The last part is a code from the report they were shown, the start of the question's digest. A change to the question, an alternative, a cited source's version, or a saved search or research record means that they must rule again.
- **Reuse needs a licence that was read** and that allows the use. The project's own terms are exempt, and the report asks a person to check that the wording is the project's own.
- **Restricted evidence leaves a number.** An alternative whose definition is restricted shows its number and nothing else, and no ruling can rest on it.
- The rule for what a proposed correspondence is worth is a pure function, confirmed with CrossHair. A test also covers every combination of its facts.

## Consequences

- The tool cannot tell whether a person's scope comparison is right. When two scopes are called the same but written differently, the report asks for a check.
- Any edit to the question or its research after a ruling, even a spelling fix, needs a new ruling. The record of the decision itself may change, because the ruling is written up there.
- The tool finds the ruling's fixed form in the quoted words. It does not read the sentence around them, so a person checks that nothing there takes the ruling back.
- Two harmless uses of one word in different fields also need a short conflict record.
- One term per question. A definition in a workbook or a PDF needs a text copy before it can be cited.
- A recorded ruling mints nothing. The ontology skill's change and mapping steps still apply.

## Alternatives considered

- **Score how alike two terms are.** A score invites people to treat a high number as identity, and it cannot see scope.
- **Let the tool search registries.** It would need the network and would turn a listing into evidence.
- **Accept a ruling without its words.** Nobody could later tell a real ruling from an assumed one.
