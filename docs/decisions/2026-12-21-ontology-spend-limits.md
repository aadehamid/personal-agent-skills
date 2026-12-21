# Holding ontology work within spending limits

Status: Decided  
Date: 2026-12-21  
Answers: [2026-12-21-ontology-spend-limits-answers.md](2026-12-21-ontology-spend-limits-answers.md)

## Context

Routing (2026-12-21) decides which skill takes a request and which actions it may take, including paid calls and delegation. It did not say how much may be spent, how workers sharing one allowance avoid spending it twice, what happens when a call's outcome is lost, or how to choose between a deterministic tool and a model. The owner's design interview settled these on 20 December 2026. The answers file quotes the questions, the recommendations and the owner's words.

## Decision

The owner approved Round 12, which holds questions 69, 70, 72, 74, 75 and 76, as recommended (20 December 2026):

> Approve Round 12 Q68 to Q76 as recommended and update the architecture and graph

69. Should the system use deterministic tools before asking a model?

> Yes. Use parsers, queries, reasoners and validators for work with explicit rules. Use models for interpretation and proposals. A model cannot waive a failed check or approve its own proposal.

70. Should routing depend on the task and data policy rather than a fixed model for each skill?

> Yes. First exclude destinations that lack permission, locality, capability or validation. Then choose the least costly route that meets the task’s quality and latency requirements. Pin the actual tool, model and policy versions. Stop if no route qualifies.

72. Should the coordinator run independent work concurrently?

> Yes, within explicit limits on workers, rate and spend. Isolate outputs, reconcile conflicts before integration and serialize authoritative writes. Calling a skill does not itself authorize spawning another agent.

74. How should the system control paid work?

> Require explicit authorization and a ceiling per run and stage. Reserve funds before parallel calls, count retries and cap time and calls. Pause before exceeding a limit or when cost cannot be bounded. Save progress and ask before increasing the ceiling.

75. What should happen when a tool or provider fails?

> Retry only transient failures within a fixed limit. Check whether a side effect already occurred before retrying. Use only an authorized, tested alternative that meets the same restrictions. Otherwise stop the affected branch and explain how to resume.

76. How should we decide whether a routing policy is better?

> Compare with a baseline on held-out tasks in two unrelated domains. Measure missed exceptions, exact answers, unsupported claims, elapsed time, reviewer effort and cost per accepted result. Include rejected work and retries. Reject savings that compromise required quality, privacy or approval controls.

## How it is carried out

This is the agent's design, made under a standing delegation from the owner for this work; the owner can reverse it.

- The cost owner creates a ledger (`ontology-budget/1`) with `scripts/budget.py init` before any billable work: the limit in whole minor units, the localities work may run in, the elapsed time, how many workers may hold reservations at once, and how many attempts each step may take (questions 72 and 74).
- A worker reserves each call's hard ceiling before the call and settles the metered cost after it. Each operation reads, decides and writes under one exclusive lock, so held plus committed never passes the limit, even with two workers racing for the last of it (questions 72 and 74). A cost above its reservation is refused: stop and ask the cost owner (question 74).
- A call whose outcome is lost is marked unknown. It stays held, and its step takes no other attempt until the meter settles it, so a side effect is checked before any retry (question 75). A repeated operation changes nothing.
- `scripts/compare_routes.py` first excludes every route without the task's permission, locality, capability or validation, with the reason (question 70). It measures the rest on held-out tasks from at least two unrelated domains, counting failed and rejected attempts, reviewer time, unsupported claims, missed exceptions and elapsed time (question 76). It chooses a deterministic route that meets the bar before any model (question 69), then the lowest cost per accepted result, and stops when no route qualifies (question 70). It reads controlled metering and calls nothing.
- A TLA+ model checked by TLC ties each action to a ledger operation; without the lock, TLC finds two workers overspending, and a test replays that interleaving against the code.

## Alternatives considered

These are the agent's summary, not the owner's words.

- **Count spending after each call.** Simpler, but two workers can each start a call the remaining allowance covers only once; question 74 asks to reserve before parallel calls.
- **Retry a timed-out call after a delay.** It may already have been billed; question 75 asks to check for a side effect first.
- **Pick the cheapest route per attempt.** It hides failed attempts and reviewer time, which question 76 counts.
