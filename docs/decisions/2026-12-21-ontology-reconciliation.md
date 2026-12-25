# Putting a document's clause beside a workbook's cell

Status: Decided  
Date: 2026-12-21

## Context

[Finding candidates locally](2026-12-21-ontology-local-extraction.md) gives a clause with its place in a document, and [reading a workbook](2026-12-21-ontology-workbook-intake.md) gives a cell with its type, unit and reference. When the two speak of the same thing they can disagree. A reviewer needs to see both accounts whole, and neither tool shows them together.

## Decision

The design below is the agent's, made under a standing delegation from the owner for this work; the owner can reverse it.

- **`ontology-discovery/scripts/reconcile.py` joins only what a person joined.** A reviewed list gives each pair a number and says which candidate it joins to which cell: the candidate, the record's identifier and the column. The tool never guesses that two names mean one thing. An identifier matches exactly as written, so `123` is not `00123`. One that several rows share is `held`: every row is shown and none is chosen. So is one that a single row has while another row's identifier cannot be read or shown, because that row may have it too.
- **A person says what the clause states.** Reading "five thousand dollars" as 5000 is interpretation, and a list of rules for it would never be complete. The reviewer may write the value, its type and its unit in the list. The value is written as text and decoded by the rules used for a cell, so that the list's own format cannot change it. One that a spreadsheet could not store as written is refused. The report shows the clause's words, that reading and the cell together. Without a reading the pair is `not compared`, never an agreement.
- **Only like is compared with like.** Different types or units are `not compared`, and the report says why. So is a number, date or time that its format shows as a percentage or in thousands, or that a conditional format in the sheet may show another way, and a time finer than a millisecond. An empty, merged, unresolved or withheld cell is `no value`, never zero.
- **A protected column is denied by its letter,** before the record is looked up. The report shows neither the letter, the name, the value nor whether the record exists.
- **What the list says is shown only when a cell of its own is.** The record or the reading may have been copied from a column that has been protected since.
- **Nothing is taken on trust.** The tool replays the candidates, refuses them when a line has been restricted since, here or in another source with the same words, works out each clause's place again and reads the workbook again. The list names the extraction report, the workbook and the profile it was reviewed against, and the columns protected then. A change to any of them makes the tool refuse the list until a person reviews it again.
- **Both accounts stay, and nothing is approved.** The report has no merged or preferred value. Every pair is `proposed`, also when the two agree.
- **An earlier report is pointed to, not copied.** Each pair says whether it is unchanged, changed or new, by the number the list gives it, so a change of clause, column or protection does not lose it. A number is used because a name chosen by a person could repeat a column's name or value after it is protected. Copying it could show a cell that has been protected since. The cost is that a reader opens the earlier report to see the first account, so that report must be kept.
- The rule for a pair's outcome is a pure function, confirmed with CrossHair. A test also covers every combination of its facts.

## Consequences

- Two numbers are the same when a spreadsheet stores them alike, about 16 digits. A cell that stores 0.30000000000000004 conflicts with a reading of 0.3, and the reviewer sees both.
- One row whose identifier cannot be read or shown, such as one a formula works out, holds every pair in that sheet that finds a record, until its owner settles the row.
- A clause such as "at least 5,000" is compared by the value the reviewer gives. The clause's words, beside it, carry the condition.
- An earlier report's digest covers the file's bytes, so it shows any damage or edit. It does not prove who wrote the report.
- One document and one sheet per run.
