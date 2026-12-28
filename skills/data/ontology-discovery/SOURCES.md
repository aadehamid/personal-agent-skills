# Sources

This file lists what the ontology-discovery skill draws on: what the skill took from each, the version or date used, and how to check for a newer one. Agents do not read it. All text in the skill is our own wording.

## 1. The owner's decision

- **What it is:** `docs/decisions/2026-12-21-ontology-claim-trace.md` in this repository, with the owner's words and the recommendations they approved in its answers file.
- **What the skill took:** discovery proposes and never approves; a proposal keeps source locations, conflicting interpretations and unsupported claims; source statements stay apart from inference; originals stay authoritative over compiled copies; permissions apply to excerpts, with denial when authority is unknown; a claim shows its permitted evidence and counterevidence without exposing restricted information.
- **How to check for an update:** read `docs/decisions/README.md` for a later record that changes the skill's scope.

## 2. The owner's approval of spaCy

- **What it is:** `docs/decisions/2026-12-21-ontology-local-extraction.md` in this repository.
- **What the skill took:** the approval to fetch a pinned spaCy through uv, and the design of `scripts/extract.py`: spaCy's blank pipeline with rules only, permission before processing, offsets in the original file, and the manual route without spaCy.
- **How to check for an update:** read `docs/decisions/README.md` for a later record that changes local extraction.

## 3. The coordinator's request checks

- **What it is:** `skills/data/ontology-engineering/scripts/request.py` and `route.py` in this repository, and the routing decision `docs/decisions/2026-12-21-ontology-request-routing.md`.
- **What the skill took:** `scripts/request.py`, copied byte for byte, so `check_request.py` routes a request exactly as the coordinator does; the interview companion offer (`grill-with-docs` with consent, a manual record without it); and `templates/interview-record.md` for a transcript written by hand.
- **How to check for an update:** the repository's `scripts/test_shared_request.py` fails when the copy differs from the master. After editing the master, copy it here.

## 4. Quotation matching

- **What it is:** the knowledge-ingest skill's `cli/kb/quotes.py` in this repository.
- **What the skill took:** the rule that a quotation starts and ends on word boundaries, with the same opening and closing punctuation (`OPEN_OK`, `CLOSE_OK` in `trace_claim.py`, `_OPEN_OK` and `_CLOSE_OK` there). `kb quotes` searches a whole source; `trace_claim.py` looks only at the cited lines, because a reviewer opens the locator. It does not fold case or punctuation: a changed character is a mismatch.
- **How to check for an update:** when a pull request changes the boundary characters in `quotes.py`, compare them with `trace_claim.py`.

## 5. The owner's decisions on reuse

- **What it is:** `docs/decisions/2026-12-22-ontology-reuse-question.md` in this repository, and the ontology skill's `references/external-ontologies.md`, which holds the rules for surveying and mapping public vocabularies.
- **What the skill took:** compare definitions, scope, licence and version before proposing a term; a label match is not enough; a registry's listing is a lead; map only between things of the same kind; a gap is a finding with its evidence.
- **How to check for an update:** when a pull request changes the rules in `external-ontologies.md`, compare them with the docstring of `scripts/reuse.py`.

## 6. The owner's decisions on classifications

- **What it is:** `docs/decisions/2026-12-22-ontology-classification-views.md` in this repository.
- **What the skill took:** compare the views that answer the project's questions; keep each classification with its relation, context and evidence; flag a second parent for review; keep competing definitions in their context; judge readiness for each use.
- **How to check for an update:** read `docs/decisions/README.md` for a later record that changes how discovery classifies.

## 7. The owner's decisions on qualifiers

- **What it is:** `docs/decisions/2026-12-22-ontology-claim-qualifiers.md` in this repository.
- **What the skill took:** keep every qualifier that can change an answer; keep effective time, recorded time and the day evidence became available apart; leave what a limit reaches, and an unclear date, to a person; name where a trained parser could help.
- **How to check for an update:** read `docs/decisions/README.md` for a later record that changes how discovery treats qualifiers.

## 8. The decision on document files

- **What it is:** `docs/decisions/2026-12-24-document-evidence.md` in this repository.
- **What the skill took:** a claim quotes the original file, read again at each check; hidden parts are counted and shown only when the record includes them; a machine's reading of a scan stays unresolved.
- **How to check for an update:** read `docs/decisions/README.md` for a later record that changes how discovery reads files.

## 9. Tools

| Tool | Version | Where used | What was taken |
|---|---|---|---|
| Python, https://www.python.org/ | 3.11 or later (`tomllib`) | `scripts/trace_claim.py`, `scripts/check_request.py`, `scripts/extract.py`, `scripts/workbook.py`, `scripts/reconcile.py`, `scripts/reuse.py`, `scripts/terms.py`, `scripts/views.py`, `scripts/qualifiers.py`, `scripts/score.py`, `scripts/glossary.py`, `scripts/claim_index.py`, `scripts/read_around.py` | The standard library: `tomllib`, `hashlib`, `json`, `unicodedata`, `bisect`, `re`, `zipfile`, `xml.etree`, `decimal`, `datetime`. `extract.py`, `workbook.py`, `reconcile.py` and `terms.py` also use the optional packages listed in this table. |
| CrossHair, https://crosshair.readthedocs.io/ | 0.0.118, with z3-solver 5.5.0.0, the pins in the repository's CrossHair decision record | `scripts/test_trace_claim.py`, `status_rule` and `overlap_rule`; `scripts/test_extract.py`, `permitted_rule`; `scripts/test_workbook.py`, `treatment_rule`; `scripts/test_reconcile.py`, `outcome_rule`; `scripts/test_reuse.py`, `standing_rule`; `scripts/test_terms.py`, `admitted_rule`; `scripts/test_views.py`, `standing_rule`; `scripts/test_qualifiers.py`, `days_rule` and `reading_rule`; `scripts/test_score.py`, `covering_rule` | The checker that confirms these contracts over all paths, run by the repository's `scripts/check.sh`. |
| spaCy, https://spacy.io/ | 3.8.21 (released 9 December 2026), MIT licence; wheels for Python 3.10 to 3.15 | `scripts/extract.py`, `scripts/terms.py` and their tests | `spacy.blank`, the `sentencizer`, the `span_ruler` with phrase patterns matched on lower case, and the `PhraseMatcher` with the tool's own word splitting. No trained pipeline or model download. Optional: without it, `extract.py` reports that extraction was skipped. |
| rdflib, https://rdflib.readthedocs.io/ | not pinned, as in the ontology skill's checks; the matcher file names the version that built it | `scripts/terms.py`, `scripts/test_terms.py` | The Turtle parser and the SKOS, OWL and DCMI Metadata Terms namespaces. Optional: without it, no matcher is built. |
| SKOS Reference, https://www.w3.org/TR/skos-reference/ | W3C Recommendation, 18 August 2009 | `scripts/terms.py` | The label properties, and the rule that a concept has at most one preferred label in each language, checked for the profile's language and its regional forms. |
| openpyxl, https://openpyxl.readthedocs.io/ | 3.1.5 (released 28 June 2024), MIT licence, with its one dependency et-xmlfile 2.0.0 (MIT) | `scripts/workbook.py`, and through it `scripts/reconcile.py`; `scripts/test_workbook.py`, `scripts/test_reconcile.py` | `ExcelReader` and its package reader, to find the sheets, the calendar and the parts that the workbook itself links to; the built-in number formats; and `Translator`, for a shared formula. `workbook.py` reads the cells, strings, number formats, merged ranges, comments and a sheet's links to its other parts from the file itself, because openpyxl drops every link of a sheet when it cannot read one, moves a hyperlink into a cell, drops a formula that a merged cell covers, accepts an index that points nowhere and rounds early dates. Optional: without it, `workbook.py` reports that the workbook was not read. |
| GLiNER2, https://github.com/fastino-ai/GLiNER2 | gliner2 2.2.2 with the model fastino/gliner2-large-v1 at d7aa8a2850d175a9227ff80358ea380723d03ad2, both Apache 2.0; with torch 2.9.1 (BSD-3-Clause), transformers 4.57.6 (Apache 2.0), protobuf 7.37.1 (BSD-3-Clause), sentencepiece 0.2.3 (Apache 2.0) and tiktoken 0.14.0 (MIT), the versions it was tried with | `scripts/find_exceptions.py` | `from_pretrained` on a local folder, and `classify_text` with three described classes. Optional. The report names the version and the digest of the model file. |
| Nemotron 3.5 Decision 8B, https://huggingface.co/ggml-org/NVIDIA-Nemotron-3.5-Decision-8B-GGUF | the Q4_K_M file at be8a762f2ec4572a4e1498fd080c122e4cdbda04. That page says Apache 2.0, and NVIDIA's own says OpenMDW 1.1: read NVIDIA's terms before company use | `scripts/find_exceptions.py` | The question about an exception, answered as a number from 0 to 1. Optional. Any decision model with the same form of answer can take its place, once it is measured. |
| llama.cpp, https://github.com/ggml-org/llama.cpp | 1.2.0, build b13368, MIT licence; 1.0.0 cannot load the model | started by a person, beside `scripts/find_exceptions.py` | Its server and the address `/v1/systemone`. The tool does not start it. |
| pypdf, https://pypdf.readthedocs.io/ | 7.4.2, BSD-3-Clause licence, written in Python only and without dependencies from Python 3.11 on | `scripts/documents.py`, `scripts/test_documents.py` | `PdfReader` and `extract_text` in its plain mode, with its hook for drawing commands, to find invisible text. Optional: without it, no PDF is read. A new pin can change the order or the breaks of lines. The digest of the reading then differs, and each PDF source has to be recorded again. |
| Office Open XML, ECMA-376, https://ecma-international.org/publications-and-standards/standards/ecma-376/ | the transitional form that Word and PowerPoint save by default | `scripts/documents.py` | The elements for paragraphs, tables, runs, tracked changes, hidden text and its styles, notes, comments and slides. |
| WebVTT, https://www.w3.org/TR/webvtt1/ | the W3C's text of the format | `scripts/documents.py` | The header, cues, times, voice tags and notes of a transcript. |
| grill-with-docs and wayfinder, https://github.com/mattpocock/skills | not pinned; a route pins the version the tools profile lists | offered by `scripts/check_request.py` through `request.py`, and by `SKILL.md` for a definition conflict or a word with several meanings | The interview companion offered for a focused expert interview, and the one offered for a decision that spans sessions. Optional: the skill works without them. |

How to check for updates: read the CrossHair decision record for a new pin, and the routing decision for a change to the companions offered. For spaCy, read its release notes (https://pypi.org/project/spacy/#history); a new pin changes the version here, in the docstrings of `extract.py`, `terms.py`, `find_exceptions.py`, `test_extract.py`, `test_terms.py` and `test_find_exceptions.py`, in `SKILL.md`, in `README.md`, in `templates/patterns.toml` and in the repository's `scripts/check.sh`, and the tests must pass with it. For the two models of `find_exceptions.py`, measure a new version on documents with a key before you change it here, because the marks depend on it. For openpyxl, read its change log (https://openpyxl.readthedocs.io/en/stable/changes.html); a new pin changes the version here, in the docstrings of `workbook.py`, `reconcile.py` and their two test files, in `SKILL.md`, in `README.md` and in `scripts/check.sh`. Check that `ExcelReader.read_manifest`, `read_workbook` and the parser's `find_sheets` and `rels` still work as `Package` in `workbook.py` uses them.
