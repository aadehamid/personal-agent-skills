# Surveying and reusing public ontologies

Serves Step 0, and the external mappings applied at later steps (Steps 5 and 7). Read it at Step 0, when applying a mapping, and whenever the user asks whether an existing ontology, vocabulary or code list covers part of the scope.

## Where to look

**Start with the research the project already holds.** Before any search, look through the owner's inputs and the project's earlier decisions for documents that name a reusable ontology, vocabulary, standard or code list. List each candidate in the table "Candidates the project already names" of `templates/survey-register.md`, with every document that names it, what each decides, and any disagreement. Add the documents checked to the note of `inputs.reusable_vocabularies` in `requirements.yaml`, beside what the note says about a gap.

- **Assess every candidate against the publisher's copy**, whatever a document decides. The survey table then holds the treatment that the owner, or a recorded delegation, approved and why, and cites any document it departs from. When the choice is unresolved, or would change a recorded decision, give the owner the evidence and your recommendation (`governance.md`, rules 4 to 6 and 10 to 12).
- **Run the searches below as well.** *Why:* in one project, the research files and the registry searches each found candidates that the other missed.

Then look in these places:

1. Sector standards bodies: code lists and data-exchange standards (product codes, item identifiers, circulation protocols).
2. Published domain ontologies: GitHub, ontology portals, and the registries below.
3. Registries and authority files: legal entities and their ownership (for example GLEIF Level 2), places, standard identifiers.
4. W3C and community vocabularies: ORG, PROV-O, P-Plan, DCAT, OWL-Time, QUDT, SOSA/SSN.

Search the web for the domain plus "ontology", "OWL", "vocabulary" and "code list".

**In new work, no permission is needed to search public vocabularies online and to read the definitions and licences they publish.** Any other fetch, such as another document of a publisher, needs a `network` grant. Send only the general term ("invoice", "loan"), never text from a source or a name that a source restricts. When the owner said to stay offline, run none of them, on this machine or another: record each row as "not run (the owner said to stay offline)" with the date and the query terms, and list it as an open item. Step 0 stays open, and "Offline" below says which steps may go on. Only the owner's later yes opens these searches, not a working connection.

### The registries to search

Search all four core registries for the domain's main nouns and record each search in the registry-search table of `templates/survey-register.md`: the registry, the date, the query terms, and the hits by name, or "no hits". Each hit worth assessing then gets its own row in the survey table. A registry's listing is a lead; assess the source itself (below).

**Offline.** An **open search** is any search in the registry-search table of `templates/survey-register.md` (the four core registries below, the required web search in "Where to look", each further registry below that fits the domain, and any other search recorded in that table) in one of three cases: the owner ruled it out by saying to stay offline; somebody tried the web, registry or other recorded query and it ended in an error; or, for a registry, the endpoint test below failed and no working endpoint could be found. Record a failed query or failed endpoint test as "not run (offline)" with the date, the error and the query terms you would use, and one the owner ruled out as "not run (the owner said to stay offline)" with the date and the terms. A search that nobody has tried and that the owner has not ruled out is not an open search; it is unfinished work of Step 0. A search that completed and found nothing is recorded as "no hits" and is complete, not an open search. List each open search as an open item (`governance.md`, rule 14). The "Done when" below is then not met, so Step 0 stays open with that reason.

- **Steps 1 to 9 may start, and close on their own gates**, while open searches are the only work of Step 0 still open. A source, licence or treatment that the "Done when" below still asks for is other work, and stops them. *Why:* a mapping found later is applied at its own step (rule 1), and a registry can stay down for months while nobody on the project can bring it back.
- **While a search is open, do not record that no existing ontology covers an area or a term** (rule 8). A gap in the project's own evidence, such as a process without a measure, is still recorded. Mapping to a term that was read stays possible. A new term that no mapping settles may be drafted as proposed, and its record says that the comparison is not finished.
- **Step 10 needs Step 0 closed, or the owner's recorded decision to release without the open searches.** That decision is possible only while open searches are the only work of Step 0 still open. It names each search and each term whose comparison is not finished, and the release lists them under "Known gaps" (`release.md`, rule 18). It covers one release: for that release, Step 0's gate counts as met wherever a rule asks for every step's gate, and the next release needs the searches or a new decision. *Why:* until the release, a term can still change when a search finds something; a released IRI is permanent.
- **Where you may search, try each open search again** at the start of each of Steps 1 to 10, and once more before you ask anybody to approve a release or its candidate, and date each try in its row. A change to a released ontology tries them before its plan (`ontology-change`, step 2). You may not search while the owner's instruction to stay offline stands, which only the owner's later yes ends, nor in a change to a released ontology without a `network` grant.
- **When a search runs,** fill its row, assess its new hits, and look again at the proposed terms and at each term that the owner's decision named. Where a person ruled on a term and the comparison listed this search as not run, ask for that ruling again, also when the search found nothing, because its evidence changed (`ontology-discovery`, step 6). Close Step 0 when its gate is met. A hit nobody has assessed yet is other work, so the steps above wait for it. Bring the "Known gaps" of a release or candidate in preparation up to date, also when the search found nothing: that is a change to it. What a result changes goes back through the gates of the steps it touches, and a release or candidate that changes after its approval needs the approval again, with or without the release gate (`release.md`). A released package stays as it is (`release.md`, rule 10): what the result changes there goes into the next release.

When the build's own network blocks a registry that the internet can reach, the search may run on another machine, such as the owner's computer; note where it ran beside the registry's name in the row.

| Registry | What it holds | How to search it |
|---|---|---|
| Linked Open Vocabularies (LOV), https://lov.linkeddata.es/ | Reusable RDF vocabularies with curated metadata: versions, who maintains them, and which vocabularies reuse which | The REST API: `https://lov.linkeddata.es/dataset/api/v2/vocabulary/search?q=<term>` for vocabularies and `.../api/v2/term/search?q=<term>` for terms (the vocabulary search last checked 2026-11-27, the term search 2026-11-24). The older documented path `/dataset/lov/api` returned 404 that day, and the vocabulary search page showed no results for 7 of 8 terms the API found, so record the API search |
| BARTOC, https://bartoc.org/ | Knowledge organization systems of every kind (thesauri, classifications, subject headings, ontologies), any subject and language | `https://bartoc.org/api/voc/suggest?search=<term>&limit=100` (last checked 2026-11-24). `/api/voc?search=` ignored the term that day: every query returned the same list. On 2026-12-27 the site did not answer, from two networks |
| Open Knowledge Graphs, https://openknowledgegraphs.com/ | Ontologies, vocabularies, taxonomies, data standards and semantic software, drawn from Wikidata and refreshed daily | The site's search runs in the browser; the API `https://api.openknowledgegraphs.com/ontologies?q=<term>&limit=100` answers (last checked 2026-11-24, when it reported a text-only mode with its semantic search paused; note it beside the registry's name in the row when it says so) |
| DBpedia Archivo, https://archivo.dbpedia.org/ | Archived versions of web ontologies, checked for new versions several times a day, each with a star rating for retrievability and quality tests | It has no keyword search: filter its full list of ontologies by name and IRI (last checked 2026-11-24, when the root URL led to the list). Its `/info` page lists every archived version with its tests; `https://archivo.dbpedia.org/download?o=<ontology IRI>&f=<ttl, owl or nt>` fetches the latest archived version in that format (owl when `f` is left out). On 2026-12-27 its certificate did not name `archivo.dbpedia.org`. When the certificate check fails, leave it on. If the search then cannot run, follow "Offline" above and note the certificate error |

*Why these four:* LOV and Archivo cover RDF vocabularies, BARTOC covers thesauri and classifications that never became RDF, and Open Knowledge Graphs adds standards and tools. Cite the Archivo version you read, from its `/info` page, when the publisher's own copy can change under the same IRI (rule 7). A star rating says the file loads and passes Archivo's tests; it says nothing about fit or licence.

**Before you search a registry, test its endpoint with two terms: one it must match, such as "ontology" or "vocabulary", and one other.** An error (a 404, a 5xx or an HTML error page), no results for the term it must match, or the same results for both terms means the endpoint has moved or broken: find the current one on the registry's own site and note it beside the registry's name in the row, and record no search through the broken one. When no working endpoint can be found, the search is not run, as under "Offline" above. Once the endpoint passes, a domain term that returns nothing is "no hits". *Why:* a broken endpoint either returns nothing, which reads as a search with no hits, or returns the same list for every term, which reads as real hits for every term.

**Check each hit against the term before you count it.** Drop a match on part of another word ("art" inside "chart") and a match on only one word of a multi-word query ("data and metadata" matching "and"). Keep a match on another form of the term: a plural, or a label written in CamelCase or with hyphens or underscores ("DataCatalog" for "data catalog"). *Why:* a registry's raw count includes the false matches and overstates what exists, and a strict string match would drop the real ones.

**Also search each of these that fits the domain,** and record it in the same table:

| Registry | What it holds | Fits |
|---|---|---|
| Research Data Alliance Metadata Standards Catalog, https://rdamsc.bath.ac.uk/ | Metadata standards. It replaced the RDA Metadata Standards Directory, which says the catalog superseded it and that the directory is no longer maintained (checked 2026-11-27) | Any domain that publishes datasets |
| BioPortal, https://bioportal.bioontology.org/, and other installations of OntoPortal, https://ontoportal.org/ | Ontologies loaded into a portal, with search and mappings between them | Biomedical domains for BioPortal, which its site, https://www.bioontology.org/, calls a repository of biomedical ontologies; for other domains, OntoPortal's list of its other installations |
| W3C SKOS Datasets wiki, https://www.w3.org/2001/sw/wiki/SKOS/Datasets | A community list of thesauri and classifications published in SKOS | Any domain; the page was last edited on 3 July 2018 (checked 2026-11-27), so check each entry's own site for a current version |

**Cite each resource from its publisher's own copy, never from what a registry, an aggregator or a catalogue says about it.** An archived copy, such as an Archivo version, may pin the exact file you read, beside the publisher's citation, with its version and date (rule 7). *Why:* a listing can be stale or wrong about version and licence, and only the publisher's copy is authoritative.

**A source's host may refuse automated readers.** A bot-protection page, such as one that says "Access Denied", is a refusal even when it comes with HTTP 200, so never record its text as the source. Where the host's terms allow it, read the source in a browser on another machine, such as the owner's computer, or ask the owner to fetch it. On a code host such as GitLab or GitHub, list the file names and paths through the host's documented REST API rather than its web pages. Note the machine and the commit or release you read in the source's row of the survey table. Where the terms do not allow it, ask the publisher or the owner for a copy, or record the gap as a finding (rule 8). Until the source is read, or ignored by a decision that names it ("Choose one treatment"), its row says "not checked" and why, and Step 0 stays open. That is other work in the sense of "Offline" above, so the later steps wait for it.

### Collect an external research result

The agent submitting a browser research query owns it until capture or confirmed failure. Record the exact query, submission time and the run handle or result URL once the tool accepts it. Tell the owner the expected finish time. If no estimate is available, give the time of the next check.

Name who monitors the run. The submitting agent monitors by default. The monitor checks the recorded run about every 30 seconds unless the tool specifies another interval or reports completion directly. If another agent is monitoring, the submitting agent checks for the result two minutes after the expected finish time or at the next check time given to the owner.

Read the tool's completion indicator before recording an answer as final. A partial answer or a failed status request leaves the run open. If the run is active or its status is unknown 15 minutes after submission, report its last known status, handle and remaining work. Continue to track that handle. Treat these intervals as defaults and use the task's deadline or the provider's limits when they differ. Retry a confirmed failed or cancelled run as a new attempt with its own handle and submission time.

When the recorded run completes, save its handle, result URL, query, answer, linked sources and completion time. Read the primary sources for claims the build uses. Close the agent's research tab after saving the result when the tab is no longer needed. When a run fails or is cancelled, record the reported status and error before closing the tab. Report the outcome and any evidence gaps without waiting for a status request.

### Standards behind restricted access

Separate the strength of the evidence from permission to use the copy. For a standard, record the issuing body, edition or dated revision, clause, exact copy used and access date. Before treating a reproduction as evidence from the issuing body, verify both:

- **Wording.** Compare the clause with the identified edition. If you cannot read that edition, obtain written confirmation through the issuing body's official channel or from a custodian the issuing body identifies as holding that edition. Verify the custodian's authority through the issuing body. The confirmation must identify the edition and the exact passage in the copy. A copy provider's statement alone does not verify its copy.
- **Conditions.** Check whether the claim depends on a condition, exception, definition or cross-reference. Use the edition or confirmation from the same verified authority to establish which of these apply. Read each part that affects the claim before accepting the reproduction as evidence for it. Confirmation of the words in an excerpt proves only its wording.

Record the evidence for both checks and cite the standard and the copy. When either check remains open, use the copy only for what its own author establishes. Treat a restatement as evidence from its author and use the project's evidence order. Use a sales page or sample to locate the standard or establish only what the page itself says about edition and scope.

Before extracting or quoting a passage, check the work's licence and the terms of the host supplying the copy. Record the licence or other documented permission, the host terms, any attribution and the permitted use. Check automated access, quotation and redistribution separately when the build uses them. Public access can support reading while leaving quotation or redistribution restricted. When a required use lacks a verified basis, link to the source as a research lead and find evidence the build can use. Hold the claim if the remaining evidence does not meet its required tier.

## Common vocabularies to check where they fit

Some vocabularies recur across industries. Check each one whose topic your scope touches, and give it a row in the survey register with its treatment; one your scope does not touch needs no row. Read each one's licence at its publisher before you map to it (rule 4). The ones marked **map by code only** are not published as RDF, or their terms restrict copying: map to them by identifier (rule 3, and "Choose one treatment" below), and never import them.

| Topic | Vocabulary | Publisher | Licence, as published (read it again before use) |
|---|---|---|---|
| Statistics | SDMX (Statistical Data and Metadata eXchange), ISO 17369 | The SDMX sponsor organisations, https://sdmx.org/ | sdmx.org states no licence for the standard, and its footer reads "All rights reserved" (read 2026-11-27). Confirm its terms with the publisher before you map to it. **Map by code only** |
| Financial reporting | IFRS Accounting Taxonomy | IFRS Foundation, https://www.ifrs.org/issued-standards/ifrs-taxonomy/ | Free for professional use (preparing, auditing or advising on reports); a licence is needed for commercial use, such as building it into software for others (the taxonomy page, read 2026-11-27). Read its licensing terms and conditions, https://www.ifrs.org/content/dam/ifrs/about-us/legal-and-governance/legal-docs/taxonomy/taxonomy-terms-and-conditions.pdf, before any commercial use, mapping included. **Map by code only** |
| Products and services | UNSPSC (United Nations Standard Products and Services Code) | United Nations Development Programme (UNDP), which owns it, https://www.undp.org/unspsc | UNDP calls it an open standard, and the current version can be downloaded at no cost (read 2026-11-27). Not published as RDF: **map by code only** |
| Products | GS1 Global Product Classification (GPC) | GS1, https://www.gs1.org/standards/gpc | The GPC page states no terms (read 2026-11-27): read GS1's terms before use. **Map by code only** |
| Skills and occupations | ESCO (European Skills, Competences, Qualifications and Occupations) | European Commission, https://esco.ec.europa.eu/ | Free to download in all 28 ESCO languages; the download page states no licence (read 2026-11-27), so read the Commission's legal notice, https://commission.europa.eu/legal-notice_en, before you map to it |
| Data catalogues | DCAT-AP (DCAT Application Profile for data portals in Europe), version 3.0.1 | SEMIC, Interoperable Europe, European Commission, https://semiceu.github.io/DCAT-AP/ | CC BY 4.0 (read 2026-11-27) |
| Tabular data | CSV on the Web (CSVW): the Metadata Vocabulary for Tabular Data, namespace `http://www.w3.org/ns/csvw#`, and the Model for Tabular Data and Metadata on the Web | W3C, https://www.w3.org/TR/tabular-metadata/ and https://www.w3.org/TR/tabular-data-model/ (both Recommendations, 17 December 2015) | A W3C vocabulary: use it by IRI (rule 2) |

*Why:* these topics (statistics, financial reporting, products, skills, catalogues, tables) turn up in many domains, and a survey that searches only the domain's own words misses them. Two are European (ESCO and DCAT-AP); look for the national or sector equivalent where your scope lies elsewhere.

## Assess each candidate

| Point | Question |
|---|---|
| Scope fit | Which of your competency questions or concepts does it cover? |
| Licence | May you link to it, copy terms, redistribute? Read the licence or end-user agreement itself, not a summary. Where it travels only inside a download or behind a sign-in, read it there, and quote the notice and attribution it requires in the register. |
| Governance of its code lists | Who may change each code list: only its publisher, any adopter by adding values, or each adopter freely? Write "not stated" where the source does not say. |
| Maintenance | Date and version IRI of the last release; who maintains it? |
| Upper ontology | Does it pull in BFO or another foundation you would also have to adopt? |
| Size | How much of it would you never use? |

## Choose one treatment

- **Map (the default).** Keep your own term and record its correspondence. Use `skos:exactMatch` for concepts that can substitute for each other across retrieval uses. Use `skos:closeMatch` for concepts that can substitute for each other in some retrieval uses. Decide which mappings enter the release graph under rule 10.
- **Import:** only a small, stable, openly licensed source you would otherwise rebuild term for term.
- **Ignore:** record why. *Why:* nobody repeats the search. The owner, or a recorded delegation, may also ignore a source that nobody could read. That decision names the source, and its reason says that it was not read. Step 0 then no longer waits for that source. Where nothing else covers an area that it might cover, the finding names it as not read (rule 8).

**Map by code only** is a limit on Map, not a fourth treatment: the external code goes on your node as an identifier with `rdfs:seeAlso` to its record (rule 3), and none of the source's terms, labels or structure is copied in. Use it for a source that is not published as RDF, or whose terms restrict copying.

## Rules

1. **Record every source in a register:** coverage, licence, version, treatment, and the step where you apply it. For a source you ignore, the treatment and its reason are enough; write "not needed (ignored)" in the other cells. Apply each mapping at its step, not all at once. *Why:* a mapping needs the local concept it points from, which a later step builds.
2. **Use W3C vocabularies by IRI**, without importing them (`org:Role`, `prov:Activity`). *Why:* consumers read them with no mapping, and the import brings nothing a question needs.
3. **Map a registry by identifier:** the registry ID as an identifier on your node, with `rdfs:seeAlso` to its record. Where the registry lacks the relation you model, say so in a note. *Why:* the identifier is checkable, and the note stops a reader expecting a registry relation that does not exist.
4. **Check what a standard's licence allows before you map to it.** Pointing to a code by its identifier uses a standard without changing it; copying its code lists into the ontology may need its legends, or be forbidden. *Why:* many sector standards license use but not modification or derived works.
5. **Map only between things of the same kind.** A business process is not a BFO-typed class of logistics process, facility or shipment; a SKOS match between them claims a meaning match no source checks. Park such a mapping with a trigger (a concept layer of the matching kind, or a consumer that needs the external terms). *Why:* a cross-kind match is read as equivalence.
6. **Park a mapping that has no local concept to point from yet,** with a trigger naming the concept or module that will bring it. *Why:* a mapping without a local end cannot be stated.
7. **Cite each mapped source with its version or version IRI and the date you checked it.** *Why:* external ontologies change, and a mapping is correct only against the version you read.
8. **Record a gap as a finding when nothing covers an area; never stretch a neighbouring ontology to fill it.** *Why:* public ontologies often cover one part of a sector well and leave the rest bare, and a stretched mapping misleads.

## Record mappings as SSSOM

Keep every mapping to another vocabulary as a row in an SSSOM/TSV file (Simple Standard for Sharing Ontology Mappings, [sources](../SOURCES.md)), beside the module it maps from. Start from `templates/mappings.sssom.tsv`.

9. **One row per mapping, with its justification and who made it:** `subject_id`, `predicate_id`, `object_id` and `mapping_justification` on every row, `author_id` as a role, `confidence` from 0 to 1, and a `comment` that says what tells the two terms apart when the match is not exact; `scripts/check_sssom.py` fails a non-exact match without one. *Why:* a mapping without its justification and confidence reads as certain, and SSSOM posits there can be no mapping without a justification.
10. **Choose which mapping assertions enter the graph.** Emit a SKOS mapping only when both ends are intended to be SKOS concepts. The SKOS schema can infer that type at both ends, including an end that is also an OWL class. Keep an approximate correspondence between OWL classes in the SSSOM table when you intend only a recorded mapping. A graph can use `rdfs:seeAlso` for navigation. Pin the SSSOM table in a decision and identify the rows approved as graph assertions by subject, predicate and object. Mark the remaining rows as metadata only. A decision can cover a whole table when all rows share the same treatment. Keep rejected rows in the table only. Verify the decision at the [release gate](release.md#tests-every-release-carries). [SKOS S19, S20, S39, S40 and S42](https://www.w3.org/TR/skos-reference/#mapping)

    Reserve formal class or identity axioms for a recorded decision about their entailments. `scripts/check_sssom.py` accepts SKOS mapping predicates and `rdfs:seeAlso` by default. A reviewed exception needs `--allow-predicate`. Record a rejected candidate with `predicate_modifier: Not`.
11. **Say how each mapping was found:** `semapv:ManualMappingCuration` for a person's judgement; a matcher's justification (`semapv:LexicalMatching`, or with `sssom_version: 1.1` a value such as `semapv:StructuralMatching`) for a candidate a tool proposed, then `semapv:MappingReview` once a person has checked it. A candidate a language model proposed has no released justification of its own yet (the development branch's `semapv:LLMBasedMatching` is in no release), so record it as `semapv:UnspecifiedMatching` with the model named in `mapping_tool`. *Why:* a tool's candidate is not a decision; the human gate in `quality.md` applies to mappings too.
12. **Pin the other vocabulary's version** in `object_source_version`, in the metadata block or on every row (rule 7; the check fails a set that states it in neither), and run `scripts/check_sssom.py` on every `*.sssom.tsv` the project keeps from its check script; `templates/check.sh`, section 2b, has the lines.


### Review candidate alignments

For large mapping sets, use an aligner such as LogMap to suggest pairs. Pin both input vocabulary versions and record the aligner version and settings. Keep the suggested endpoints, relation and score in a working table. Use scores to order review. Keep the tool's score separate from the reviewed mapping confidence.

Compare each proposed pair against the pinned definitions, scopes and entity types. Check the relation and its direction. Record the reviewer's decision and rationale for the actual pair and relation. Put approved rows in the release's SSSOM table with `semapv:MappingReview` for reviewed tool suggestions and identify the reviewer. Record an explicitly rejected row with rule 10's negative modifier if the rejection belongs in the released table. Keep pending rows in the working table.

When the project uses candidate alignment, add its disposition comparison to section 2b of the project check script. Run it after the SSSOM format check and before using the rows for graph emission. Compare every proposed publication row with the independently recorded review by its ordered subject, predicate and object and its positive or negative disposition. Test unreviewed rows at different scores, a rejected row changed to positive and a reversed mapping. Verify the separately approved graph emissions under rule 10.

## Copies, counts and code lists

13. **Keep a vendored copy of a third-party source exactly as published, where its licence allows a copy to be kept.** Exclude it from the project's word sweeps and redaction scripts by an exclusion in each script, with a test that the copy is untouched. Before each release, and whenever you re-read the source's version (rule 7), compare the copy with a fresh one from the publisher, sheet by sheet and cell by cell for a workbook. Record every difference, then restore the publisher's text in the copy and fix whatever changed it; the copy matches again before the step or release closes. *Why:* a sweep that replaces a word across the repository edits the vendored file too, and the copy then no longer matches the publisher's, which only a cell-by-cell comparison shows.
14. **Before each release, count the cited external elements from the built ontology, never from a note.** Re-verify each cited element by its identifier against the publisher's copy, and state the count the check found. *Why:* a note's count drifts as concepts are added and removed, while the built files say what is cited.
15. **Map to a code list according to who may change it.** A list only its publisher changes: map to any of its values. A list adopters may extend by adding values: map only to the values its publisher lists, never to an adopter's addition. A list each adopter may change freely, or one whose governance is "not stated": do not map a concept that must mean the same for every adopter to it; give it the identifier and `rdfs:seeAlso` only (rule 3), with a note. *Why:* a value an adopter may change carries no shared meaning, so a mapping to it says nothing a second adopter can rely on.

The reference framework's own register entries (its cited elements and the copy the project keeps) are in `templates/survey-register.md`, "Reference framework", and Step 0 of `foundations.md`.

## Done when

Each candidate that the owner's inputs or the project's earlier decisions name has a row in the register's candidate table, with every document that names it, what each decides and any disagreement, and a row in the survey table with its approved treatment, or the candidate table says "None named" and lists the documents checked; each of the four core registries in "The registries to search", the required web search in "Where to look", and each further registry there that fits the domain, has a row in the register's registry-search table with its query terms and its hits or "no hits"; no other row of that table is an open search or untried; each common vocabulary whose topic the scope touches has a row in the survey table; where the project keeps a copy of the reference framework, that copy matches the publisher's (rule 13); every surveyed source has a recorded treatment and, unless it is ignored (rule 1), its licence, version and target step; every gap is recorded as a finding, and every applied mapping is a row in a mapping set that passes `scripts/check_sssom.py`.
