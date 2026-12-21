# Putting a document's clause beside a workbook's cell

Status: Decided  
Date: 2026-12-21

## Context

[Finding candidates locally](2026-12-21-ontology-local-extraction.md) gives a clause with its place in a document, and [reading a workbook](2026-12-21-ontology-workbook-intake.md) gives a cell with its type, unit and reference. When the two speak of the same thing they can disagree. A reviewer needs to see both accounts whole, and neither tool shows them together.

## Decision

The design below is the agent's, made under a standing delegation from the owner for this work; the owner can reverse it.

- **`ontology-discovery/scripts/reconcile.py` joins only what a person joined.** A reviewed list names, for each pair, the candidate, the record's identifier and the column. The tool never guesses that two names mean one thing. An identifier matches exactly as written, so `123` is not `00123`. One that several rows share is `held`: every row is shown and none is chosen.
- **A person says what the clause states.** Reading "five thousand dollars" as 5000 is interpretation, and a list of rules for it would never be complete. The reviewer may write the value and its unit in the list. The report shows the clause's words, that reading and the cell together. Without a reading the pair is `not compared`, never an agreement.
- **Only like is compared with like.** Different types or units, or a cell that its format shows as a percentage or in thousands, are `not compared`, and the report says why. An empty, merged, unresolved or withheld cell is `no value`, never zero.
- **A protected column is denied by its letter,** before the record is looked up. The report shows neither the letter, the name, the value nor whether the record exists, and it leaves out the reviewer's reading, which may have been copied from the cell.
- **Nothing is taken on trust.** The tool replays the candidates, works out each clause's place again and reads the workbook again. The list names the versions it was reviewed against, and a change to the document, the workbook or the profile makes the tool refuse it.
- **Both accounts stay, and nothing is approved.** The report has no merged or preferred value. Every pair is `proposed`, also when the two agree.
- **An earlier report is pointed to, not copied.** Each pair says whether it is unchanged, changed or new, and where the earlier account is. Copying it could show a cell that has been protected since. The cost is that a reader opens the earlier report to see the first account, so that report must be kept.
- The rule for a pair's outcome is a pure function, confirmed with CrossHair. A test also covers every combination of its facts.

## Consequences

- The comparison is exact. A cell that stores 0.30000000000000004 conflicts with a reading of 0.3, and the reviewer sees both.
- A clause such as "at least 5,000" is compared by the value the reviewer gives. The clause's words, beside it, carry the condition.
- One document and one sheet per run.
