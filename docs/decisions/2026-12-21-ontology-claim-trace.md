# Tracing a proposed ontology claim to its evidence

Status: Decided  
Date: 2026-12-21  
Answers: [2026-12-21-ontology-claim-trace-answers.md](2026-12-21-ontology-claim-trace-answers.md)

## Context

Routing (2026-12-21) sends new work to ontology-discovery, a skill that did not exist yet. Discovery has to turn a document into a proposal that a person can check: what the document says, what the proposer concludes from it, and what the reader may not see. The owner's design interview settled the principles on 19 December 2026. The answers file quotes the questions, the recommendations and the owner's words.

## Decision

The owner approved these recommendations (19 December 2026):

> Yes, agree with all four recommendations (Q2 through Q5)

4. Should discovery be a separate skill from formal ontology construction?

> Yes. Discovery proposes terms, relationships, evidence and questions. The ontology skill handles formal modeling and validation. A project with reviewed inputs can skip discovery.

> I agree with all of your recommendations. his mean we shoudl alos review the relate project memmory skill as part of this engineering

7. Should OKF be the preferred interchange for compiled documents, with Neo4j optional?

> Yes, subject to a lossless compatibility test. Keep originals authoritative and let a project run without a graph server.

> Yest to all of your recommendations with comments below.

13. Should discovery produce an evidence-backed proposal rather than directly modifying the approved ontology?

> Yes. Include source locations, conflicting interpretations, unsupported claims, unanswered questions and candidate tests. Keep proposals separate from approved definitions.

> Approve Round 7 Q27 to Q33 as recommended and update the architecture and graph

27. Should we record how a claim was obtained separately from whether it was approved?

> Yes. Distinguish source statements, observed data patterns, model suggestions and formal derivations. Record the extraction method separately. Preserve the existing APPROVE, STAND and HOLD verdicts.

> Approve Q51 to Q58 as recommended and update the architecture and graph

57. Should access control apply to derived answers and evidence as well as source data?

> Yes. Enforce permissions at every interface, including caches, exports, search, reasoning and source excerpts. Default to denial when authority is unknown. Test indirect disclosure and permission changes.

> Approve Round 11 Q59 to Q67 as recommended and update the architecture and graph.

60. Should every displayed claim have an inspectable path to its meaning and permitted evidence?

> Yes. Show the plain-language claim, identifier, version, scope and status. Distinguish source statements, derived conclusions, hypotheses and explanatory text. Show permitted evidence and counterevidence without exposing restricted information.

## How it is carried out

This is the agent's design, made under a standing delegation from the owner for this work; the owner can reverse it.

- A new skill, `skills/data/ontology-discovery`, starts with one tool: `scripts/trace_claim.py`. It reads a sources record (`ontology-sources/1`) and one claim (`ontology-claim/1`), and writes a review packet (`ontology-trace/1`). (Note, 27 December 2026: it can also trace many claims in one run and write one report, `ontology-traces/1`: see [the amendment](#amendment-27-december-2026-many-claims-in-one-run-and-an-exit-code-for-the-quotations).) It changes nothing and approves nothing (questions 4 and 13). Its entry, `check_request.py`, runs the coordinator's own request checks (Routing, 2026-12-21).
- Each source records its path, sha256, version, title and access. Each cited passage names its source, its lines and its exact words. The tool opens those lines. A quotation that is there, on word boundaries, is shown as original wording. The claim's statement and inference are always shown as proposed wording (questions 27 and 60).
- A passage the tool cannot read is unresolved: a missing or changed file, lines past the end, or bytes that are not text. It is listed in the packet with its reason, never dropped.
- A compiled copy counts only when its words match its original's in order. Otherwise it is rejected, and the original must be cited (question 7).
- A source with no recorded access is restricted (question 57). A passage from a restricted source or restricted lines is withheld: the packet says only that evidence was withheld, with no title, path, version, digest, locator or text. Before writing, the tool checks every string of the packet and of its console summary against restricted ids, titles, paths, versions, digests and withheld speakers' names, each as a whole word, and against restricted text. Six words in a row count, or all of a shorter passage. An error names fields and positions, never a value, name or path from the inputs. Restricted material that cannot be checked as recorded is refused rather than passed. A claim whose own words repeat restricted material is refused, and nothing is written (questions 57 and 60).
- An interview transcript is a source with a speaker, an attribution (named or withheld), a date and a scope. A claim that cites one must link its glossary entry and decision record. A claim that rests only on interviews is flagged as needing an authoritative source. A dispute and its contrary evidence stay in the packet until the claim's owner settles them (questions 13 and 27).
- A claim's disposition is open, disputed, accepted-for-review or rejected; the tool refuses "approved" (questions 13 and 27). An interview companion is offered with consent, and the same record written by hand works without it (Routing, 2026-12-21).

## What the tool guarantees (amended 21 December 2026)

After five rounds of independent review, the check that refused a claim whose own words repeat restricted material was still missing new spellings. That check matches text against a list, so it can always be evaded by one more spelling, punctuation mark or line layout. On 21 December 2026 the agent asked the owner which guarantee the tracer should promise, with three options: split the guarantee, keep the full guarantee, or hide the author's text whenever restricted material exists. The question and options are saved in full in the [recorded answers](2026-12-21-ontology-claim-trace-answers.md). The owner chose:

> Split it (Recommended)

The option the owner chose read, in full:

> Guarantee that nothing the tool copies from a restricted source reaches the packet or an error. Close the 5 defects in that class, plus the corrupt-write and crash bugs. Call the check on the claim author's own words a best-effort screen in the docs, with cheap fixes for the spellings Codex found. A person with access confirms the claim's own text before sharing. Then one review round focused on the guarantee.

So the tool guarantees that nothing it copies from restricted material reaches the packet, the console or an error, and tests close each path by which it could. The screen of the author's own words, and of permitted text that happens to repeat restricted text, is best effort: it refuses a claim that repeats restricted names or six restricted words in a row, and a person with access confirms the claim's wording before the packet is shared. The design that carries this out is the agent's, made under the owner's standing delegation for this work; the owner can reverse it.

## Alternatives considered

These are the agent's summary, not the owner's words.

- **Search the whole document for each quotation**, as the knowledge-ingest skill's `kb quotes` does. That proves the words exist somewhere in the document, not at the cited locator, which is what a reviewer opens.
- **Accept a compiled copy after a fuzzy comparison.** A dropped or changed word in a rule changes its meaning, and question 7 keeps originals authoritative.
- **Hide only the restricted source's text.** Its title or path can reveal as much, and question 60 forbids exposing restricted information.

Note, 2026-12-24: [Quoting a Word, PowerPoint, email or PDF file itself](2026-12-24-document-evidence.md) adds these files and WebVTT to the text files that a claim can cite.

## Amendment, 27 December 2026: many claims in one run, and an exit code for the quotations

This is the agent's account. A project that uses the skill traces its claims before each pull request, and it reported two gaps:

- The tool took one claim for each run. The project wrote its own loop.
- Exit 1 means that something waits for a person. A disputed claim, contrary evidence and a file with parts that are not read, such as the pictures of a PDF, each cause it, so most of the project's claims exit 1 with every quotation right. The project ignored the exit code and read each report with a script of its own.

The owner has approved fixing reported problems: "please you have my approval to always fix issues reported." [The answers file](2026-12-22-ontology-dated-conclusions-answers.md#the-owner-26-december-2026-on-reported-problems) has the exact words. The details are the agent's:

- `--claims` takes claim files and folders. One run reads the sources once, prints one line for each claim and a total, and writes one report (`ontology-traces/1`) with the same packets that single runs give. If one claim is not valid, the run lists the errors of all of them and writes nothing. An error gives the claim's number, not its file name, because no error repeats a name from the inputs.
- `--quotations` changes the exit code and nothing in the packets. Exit 0 then means that every cited passage is verified: the basis, the exception and the contrary evidence. A withheld passage is not verified, because this reader cannot check it.
- A claim file that is itself a restricted source, or a copy of one, is now refused, with either option. Before, its statement could reach the packet. The independent review found this.
- The abbreviation `--cl`, which Python's command-line parser accepted for `--claim` and no document named, is now refused, because it could mean either option.
- Without `--quotations`, the exit codes stay as they were. The total says how many claims wait for a person, so exit 0 is not read as an approval.

## Amendment, 27 December 2026: a claim records who marked it, and what they read

This is the agent's account. A project that uses the skill had its claims marked by a reviewer and kept the marks in a separate file. A claim that was redrafted after its mark looked like one that nobody had touched. A claim that was edited after it was accepted kept `accepted-for-review`, with no sign of the edit. The owner has approved fixing reported problems: "please you have my approval to always fix issues reported." [The answers file](2026-12-22-ontology-dated-conclusions-answers.md#the-owner-26-december-2026-on-reported-problems) has the exact words. The details are the agent's:

- A claim may hold a `[mark]`: who gave the disposition, the date, the disposition and `content_sha256`, the digest of the content that they read. The packet prints that digest for each claim.
- The digest covers what the packet shows, because that is what a reviewer reads: the id, the statement, the inference, the exception, the open points, and each passage with its status, lines, words and note. It leaves out the disposition, the links and the mark, so recording a mark does not make it out of date.
- A withheld passage counts as withheld and no more, because a digest of its words would let a reader test guesses. For the same reason the packet does not repeat a mark's own digest: an old one may be of words that are withheld now. The independent review found both.
- A mark goes out of date when a withheld passage is shown, or when the packet shows other words of a source than before. The reviewer then reads what they had not read before. A change in words of the cited lines that the claim does not quote is not in the packet, so the mark stays.
- A claim file that is also a recorded source is refused. A claim is no evidence for itself, and it could show an old mark's digest as a passage.
- When the packet shows something else, or the disposition is not the one marked, `to_review` says so. No new disposition is needed: a redrafted claim is one whose mark is out of date.
- A claim without a mark is treated as before, so no existing claim changes its result.
- The tool cannot tell whether the named person gave the mark, and a mark approves nothing. The packet and the console say both beside each mark. The line for a claim in a run of many says only that a mark is out of date. A new version of a source leaves the mark as it is when the packet shows the same words.

## Amendment, 27 December 2026: a glossary built from claims

This is the agent's account. The skill lets a claim link a glossary entry, but did not say what an entry holds. A project that uses the skill made its own format and its own check for 70 terms. The owner has approved fixing reported problems: "please you have my approval to always fix issues reported." [The answers file](2026-12-22-ontology-dated-conclusions-answers.md#the-owner-26-december-2026-on-reported-problems) has the exact words. The details are the agent's:

- `templates/glossary.toml` gives the format `ontology-glossary/1`: a term, its kind, a definition, the claims it rests on, its limits, and the terms it is confused with.
- `scripts/glossary.py` checks it against a report of `trace_claim.py --claims`. An entry may rest only on claims that are accepted for review, whose marks are current and whose passages are all verified. A withheld passage is not: the glossary is then traced with a sources record for people who may read it. It keeps the digest of each claim as it was read, so a claim whose content changes later puts the entry out of order. A change of a link alone does not, because the digest leaves the links out.
- A limit that names a claim which the entry does not rest on must say that it waits for it. When that claim is accepted, the check says so, because the limit may be out of date.
- It reads the report and not the claim files. So it needs no second reader for claims and sources, and never sees restricted evidence. The report has to be made in the same sitting, and the skill says so.
- It writes the page for the reviewer only when every entry is in order.
- It approves nothing, and cannot tell whether a definition says what its claims say.

## Amendment, 27 December 2026: a claim that names another claim

This is the agent's account. A project that uses the skill had a claim whose inference said that an earlier claim "says" something. It did not. The tool checks quotations from sources, so nothing noticed until a person read both.

The owner has approved fixing reported problems: "please you have my approval to always fix issues reported." [The answers file](2026-12-22-ontology-dated-conclusions-answers.md#the-owner-26-december-2026-on-reported-problems) has the exact words. The details are the agent's:

- The packet lists each other claim that a claim's own words name, and where, for a person to compare. The tool cannot judge whether the sentence is right.
- An id counts when it has the form of the claim's own id with other digits. The tool knows no other form, and a claim traced alone then gives the same packet as in a run of many. An id without a digit is not found, because it could be any word. Of a range such as C3-C5, the two ends are listed.
- A run of many also prints each named claim that is not in the run. That is no error, because a project may trace one batch at a time.
- A claim that names another now exits 1 where it exited 0 before. With `--quotations` the exit code still depends on the quotations alone. A named claim that is not in the run never decides whether the report is written: when its line would repeat restricted text, the line is left out.

## Amendment, 27 December 2026: the index of claims is generated

This is the agent's account. A project that uses the skill kept sentences about its claims by hand: a count by disposition, a range of ids, which claims cite which source. Each was true when it was written. Later claims made them wrong, and reviewers held two pull requests for it and asked for changes in four more review rounds.

The owner has approved fixing reported problems: "please you have my approval to always fix issues reported." [The answers file](2026-12-22-ontology-dated-conclusions-answers.md#the-owner-26-december-2026-on-reported-problems) has the exact words. The details are the agent's:

- `scripts/claim_index.py` writes the index from the report of a trace of all the claims. It reads no source and no claim file, and a withheld passage names no source. It cannot screen the index for restricted text, so a person with access looks at the index before it is shared when the record holds such material.
- `--check` tells whether a written index is still current, for the project's check script. The index is as current as the report it is made from, so the check traces the claims first.
- `--write` replaces an index and keeps any other file. The last line of an index is the digest of the lines above it, so an index that somebody edited is kept too. The digest guards against a mistake, not against somebody who computes it for another text.
- For a PDF the index gives the pages that hold a cited passage. The project asked for the chapters. The report does not hold them, and a file does not always say where its chapters start.
- The skill now tells the agent to link to the index, and to keep counts, ranges and lists of coverage out of other documents.

## Amendment, 27 December 2026: the text around each passage can be printed

This is the agent's account. A project that uses the skill had 71 claims reviewed against their sources. Every quotation was right, and 48 claims needed a change, almost always because the statement left out a limit that stands near the quotation. The project then told its drafting agents to read around each passage. That reduced the fault, and a second review still found 14 more. It asked for a tool that prints the text around each passage, so that a drafter and a reviewer read the same context.

The owner has approved fixing reported problems: "please you have my approval to always fix issues reported." [The answers file](2026-12-22-ontology-dated-conclusions-answers.md#the-owner-26-december-2026-on-reported-problems) has the exact words. The details are the agent's:

- `scripts/read_around.py` prints, for each passage of a claim, the lines that step 8 of the skill names, as far as it can find them. It does not find the headings of a Word or PDF file, the tables of a PDF, the notes under a table after the first paragraph there, or the notes that belong to a line, and its docstring says so.
- It is a script of its own, and the packet does not change. A packet goes to people who may not need the source's text, and the digest that a mark records covers what the packet shows.
- It prints no line that is restricted, repeats restricted material or cannot be read. Then the lines of that passage lose their numbers, because a gap in the numbers would show where the line is.
- It judges nothing. Exit 1 says that some text could not be printed, and says nothing about the claim.

## Amendment, 27 December 2026: a definition is read beside its claims

This is the agent's account. A project that uses the skill drafted a glossary of 580 entries from accepted claims, and every check passed. A reviewer then read 30 entries and found a fault in 15. Almost always the claim held a condition, a scope, an exception or an open point, and the definition left it out. After a second pass over all entries, another sample of 30 still had 8 with a fault.

The owner has approved fixing reported problems: "please you have my approval to always fix issues reported." [The answers file](2026-12-22-ontology-dated-conclusions-answers.md#the-owner-26-december-2026-on-reported-problems) has the exact words. The details are the agent's:

- `glossary.py --beside` puts each definition beside what its claims say: the statement, the inference, the exception, the contrary evidence, the open points and the quotations. It judges nothing, and leaves it to the reader to see which sentence rests on which claim: a tool that cut a text into sentences got it wrong in trials. With the list of limiting words it also lists those words, as an aid to reading.
- That page is plain text. As Markdown, each viewer changed or hid some of a source's exact words.
- It writes that page for entries that are out of order too, because it serves the drafting. The page for the reviewer still needs every entry in order.
- `--sample` lets the digest of the glossary choose the entries. Nobody picks them by hand. A changed glossary is drawn from again, and an entry can come up twice. Somebody who changes the file until they like the sample is not stopped.
- `[sample]` records the last measurement, and the reviewer's page gives it. The tool cannot tell whether the reading took place, or whether the glossary changed after it.
- The skill names the recurring faults as drafting rules. The sample size of 30 is the one the project used. It is no promise about the other entries.

## Amendment, 27 December 2026: a glossary of many terms

This is the agent's account. A project that uses the skill drafted 675 entries before it compared any term with existing ones, and nothing said so. The tool then refused the file, because it took 1 MiB as the largest glossary. In four parts it was read, but the check that ids and terms are unique saw one part at a time.

The owner has approved fixing reported problems: "please you have my approval to always fix issues reported." [The answers file](2026-12-22-ontology-dated-conclusions-answers.md#the-owner-26-december-2026-on-reported-problems) has the exact words. The details are the agent's:

- A glossary may have 16 MiB, as a source may. The limit of a claim file and of a sources record stays at 1 MiB.
- An entry may name, in `compared`, where the comparison of its term is recorded. The console and the reviewer's page count the entries without it. That is no fault: a glossary restates claims, and a term needs the comparison before it is proposed for the ontology. The tool does not open what `compared` names.
- The record of a comparison stays one file for one term, because each ruling is an expert's answer to one question. With many terms, only those that are to go into the ontology need one.
