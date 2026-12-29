# Keeping what limits a claim

Status: Decided  
Date: 2026-12-22  
Answers: [2026-12-22-ontology-dated-conclusions-answers.md](2026-12-22-ontology-dated-conclusions-answers.md), questions 29, 32 and 48

## Context

Discovery finds sentences that state a claim and checks the words that a draft quotes. Neither step says what limits the claim. A person can quote "a loan needs two approvals" from a sentence that goes on with "unless the board waives it", and every check passes. An expired rule and its successor look equally valid, and "3/4/2026" is read by whoever looks first.

On 19 December the owner approved keeping every qualifier that can change an answer, recording effective dates and exceptions, and keeping effective time apart from recorded time. The answers file quotes the questions and the owner's words.

## Decision

The design below is the agent's, made under a standing delegation from the owner for this work; the owner can reverse it.

- **`ontology-discovery/scripts/qualifiers.py` lists what limits each claim:** its force, negation, conditions, exceptions, amounts and dates, each at its place in the original file.
- **It looks for words that a person approved,** in `templates/cues.toml`. It needs only Python's standard library, so it works without spaCy and without a network.
- **It settles nothing.** The tool finds limits and shows each one with its sentence. A person confirms what it limits, where it ends, and whether a date or an amount means what the words suggest. The report says where a trained parser could propose an answer: for a negation, a condition and an exception.
- **A longer phrase counts instead of a shorter one inside it.** "Must not" is one prohibition, and no obligation beside a "not". A plain force such as "may only" does not hide the limit in it.
- **A cue is never dropped because its value cannot be read.** "Effective upon approval" and "above the statutory maximum" are listed without a date or an amount.
- **A date keeps one of four roles:** effective from, effective until, recorded, or available as evidence. The tool names the day only when the words name just one. "03/04/2026" names two, so it names none.
- **A limit outside the claim's sentence is shown beside the claim.** It counts when it stands in a heading above, in the same section, in the text under a heading above, or before the first heading. A limit in no claim is listed wherever it stands in the document.
- **A claim gets one of three readings:** to confirm, limits beside it, or no limit found. The last is reported as just that, never as "holds without conditions".
- **It reads the whole sentence around a quotation,** and lists what the claim's own words leave out. (Note, 27 December 2026: a row of a CSV file is a block of its own, so no sentence runs into the next row, when the file shows where its rows end, and a quotation over several blocks is read block by block: see [the amendment](#amendment-27-december-2026-rows-of-a-table-and-a-quotation-over-several-blocks).) Every limit is counted: when the source gives two and the claim keeps one, the tool shows both. Conditions, exceptions and negations count by number alone, because a person words them anew. A quotation that fits several places is read in each. The passages behind a drafted exception are read the same way, so an exception that ends keeps its end.
- **Two claims are compared by what limits them, and by what stands beside them.** When the approved words show no difference but the sentences are worded differently, the tool says so. With a day given, it says whether the dates it found cover that day, for a person to confirm. It never says that two claims mean the same.
- Restricted lines are never read. The report says when withheld text stands next to a claim, because it may hold the exception. A report of either tool is refused once what may be read has changed, so `extract.py` now records a digest of what it could read.

## Consequences

- The result is as good as the approved words. A limit worded in another way is missed, so a person still reads the source.
- A person confirms every limit, also one that looks plain, such as "if approved". That is more work, and it is the point where a rule can lose its meaning.
- Common words count too. "From the supplier" is listed as a start date that could not be read. Whoever approves the words can take a phrase out.
- One limit in a section shows beside every claim of that section, and one before the first heading beside every claim of the document.
- A condition that a person worded anew counts as present, by number only. Whether it says the same is for the reviewer.

## Alternatives considered

- **Settle the plain cases by rules on words and punctuation,** such as where a condition ends in "if X, Y". This was built first. Three reviews in a row found ordinary sentences that it settled wrongly: a dash for a comma, "or later" after a date, a number in words. The rules are gone, and nothing depends on them.
- **A trained spaCy pipeline that parses each sentence.** It needs a model download, which the owner has not approved, and its errors look like answers. The report lists the points it could help with, so it can be added later and compared.
- **Let a language model name the qualifiers.** It works on more wordings. It also needs a model call for each document, and the same input can give another answer.
- **More patterns in `extract.py`.** That tool finds whole sentences and needs spaCy. The places inside a sentence, the roles of dates and the comparison would have changed most of it.

Note, 2026-12-24: [Quoting a Word, PowerPoint, email or PDF file itself](2026-12-24-document-evidence.md) lets `qualifiers.py` read these files. For a PDF it needs pypdf 7.4.2 besides Python's standard
library.

## Amendment, 26 December 2026: words that nobody has approved

This is the agent's account. A project that uses the skill reported that it had no way to work on a draft while nobody had approved the cue words. `qualifiers.py` refused a cues file without `approved_by`, and it accepted any text there. The agent found that `PENDING`, or a person who may only read, was recorded as the approver. `extract.py` did the same for its patterns.

The owner has approved fixing reported problems. [The answers file](2026-12-22-ontology-dated-conclusions-answers.md#the-owner-26-december-2026-on-reported-problems) has the exact words. The details are the agent's:

- `approved_by` may be left out of a cues file or a patterns file. The report is then a draft: that is its first line to review, and the exit code is never 0. A claim that `extract.py` drafts from such patterns carries an open point, and `score.py` refuses to measure them.
- With `--authority`, both tools check the name against the authority roster. A person who may not approve, or whom the roster limits to named files, is refused. `terms.py` and `reuse.py` already worked this way.
- Without `--authority`, a name still works and the report says that it was not checked. Existing commands therefore keep their exit codes. Requiring the roster would be stricter, and it would stop every existing command.
- The roster says who may approve. It cannot say that they did, or for which kind of sign-off. The skill therefore separates three sign-offs, on the words, on each limit and on the claim, and says that a delegate gives only those that the owner's written delegation names.
- A claim may list `open_points`. `trace_claim.py` repeats each one for review, so a trace does not end with exit 0 while a listed point is open. A sign-off that nobody listed stays invisible to the tool. `qualifiers.py` repeats the points of a claim too.

## Amendment, 27 December 2026: rows of a table, and a quotation over several blocks

This is the agent's account. A project that uses the skill reported two faults in the reading of a quotation:

- The rows of a CSV file seldom end with a full stop, so several rows read as one sentence. The tool then said that a claim left out an obligation that stands in another row.
- A quotation that runs over a blank line was not read at all, although every line of it may be read. The message named a wrong quotation or withheld lines, and neither was the cause.

The owner has approved fixing reported problems: "please you have my approval to always fix issues reported." [The answers file](2026-12-22-ontology-dated-conclusions-answers.md#the-owner-26-december-2026-on-reported-problems) has the exact words. The details are the agent's:

- In a file named `.csv` or `.tsv`, each record is a block of its own, also when a quoted field runs over several lines, a blank one included. A table has no headings, so a row that starts with `#` is a row. The rule is in `extract.py`, so `terms.py`, `find_exceptions.py` and `qualifiers.py` follow it too. The other rows still stand beside the claim, for a person to judge.
- The fields of a `.csv` file may be separated by commas, semicolons or tabs. The tool does not guess which: each of these that occurs in the file must give the same records.
- Where they do not, where the quotation marks do not fit, or where lines with quotation marks follow a withheld line, all lines up to the next withheld one or the end are read as one text, and the report says so. A blank line does not divide them, because a quoted field may hold one. A limit may then be listed for another row. The independent review showed four times that a guess about where a record ends can join rows or lose a limit without a word.
- Only lines that may be read decide all this. Otherwise the report could show what a withheld line holds.
- A quotation over several blocks is read block by block. The report says so, and asks a person whether a limit in one block reaches the others.
- When one line of the quotation is withheld, nothing of it is read, as before. The message then names no place.
- Run `extract.py` again on a CSV file that was read before this change. The other tools refuse some earlier candidates reports of such a file, and not all.

A row in a table inside a text or Markdown file has no such mark, and still runs into the next line when no full stop ends it.

## Amendment, 27 December 2026: many claims in one run

This is the agent's account. A project that uses the skill ran the tool once for each claim about one long document. Each report repeated more than 2,500 lines about limits that the claim did not quote, and nearly all of them were the same in each report.

The owner has approved fixing reported problems: "please you have my approval to always fix issues reported." [The answers file](2026-12-22-ontology-dated-conclusions-answers.md#the-owner-26-december-2026-on-reported-problems) has the exact words. The details are the agent's:

- `--claims` takes many claims about one source, as files and folders. The document is read for all of them together, not once for each. Each sentence names the claims that quote it, and each limit that no claim quotes is listed once.
- Nothing that a run of one claim asks is lost. A limit that only some of the claims quote is listed for the others, also when a candidate holds it.
- The checks are those of a run of one claim: the version of the source, the lines that may be read, and the search of the whole report for restricted text. One claim that is wrong stops the run, and the error lists all that are. A claim whose basis and exception quote nothing from this source is not wrong, because a folder often holds claims about several sources. The report names each one as skipped and does not read it.
- A claim whose own words repeat restricted material is now refused, with the name of the field, as `trace_claim.py` does. A comparison is refused when it would repeat what was restricted after its reports were written. Both hold for one claim too.
- Nothing is kept from one run for the next. A stored index of a document could outlive a change in what may be read. It could also carry text from one route to another, so only claims that one route allows belong in one run.

## Amendment, 28 December 2026: what the tool can say about a claim's own words

This is the agent's account, under the same approval to fix reported problems. A project ran the tool on more than 200 claims, most of them about saved web pages. The console printed more than 16,000 lines. A line said that a claim left something out when the claim said it in other words, so nobody could tell a loss from a new wording.

- **The report says what the tool knows:** a limit is "not found" in the claim's own words, and a person compares them. It says whether the claim quotes the limit itself or the limit stands in the rest of the sentence. The first kind comes first.
- **A date word with no date beside it is no longer one of these lines,** because the claim could not have lost a date. It stays among the limits to confirm. "Effective upon approval" is such a case and does limit a claim, so the console counts the ones that a claim quotes, and step 9 asks for each of them.
- **For many claims the console prints counts and the first kind.** The report keeps every line, and the console says how many it did not print.
- **Step 9 can close for many claims without a reading of every line.** Each limit that a claim quotes, and each quoted date word without a date, is still put back or has a person's reason. Of the rest, somebody reads two samples: one of the lines on limits beside a quotation, and one of the other lines. Nobody can read thousands of lines, and a gate that nobody can meet gets passed over. The rule that a person confirms every limit still holds: the limits that nobody read are reported as unconfirmed, and stay in the open points of the claims.
- **A web page is named, not read.** The tools go by the file's name. Two versions looked into the file, and both could tell something of a line that is withheld. Whether the tools should read such pages is a decision for the owner.
