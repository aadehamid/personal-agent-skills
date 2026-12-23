# Sources

## Project experience

The workflow is derived from building and testing offline ontology references:
pinning released inputs, separating reader views from source facts, preserving
anonymous constraints, inspecting phone layouts, and validating the extracted
delivery artifact. The implementation and project-specific decisions remain in
their consuming repository. This skill contains the method and neutral library
examples. No project code or ontology data is copied into the skill.

## Standards

The playbook paraphrases these sources. No specification text is vendored.
Check the cited sections when changing the semantic contract. Sources were read
2026-11-07 unless a row records another date.

| Source | Version and date | Use |
|---|---|---|
| [RDF 1.1 Concepts and Abstract Syntax](https://www.w3.org/TR/rdf11-concepts/) | W3C Recommendation, 25 February 2014 | Sections 3 and 4: RDF term identity, literals, blank-node scope, graph isomorphism and datasets. |
| [RDF Schema 1.1](https://www.w3.org/TR/rdf-schema/) | W3C Recommendation, 25 February 2014 | Sections 3.1 to 3.4: range, domain, subclass and subproperty semantics. |
| [SKOS Reference](https://www.w3.org/TR/skos-reference/) | W3C Recommendation, 18 August 2009 | Concepts, schemes, labels, documentation and semantic relations. |
| [Shapes Constraint Language](https://www.w3.org/TR/shacl/) | W3C Recommendation, 20 July 2017 | Targets, property paths and cardinality constraints. |
| [XML Schema Definition Language 1.1, Part 2: Datatypes](https://www.w3.org/TR/2012/REC-xmlschema11-2-20120405/) | W3C Recommendation, 5 April 2012; read 2026-11-08 | Integer lexical forms and the whitespace facet used when reading stage order. |
| [Web Annotation Vocabulary](https://www.w3.org/TR/annotation-vocab/) | W3C Recommendation, 23 February 2017 | The names `oa:Annotation`, `oa:hasTarget`, `oa:bodyValue`, `oa:motivatedBy` and `oa:replying`, which `claim_view.py` writes for a comment and its answer. The other names are its own, under `urn:ontology-review:`. |

## Plannotator

`claim_view.py` starts the reader's own [Plannotator](https://plannotator.ai/) and
includes none of its code. On 2026-12-22 version 0.29.19 was run on macOS. The
options `annotate`, `--gate`, `--json` and `--result-file` come from its own help.
The answers `approved`, `annotated` and `dismissed` come from the review
instructions that are installed with it. The settings that switch off its sharing,
history, update checks and usage message were read in the program itself. For a
new version, look at these again and run the test that the README names.

## markdown-it-py

`guide.py` reads the sources with
[markdown-it-py](https://pypi.org/project/markdown-it-py/4.4.0/) 4.4.0 (MIT), pinned on
2026-12-23, and its dependency mdurl. It parses CommonMark with tables, so headings,
lists, comments and code blocks are told apart as other programs do. For a new version,
run the tests with it and change the pin in the commands.

## TLC

`guide.py` reads the output of TLC, the model checker for TLA+, and includes none of
its code. The lines it looks for were read in the output of
[version 1.7.4](https://github.com/tlaplus/tlaplus/releases/tag/v1.7.4) on
2026-12-23: a finished run, a broken invariant with its steps, an invariant that the
first state breaks, a deadlock, a broken temporal property, a run with `-continue`, and
an action of an instance, `-tool`, VIEW, and a module that is read from the model's folder. For another version, run these again and compare.

## Viewer design references

[Horoi](https://github.com/kvistgaard/horoi/tree/33caa8cc916e7efb767a5c2831216ff1cb11c509)
was inspected at commit `33caa8cc916e7efb767a5c2831216ff1cb11c509` on
2026-11-07. Its reference-page approach informed the method. Its class/property
renderer illustrates why a candidate must be tested against the input's term
kinds and definition predicates. This skill includes no Horoi code. A consuming
project that reuses it must retain its Apache 2.0 notices and record modifications.

[Brick's ontology site](https://ontology.brickschema.org/) was inspected on
2026-11-07. The live HTML referenced RDF Garden's version-2 explorer; browser
inspection returned HTTP 429. The skill claims no verified interactive behavior
or licence for that explorer, and includes none of its code. For an update,
inspect the live deployment and its actual dependency version again.

To refresh these references, retrieve the current primary source, retain a local
snapshot under the ignored `upstream/` folder when comparison is useful, and
compare only the claims the playbook relies on. Record the new version and date
after verifying them. A new upstream release does not automatically require a
viewer migration.
