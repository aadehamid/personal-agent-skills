# Recorded answers, 2026-12-21: tracing a proposed ontology claim to its evidence

Copied from the owner's design interview for the ontology skills, which the owner keeps privately with the rest of that design. The agent's questions and recommendations are quoted in full with their list numbers kept. The owner's words are exact. Times are US Central.

## The agent, 19 December 2026, Round 2

```text
4. Should discovery be a separate skill from formal ontology construction?
Recommendation: Yes. Discovery proposes terms, relationships, evidence and questions. The ontology skill handles formal modeling and validation. A project with reviewed inputs can skip discovery.
```

## The owner, 19 December 2026, 14:14

> Yes, agree with all four recommendations (Q2 through Q5)
>
> With comments below>
>
> Q3: We can also use relate to persist the memory in graphs like we have been doing here. We can use existing skill in my personal skill for this. What do you think? By the way let us update the relate memory graph with what we are discussing here includinging decisions
>
> Q4: we should have it somewhere where or how to install these original tools. A command to run to install all of them in a virtual environment made with uv will be great.
>
> Q5: let us also document this validation or governing steps in the architecture document

## The agent, 19 December 2026, Round 3

```text
7. Should OKF be the preferred interchange for compiled documents, with Neo4j optional?
Recommendation: Yes, subject to a lossless compatibility test. Keep originals authoritative and let a project run without a graph server.
```

## The owner, 19 December 2026, 14:22

> I agree with all of your recommendations. his mean we shoudl alos review the relate project memmory skill as part of this engineering

## The agent, 19 December 2026, Round 4

```text
13. Should discovery produce an evidence-backed proposal rather than directly modifying the approved ontology?
Recommendation: Yes. Include source locations, conflicting interpretations, unsupported claims, unanswered questions and candidate tests. Keep proposals separate from approved definitions.
```

## The owner, 19 December 2026, 14:33

> Yest to all of your recommendations with comments below.

The comments that follow concern structured data formats and decision models (questions 10 and 11), not this record.

## The agent, 19 December 2026, Round 7

```text
27. Should we record how a claim was obtained separately from whether it was approved?
Recommendation: Yes. Distinguish source statements, observed data patterns, model suggestions and formal derivations. Record the extraction method separately. Preserve the existing APPROVE, STAND and HOLD verdicts.
```

## The owner, 19 December 2026, 15:41

> Approve Round 7 Q27 to Q33 as recommended and update the architecture and graph

## The agent, 19 December 2026, Round 10

```text
57. Should access control apply to derived answers and evidence as well as source data?
Recommendation: Yes. Enforce permissions at every interface, including caches, exports, search, reasoning and source excerpts. Default to denial when authority is unknown. Test indirect disclosure and permission changes.
```

## The owner, 19 December 2026, 23:42

> Approve Q51 to Q58 as recommended and update the architecture and graph

## The agent, 19 December 2026, Round 11

```text
60. Should every displayed claim have an inspectable path to its meaning and permitted evidence?
Recommendation: Yes. Show the plain-language claim, identifier, version, scope and status. Distinguish source statements, derived conclusions, hypotheses and explanatory text. Show permitted evidence and counterevidence without exposing restricted information.
```

## The owner, 19 December 2026, 23:57

> Approve Round 11 Q59 to Q67 as recommended and update the architecture and graph.

The owner's next lines ask about packaging companion tools with the skills, not about this record.
