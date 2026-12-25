# Quoting a Word, PowerPoint, email or PDF file itself

Status: Decided  
Date: 2026-12-24  
Answers: [2026-12-24-document-evidence-answers.md](2026-12-24-document-evidence-answers.md)

## Context

[Tracing a proposed claim to its evidence](2026-12-21-ontology-claim-trace.md) reads text files. Most policies are Word or PDF files. Until now such a file needed a text copy, and a claim that cited the copy stayed unresolved, because no program could compare the copy with its original.

## Decision

The owner asked on 23 December 2026 for tests with made-up documents:

> Can we create a synthetic document of these various formats, especially the formats that we have in enterprise context engineering, ECE, Rebo? We can also potentially create a synthetic scanned copy of a document as well so that we can test how well this is gonna do.

The same day the owner set one condition for every tool:

> by the way whatever tools we pick must run on Windows.

For libraries, the owner had said on 22 December:

> It is okay if you need to insall any library to accomplish the task. you have my approval

The design below is the agent's, made under a standing delegation from the owner for this work; the owner can reverse it.

- **A claim quotes the original file, and no copy stands between them.** The first design wrote a text copy and recorded it as a second source. Two files can differ, so that design needed a rule for when they do. Now the record of the original names its format, and `documents.py` reads the file again at each check.
- **The record keeps a digest of the reading.** It covers every line, the place of each and what was left out. If another version of the reader or of pypdf gives other lines, the digest differs. The quote is then unresolved, and an old line number never points at new words.
- **Each line has a place that a person can find:** a paragraph, a table cell, a slide, a header field, a page or a time.
- **What a reader does not see at once is counted, not shown.** This holds for comments, speaker notes, hidden words, hidden slides, words that a tracked change deleted, and text that a PDF does not draw. The people who wrote them may not have meant them for this audience. The record includes them only when the source's owner permits it.
- **What is left out of a restricted source stays protected.** The tool still reads the words of a comment, a hidden slide or an attachment there, for one use: a claim or a quote that repeats them is withheld. It cannot compare what it cannot read, such as a picture or an attached Word file, so the packet then asks a person with access to look. A part of one word is not compared either, because a hidden "no" would block every claim with that word.
- **What is not text is counted too:** pictures, charts, formulas, attachments, form fields and pages without text. The review packet names them, so nobody takes the quote for the whole file.
- **A gap within the text is told apart from a part beside it.** A formula inside a sentence is a gap, and a picture is not. While the original has a gap, no copy of it counts as checked.
- **A machine's reading of a scan stays unresolved.** It can invent a word that looks right. It is recorded as a compiled copy, and a person compares it with the page.
- **Python's own library reads Word, PowerPoint, email and WebVTT files.** They are XML or plain text, and the format says which words are hidden or deleted. Common readers drop that difference.
- **pypdf 7.4.2 reads PDF files.** On twelve made-up policies it and pypdfium2 5.16.0 both missed no word. pypdf is written in Python only, so it runs wherever Python does. Its licence is BSD-3-Clause. It is optional: without it only PDF files stay unread.

## Consequences

- This amends four earlier decisions. [Tracing a claim](2026-12-21-ontology-claim-trace.md) and [finding candidates locally](2026-12-21-ontology-local-extraction.md) read more than text files. [Checking for an existing term](2026-12-22-ontology-reuse-question.md) can verify a definition in a PDF. [Finding qualifiers](2026-12-22-ontology-claim-qualifiers.md) needs pypdf when the source is a PDF.
- Records written before stay valid, and text files and workbooks give the same results as before.
- An earlier version of the tools refuses a record with the new fields. It never misreads such a file.
- When a new version of pypdf changes the lines, every PDF source has to be recorded again and its line numbers checked.
- Numbers that Word gives to headings and list items are not in the file's text. A quote that includes one is a mismatch.
- A Word file does not say how many pages it has. A header for later pages is read also when there is only one page, and its place says which pages it is for.
- The tool cannot see that words are covered by a shape, off the page or in the colour of the page.
- The files in the tests are tidy and made by programs. A PDF with columns, or one from an old scanner, can give lines in an odd order. Each company has to try the tool on its own files first.
