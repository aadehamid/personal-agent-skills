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
- **No formula is shown beside a protected column.** A formula can carry a protected value into any cell: directly (`=E2`), through other cells, by a named range, or across an array whose other cells look like plain numbers. Working out which formulas do so would be a list that is never complete. So when a workbook has a protected column, every formula and every cell a formula fills is withheld, and the reader asks the owner for the value. The cost is that harmless formulas are withheld too. Formulas are looked for in the cells as the file gives them, before openpyxl arranges them, because it drops a formula that a merged cell covers while keeping the results the formula saved elsewhere. A file that gives one cell twice is refused. So is a sheet with a pivot table beside a protected column, because a pivot table copies values without a formula. Which cells a formula fills is taken from the file: if a damaged file misstates it, the results look like typed values.
- **openpyxl's own messages are never shown,** because its warnings quote cell values, protected ones included.
- **The check for other sources' restricted material is best effort,** as the owner decided for the other two tools: a cell that repeats it is withheld, and the report asks a person with access to check. A protected value that a person, a macro or a query put in an unprotected column as a plain value is shown; protecting every column that holds it is the owner's part.
- **The other two tools do not read cells.** They stay independent of openpyxl. When the record holds a restricted workbook or protected columns, their reports ask a person with access to check that nothing repeats them.
- **openpyxl is optional.** Without it the tool writes a report saying the workbook was not read, with the manual route.
- The rule for what becomes of a cell is a pure function, confirmed with CrossHair and enumerated over all 64 combinations of its facts.

## Consequences

- CI fetches openpyxl 3.1.5 and et-xmlfile 2.0.0 for the workbook tests. The tests that need them fail rather than skip when `REQUIRE_OPENPYXL=1`.
- `workbook.py` relies on two private parts of openpyxl, `WorkSheetParser` and `Worksheet._pivots`. A new pin must check both.
- Comparing a document's claim with a cell, and joining the two through reviewed identifiers, is separate work.
