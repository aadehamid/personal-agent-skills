# Recorded answers, 2026-12-21: a portable ontology project record

Copied from the owner's design interview for the ontology skills, which the owner keeps privately with the rest of that design. The agent's questions and recommendations are quoted in full with their list numbers kept. The owner's words are exact. Times are US Central.

## The agent, 19 December 2026, Round 2

```text
3. Should each project keep a versioned record that any agent can read without the original conversation?
Recommendation: Yes. Record completed checks, open questions, decisions, artifact locations and the next action. Link to authoritative files rather than copying their contents.
```

The same round asked three more questions, numbered 2, 4 and 5, about the coordinator, discovery and approvals. They are not quoted here because this record does not rely on them.

## The owner, 19 December 2026, 14:14

```text
Yes, agree with all four recommendations (Q2 through Q5)

With comments below>

Q3: We can also use relate to persist the memory in graphs like we have been doing here. We can use existing skill in my personal skill for this. What do you think? By the way let us update the relate memory graph with what we are discussing here includinging decisions
```

The answer went on with comments on Q4 and Q5, which this record does not rely on.

## The agent, 19 December 2026, Round 3

```text
6. Should project memory, document evidence, approved definitions and operational facts have separate authority even when they share storage?
Recommendation: Yes. Keep four logical roles, not four mandatory databases. Memory points to decisions and cannot override them.
```

```text
9. Should Relate be the default memory option but not a prerequisite for resuming a project?
Recommendation: Yes. The versioned project record must suffice when the graph is unavailable.
```

The same round asked two more questions, numbered 7 and 8, about document interchange and RDF packages. They are not quoted here because this record does not rely on them.

## The owner, 19 December 2026, 14:22

```text
I agree with all of your recommendations. his mean we shoudl alos review the relate project memmory skill as part of this engineering
```

## The agent, 19 December 2026, a storage question outside the numbered rounds

```text
Question: Would you prefer Option A or Option B?

Option A: Keep the ontology design graph separate.

Option B: Keep the graph in the Home Repo, logically separated.

Recommendation: I would choose Option B for developing the reusable ontology skills, and separate graphs for each consuming ontology project.
```

## The owner, 19 December 2026, 15:10

```text
option B
```
