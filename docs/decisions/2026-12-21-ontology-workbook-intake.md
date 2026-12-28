# Reading a workbook as typed ontology evidence

Status: Decided  
Date: 2026-12-21  
Answers: [2026-12-21-ontology-workbook-intake-answers.md](2026-12-21-ontology-workbook-intake-answers.md)

## Context

[Tracing a proposed ontology claim to its evidence](2026-12-21-ontology-claim-trace.md) and [finding candidates locally](2026-12-21-ontology-local-extraction.md) read text files. Much of what a business records is in workbooks, and a text copy of a sheet loses what makes a cell evidence: its type, its unit, its leading zeros, its reference, and whether it was empty. Python's standard library cannot read .xlsx files.

## Decision

On 21 December 2026 at 14:24 US Central the agent asked how the tool should read workbooks, with three options (saved in full in the [recorded answers](2026-12-21-ontology-workbook-intake-answers.md)). The owner chose at 14:31:

> Pinned openpyxl (Recommended)

The pin is openpyxl 3.1.5 with its one dependency, et-xmlfile 2.0.0, the releases current on that date (both MIT licence). uv fetches them on the command line, as it does spaCy and CrossHair; nothing is installed into a project.

The design below is the agent's, made under a standing delegation from the owner for this work; the owner can reverse it.

- **A workbook is a kind of source.** The sources record gains `kind = 'workbook'`, with `protected_columns` in place of a document's `restricted_lines`. Records written before stay valid.
- **`ontology-discovery/scripts/workbook.py` reads one sheet** through a profile a person reviewed: the sheet, the header row, the key column, and each column's name, expected type and unit. Columns the profile leaves out are counted, not shown.
- **Values are kept as stored.** Each keeps its cell reference, type, number format and unit. A type the profile did not expect is listed, not converted. A number whose format shows leading zeros keeps its stored value, and the report says the zeros are only in the display. An empty cell is empty, a cell under a merged cell is `merged`, and a formula with no saved result is `unresolved`; none of them becomes zero. A date kept as a serial number before 1 March 1900 is `unresolved` too, because Excel counts a 29 February 1900 that never was.
- **The key cell's text is the record's identifier,** so reading the same rows again gives the same identifiers. Rows that share one are held, not merged. A row without one is listed, not given one. Every other record is `proposed`, and the tool approves nothing.
- **A protected column is denied by construction.** Its values, its header and the name the profile gives it never reach the report, the console or an error. The report gives only the count.
- **No formula is shown beside a protected column.** A formula can carry a protected value into any cell: directly (`=E2`), through other cells, by a named range, or across an array whose other cells look like plain numbers. Working out which formulas do so would be a list that is never complete. So when a workbook has a protected column, every formula and every cell a formula fills is withheld, and the reader asks the owner for the value. The cost is that harmless formulas are withheld too. A file that gives one cell twice is refused. So is a sheet with a pivot table beside a protected column, because a pivot table copies values without a formula. Which cells a formula fills is taken from the file: if a damaged file misstates it, the results look like typed values.
- **openpyxl opens the file, and the tool reads the stored cells itself.** The first design took each value from openpyxl's finished sheet. Independent review found that openpyxl arranges the cells for editing, and that this changed evidence or showed protected values: it moves a hyperlink into an empty cell, drops a formula that a merged cell covers, reads index -1 as the last entry of a table, renames sheets, and rounds early dates. Correcting each case would be a list that is never complete. So openpyxl finds the sheets and parts, supplies the built-in number formats and translates shared formulas. The tool decodes the cells, strings, number formats and merged ranges by strict rules. A value that breaks a rule is `unresolved`, a structure it does not know refuses the file, and the cells of a protected column are skipped when the sheet is read. This is close to the second option the owner was offered, an own reader, but it keeps the approved package for the parts where it is reliable.
- **openpyxl's own messages are never shown,** because its warnings and errors can quote the file.
- **A workbook with protected columns must be the version its record names,** in every tool. Otherwise a copy of it could be recorded without the protection, and a stale digest would hide that the two are the same.
- **The check for other sources' restricted material is best effort,** as the owner decided for the other two tools: a cell that repeats it is withheld, and the report asks a person with access to check. A protected value that a person, a macro or a query put in an unprotected column as a plain value is shown; protecting every column that holds it is the owner's part.
- **`trace_claim.py` and `extract.py` do not read cells.** They stay independent of openpyxl. When the record holds a restricted workbook or protected columns, their reports ask a person with access to check that nothing repeats them.
- **openpyxl is optional.** Without it the tool writes a report saying the workbook was not read, with the manual route.
- The rule for what becomes of a cell is a pure function, confirmed with CrossHair and enumerated over all 64 combinations of its facts.

## Amendment, 27 December 2026: comments on cells

This is the agent's account. A project that uses the skill had a publisher's template in the .xlsm format. The comment on each heading gave the column's technical name, and the tool could not read it. The tool's text also named only .xlsx, and nothing said whether a claim can rest on a cell.

The owner has approved fixing reported problems: "please you have my approval to always fix issues reported." [The answers file](2026-12-22-ontology-dated-conclusions-answers.md#the-owner-26-december-2026-on-reported-problems) has the exact words. The details are the agent's:

- A column of the profile can set `comments = true`. The report then gives the comment beside its cell, the header included. The report says whether the sheet has comments, or that it cannot be told.
- A comment on a protected column is not decoded. One that repeats restricted material, or whose cell is withheld, is withheld.
- A comment on a row that is not recorded is listed by its cell and not shown. The author that the file names is not shown. The text itself can still hold a name.
- A threaded comment is read from the plain copy that the file keeps for older programs, and a person is asked to compare it with the thread. A thread without that copy, or with an empty one, is unresolved.
- The review of this change found older faults in what comments share with cells, corrected here. They change what a profile without the option gives in a few unusual files. openpyxl drops every link of a sheet when it cannot read one, which could hide a pivot table beside a protected column, and a part name in another case hid all its links. The tool now reads the links itself, whatever the case of the name. An escaped character is now decoded inside one run of formatted text, never across two. A cell whose stored text or number holds markup the tool does not know is now unresolved, where it was read in part, and words or unknown markup beside the stored value refuse the file.
- .xlsm files are read like .xlsx files. No macro runs.
- `trace_claim.py` still cites lines only. The skill now says that no claim can rest on a cell, and where to state what only a cell says.

## Consequences

- CI fetches openpyxl 3.1.5 and et-xmlfile 2.0.0 for the workbook tests. The tests that need them fail rather than skip when `REQUIRE_OPENPYXL=1`.
- `workbook.py` uses `ExcelReader`, which openpyxl does not document for this use. A new pin must check it.
- Comparing a document's clause with a cell, joined by identifiers a person reviewed, is settled in [putting a document's clause beside a workbook's cell](2026-12-21-ontology-reconciliation.md).
