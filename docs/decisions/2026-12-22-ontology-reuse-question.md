# Checking for an existing term before making a new one

Status: Decided  
Date: 2026-12-22  
Answers: [2026-12-22-ontology-reuse-question-answers.md](2026-12-22-ontology-reuse-question-answers.md)

## Context

Before a team adds a term, someone must check whether one already exists. Two mistakes are common. A term with the same label but another scope is taken for the same thing. A source nobody could open is reported as "nothing found".

On 19 December the owner answered the question whether discovery should check existing vocabularies before proposing new terms:

> Yest to all of your recommendations with comments below.

The recommendation the owner approved was the agent's:

> Yes. Compare definitions, scope, licensing and version. Recommend reuse, mapping or a new term with reasons. A label match is not enough.

## Decision

The design below is the agent's, made under a standing delegation from the owner for this work; the owner can reverse it.

- **`ontology-discovery/scripts/reuse.py` checks one question about one term.** The question file lists the term, each place searched and each existing term found. Every definition, licence, search result and research answer is a passage in a recorded source, opened at its lines by the claim tracer's rules, so the version comes from the source that was read.
- **A person compares meanings; the tool checks what the comparison rests on.** An exact match stands only when both definitions were read, the scopes are the same and the two are the same kind of thing. The report shows that two labels are the same, and gives it no weight.
- **A registry's listing is a lead.** It is never ground for a ruling until its publisher's own copy is read. Each search lists the documents saved from that place. A definition or licence counts only when a readable search outside a registry saved it; anything else, a copy of a registry's page included, is a lead.
- **Unread is blocked, not absent.** A source nobody could read, a search that was not run, or one whose result cannot be read rules out a gap. A person may still map to a term that was read; the report then lists what was not.
- **A shared label with another meaning needs a conflict record.** It links a local record of the open decision and the research it waits for. A ruling waits until that research is done.
- **The report offers the rulings, and the expert picks one.** It lists each possible ruling as a line, such as "R1 map 1" and a digest, with what that ruling still lacks. The expert answers in writing: that line, then their reasons. The answer is a source of its own, with the expert as its named speaker, and the authority roster must let them approve. The first line must be that line and nothing else, apart from spaces at its ends, so words about one thing cannot support another.
- **The digest covers all the evidence.** It is made from the question, everything the report shows and the content of each cited source. A new version, a changed search result, or a source that becomes readable changes the digest, and the expert must rule again.
- **Reuse needs a licence that was read** and that allows the use. The project's own terms are exempt, and the report asks a person to check that the wording is the project's own. (Amended on 26 December 2026, below.)
- **Restricted evidence leaves a number.** An alternative whose definition is restricted shows its number and nothing else, and no ruling can rest on it.
- The rule for what a proposed correspondence is worth is a pure function, confirmed with CrossHair. A test also covers every combination of its facts.

## Consequences

- The tool cannot tell whether a person's scope comparison is right. When two scopes are called the same but written differently, the report asks for a check.
- Any edit to the question or its evidence after a ruling, even a spelling fix, needs a new ruling. The record of the decision itself may change, because the ruling is written up there.
- The tool cannot tell whether the numbers a search found fit the words it returned, or who really wrote the ruling. The report shows the words, and a person checks both.
- An expert who rules in a meeting must confirm it in writing, because the line has a 64-character digest to copy.
- Two harmless uses of one word in different fields also need a short conflict record. So does an alternative whose evidence is withheld, whatever its label.
- One term per question. A definition in a workbook or a PDF cannot be verified by this tool: a text copy is checked against its original, which must be readable text too. Record it as `unread`, and have a person compare it.
- A recorded ruling mints nothing. The ontology skill's change and mapping steps still apply.

## Alternatives considered

- **Score how alike two terms are.** A score invites people to treat a high number as identity, and it cannot see scope.
- **Let the tool search registries.** It would need the network and would turn a listing into evidence.
- **Accept a ruling without its words.** Nobody could later tell a real ruling from an assumed one.
- **Find the ruling inside an interview transcript.** This was built first. A question could be read as an answer, a second ruling could be missed, and a short code tied the words to only part of the evidence.

Note, 2026-12-24: [Quoting a Word, PowerPoint, email or PDF file itself](2026-12-24-document-evidence.md) amends the point about PDF files. This tool now verifies a definition in a PDF, Word, PowerPoint, email or
WebVTT file. One in a workbook or a scan still cannot be verified.

## Amendment, 26 December 2026: where a term was found and who wrote it

This is the agent's account. A project that uses the skill reported that a term found only in its own documents was marked as the project's own, although another party may have written the wording. Mapping it then lacked nothing, and only a line for review asked for a check. The agent reproduced this with made-up terms and found that `import` had the same gap, and that an expert's ruling on either was recorded without a licence.

The owner has approved fixing reported problems. [The answers file](2026-12-22-ontology-dated-conclusions-answers.md#the-owner-26-december-2026-on-reported-problems) has the exact words. The details are the agent's:

- The place of a search no longer says who owns a term. The report's `own` field is gone and `ownership` replaces it. The report's contract is now `ontology-reuse-report/2`, so a program can tell the two apart. In a report of version 1, `own` and an empty `missing` list for `map` or `import` do not show a right.
- An alternative can cite `ownership` passages: words that say the project wrote the definition. The tool opens them like any other passage. An interview counts, because the owner may be the only one who knows. A registry's words do not count, and neither does any part of the definition. A copy of a registry's file does not count when the tool can see that it is one: the bytes are the same, or the record says what it was compiled from, over any number of steps. The same rule covers definitions and licences. An edited copy that is recorded as an original is not seen, so a person has to know where a source came from.
- Without that evidence or a licence that allows the use, `map` and `import` list the gap under `missing`, and a ruling on them is blocked. `reject` and `gap` never needed a licence and still do not.
- With the evidence, a person still checks that it shows what it is cited for. The tool cannot judge that.

This is stricter: a project that maps its own terms has to cite that evidence once for each term. A ruling recorded before this change has to be given again, because the report that it was made on has changed.
