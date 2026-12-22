# Checking a use's answers in a property graph

Status: Decided  
Date: 2026-12-22  
Answers: [2026-12-22-projection-answers-answers.md](2026-12-22-projection-answers-answers.md)

## Context

`load_verify.py` proves that a Neo4j graph holds the files it was given. It asks no question, and it cannot see what the files lost before the load. In a trial, a preparation step dropped the end date of one role. Every check passed, and the graph named two duty librarians for a day that had one.

The owner had approved the agent's recommendations that each projection declares what it preserves, transforms or cannot express, that a use is blocked when a required distinction is lost, that answers are held to one standard whatever the inference mode, that permissions apply to derived results with denial as the default, and that delivery skills share one contract. The answers file quotes them.

## Decision

The design below is the agent's, made under a standing delegation from the owner for this work; the owner can reverse it.

- **A new script, `replay.py`, beside `load_verify.py`.** The load and its checks stay as they are.
- **The approved release is the authority.** The script compares the graph with the release itself, and not with the files that were prepared from it.
- **Each use is judged by itself,** on its own questions and on the terms it depends on. One use can fail while another passes.
- **A right answer does not excuse a loss.** A use fails when a term it depends on lost or gained a statement, even if today's question still gets the expected answer.
- **A changed value needs a written reason.** Neo4j stores a decimal as a float. The use says why that is harmless, or it fails. A reason covers its own term and datatypes, and never excuses a lost statement.
- **The Cypher must name every term that the SPARQL names.** Otherwise the two do not ask the same question.
- **The questions are those of the `ontology-validation` skill,** and its checker judges both answers.
- **The graph must be the one in the projection report.** Otherwise a use that would pass is blocked.
- **The loss report goes to a named reviewer only.** Without a reviewer and a permission in the uses file, none is written. What is printed, errors included, holds no term, value or answer.

## Consequences

- Someone has to write each question twice, in SPARQL and in Cypher.
- A use that reads decimals needs a reason from the start.
- The script controls where the report is written and who can open that file. It does not control what a reviewer does with it.
- Rule 4b graphs and questions about named graphs are not supported.

## Alternatives considered

- **Compare counts or hashes only.** They show that something differs, and not which use it harms.
- **Fail the whole graph on any loss.** A use that needs none of the lost statements would be stopped without cause.
- **Translate SPARQL to Cypher automatically.** A fault in the translation would then be hidden in both the question and its check.
