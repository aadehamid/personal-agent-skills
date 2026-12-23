# Closing a case only when every consumer holds the repair

Status: Decided  
Date: 2026-12-23  
Answers: [2026-12-23-case-closure-answers.md](2026-12-23-case-closure-answers.md)

## Context

A case that held a real change could not end. In a trial, a lending policy changed from 21 to 14 days, and the ontology was repaired. The letters still said 21 days, and nothing noticed. After somebody corrected the letters too, the case and its restriction stayed for good.

The owner had approved that a case closes only on evidence of the deployed revision, the refreshed copies, the answers, the consumer's acceptance and a period of observation, and that it opens again on contradicting evidence. The answers file quotes this.

## Decision

The design below is the agent's, made under a standing delegation from the owner for this work; the owner can reverse it.

- **What a use reads is watched like any other item.** A use names in `served_by` the items that look at it. A `rollout` item asks `rollout.py` what a store and its copies hold. A `receipt` item reads what the holder of a copy elsewhere wrote. A copy on this computer is a `source` item. A use that names none cannot be called repaired.
- **A command judges by one version of what it reads.** It reads the watch file, and each file that a pin names, once. Before it writes, it checks that the same version is still there. Otherwise it notes the other one and starts again. Fixing one unlucky moment after another had left the next one open. An edit that comes after this last look counts for the next command.
- **A receipt counts from the moment its holder looked.** An old one that arrives late is therefore older than the trouble, and closes nothing.
- **The owner of each use accepts the repair, and somebody accountable for the item closes the case.** Both follow fresh looks, and both name the digest of what they reviewed: the case, the acceptances so far, and for each use its description and what every item is compared with. An acceptance is for one numbered run of good looks. It ends when a look goes wrong or cannot be made, when a look comes too late or is older than the one before it, when the case has new trouble, or when the use, a pin or an agreed interval changes. Nothing brings it back, also not when everything looks as it did before. For this, every command that writes to the ledger first notes there what the watch file says, also when it then refuses.
- **A difference that somebody dismissed as harmless never proves a repair.** The use goes on, and the case stays open until the consumer holds what its pin says.
- **One part that is known to be wrong counts, also when another part cannot be read.** For this, `rollout.py` now says of each part which sides it still could be on. An unreadable list of consequences stops the consumer, and hides nothing of the copies. A copy that holds neither release could be on none, and a copy that recovered between two looks was wrong all the same.
- **A file that says how a copy should look has to show it.** `status` now checks these files too, and not only the plan. Before the first move no approval vouches for them, so a changed one could make a wrong copy look right. For the same reason, an acceptance ends when one of them changes, also when it still shows its side.
- **A case reaches every use that rested on what it is about while it was open,** also one that came later or only for a moment. For terms this goes by the concepts that changed. Its owner has to accept the repair too.
- **What the case once relied on is not forgotten.** A use, or an item that looked at one, that left the watch file while the case was open has to be named with `--gone`. A newer case that takes over keeps that memory.
- **An item that is still compared with the same thing as when the case opened has to be named.** Otherwise a consumer that everybody forgot would match its old pin and pass.
- **The repair has to stay good for the days that the use agreed.** The days count from the first good look after the last trouble, and not from the trouble itself. They end with the beginning of the last look, so a slow look adds no time to another one. A gap longer than the item's `every_days` starts the count again.
- **A closed case opens again, with its history, when an item it rested on is found wrong under the same pin.** So does a case that a report names, a dismissed one included. A different change of the case's own source is a new case. If that newer case is open already, the contradiction joins it, because an item has at most one open case.

## Consequences

- Each supported use needs an item that looks at what it reads, or its cases stay open.
- A receipt is a person's word. The script checks its date and what it names, not whether it is true.
- Closing takes at least the days of observation, and scans have to go on meanwhile.
- Retirement of a release or a term is not covered here.

## Alternatives considered

- **Close on the repaired source alone.** The trial shows a consumer that still gives the old answer.
- **Count a receipt from the day it is read.** The model then closes a reopened case on an old success.
- **Open a new case for stale output.** The history of the repair that failed would be somewhere else.
