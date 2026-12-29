# Recorded answers, 2026-12-28: three rules on verification

The agent's question and the owner's words are exact, except where "[...]" marks a part about another repository.

## The agent's question

> ❓ **Q66** - **Add the missing shared rules to Home?**: Three small text changes are left, each with its own pull request:
> 1. Every excused check needs a reason and another control that covers it.
> 2. A result counts only for the function and limits that were really checked.
> 3. Tests need permission to use live services, sessions take turns with full checks, and an unfinished formal check may run once more. That last part depends on Q67.
>
> ➡️ Yes, all three.

Q67 asked what one project should do when a formal check runs out of time on a slow machine. The recommended option was:

> (a) Repeat that one check once, alone, and record both results. Never repeat a check that found an error.

The message ended:

> Do you approve the three rule changes in your Home repository (Q66), and building option (a) [...] (Q67)?

## The owner's answer, 28 December 2026

> I approved

## The plan that the message named

The message gave the path of a private plan as the full text. These are its three rules, word for word:

> **Rule.** When a gate lets named items pass without a result, each item has its own reason, the requirement it belongs to and another control that covers that requirement. The other control has been seen to fail on a deliberate fault. The gate reports an excused item that now passes, so that the list gets shorter.

> **Rule, in four parts.**
> 1. Before you rely on an older check for something costly, break the code on purpose and see the check fail.
> 2. Check the function that the application calls. A result about a helper or a reference says nothing about the application until a test links the two.
> 3. When code and a proof both state limits, a script compares them.
> 4. State how the software compares numbers separately from the tolerance an engineer accepts. Neither one changes the other.

> **Rule, in three parts.**
> 1. A test that uses a live service runs only when someone sets a flag for it and the owner has authorized it. A credential file on the computer is not permission. Other tests run with an empty home folder and with usage reporting off.
> 2. When several sessions share one computer, they take turns with full checks.
> 3. A formal check that ends without a result may run once more, alone. Both results are recorded. It never runs again after it found a counterexample.
