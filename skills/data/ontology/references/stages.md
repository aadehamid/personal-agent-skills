# Stages and input modes

Read this when you start a new ontology, or when someone asks how far a build has gone. It maps six stages of maturity, from a list of agreed terms to a loaded knowledge graph, onto the steps of `SKILL.md` and the sibling skills. The stages add no rules: each stage is done when the gates of its steps, or the named part of a step's gate, are met.

## The six stages

| Stage | What it adds | Steps and skills | Deliverable | Done when |
|---|---|---|---|---|
| 1. Controlled vocabulary | One agreed name and one meaning per term, inside a recorded scope | Steps 0, 1, 8 and 2 (Step 8 runs right after Step 0) | Survey register, policies, locked competency questions, scope review, identity table: every term with an IRI, a kind, a preferred label and its local ID | The gates of Steps 0, 1, 8 and 2 are met |
| 2. Vocabulary metadata | What a reader and a steward need to know about each term: its definition, scope note, source, owner by role, status, notation and change note | Step 3, its metadata part: `quality.md` (the definition bar; point 8 for the owner role, approval date and change note), `identity-taxonomy.md` (Step 2, rule 2 for the notation; Step 3, rule 5 for the definition and scope note, rule 10 for the status) | Every term with `skos:definition`, `skos:scopeNote` once approved, `dcterms:source`, `dcterms:creator` naming a role, `skos:notation`, and its status (`dcterms:dateAccepted` when approved, `owl:deprecated` when retired) with a `skos:changeNote` naming the decision record | `check_taxonomy.py` passes its label, definition and notation checks, and the definition review is recorded for every point except point 3, the parent test, which closes in stage 3 |
| 3. Taxonomy | A broader-narrower hierarchy | Step 3, its hierarchy part (`identity-taxonomy.md`, Step 3) | SKOS concept schemes in which every concept except a top concept has exactly one parent | `check_taxonomy.py` passes on the data files, and point 3 of the definition review (the parent test) is recorded for every concept |
| 4. Thesaurus | Other labels, related links, reciprocal scope notes, and mappings to external vocabularies | Step 3, its alias and link part (`identity-taxonomy.md`, Step 3, rule 8; `quality.md`, point 4), with the mappings from Step 0 (`external-ontologies.md`) | Alternative labels chosen by rule, `skos:related` links, the mapping set | The Step 3 gate is met, and `check_sssom.py` passes on the mapping set |
| 5. Ontology, with rules and checks | Classes, properties, qualified relationships, roles, plans and runs, links between modules, the machine checks and the exam the owner set | Step 3, its class and property part (`domain-model.md`), then Steps 4, 5, 6, 7, 9 and 11 | Modules with classes and properties (each with a domain, a range and a cardinality), relationship facts with verdicts, RACI assignments, the definition-to-run pattern, integration links, SHACL shapes with negative tests, and the competency questions as SPARQL with their expected results | The gates of Steps 3 to 7, 9 and 11 are met (Step 11 runs again on each release) |
| 6. Knowledge graph | A published release, loaded into stores, projected and drawn | Step 10; Step 12 with the `ontology-to-lpg` skill; the `rdf-store` skill for triple stores; the `ontology-visualization` skill for a viewer | Release packages and a catalog; the release in a triple store, proved by a round trip; the property graph, proved against the release; a viewer built from the release | Step 10's gate; `rdf-store`'s round trip comes back isomorphic; Step 12's gate; the viewer passes its own release validation |

Three points keep the stages honest:

- **Stages 2 to 5 overlap inside Step 3.** One step records the metadata, builds the hierarchy, adds the thesaurus links and decides the classes, because a term's definition, its place and its kind are decided together. Report a stage as reached only when its part of Step 3 meets its share of the gate. The definition review straddles stages 2 and 3: a definition can be written and reviewed before the hierarchy settles, but its parent test runs only against the narrower concepts the hierarchy holds.
- **The rules and checks sit inside stage 5.** The shapes (Step 9) and the competency questions (Step 11) test the classes and properties, so they are written with them, not after a release. The competency questions themselves were locked in stage 1.
- **Stage 6 holds the definitions and the reference instances, not the business's records.** Event records and measure values stay in the consumers' systems (`foundations.md`, policy 2). A consumer's data joins the graph by linking to the released IRIs.

To change a released ontology later, use the `ontology-change` skill. It works on any stage that has a release.

## Input modes

Every build starts with `templates/requirements.yaml` (`governance.md`, rules 1 to 3). It records which inputs exist, and which are thin or missing. The mode follows from them:

| Mode | When | How it enters |
|---|---|---|
| Internal documents only | The organization has its own terms, process hierarchy, data and decisions, and wants the ontology built from them | The requirements file names each input. The hierarchy of processes or concepts is the backbone of Steps 2 and 3. Every fact cites its source in the evidence order (`foundations.md`, policy 3). Each gap is named, not filled by guess: a thin or missing input says how it limits the design (`governance.md`, rule 1), and a term with no definition, owner or source stays open on the definition review or the parked list. Fill each gap from industry standards (`industry-reference.md`, with the source cited as outside evidence) or from the owner, a human in the loop, whose answer is saved word for word (`governance.md`, rules 3 and 5). |
| Minimal internal documents, relying on industry standards | No single organization's inputs, or a reference meant for a whole industry | Read `industry-reference.md`: standards and regulators first, then three or more independent organizations, term by term. Step 0's survey finds the existing vocabularies to map to. The owner still locks the competency questions and the scope. |
| Hybrid | The organization's own inputs where they exist and industry evidence for the rest; or an organization's existing release turned into a neutral reference | Record per term which source it rests on, own or industry, in the evidence order. Read `industry-reference.md` for the evidence each industry term needs. To turn an existing release into a reference, also read `generalization.md` for the baseline, the migration map and the removal of what belongs to one organization. |

## Proving the skills work end to end

When you change any of these skills, run a smoke test: give a fresh agent only the skills and a small domain unrelated to the last build, and have it go from Stage 1 to Stage 6. Record each place where it stalls or guesses as a skill gap, and fix the skill. A domain with public sources, such as a public library's lending, keeps the test quick and repeatable.
