# Recorded answers, 2026-12-21: reading a typed workbook as evidence

The agent asked this question in the working session. The owner's words are exact. Times are US Central.

## The agent, 21 December 2026, 14:24

The question and its three options, as the agent put them. One internal label in the question is replaced with its meaning in square brackets; nothing else is changed.

```text
[The workbook work] must read .xlsx workbooks and keep leading zeros, empty cells, cell references and value types. Python's standard library can't read .xlsx, and [the local language processing rules bar] new installations without your approval. How should the tool read workbooks?

- Pinned openpyxl (Recommended): Fetch a pinned openpyxl through uv on the command line, as with spaCy. It is the standard upstream .xlsx reader: pure Python and MIT licensed. A copy is already in uv's cache from earlier work. Without it, the tool reports that it skipped the workbook and gives the manual route.
- Own reader, standard library: Write a small .xlsx reader with zipfile and xml. It needs no new package, but it's new code that must handle shared strings, dates and number formats. Review would likely find more edge cases.
- CSV export only: Read only a CSV export. No new package, but CSV loses the cell types and formats the ticket asks to keep, so a person must declare the types for each column.
```

## The owner, 21 December 2026, 14:31

The owner chose the first option:

> Pinned openpyxl (Recommended)
