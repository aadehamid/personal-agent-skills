# Recorded answers, 2026-12-21: finding ontology candidates locally with spaCy rules

The agent asked these questions in the working session. The owner's words are exact. Times are US Central.

## The agent, 21 December 2026, 08:08

The question that ended a status message. One internal label in it is replaced with its meaning in square brackets; nothing else is changed.

```text
May I fetch a pinned spaCy version through uv, the way the repository already fetches CrossHair, so the [local language processing] extraction can run here and in CI?
```

## The owner, 21 December 2026, 08:09

> yes, fetch a pinned spaCy through uv

## The agent, 21 December 2026, 11:56

The decision part of a status message, quoted in full. The rest of the message reported progress on private work items.

```text
**The decision.** I recommend the same split as the tracer:
- **Guaranteed, by construction:** spaCy never reads a restricted source, a compiled copy of one, or the chosen document's restricted lines. The report, errors and replay never carry restricted material.
- **Best effort:** catching another restricted source's wording or name inside a permitted document. The report already counts every line it withholds, so a person with access checks the candidates before they're shared.

The other option is a hard rule: refuse to extract at all when the sources record holds any other restricted source. That guarantee is complete, but it means people must keep a separate sources record for extraction.

Should extraction get the same split as the tracer (my recommendation), or the hard rule that refuses extraction when any other restricted source is in the record?
```

## The owner, 21 December 2026, 11:57

> yes please

## The agent, 21 December 2026, 12:31

The message after the fifth review round, quoted in full.

```text
Round 5 found two more defects in the guarantee, so I've stopped here as promised rather than starting a sixth round. Both are narrow:

1. **Replay can read a restricted file through a hard link.** The rule against recording one file twice compares paths, so two hard links to the same file pass as different files. Extraction itself refuses this case, because it checks that every restricted file is the recorded version. Replay doesn't run that check, so a sources record with an out-of-date digest lets the hard link through. **Fix:** decide whether two entries are the same file by its identity on disk rather than by path. That closes it for the tracer, extraction and replay alike.

2. **Exit 2 can leave a report behind when the system refuses to delete it.** This only happens in a folder that allows creating files but not deleting them. The tool already says the file was left and prints no traceback, but the docs promise that exit 2 leaves nothing. No code can delete a file the system won't let it delete. **Fix:** make the docs say what happens: exit 2 leaves nothing, unless the system refuses to remove a file the run created, in which case the error says so.

**Options**
- **A (recommended):** make both fixes, each with a test that fails first. Then ask Codex to confirm only those two fixes, as I did for the tracer's hard-link fix. Then open the PR, where CI and the Cursor bot still review it.
- **B:** open the PR now, and file the two findings as issues to fix in a follow-up PR.
- **C:** make the fixes and run a sixth full review round.

The rounds are shrinking: 6, 3 and 2 findings before the split, then 7 and 2 in the focused rounds. Neither new finding comes from the best-effort check.

Shall I go with A: make the two fixes, have Codex confirm just those, then open the extraction PR?
```

## The owner, 21 December 2026, 13:02

> yes, make the two fixes and open the PR. lets go with option A
