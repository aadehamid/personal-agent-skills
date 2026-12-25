# Recorded answers, 2026-12-19 and 2026-12-20: delivery to a consumer

This entry is copied from the owner's design interview for the ontology skills, which the owner keeps privately with the rest of that design. The agent's questions and recommendations are quoted in full with their list numbers kept. The owner's words are exact.

## The agent, 19 December 2026, Round 8

```text
39. Should the actual release be tested through its intended consumer interfaces, including recovery?
Recommendation: Yes. Rebuild from pinned inputs, verify the release package, load it through the supported paths, compare answers and rehearse rollback. Recheck stale inferences, lost qualifiers and compatibility after upgrades.
```

## The owner, 19 December 2026

> Approve Round 8 Q34 to Q42 as recommended and update the architecture and graph. Comments below:

The comments that follow are about other tools and are left out.

## The agent, 19 December 2026, Round 10

```text
51. Should each use case choose its delivery channels rather than require one platform or every platform?
Recommendation: Yes. Select only the channels needed by the consumer. Keep the approved RDF release authoritative. A consumer may use a package directly without a running database.

52. Should each supported interface publish a versioned consumption contract?
Recommendation: Yes. Specify the consumer, permitted questions, inputs, stable identifiers, result semantics, units, time basis, freshness, error states, access rules, service targets and compatibility window.

58. Should every deployment have an operating contract and a tested failure mode?
Recommendation: Yes. Name the service owner, versions, isolation boundary, service targets, monitoring, fallback, recovery and retirement rules. Degrade only when the consumer contract permits it. Otherwise return an explicit unavailable or stale status.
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
