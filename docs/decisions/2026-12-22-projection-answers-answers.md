# Recorded answers, 2026-12-19 and 2026-12-20: what a projection keeps

This entry is copied from the owner's design interview for the ontology skills, which the owner keeps privately with the rest of that design. The agent's questions and recommendations are quoted in full with their list numbers kept. The owner's words are exact.

## The agent, 19 December 2026, Round 10

```text
53. Should each projection declare what meaning it preserves, transforms or cannot express?
Recommendation: Yes. Require lossless RDF round trips where promised. For other representations, map required semantics explicitly and compare typed answers. Block a use if a required distinction is lost.

54. Should reasoning be selected per workload, with the same answer obligations across modes?
Recommendation: Yes. Choose materialized, query-time or hybrid inference by freshness, cost and explanation needs. Record the rule set, release, data snapshot and last refresh. Do not present stale answers as current.

57. Should access control apply to derived answers and evidence as well as source data?
Recommendation: Yes. Enforce permissions at every interface, including caches, exports, search, reasoning and source excerpts. Default to denial when authority is unknown. Test indirect disclosure and permission changes.
```

## The owner, 19 December 2026

> Approve Q51 to Q58 as recommended and update the architecture and graph

## The agent, 20 December 2026, Round 14

```text
92. Should the delivery skills remain optional and use one consumer contract?
Recommendation: Yes. Extend RDF loading, property graph projection and visualization to report against the same pinned release and use-specific expected results. Keep representation-specific checks. Typed equivalence is not a substitute for lossless storage where promised. Test Plannotator feedback separately from publication.
```

## The owner, 20 December 2026

> Approve Round 14 Q86 to Q94 as recommended and update the architecture and graph
