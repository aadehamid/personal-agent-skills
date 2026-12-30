<!-- Copy at Step 0. Rules: references/foundations.md, "Step 0", and references/external-ontologies.md. In the framework, boundary and survey tables, every fact about a source is one you read in the publisher's own copy; write "not checked" rather than a guess, and the gate stays open. For a source you ignore, "not needed (ignored)" in the other cells beside its treatment and reason is enough (external-ontologies.md, rule 1); if the ignored source was not read, record "not read" and why in the Treatment cell. Local concepts, boundary notes, treatments, reasons and target steps come from the project's own evidence and decisions. For a candidate that the project's documents name, cite the decision that approves its treatment. The registry-search table records your own searches instead (its note says how). Delete every comment. -->

# Step 0: reference framework and survey

Checked <YYYY-MM-DD>.

## Reference framework

<!-- Adopt each official reference framework that covers part or all of the scope (foundations.md, "Step 0"). Repeat the five bullets below for every adopted framework when more than one narrow framework applies side by side. Write "None found" for the whole scope (or for a named uncovered area) only after the bounded search below is complete with no open search and no unchecked potentially relevant candidate remaining, and record the search scope and date as a finding. Never write "None found" for an area while a candidate that might cover it stays "not checked" or a search stays open. -->

- **Framework:** <name, version, publication date, publisher's URL>
- **Licence and attribution notice:** <the notice as the publisher states it, and where it must travel>
- **Copy stored at:** <path in the repository, with the notice intact (`references/external-ontologies.md`, rule 13); if the licence forbids keeping a copy, state that restriction and cite the publisher's URL>
- **Covered scope:** <the activities, questions or concepts this framework covers>
- **Uncovered scope:** <what lies outside this framework; assess gaps across all adopted frameworks and surveyed sources together in Findings (`external-ontologies.md`, rule 8), not one framework at a time>

### Cited elements

| Framework element ID | Name in the publisher's copy | Verified against (document, page or section) | Local concept |
|---|---|---|---|
| <framework, ID> | <name> | <where you read it> | <local IRI, attached by `dcterms:references`> |

### Boundary notes

<!-- A boundary note records one place where the local model differs from an adopted framework, and why. One row per divergence. -->

| Local concept | Framework element | How they differ | Reason | Mapping (`exactMatch`, `closeMatch` or none) |
|---|---|---|---|---|
| <local term> | <framework, ID and name> | <what the local term includes or excludes that the framework does not> | <the evidence, by tier> | <match> |

## Candidates the project already names

<!-- Fill this before any search (external-ontologies.md, "Where to look"). If no document names a candidate, write "None named" and list the documents checked. -->

| Candidate | Named in (document and place) | What each document decides, in its own words | Disagreement, if any |
|---|---|---|---|
| <name> | <path, section or lines> | <document: decision, or "names it only"> | <which decisions differ, and how> |

## Registry searches

<!-- One row per core registry in references/external-ontologies.md, "The registries to search", one row for the required web search in "Where to look", one per further registry there that fits the domain, and one per further search you ran, tried or were told not to run. Note anything about the run itself, such as where it ran or a changed endpoint, beside the registry's name. These cells record what you did, not a publisher's fact: the date, the exact query terms, and the hits by name as the registry listed them. "no hits" is a complete answer for a search that found nothing; never leave the row out. A search you tried and could not run is "not run (offline)" with the error, and one the owner ruled out is "not run (the owner said to stay offline)", each with the date and the terms you would use; Step 0 then stays open, and external-ontologies.md, "Offline", says which steps may go on. -->

| Registry | Date | Query terms | Hits (names), or "no hits" |
|---|---|---|---|
| Linked Open Vocabularies (vocabulary and term search) | <YYYY-MM-DD> | <terms> | <hits> |
| BARTOC | <YYYY-MM-DD> | <terms> | <hits> |
| Open Knowledge Graphs | <YYYY-MM-DD> | <terms> | <hits> |
| DBpedia Archivo | <YYYY-MM-DD> | <terms> | <hits> |
| Web search (domain + "ontology", "OWL", "vocabulary", "code list") | <YYYY-MM-DD> | <terms> | <hits> |

## Survey of public ontologies and code lists

| Source | What it covers | Licence (read in full; quote any notice or attribution it requires; who may change its code lists, or "not stated") | Version or version IRI, date checked | Treatment (map, import, ignore) and why | Target step |
|---|---|---|---|---|---|
| <name and URL> | <the questions or concepts it covers> | <licence> | <version, date> | <treatment> | <step> |

## Findings

- <Each area no source covers, as a finding (external-ontologies.md, rule 8). Where coverage of an area remains unconfirmed because a source that might cover it was not read (including one ignored by decision) or a search remains open, name the area and that source or search, and leave its coverage unresolved.>
