---
name: ontology-discovery
description: >-
  Ontology discovery from documents (text, Word, PowerPoint, email, PDF) and interviews: record each source with
  its permission and version, then trace a proposed claim, its exception and any contrary evidence to the exact
  passages they cite and withhold restricted evidence. Use when new ontology work starts from a document or an
  expert interview; when someone asks what a source says about a term or rule; when terms, claims and exceptions
  should be found by rule, or measured against a key; when a rule's conditions, exceptions, amounts or dates
  must not get lost; when someone asks which approved vocabulary terms a document uses; when a workbook's cells
  are evidence, or may disagree with a document; when a new term must be compared with existing ones; when one
  item belongs in several classifications, or one word has several meanings; or when a claim's evidence needs a
  check before review. Not for formal modeling, validation or release (the ontology and ontology-validation
  skills); it never approves a claim.
---

# Ontology discovery

You propose; people decide. You read sources the owner permits, propose a claim in your own words, and prove each
word you quote from them. `scripts/trace_claim.py` opens every cited passage and writes the review packet.
`scripts/extract.py`, optional, finds candidates in a permitted document with spaCy's rules, and `scripts/score.py`
measures what it finds and misses against a key that somebody else wrote. `scripts/find_exceptions.py`, optional, lets
two open models on this computer point at sentences that may state an exception. `scripts/read_around.py`
prints the text around each passage that a claim cites, and `scripts/qualifiers.py` lists what limits each claim. `scripts/workbook.py`
reads a permitted workbook's cells as typed evidence, `scripts/documents.py` gives a Word, PowerPoint, email, PDF or
transcript file numbered lines with their places, `scripts/reconcile.py` puts a clause beside a cell,
`scripts/terms.py` finds approved vocabulary terms in a document, `scripts/reuse.py` compares a term with existing
ones, `scripts/views.py` shows where one item belongs in several classifications, `scripts/glossary.py` checks a
proposed glossary against the claims it rests on, and `scripts/claim_index.py` writes the index of a project's claims.
Each docstring holds its file formats, rules and exit codes.

Use Python 3.11 or later for the TOML files. If uv picks an older interpreter,
set `UV_PYTHON` to a compatible version for this session.

## The steps

0. **When you start without the coordinator, check the request first.** Run
   `uv run --no-project --python=">=3.11" python scripts/check_request.py request.toml --authority authority.toml --tools tools.toml`
   with the request, authority roster and tools profile from ontology-engineering's templates. New work allows
   reading, extracting and drafting; any other kind of request goes back to ontology-engineering's `route.py`.
   A `NOTE` names a holder whose reach the roster does not state: ask the owner, record the answer there and run again.
   When a request has several targets and a grant names none, a `NOTE` says how to correct it: take the targets from the giver's recorded words,
   or write `targets = 'none'` when they meant work that uses no target, such as opening web pages.
   A `LIMIT` names a target that must stay out of an allowed action: nothing taken from it goes into that action.
   Done when it exits 0 without a `NOTE`, or you have reported each STOP line to the owner and stopped.
1. **Record each source before you read it for claims.** Copy `templates/sources.toml` beside the evidence. Give
   each file its id, path, sha256, version, title and kind. Write `access = 'permitted'` only for a source whose
   owner has said this audience may see it, and list any withheld lines in `restricted_lines`. A source whose
   access you do not know stays restricted. For a workbook, ask its owner which columns this audience may not see,
   and list their letters in `protected_columns`.
   For a Word, PowerPoint, email (.eml), PDF or WebVTT file, run
   `uv run --no-project --python=">=3.11" --with pypdf==7.4.2 python scripts/documents.py --file <path> --format <docx|pptx|eml|pdf|vtt>`
   and copy the fields it prints into the entry. Tell the source's owner each `LEFT OUT` line, and add `include` only for
   a part they permit: comments, speaker notes, hidden words or deleted words. Then read the file as
   `uv run --no-project --python=">=3.11" --with pypdf==7.4.2 python scripts/documents.py --sources sources.toml --source <id> --lines <new-file>.txt`
   writes it, and cite those line numbers. A PDF needs pypdf, and uv keeps a
   package for one command only. So while `sources.toml` lists a PDF, add `--with pypdf==7.4.2` to each later
   command marked "PDF". Without a PDF, leave it out of the two commands above. Exit 3 means pypdf is missing: say so,
   and quote the page by hand as unresolved. For a scan, cite a machine's reading as a `compiled` copy. It stays
   unresolved until a person has compared it with the page.
   Done when every file you will cite has an entry, and each permitted one names who permitted it in the request
   or the project record.
2. **Optionally, find candidates locally.** Copy `templates/patterns.toml` and give it the project's own patterns. When a
   person has approved them, write that person's id in `approved_by`. Until then,
   leave `approved_by` out: the report and the drafted claim then say that nobody approved the patterns. Run
   `uv run --no-project --python=">=3.11" --with spacy==3.8.21 python scripts/extract.py --sources sources.toml --patterns patterns.toml --source <id> --authority authority.toml --report <new-file>.json --draft-claim <new-file>.toml` (PDF: add `--with pypdf==7.4.2`)
   on one permitted original. spaCy reads only its permitted lines; the tool reads restricted files to check
   against them, and refuses the run if one is missing or changed. It gives each term, claim and exception with its
   place in the original file. Check it with `--replay <report> --sources sources.toml` (PDF: add `--with pypdf==7.4.2`), again whenever the sources
   record changes. Exit 3 means spaCy or its language data is missing: say so, and continue by hand from step 8.
   When the report says a person with access must check the candidates, say so before anyone shares them.
   The rules find only the wordings they list, so read all permitted text for exceptions yourself, also where
   nothing was found.
   When the project has the two models that `scripts/find_exceptions.py` names, let them say where to look first. Run
   `uv run --no-project --python=">=3.11" --with spacy==3.8.21 --with gliner2==2.2.2 --with torch==2.9.1 --with transformers==4.57.6 --with protobuf==7.37.1 --with sentencepiece==0.2.3 --with tiktoken==0.14.0 python scripts/find_exceptions.py --sources sources.toml --source <id> --gliner <model-folder> --decider http://127.0.0.1:<port>/v1/systemone --report <new-file>.json` (PDF: add `--with pypdf==7.4.2`)
   Its exit 1 is the normal end. The report lists every sentence, the marked ones
   first. A mark can be wrong and an unmarked sentence can hold an exception, so read both groups. Exit 3 means a tool is
   missing: say which, and read the text without it. Start no model server and fetch no model without permission.
   Before anyone relies on the candidates without that reading, measure them: somebody other than the patterns'
   approver fills `templates/key.toml` for documents the patterns were not written from, before the first run. Then run
   `uv run --no-project --python=">=3.11" python scripts/score.py <report>.json --sources sources.toml --key key.toml --report <new-file>.json` (PDF: add `--with pypdf==7.4.2`)
   Its exit 1 means that an exception was missed or that extraction was skipped. ontology-engineering's `compare_routes.py` decides whether a route
   qualifies, from the `[[attempt]]` that `--route` prints.
   Done when the report exists and replays with exit 0, or exit 3 is reported, and you have read the permitted text
   for exceptions.
3. **Read a workbook, when one is evidence.** Copy `templates/workbook-profile.toml`, fill in the sheet, its key
   column and the columns to read, and have someone who knows the sheet review it. Then run
   `uv run --no-project --python=">=3.11" --with openpyxl==3.1.5 --with et-xmlfile==2.0.0 python scripts/workbook.py --sources sources.toml --profile workbook-profile.toml --report <new-file>.json` (PDF: add `--with pypdf==7.4.2`)
   Each value keeps its cell, type, number format and unit. Give each value with its cell reference, exactly as the
   report has it: an `empty` cell is empty, not zero, and a `held` record is not one row or the other. When
   `sheet_has_comments` is not false, a comment may explain a cell: to read them, set `comments = true` on those columns of the profile. No claim can rest on a cell
   or a comment, because `trace_claim.py` cites lines: give what only a cell says from this report, with the
   workbook, sheet and cell, as proposed, and compare it with a document's clause in step 4. Exit 3 means
   openpyxl is missing: say so, and record the cells by hand as the report describes.
   Done when the report exists and every `to_review` line is settled by a person or carried into your summary.
4. **Compare a clause with a cell, when a document and a workbook speak of the same thing.** Copy
   `templates/identifiers.toml`. Propose each link from the two reports, and have someone who knows both sources
   check it: the record, the column and, where given, what the clause states. Keep each link's number from one run to
   the next. Then run
   `uv run --no-project --python=">=3.11" --with openpyxl==3.1.5 --with et-xmlfile==2.0.0 python scripts/reconcile.py --sources sources.toml --extraction <candidates>.json --profile workbook-profile.toml --identifiers identifiers.toml --report <new-file>.json` (PDF: add `--with pypdf==7.4.2`)
   Add `--previous <earlier-report>.json` when you have reconciled these sources before, and keep the earlier report.
   Show both accounts for every pair that is not `agrees`, and leave the choice to their owners. Exit 3 means
   openpyxl is missing: say so, and set the two accounts side by side by hand.
   Done when the report exists and every `to_review` line is settled by a person or carried into your summary.
5. **Optionally, find the approved terms a document already uses.** When the project has SKOS vocabularies, copy
   `templates/terms.toml` and have the person who approves the labels, by the authority roster, sign it. Build the
   matcher, then match one permitted original:
   `uv run --no-project --python=">=3.11" --with rdflib python scripts/terms.py build --profile terms.toml --authority authority.toml --matcher <new-file>.json`
   `uv run --no-project --python=">=3.11" --with spacy==3.8.21 python scripts/terms.py match --profile terms.toml --matcher <matcher>.json --sources sources.toml --source <id> --report <new-file>.json` (PDF: add `--with pypdf==7.4.2`)
   Show the approver what build prints as `left out`: a high count can mean a wrong scheme, language or approval.
   When the tool refuses a matcher because something changed, ask the steward to approve the change in the profile,
   then build again. Exit 3 means rdflib or spaCy is missing: say so, and compare by hand.
   Done when a person has sampled `unmatched_lines` for new terms and settled every `to_review` line, or, without a
   report, has compared by hand. Carry what is still open into your summary.
6. **Before proposing a new term, compare it with what exists.** Copy `templates/reuse.toml`. One file holds one term.
   With many terms, compare those that are to go into the ontology, and let their files share the sources record and the
   saved results of a search. Search five kinds of
   place: this project and its releases, the owner's candidates, the sector's own sources, registries, and publishers'
   artifacts. The ontology skill's `references/external-ontologies.md` says where to look and how to read a licence.
   Search public vocabularies online without asking, and read the definitions and licences they publish: new work has
   that permission (`STANDING` in the route). Any other fetch, such as another document of a publisher, needs a
   `network` grant. Send only the general term, never text from a source or a name that a source restricts. If the owner said to stay offline, record
   each of those searches as `not_run` with that reason.
   Save what each search returned as a source and quote the words that show it; record one you could not run as
   `not_run`. Save each definition and licence you read as a source, list it under
   `saved` in the search of the place it came from, compare scope and meaning, and run
   `uv run --no-project --python=">=3.11" python scripts/reuse.py --sources sources.toml --question reuse.toml --report <new-file>.json` (PDF: add `--with pypdf==7.4.2`)
   When definitions disagree, record the conflict: offer `wayfinder` for the open decision and `grill-with-docs` to put
   the alternatives to the expert, and run either only after an explicit yes. Without them, or when you may not publish
   to a tracker, keep a local record and link it. Start research agents only with permission.
   Finding a term in this project's documents does not show who wrote it. Where the project did, cite the words that
   say so under `[[alternative.ownership]]`. Without such words that the tool can read and show, the report says "not
   established" or "withheld", and `map` and `import` need a licence. An empty `missing` list says that the tool found
   nothing else missing. It is not a permission.
   Give the expert the report. It lists each ruling they could give and what that ruling still lacks. Ask them to answer
   in writing: the line they choose, copied from the report, then their reasons. Save their answer, and nothing else, as
   an `interview` source that names them as the authority roster does. Add `[ruling]`, and run again with
   `--authority authority.toml` and a new report path. When anything in the evidence changes, ask them to rule again.
   A rejection settles one alternative, not the question: keep that report and ask again about the rest.
   Done when a map, an import or a gap is `recorded`, or you have reported that the question is still open or blocked;
   and, either way, every `to_review` line is settled by a person or carried into your summary.
7. **Show where each item belongs, when people classify it in more than one way.** Copy `templates/views.toml`. Compare
   the views that answer the project's questions: who does it, when, where, to what, and why. None has to be the main
   one. Give each thing one `[[item]]`, and each view its own `[[place]]` with quoted evidence. A domain, a module or a
   release is a `[[boundary]]`, never a view. Write an `[[omission]]` for each item that has no place in a view, and for
   scope that nobody covered. An item that others are filed under, such as a department, needs none: the report names
   the views it is not in.
   When one word has several meanings, give each meaning its own item. Offer `grill-with-docs` for the workshop, and
   `wayfinder` when the decision needs another session. Run either only after an explicit yes, and without them write
   the same record by hand. Link the glossary entry and the decision, and leave the definition with its item. Then run
   `uv run --no-project --python=">=3.11" python scripts/views.py --sources sources.toml --record views.toml --report <new-file>.json` (PDF: add `--with pypdf==7.4.2`)
   In a later session, add `--previous <earlier-report>.json`, and keep the earlier report. Each change since then
   blocks the uses it touches until a person confirms it. Only then compare the next record with the new report.
   When step 2 found terms, give each approved pattern its item in a `[[phrase]]`, and add
   `--candidates <candidates>.json`. Show the steward every reading of an overlap. The longest is not the right one by
   default, and an overlap is no evidence that one item is a kind of another.
   When a strict view has a second parent, show the steward both. Never drop one, relax the view or duplicate the item
   to get past it. Start formal modeling only for a use that is `ready to model`.
   Done when the report exists and every `to_review` line is settled by a person or carried into your summary.
8. **Draft one claim.** Copy `templates/claim.toml`, and start from the draft claim when step 2 wrote one. Before you
   write the statement, read around each passage it will rely on, in the lines you may read:
   - the ten lines before it and the fifteen after it, the headings above it, and the first paragraph of its section;
   - in a table, the column headings, the whole row and the notes under the table. The reading of a PDF can list a table
     column by column. When it does not show which heading or row a value belongs to, compare it with the page. While
     the page does not settle it either, or nobody has looked, leave that link out of the statement and write the
     question in `open_points`;
   - the footnotes and endnotes that belong to these lines. The reading of a Word file lists them after the text and
     shows no mark where they belong. Read them all, and look in the file itself for the mark of each one that could
     limit the claim. While the file does not settle which passage a note belongs to, or nobody has looked, leave that link
     out of the statement and write the question in `open_points`.
   When a line there is withheld or cannot be read, write in `open_points` that not all of the text around the passage
   was read. Never say which line.
   Once the claim file names its passages, print most of this with
   `uv run --no-project --python=">=3.11" python scripts/read_around.py --sources sources.toml --claims claim.toml` (PDF: add `--with pypdf==7.4.2`)
   and read it beside the statement. Its docstring lists what it cannot find; look for that in the file.
   Look for a condition, an exception, a step that must come first, a choice, and a list that is not complete.
   Then write the statement in your own words, so that it says no more than the source does with those limits. For each
   passage it relies on, each limit included, give the lines and copy the words exactly. Put what you conclude beyond
   those words in `inference`. Record the exception the source states, if it states one, with its own passages, and each
   passage that contradicts the claim under `contrary` with a note. Cite the original document; cite a compiled copy
   only when you have no original to open.
   Done when you have read all of this for every passage, or `open_points` says that you have not, every quotation is
   copied from the lines you cite, each limit you found around them is in the statement or in `[exception]` with a
   passage of its own, and nothing in the claim's own words repeats a restricted passage, title or path.
9. **Check what limits the claim.** Copy `templates/cues.toml`, replace the examples with the words this kind of
   document uses, and have the person who approves them sign it: their id goes in `approved_by`, and the roster must let
   them approve. While nobody has signed, leave `approved_by` out and run it as a draft. Run
   `uv run --no-project --python=">=3.11" python scripts/qualifiers.py --sources sources.toml --cues cues.toml --source <id> --claim claim.toml --authority authority.toml --report <new-file>.json` (PDF: add `--with pypdf==7.4.2`)
   and add `--candidates <candidates>.json` to read every claim that step 2 found. The tool reads the whole sentence
   around each quotation. It lists the limits not found in the claim's own words, those that the claim
   quotes itself first. Your words may say the same in another way, so compare them. Put back what is lost: a condition, an
   exception, an amount or a date belongs in the statement, or in `[exception]`. The tool settles no limit, and neither do you:
   take each one, and what stands beside the claim, to a person. For many claims about one source, give `--claims` with
   files and folders in place of `--claim`: the document is read for all of them together, and each limit that no
   claim quotes is listed once. The console then shows counts for each claim and the lines to compare first; the report holds
   every line. A claim whose basis and exception quote nothing from this source is named under SKIPPED,
   not read. Put only claims that one route allows in one run. Put each sign-off that is still missing in the claim's
   `open_points`, so that the trace repeats it. For two versions of a rule, run it with `--compare`
   and show each line that differs.
   When the tool prints a `NOTICE` that a source is a web page, record a copy of the page as text or PDF and cite that. It
   goes by the file's name, and is left out when it would repeat restricted material, so look at the files yourself too.
   Done when the report exists, each limit not found in the claim's own words is put back or has a person's reason, so is
   each date word without a date that the claim quotes, such as "effective upon approval", and every other `to_review`
   line is confirmed by a person or carried into your summary. With `--claims`, where nobody can read every line, this is
   enough instead:
   - each `quoted` line, and each quoted date word without a date that the console counts, is put back or has a person's
     reason;
   - somebody who did not draft the claims has read at least 30 of the `beside its quotation` lines and at least 30 of the
     others, each sample spread evenly over the report, or all when there are fewer. The first sample holds a line of
     every aspect that its lines name, such as `exception` or `amount`: add one where the even spread missed it;
   - where anybody, in a sample or outside it, finds a lost limit, all lines are read that name the same aspect, and
     each lost limit found is put back or has a person's reason;
   - your summary gives the report's path, who read the samples, what they found, and how many lines nobody read. The
     limits in those lines stay unconfirmed: say so, and add it to the open points of the claims.
10. **For an interview, offer the companion and record the answer.** When the route offers `grill-with-docs`, ask
   the caller and run it only after an explicit yes; it adds no action. Without it, write the transcript by hand,
   from `templates/interview-record.md` in ontology-engineering. Record the transcript as an `interview` source
   with the speaker, the attribution the speaker agreed to (named or withheld), the date and the scope. Link the
   claim to its glossary entry and decision record.
   Done when the transcript is recorded as a source and the claim names both links.
11. **Trace the claim.**
   `uv run --no-project --python=">=3.11" python scripts/trace_claim.py --sources sources.toml --claim claim.toml --report <new-file>.json` (PDF: add `--with pypdf==7.4.2`)
   To trace many claims in one run, give `--claims` with files and folders in place of `--claim`. It prints one line
   for each claim and a total, and the report holds every packet. To gate on the quotations alone, add `--quotations`:
   exit 0 then means that every cited passage is verified. It does not mean that a claim is accepted, and what a person
   must settle is still in the report. When a claim's own words name another claim by an id of the same form (`LO-C7`
   in the claim `LO-C1`), the report says where: open that claim and compare. In a run of all your claims,
   `NOT IN THIS RUN` means that no claim has the id.
   Done when it exits 0 or 1 and the report exists. Exit 2 is an input to fix: read each ERROR line, correct the
   record or the claim, and run again with a new report path.
12. **Hand over the packet.** Give the reviewer the report path and, from it, for each claim: the claim as proposed, each verified
   quotation with its locator, the inference, the exception, each unresolved or rejected passage with its reason,
   the number withheld, and every `to_review` line.
   If the record holds restricted material, say that a person with access must confirm the claim's own wording
   (statement, inference, links and notes) before the packet is shared: the tool screens that wording, but it
   cannot catch a paraphrase.
   When the reviewer marks a claim, set its `disposition` to theirs and add a `[mark]` with who, the date, the
   disposition and the `content_sha256` of the packet they read. An agent that marks for the owner needs the owner's
   written delegation, and its mark carries its model name. When you redraft a claim, leave the old mark in place: the
   trace then says that the claim needs a new one, and nobody takes the old mark for the new words.
   A claim that was accepted before its file could hold a mark stays without one: never work out a digest afterwards. Keep
   a list of which claim was accepted in which review file, by whom and when. That acceptance covers the words that were
   read. Where the claim's statement, passages, exception, inference or open points changed since, or nobody can tell, ask
   for a new reading first. The others get a mark when somebody next reads their packet.
   Done when every `to_review` line is in your summary, every mark given is in its claim, and you have called nothing
   approved.
13. **Propose the glossary.** A glossary restates claims and proposes nothing for the ontology, so it may be drafted while
   Step 0 of the `ontology` skill is open. A term goes into the ontology only after step 6 here, and at Step 3 there.
   When claims are accepted for review and the project needs its terms defined, copy
   `templates/glossary.toml` and write one entry for each term: what its claims say, the digest of each claim it rests on,
   and what the claims leave out. In one sitting, run step 11's trace again with `--claims` and a new report path
   (PDF: add `--with pypdf==7.4.2`), because the check reads the claims from that report and not from their files. Then run
   `uv run --no-project --python=">=3.11" python scripts/glossary.py --glossary glossary.toml --traces <report>.json --write <new-file>.md`
   Exit 1 lists each entry that rests on a claim nobody accepted, on one whose content changed since, on one with a
   passage that is not verified, or on one whose mark is out of date. It also lists a definition or a difference that
   names a claim the entry does not rest on, a limit that names one it neither rests on nor waits for, and a limit
   that waits for a claim accepted by now or absent from the traces. Read the claim again before you record its new
   digest.
   A definition restates claims, so write each sentence with its claims open, and name them in it. Keep a condition, a
   scope and an exception in the sentence they limit. "Can" stays "can", and an example list stays a list of examples.
   Say what is your own inference, and state an open point as open. Search all claims before you write that none says
   something.
   Name in `compared` where an entry's term was compared with existing ones. `NOT COMPARED` counts the entries that name
   none. The tool does not open what you name. A missing one is no fault in a glossary: tell the reviewer the number.
   Then read every sentence against its claims. The same command with `--beside <new-file>.txt` in place of
   `--write <new-file>.md` gives each definition with what its claims say under it; add `--cues cues.toml` for the words that may limit a claim. Before the glossary goes to its
   reviewer, have somebody who did not draft it read a sample with `--beside` and `--sample 30`, or all entries when there
   are fewer. Correct a kind of fault in all entries, not only in the sample, and then have a sample read again. Record in
   `[sample]` who read how many the last time, and in how many they found a fault. Then run the first command once more with
   a new path after `--write`: that page gives the measurement, and is the one for the reviewer.
   Done when it exits 0 and the reviewer has the page with the last measurement at its top. Whether a definition says
   what its claims say is their call.
14. **Generate the index of claims.** When a project keeps its claims as files, trace all of them in one run
   (`--claims`, step 11; PDF: add `--with pypdf==7.4.2`), and write the index from that report:
   `uv run --no-project --python=">=3.11" python scripts/claim_index.py --packets <the report>.json --write <index>.md`
   It holds the counts by disposition, what each claim cites, and which claims cite each source, with the pages of a PDF.
   Run it again when a claim or a source changes. In the project's check script, run the trace to a new report and then
   the same command with `--check` in place of `--write`.
   When the sources record holds restricted material, have a person with access look at the index before it is shared.
   Done when `--check` exits 0 on a report of all the claims as they are now.

## Rules

- **One sign-off never stands for another.** Approving the cue words or the patterns says which words to look for.
  Confirming a limit says what it applies to and where it ends. Approving the claim is its owner's act, outside this
  skill. Read, extract and draft include none of these. A delegate gives only the sign-offs that the owner's written
  delegation names, and needs `approve` in the roster to sign words or patterns. An agent proposes and never signs: write
  no name that did not sign, and no placeholder.
- **A quotation is the source's words, at the lines you cite.** Copy it character for character, on one
  line. Where the source breaks a line, write one space, and cite every line the words are on: `lines = [1, 2]` for
  words that start on line 1 and end on line 2. When the check reports a mismatch, fix the quote or the lines from the source. Never edit the source to
  match the quote.
- **Point at the index; do not retell it.** Leave counts, ranges of claim ids and lists of what a claim or a source
  covers out of other documents, and link to the generated index. When a document must say what was read, name the claims
  that show it. A source that no claim cites may have been read all the same: say who read what, and when.
- **Unreadable stays unresolved.** A missing or changed file, lines past the end, or bytes that are not text
  produce no wording. Report them as unresolved, and never reconstruct the words yourself.
- **The original is authoritative.** A compiled copy whose words differ from the original's in any way is
  rejected; cite the original.
- **Restricted means absent.** A withheld passage appears as a count. Its id, title, path, version, locator and
  text stay out of the packet and out of anything you write about it. If the tool refuses a claim for repeating
  restricted material, rewrite the claim; never move the material into another field or into your reply.
  If it refuses because restricted material cannot be checked, record the file's current version or correct
  its `restricted_lines` with the owner; never lift the restriction to get past the refusal.
- **A cell is what the sheet says.** Never convert a type, fill an empty cell, pick between held rows, or work out a
  value the report withholds. When a protected column blocks a formula's result, ask the owner for the value.
- **A disagreement stays visible.** Never change, drop or average an account because another differs. An agreement is
  not an approval, and `not compared` or `no value` is not an agreement.
- **A shared label is not a shared meaning.** Call a match exact only when the definitions were read, the scopes are the
  same and the two are the same kind of thing. A registry's listing is a lead: read the publisher's own copy.
- **Unread is not absent.** A source you could not open, or a search you could not run, rules out a gap and stays on the
  list to review, even when another ruling is recorded. Never report it as "nothing found", and never write a ruling
  the expert did not give.
- **One thing, one entry.** Two views of an item are two places, not two items. Two items that share a label stay two
  until their steward decides. Never write that they are the same to make a report pass.
- **An interview is evidence, never approval.** A claim that rests only on interviews needs an authoritative
  source before anyone accepts it. Keep the speaker's words, your interpretation and contrary evidence apart, and
  leave a disagreement open for its owner.
- **A limit is part of the claim.** "Needs two approvals if it is large" never becomes "needs two approvals". No cue
  found does not mean no condition, and a date that can be read two ways has no reading until a person gives one.
- **A match is a candidate, not a fact.** A pattern match, or its absence, establishes nothing. List every
  ambiguous match for the steward, and never merge two readings of one passage.
- **A hidden label is for matching only.** Show the preferred label. When one word names two concepts, show both.
- **Nothing here approves.** A claim's disposition is open, disputed, accepted-for-review or rejected. Approval
  belongs to the claim's owner, through the ontology skill's change and release steps.
