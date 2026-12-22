# Keeping identities stable when records, names and roles change

Status: Decided  
Date: 2026-12-22  
Answers: [2026-12-22-ontology-record-identity-answers.md](2026-12-22-ontology-record-identity-answers.md)

## Context

The ontology skill gives each term a permanent identifier. It had no way to record which source records describe one person or thing. The usual shortcut, joining on the name, makes one person of two namesakes, and makes two of one person who changed their name. When such a join turns out wrong, nothing says what was joined, why, or how to take it back.

On 19 December the owner approved the agent's recommendations on identity. The answers file quotes them.

## Decision

The design below is the agent's, made under a standing delegation from the owner for this work; the owner can reverse it.

- **`ontology/scripts/identities.py` replays one ledger of events.** The events are name, rename, role, propose, apart, merge, split, correct, policy and undo, and they are only added. What each record is now follows from the events that still count.
- **Each kind of thing needs a policy first:** who issues its key, where the key is unique, how long it holds, whether it can pass to something else, and which keys show that two things differ.
- **A merge needs an approved rule or a person's decision.** A name or a score only proposes. A rule has a version, an approval and examples of both sorts, which the tool runs each time. It counts false and missed matches. A false match stops the rule, and so does getting no example of each sort right. A missed match alone only shows a limit of the rule.
- **A merge by rule is held** when another thing fits too, when the joined thing would hold two records that an example of the rule keeps apart, when its keys were not all valid at one time, when the rule was approved later than the event, when a consumer is affected, or when the pair already waits for a person. A held merge changes nothing and stays in the history.
- **A key that tells two things apart holds even a decision.** The record is corrected, or the two are recorded as apart.
- **A corrected record and a changed policy are events too.** Each event is judged on the records and policies as they stood then, and on the rule it names, so no later event changes what an earlier one did, except an undo. Without this, a correction could make an earlier held merge count and leave the ledger unreadable. A merge that lost its support is listed for review; the tool does not take it back by itself.
- **Every link can be taken back.** An undo gives what the ledger would say without the event. It never links anything new, and a later event that rests on the undone one must be undone first. An undo cannot be undone. To bring an event back, it is recorded again and judged afresh: an earlier version of the tool allowed it, and each way to do it hid something from the reviewer. The format has no permanent merge, and nothing deletes a record.
- **An identifier is never given out twice,** also not one from a split that was undone. A retired one leads to its successors.
- **Term equivalence stays out.** No event says that two terms mean the same, no rule can merge terms, and a mapping joins no records. Mappings keep their own file and check. Two terms can be merged only by a decision.
- **A role is an event with a context and dates.** It never makes a new person.
- **A later run is compared with an earlier report.** The tool refuses an event, record, kind or rule of that report that was changed or removed.
- The rule for a link is a pure function, confirmed with CrossHair. The tests also run every sequence of three decisions about three things against a plain model.

## Consequences

- A match depends on the policy and on the records in the ledger. The tool cannot tell whether a source record is true, whether the person named had the authority, or whether a match is missing because nobody loaded it.
- The roles of a thing that was split must be given again, because the tool cannot know which part held them.
- The ledger can hold personal data. It is project evidence and no part of a release.

## Alternatives considered

- **Link records with `owl:sameAs`.** Everything said about one record then holds for the other, with no reason, date or way back.
- **Add columns to the identity table.** It keeps one prior label for each term, which cannot show a merge, a split and a reversal in order.
- **Store the current state and overwrite it.** A wrong merge would lose the state in front of it.
- **Let an undo be undone.** The past would count, stop counting and count again, and nobody could tell easily which events belong to which time. Recording the event again says the same with one more line.
- **Accept a match above a score.** Two namesakes with similar records pass, and nobody can say which rule joined them.
