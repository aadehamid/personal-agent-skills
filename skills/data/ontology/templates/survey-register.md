<!-- Copy at Step 0. Rules: references/foundations.md, "Step 0", and references/external-ontologies.md. In the framework, boundary and survey tables, a row is done only when every cell holds a fact you read in the publisher's own copy, or, for a source you ignore, "not needed (ignored)" beside its treatment and reason (external-ontologies.md, rule 1); write "not checked" rather than a guess, and the gate stays open. The registry-search table records your own searches instead (its note says how). Delete every comment. -->

# Step 0: reference framework and survey

Checked <YYYY-MM-DD>.

## Reference framework

<!-- The sector's reference standard, classification or code list. If the sector has none, write "None found" with what you searched, and record it as a finding. -->

- **Framework:** <name, version, publication date, publisher's URL>
- **Licence and attribution notice:** <the notice as the publisher states it, and where it must travel>
- **Copy stored at:** <path in the repository, with the notice intact; kept exactly as published (`references/external-ontologies.md`, rule 13)>

### Cited elements

| Framework element ID | Name in the publisher's copy | Verified against (document, page or section) | Local concept |
|---|---|---|---|
| <ID> | <name> | <where you read it> | <local IRI, attached by `dcterms:references`> |

### Boundary notes

<!-- A boundary note records one place where the local model differs from the framework, and why. One row per divergence. -->

| Local concept | Framework element | How they differ | Reason | Mapping (`exactMatch`, `closeMatch` or none) |
|---|---|---|---|---|
| <local term> | <ID and name> | <what the local term includes or excludes that the framework does not> | <the evidence, by tier> | <match> |

## Candidates the project already names

<!-- Fill this before any search (external-ontologies.md, "Where to look"). One row per ontology, vocabulary, standard or code list that the owner's inputs or the project's earlier decisions name. If none does, write "None named" with the documents you looked through. What a document decides is a lead: the survey table below holds your own treatment, from the publisher's copy. -->

| Candidate | Named in (document and place) | What each document decides, in its own words | Do the documents agree? |
|---|---|---|---|
| <name> | <path, section or lines> | <document: decision, or "names it only"> | <yes, no and how they differ, or "one document"> |

## Registry searches

<!-- One row per core registry in references/external-ontologies.md, "The registries to search", one per further registry there that fits the domain, and one per further search you ran. Note anything about the run itself, such as where it ran or a changed endpoint, beside the registry's name. These cells record what you did, not a publisher's fact: the date, the exact query terms, and the hits by name as the registry listed them. "no hits" is a complete answer for a search that found nothing; never leave the row out. A search you could not run is "not run (offline)", or "not run" with another reason, dated the day you recorded it, with the terms you would use; Step 0 then stays open and Step 1 may start (external-ontologies.md, "Offline"). -->

| Registry | Date | Query terms | Hits (names), or "no hits" |
|---|---|---|---|
| Linked Open Vocabularies (vocabulary and term search) | <YYYY-MM-DD> | <terms> | <hits> |
| BARTOC | <YYYY-MM-DD> | <terms> | <hits> |
| Open Knowledge Graphs | <YYYY-MM-DD> | <terms> | <hits> |
| DBpedia Archivo | <YYYY-MM-DD> | <terms> | <hits> |

## Survey of public ontologies and code lists

| Source | What it covers | Licence (read in full; quote any notice or attribution it requires; who may change its code lists, or "not stated") | Version or version IRI, date checked | Treatment (map, import, ignore) and why | Target step |
|---|---|---|---|---|---|
| <name and URL> | <the questions or concepts it covers> | <licence> | <version, date> | <treatment> | <step> |

## Findings

- <Each area no source covers, as a finding (external-ontologies.md, rule 8).>
