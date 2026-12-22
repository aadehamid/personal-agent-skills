# Recorded answers, 2026-12-21: when a finding holds the terminology matcher

This entry is copied from the owner's working session with the agent. The part of the agent's message that asks the question is quoted exactly; the status report before it is left out. The owner's words are exact and complete. Times are US Central.

## The agent, 21 December 2026, 23:18

```text
**Why this keeps going:** the last two blocking findings are both about reusing an old matcher file after a future update. Neither affects how the tool works today, and Codex has confirmed the ten earlier fixes.

**My recommendation:** have Codex do one last check of this commit, but change what stops the merge. I'd still stop for anything that:
- exposes restricted or unapproved material
- gives a wrong match or misses an approved term in the version being merged
- shows that this fix doesn't work

I'd record anything that depends on a future update as a follow-up issue and merge anyway. If you'd rather keep the current rule, I'll stop for any finding Codex calls blocking.

Do you want me to add this fix, get that last Codex check, and then push, open and merge the pull request under the new rule, once CI and the Cursor bot pass?
```

## The owner, 21 December 2026, 23:25

> go ahead

## What followed

This part is the agent's. The last check found that an update of the scripts in the moment the tool starts can give a matcher the wrong version. The owner's answer came before that finding. The agent applied the rule to it, because it needs a later update of the tool, and recorded it as issue #206.
