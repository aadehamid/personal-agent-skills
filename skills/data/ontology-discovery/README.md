# ontology-discovery

An agent skill for the first step of ontology work: finding out what the sources actually say. It starts from one document or one interview the owner permits, and ends with a review packet for a person. The packet holds a proposed claim, its exception, any contrary evidence, and the original passages each one cites.

The skill has one tool so far, `scripts/trace_claim.py`. It reads two small TOML files. The sources record lists each document with its path, sha256, version, title and access. The claim gives the proposer's statement and, for each passage it relies on, the lines and the exact words. The tool opens those lines and gives each cited passage one status:

| Status | When |
|---|---|
| withheld | the source or the lines are restricted, or a source's access was never recorded |
| unresolved | the file is missing or changed, the lines run past its end, or they hold bytes that are not text; a compiled copy and its original must be readable in full |
| rejected | the passage comes from a compiled copy whose words differ from its original's |
| verified | the quoted words are at the cited lines |
| mismatch | they are not; the packet shows what is there |

Only verified words are shown as the source's own wording. The claim's statement and any inference are always shown as proposed wording. **What the tool guarantees:** nothing it copies from restricted material reaches the packet, the console or an error. A withheld passage appears only as a count, and its source id, title, path, version, digest, locator, kind and text never enter the packet. A compiled copy of restricted material is restricted too. Errors name fields and positions, never a value, name or path from the inputs. Restricted material is checked only as recorded: if a restricted file, or a file with restricted lines, cannot be read in full, is not the recorded version, or ends before its restricted lines, the tool refuses and writes nothing. Two entries for the same file are refused, and so is the same content recorded twice with different restrictions. A glossary or decision link into a file that holds restricted material, by any path or link or as a byte-for-byte copy, is reported as not resolving, whatever the file holds. **What it screens, best effort:** the claim author's own words (statement, inference, links, notes) and permitted text that happens to repeat restricted text. Before writing, it refuses any of them that repeats a restricted name, path or digest, or six restricted words in a row. The screen catches the common slips: different case, Unicode spelling or punctuation, `./` in a path, and words across adjacent restricted ranges. It cannot catch a paraphrase, so a person with access confirms the claim's own wording before the packet is shared.

An interview transcript is a source too, with its speaker, attribution, date and scope. A claim that rests only on interviews is flagged as needing an authoritative source. The tool never approves a claim; its disposition stays with the claim's owner.

The skill's entry, `scripts/check_request.py`, runs the same request checks as ontology-engineering's coordinator, so a request gets the same route either way. The tool needs only Python 3.11 or later; it reads no network and installs nothing.

This README is for people. Agents read `SKILL.md`.

## Files

| Path | Who reads it | What it does |
|---|---|---|
| `SKILL.md` | the agent | The steps from recording sources to handing over the packet, and the rules for quotations, unreadable material, compiled copies, restricted evidence and interviews. |
| `scripts/trace_claim.py` | the agent | Traces one claim and writes the packet. Its docstring gives the command line, both file formats, the status rules and the exit codes. |
| `scripts/test_trace_claim.py` | the check script | Tests through the command line for each status, the exception, contrary evidence, interviews, restricted material and invalid input, plus every combination of the status rule, every overlap of restricted lines (CrossHair) and every short text of a small vocabulary for the leak rule. |
| `scripts/check_request.py` | the agent | Checks a request before discovery starts without the coordinator: the same route, allowed actions and stops as ontology-engineering's `route.py`. |
| `scripts/request.py` | `check_request.py` | A byte-identical copy of ontology-engineering's `request.py`, which holds the request formats, rules and exit codes. The repository's `scripts/test_shared_request.py` keeps it equal to the master. |
| `scripts/test_check_request.py` | the check script | A real discovery request through this entry and through the coordinator: the same route, a traced claim, and no change to the evidence. |
| `templates/sources.toml` | the agent and the source owner | The sources record to copy, with an original, a compiled copy and an interview transcript. |
| `templates/claim.toml` | the agent | The claim to copy, with a basis, an exception and contrary evidence. |
| `SOURCES.md` | maintainers | The decisions, specifications and tools the skill relies on, and how to check for updates. |
| `README.md` | you | This page. |

## How the checks are verified

The rule that picks a passage's status and the test for restricted lines are pure functions. CrossHair 0.0.118 with z3-solver 5.5.0.0 confirms both over all paths from `scripts/check.sh`: `test_trace_claim.status_rule` and `test_trace_claim.overlap_rule`. A test also checks all 64 combinations of the status rule's six facts.

The leak rule works on words, which CrossHair does not settle. A test therefore enumerates every text of up to four words and every passage of one to four words from a five-token vocabulary, with windows of two and three words. That is 1,218,360 cases. Each result is compared with a word map written by hand, which shows that case and trailing punctuation do not hide a word. These are bounded checks, not a general proof.

## Status

- **Traces one claim** to permitted documents, compiled copies and interview transcripts, with its exception and contrary evidence.
- **Open items:**
  - Text files only. A PDF, a scan or a workbook needs an extracted text copy, recorded as a compiled copy. Its words must then match an original the tool can read in full, so today such a copy is unresolved unless the original is text too.
  - A compiled copy must match its original word for word. A converter that changes markup (Markdown to plain text, for example) fails that comparison.
  - The screen of the author's own words is best effort. It catches six words in a row of restricted text, or all of a shorter restricted passage, and restricted ids, titles, paths, versions, digests and withheld speakers' names, each as a whole word: a restricted id S1 is found in "see S1." but not in a permitted id S10. A very short title or version, such as "2", can make an unrelated packet refuse when the same word appears in it, so give restricted sources distinctive titles and versions. It does not catch a paraphrase.
  - One claim per run. Reconciling several sources and claims, and structured data, come later.
