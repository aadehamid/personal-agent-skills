# Finding ontology candidates locally with spaCy rules

Status: Decided  
Date: 2026-12-21  
Answers: [2026-12-21-ontology-local-extraction-answers.md](2026-12-21-ontology-local-extraction-answers.md)

## Context

[Tracing a proposed ontology claim to its evidence](2026-12-21-ontology-claim-trace.md) checks a claim that a person or an agent has already written. Finding the candidate terms, claims and exceptions in a document was left to the person or to a model. A team should be able to find them on its own machine, with deterministic rules, no model and no network, and still keep each candidate tied to the exact place in the original file. spaCy's blank pipeline offers this: a tokenizer, a sentence splitter and rule matchers that need no trained weights. Using it means fetching a package the repository did not use before.

## Decision

The owner approved fetching spaCy on 21 December 2026, at 08:09, answering the agent's question (saved in the [recorded answers](2026-12-21-ontology-local-extraction-answers.md)):

> yes, fetch a pinned spaCy through uv

The pin is spaCy 3.8.21, the release current on that date (MIT licence). uv fetches it on the command line, as the repository already fetches CrossHair; nothing is installed into a project.

The design below is the agent's, made under a standing delegation from the owner for this work; the owner can reverse it.

- `ontology-discovery/scripts/extract.py` runs `spacy.blank(language)` with a sentencizer and a span ruler, and nothing else. Patterns are phrases a named person approved, in a patterns file whose digest the report records. A phrase holds at most 1,000 characters, well inside what spaCy reads at once.
- Permission comes before processing. spaCy reads only a permitted original's permitted lines. The tool itself reads the whole chosen file and every restricted file in the record, to check against them, and refuses the run when it cannot: a restricted file missing or changed, or a chosen file that is not text throughout. The chosen file's restricted lines, and any line whose words repeat restricted text or name a restricted source anywhere in the record (a compiled copy of restricted material included), are withheld before spaCy sees the text, and reported only as counts. A restricted name counts whether or not it holds letters or digits. A pattern that repeats restricted material is refused before spaCy builds the pipeline, because spaCy reads every pattern.
- Each candidate keeps its code-point and byte offsets in the original file. Text is matched in NFC form built one character and its combining marks at a time, so a match maps back to the original characters. Where that cannot give a block's NFC form (decomposed Hangul, for one), the block is matched as written and listed for review. `--replay` reads only a permitted original that is text, at the version both the report and the sources record name, fails an item whose lines extraction would not read now (they are restricted, they repeat what another source restricts, or they are not in one block), and checks that each candidate's character and byte offsets point to its text at the same place, in the file version the report names.
- Nested and competing matches are all kept. Overlapping matches with different labels are listed as ambiguous for the steward, never merged. A match, or the absence of one, establishes nothing.
- A draft claim from the first candidate goes through `trace_claim.py`, so extraction never checks itself.
- spaCy is optional. Without it, or without the language's data, the tool writes a report saying extraction was skipped and gives the manual route; tracing needs no spaCy.
- The rule for which lines spaCy may read is a pure function, confirmed with CrossHair over a bounded domain. Claims about language understanding are not formally checked; the tests cover them by example.

## What the tool guarantees (amended 21 December 2026)

Three review rounds found eleven defects. Seven were ordinary bugs, each fixed for good. Four came from one check: withholding, before spaCy reads it, any line that repeats another restricted source's text or name. That check matches text against a list, as the tracer's screen of the author's own words does, so each round found another form that slipped past. On 21 December 2026 at 11:56 US Central the agent put the choice to the owner in the working session (saved in full in the [recorded answers](2026-12-21-ontology-local-extraction-answers.md)). The quote below is the decision part of that message, with its bold markers removed; the words are unchanged:

> The decision. I recommend the same split as the tracer:
> - Guaranteed, by construction: spaCy never reads a restricted source, a compiled copy of one, or the chosen document's restricted lines. The report, errors and replay never carry restricted material.
> - Best effort: catching another restricted source's wording or name inside a permitted document. The report already counts every line it withholds, so a person with access checks the candidates before they're shared.
>
> The other option is a hard rule: refuse to extract at all when the sources record holds any other restricted source. That guarantee is complete, but it means people must keep a separate sources record for extraction.
>
> Should extraction get the same split as the tracer (my recommendation), or the hard rule that refuses extraction when any other restricted source is in the record?

The owner answered at 11:57:

> yes please

So extraction takes the split. Guaranteed: spaCy never reads a restricted source, a compiled copy of restricted material, or the chosen document's restricted lines, and the report, console, errors and replay never carry restricted material the tool reads; tests close each path. Best effort: other sources' restricted text or names inside the chosen document. Lines that repeat them are withheld before spaCy, and patterns that repeat them are refused, but the check cannot catch a paraphrase. When the record holds restricted material from other sources, the report says a person with access must check the candidates before they are shared. That report line is the agent's design, made under the owner's standing delegation for this work; the owner can reverse it.

After the fifth review round, which found two more defects in the guarantee, the agent stopped instead of starting a sixth and offered three options at 12:31 (saved in full in the recorded answers). The option the owner chose, quoted with its bold markers removed:

> - A (recommended): make both fixes, each with a test that fails first. Then ask Codex to confirm only those two fixes, as I did for the tracer's hard-link fix. Then open the PR, where CI and the Cursor bot still review it.

The owner answered at 13:02:

> yes, make the two fixes and open the PR. lets go with option A

The agent's account of what followed: two entries for one file are now found by the file's identity on disk, so hard links count as one file whatever digests they record; and the exit-code text says that exit 2 writes nothing unless the system refuses to remove a file the run created, in which case the error says it was left. The independent reviewer confirmed both fixes before the pull request opened.

## Consequences

- CI fetches spaCy 3.8.21 for the extraction tests. The other tests run without it, and the tests that need it fail rather than skip when `REQUIRE_SPACY=1`.
- Trained spaCy components, other local models, and a measured comparison of extraction routes are separate decisions.

Note, 2026-12-24: [Quoting a Word, PowerPoint, email or PDF file itself](2026-12-24-document-evidence.md) lets `extract.py` and its `--replay` read these files and WebVTT too, when the sources record names
the format. Any other file must still be text throughout.
