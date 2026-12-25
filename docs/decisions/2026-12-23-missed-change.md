# Finding a change that nobody reported

Status: Decided  
Date: 2026-12-23  
Answers: [2026-12-23-missed-change-answers.md](2026-12-23-missed-change-answers.md)

## Context

In a trial, a lending policy changed upstream from 21 to 14 days and the message about it was lost. The competency question still passed, because it compares the ontology with itself. `assurance.py` noticed that checked code had changed, but only told whoever ran it, in the same words each time. Nothing named an owner, a deadline or a use that had to stop.

The owner had approved scheduled comparison beside notifications, one traceable case for related signals, restrictions approved in advance on the smallest safe scope, a deputy and an escalation path, and no edit on detection. The answers file quotes this.

## Decision

The design below is the agent's, made under a standing delegation from the owner for this work; the owner can reverse it.

- **A new skill, `ontology-lifecycle`, with one script, `watch.py`.** It is the entry for an incident, which the coordinator already named.
- **Every scan compares each item with its pin.** A notification is extra evidence and is never needed. A lost one delays a finding until the next scan.
- **A case is worked out from an append-only ledger and never stored as a flag.** An item has at most one open case, so repeated scans cannot open a second one.
- **A look that failed is its own outcome.** It never counts as "the same", and it does not move the day of the last comparison.
- **A use is supported only when everything it rests on was compared in time.** A use that nothing watches is unknown. A look counts only for the pin, the uses and the concepts that the watch file named at that moment.
- **Restrictions are approved in advance, for each use.** Without one, the use is under review and its owner is asked.
- **An unknown scope reaches every use.** So does a report about something that nobody watches.
- **Only a false alarm can be dismissed here.** The dismissal names a digest of what was reviewed, looks again first, and covers that exact content and those uses, with their concepts, only. A broken property, a lapsed exception and a pin that was ever moved while the case was open are not false alarms.
- **A report about something unwatched is ended on evidence alone.** There is nothing to look at, so the person who states the coverage answers for it.
- **A property needs a witness that runs the real code.** A failing check alone does not say whether the model or the code is wrong.
- **For matched terms the baseline and the ledger hold digests, not text.** The baseline is the ordered list of readable lines, so a repeated, moved or removed line shows. A changed label reaches only the uses that rely on its concept. Results that leave out readable lines are refused, and lines that may not be read are counted and sent to a person.

## Consequences

- Somebody has to run the scan on a schedule. The time between two scans is how long a change can go unnoticed.
- Each consumer has to ask for its state before it reads. Nothing else stops it.
- A case stays open after a repair, with its restriction, until the repair is verified at each consumer. [Closing a case only when every consumer holds the repair](2026-12-23-case-closure.md) says how.
- Commands named in a watch file run on the computer that scans.

## Alternatives considered

- **Act on notifications only.** The trial shows what happens when one is lost.
- **Store open cases in a file that people edit.** Two scans at once, or a careful edit, could lose or double a case.
- **Let the scan update the pin when a change looks harmless.** Then nobody would have decided that it is harmless.
- **Run spaCy inside the scan.** The scan would then need it everywhere. It reads the report instead, and refuses one that is not about the present files.
