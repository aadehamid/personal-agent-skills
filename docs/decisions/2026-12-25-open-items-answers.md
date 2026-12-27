# Recorded answers, 2026-12-25: seven open items

The agent's list and the owner's words are exact. The same message also held questions about the Entire test on the owner's laptop, which are left out.

## The agent's list

> - **a.** Keep the new hook that links commits made during a `/goal`. I recommend yes.
> - **b.** Has KPI Store 1.2 shipped? Issue 108 waits for it.
> - **c.** Count a "CI Win" only when a run beats the fastest of the last five on `main`. I recommend yes.
> - **d.** Fix issue 266 next, where the Rex review script stops if a pane has no window. I recommend yes.
> - **e.** Accept my wording for the correction, flaky-test and gate rules, and the quote-checker details. I can show you the text first.
> - **f.** Check that the Cursor reviewer's dashboard instructions mention `REVIEW_STANDARDS.md`.
> - **g.** Turn on the GitHub rule that blocks merges into `main` in `personal-agent-skills` until `check` passes. This changes a GitHub setting, so I need a clear yes.

## The owner's answer, 25 December 2026

> a. yes; b. yes it has shipped ; c. yes ; d. yes ;e. accepted ; f.  g. yes

Item f had no answer that day. The next section has it.

## The follow-up, 26 December 2026

The agent asked about item f again, and about two settings of the rule in item g. The words are exact. The message and the answer also held an item 1, which concerns neither and is left out.

> 2. **Look at one Cursor setting.** Cursor reviews your pull requests automatically, using instructions saved in your dashboard. Open that automation and check whether its instructions mention `REVIEW_STANDARDS.md`, the file that holds your review rules. Tell me "yes" or "no". If it's no, I'll write the line for you to paste in.
>
> 3. **Answer one question about GitHub.** You approved a rule that code must pass its check before it reaches `main`. I chose two details without asking you:
>    - Nobody can skip the check, including you.
>    - The rule also applies when someone pushes straight to `main` without a pull request.
>
>    I recommend keeping both. The downside is that you can't force an urgent change through while the check is failing.

The message ended with this question:

> Do you want to keep both GitHub settings: nobody can skip the check, and it also covers direct pushes to `main`?

The owner answered:

> 3. I am good with this

and on the next line:

> 2. it did not o not mention `REVIEW_STANDARDS.md` anywhere.

## The text for the automation, 26 December 2026

The agent gave the owner this text to add at the top of the instructions of the automation "Review personal-agent-skills pull requests":

> Before you review, read AGENTS.md and REVIEW_STANDARDS.md at the root of the repository, if they exist. Read them from the pull request's base branch, not from the pull request's own version. Apply every rule in REVIEW_STANDARDS.md. If a rule there says HOLD, your verdict is HOLD and you must not merge. Name the rule in your review.

The owner answered:

> this is now added to the automation agent

## What each answer settles

| Item | Where it is recorded |
|---|---|
| a | [Entire must work with the way of working](2026-12-25-entire.md) |
| b | [Which of five older issues to act on](2026-12-25-older-issues.md) |
| c | [A "CI Win" pull request waits for a stated measurement](2026-12-25-ci-win-measurement.md) |
| d | [Issue 266](https://github.com/aadehamid/personal-agent-skills/issues/266), which needs no record |
| e | [Which of five older issues to act on](2026-12-25-older-issues.md), [Each repository names its gates](2026-12-25-gate-consistency.md) and [the quote checker](2026-12-25-quote-reader.md) |
| f | [A "CI Win" pull request waits for a stated measurement](2026-12-25-ci-win-measurement.md), "Consequences" |
| g | [Each repository names its gates](2026-12-25-gate-consistency.md), "GitHub requires the check" |
