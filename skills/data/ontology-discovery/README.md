# ontology-discovery

An agent skill for the first step of ontology work: finding out what the sources actually say. It starts from one document or one interview the owner permits, and ends with a review packet for a person. The packet holds a proposed claim, its exception, any contrary evidence, and the original passages each one cites.

The skill's main tool is `scripts/trace_claim.py`. It reads two small TOML files. The sources record lists each document with its path, sha256, version, title and access. The claim gives the proposer's statement and, for each passage it relies on, the lines and the exact words. The tool opens those lines and gives each cited passage one status:

| Status | When |
|---|---|
| withheld | the source or the lines are restricted, or a source's access was never recorded |
| unresolved | the file is missing or changed, the lines run past its end, or they hold bytes that are not text; a compiled copy and its original must be readable in full |
| rejected | the passage comes from a compiled copy whose words differ from its original's |
| verified | the quoted words are at the cited lines |
| mismatch | they are not; the packet shows what is there |

Only verified words are shown as the source's own wording. The claim's statement and any inference are always shown as proposed wording. **What the tool guarantees:** nothing it copies from restricted material reaches the packet, the console or an error. A withheld passage appears only as a count, and its source id, title, path, version, digest, locator, kind and text never enter the packet. A compiled copy of restricted material is restricted too. Errors name fields and positions, never a value, name or path from the inputs. Restricted material is checked only as recorded: if a restricted file, or a file with restricted lines, cannot be read in full, is not the recorded version, or ends before its restricted lines, the tool refuses and writes nothing. Two entries for the same file, by any path or hard link, are refused, and so is the same content recorded twice with different restrictions. A glossary or decision link into a file that holds restricted material, by any path or link or as a byte-for-byte copy, is reported as not resolving, whatever the file holds. **What it screens, best effort:** the claim author's own words (statement, inference, links, notes) and permitted text that happens to repeat restricted text. Before writing, it refuses any of them that repeats a restricted name, path or digest, or six restricted words in a row. The screen catches the common slips: different case, Unicode spelling or punctuation, `./` in a path, and words across adjacent restricted ranges. It cannot catch a paraphrase, so a person with access confirms the claim's own wording before the packet is shared.

An optional second tool, `scripts/extract.py`, finds candidate terms, claims and exceptions in one permitted document with spaCy's blank pipeline and the patterns a steward approved. It uses no trained model and no network. **Guaranteed:** spaCy never reads a restricted source, a compiled copy of restricted material, or the chosen document's restricted lines, and the report, console, errors and replay never carry restricted material the tool reads. **Screened, best effort:** other sources' restricted material inside the chosen document. A line that repeats another source's restricted text or holds a restricted name is withheld before spaCy reads it, and a pattern that repeats restricted material is refused. The screen matches text and cannot catch a paraphrase, so when the record holds restricted material from other sources, the report says a person with access must check the candidates before they are shared. Each candidate keeps its code-point and byte offsets in the original file, its lines and the patterns behind it, and `--replay` checks that its character and byte offsets both point to its text, at the same place, in the original file version the report names. Text is matched in its NFC form, built so that every match maps back to the original characters, so "café" written with a separate accent mark still matches. Where a block's NFC form cannot be built that way (decomposed Hangul, for one), the block is matched as written and listed for review. Overlapping matches with different labels are listed as ambiguous. A draft claim from the first candidate goes to `trace_claim.py` like any other. Without spaCy, the tool writes a report saying extraction was skipped and points to the manual route.

An interview transcript is a source too, with its speaker, attribution, date and scope. A claim that rests only on interviews is flagged as needing an authoritative source. The tool never approves a claim; its disposition stays with the claim's owner.

The skill's entry, `scripts/check_request.py`, runs the same request checks as ontology-engineering's coordinator, so a request gets the same route either way. `trace_claim.py` needs only Python 3.11 or later. `extract.py` also needs spaCy 3.8.21, fetched by uv on the command line; neither reads the network while it runs.

This README is for people. Agents read `SKILL.md`.

## Files

| Path | Who reads it | What it does |
|---|---|---|
| `SKILL.md` | the agent | The steps from recording sources to handing over the packet, and the rules for quotations, unreadable material, compiled copies, restricted evidence and interviews. |
| `scripts/trace_claim.py` | the agent | Traces one claim and writes the packet. Its docstring gives the command line, both file formats, the status rules and the exit codes. |
| `scripts/test_trace_claim.py` | the check script | Tests through the command line for each status, the exception, contrary evidence, interviews, restricted material and invalid input, plus every combination of the status rule, every overlap of restricted lines (CrossHair) and every short text of a small vocabulary for the leak rule. |
| `scripts/extract.py` | the agent | Finds candidate terms, claims and exceptions in one permitted document with spaCy rules, and replays a report's offsets. Its docstring gives the command line, the patterns format, the rules and the exit codes. |
| `scripts/test_extract.py` | the check script | Tests through the command line, with network calls refused: offsets that replay, a repeated mention, a separate accent mark, restricted lines that never reach spaCy, an ambiguous match, a draft claim the tracer verifies, and the skip without spaCy; plus every case of the permitted-lines rule (CrossHair) and of the normalization map. |
| `scripts/check_request.py` | the agent | Checks a request before discovery starts without the coordinator: the same route, allowed actions and stops as ontology-engineering's `route.py`. |
| `scripts/request.py` | `check_request.py` | A byte-identical copy of ontology-engineering's `request.py`, which holds the request formats, rules and exit codes. The repository's `scripts/test_shared_request.py` keeps it equal to the master. |
| `scripts/test_check_request.py` | the check script | A real discovery request through this entry and through the coordinator: the same route, a traced claim, and no change to the evidence. |
| `templates/sources.toml` | the agent and the source owner | The sources record to copy, with an original, a compiled copy and an interview transcript. |
| `templates/claim.toml` | the agent | The claim to copy, with a basis, an exception and contrary evidence. |
| `templates/patterns.toml` | the agent and the steward who approves the patterns | The patterns to copy for `extract.py`: a term, a claim cue and an exception cue. |
| `SOURCES.md` | maintainers | The decisions, specifications and tools the skill relies on, and how to check for updates. |
| `README.md` | you | This page. |

## How the checks are verified

The rule that picks a passage's status and the test for restricted lines are pure functions. CrossHair 0.0.118 with z3-solver 5.5.0.0 confirms both over all paths from `scripts/check.sh`: `test_trace_claim.status_rule` and `test_trace_claim.overlap_rule`. A test also checks all 64 combinations of the status rule's six facts.

The rule that picks which lines spaCy may read is a pure function too: `test_extract.permitted_rule` is confirmed over all paths for files of up to six lines and one restricted range, and a test checks every file of up to six lines with up to two ranges. A test also checks the normalization map on every text of up to four characters from an alphabet with separate and combined accents.

The leak rule works on words, which CrossHair does not settle. A test therefore enumerates every text of up to four words and every passage of one to four words from a five-token vocabulary, with windows of two and three words. That is 1,218,360 cases. Each result is compared with a word map written by hand, which shows that case and trailing punctuation do not hide a word. These are bounded checks, not a general proof.

## Status

- **Traces one claim** to permitted documents, compiled copies and interview transcripts, with its exception and contrary evidence.
- **Finds candidates locally** in one permitted original with spaCy 3.8.21's blank pipeline and approved phrases, with offsets that replay.
- **Open items:**
  - Text files only. A PDF, a scan or a workbook needs an extracted text copy, recorded as a compiled copy. Its words must then match an original the tool can read in full, so today such a copy is unresolved unless the original is text too.
  - A compiled copy must match its original word for word. A converter that changes markup (Markdown to plain text, for example) fails that comparison.
  - The screen of the author's own words is best effort. It catches six words in a row of restricted text, or all of a shorter restricted passage, and restricted ids, titles, paths, versions, digests and withheld speakers' names, each as a whole word: a restricted id S1 is found in "see S1." but not in a permitted id S10, and a name of punctuation alone, such as "!!!", is found wherever it appears. A very short title or version, such as "2", can make an unrelated packet refuse when the same word appears in it, so give restricted sources distinctive titles and versions. It does not catch a paraphrase.
  - One claim per run. Reconciling several sources and claims, and structured data, come later.
  - Local extraction: patterns are phrases only, one source per run. A sentence ends at spaCy's sentencizer punctuation, a blank line or a heading, so a list item without a full stop runs into the next line. A block longer than spaCy reads at once (1,000,000 characters) is not read; the report lists its lines for a person to check. Trained spaCy components, other local models and a comparison of routes are not part of this tool.
