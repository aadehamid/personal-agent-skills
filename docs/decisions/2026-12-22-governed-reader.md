# Reading only what a caller may

Status: Decided  
Date: 2026-12-22  
Answers: [2026-12-22-governed-reader-answers.md](2026-12-22-governed-reader-answers.md)

## Context

The skills route a request by the grants it carries, but nothing stood between a caller and the data. In a trial with a real triple store, a role was withdrawn and routing then refused the caller. The same caller still read the closed fact from a kept answer, a query, a search, a conclusion and an export.

The owner had approved the agent's recommendations that assistants read through governed, read-only capabilities, that permissions hold at every interface with denial as the default, and that proposed edits go through intake. The answers file quotes them.

## Decision

The design below is the agent's, made under a standing delegation from the owner for this work; the owner can reverse it.

- **One local service, `reader.py`, in the ontology-engineering skill.** An agent and an ordinary SPARQL client use the same address and get the same decision.
- **An access file says who may read what.** It names graphs with their digests, roles, and callers by the SHA-256 of their secret. Whatever it does not permit is closed.
- **A role counts by itself.** Its purpose, interface and graphs belong together, and two roles never combine.
- **The permitted graphs are chosen first and the answer is built from them alone.** Counts, conclusions and empty answers then say nothing about a closed graph.
- **A graph of conclusions is closed with any graph it was drawn from.**
- **A withdrawal takes effect when the `apply` command returns.** Each answer or error is checked again under a lock just before it is handed over, and kept answers are filed under the graphs they were built from.
- **Every refusal is the same.** An unknown caller, a withdrawn role, and a source that is closed or missing get one reply.
- **Passages follow the sources record of the ontology-discovery skill.** What it marks as restricted stays closed whatever a role says, and a compiled copy is shown only while its words are its original's.
- **A suggested edit becomes a file in the intake folder** and changes nothing.
- **The order of these steps is checked with a TLA+ model,** and each counterexample is replayed on the running service.

## Consequences

- The graph files, the state folder and any store must be closed to callers, because the service cannot protect what is read around it.
- An answer that was delivered before a withdrawal cannot be called back.
- The service loads its graphs into memory and works out one query at a time. It suits a reviewed ontology and its evidence, not a large operational store.
- It listens on one host only. Other hosts need a proxy with TLS.
- The service never answers from content that the access file does not name. When a graph file changes, what was loaded before goes on answering, and the new content is not used until a new access file names its digest.
- A passage is not shown while a closed source cannot be read, because nobody can then tell whether the passage repeats it.

## Alternatives considered

- **Check the permission when an answer is stored.** A withdrawal would then leave every stored answer readable.
- **Filter the finished answer.** Counts and conclusions would still show what was removed.
- **Rewrite each query to leave out closed graphs.** Each form of query would need its own rule, and one that was missed would show closed data.
- **Use the access rules of one triple store.** They would not cover search, passages, exports and conclusions, and each store has its own.
