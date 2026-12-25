# Improving the standard

Read this after a session with repeated review rounds, when the owner corrects how you work, or when the owner asks for a retrospective.

## The loop

1. Run a retro on the session (the `retro` skill in mattpocock-skills): list where the agent lost time or the reviewer held a PR, in order of cost.
2. For each lesson, choose exactly one home:
   - a **check** (a script, test or CI job) when a machine can catch it;
   - the project's **review standards** when it is a judgement only a reviewer can make in that project;
   - **this skill** when it holds for any project;
   - the agent's **memory** when it is about one owner's preferences or one machine.
3. Make the change through a PR, like any other change.
4. Remove what no longer earns its place: a rule whose decision changed, an instruction a check now enforces, a memory note that only replays history.

## When the owner corrects you

Apply the correction to the work in hand. If it would also hold next time, ask once, before that work goes to review: "Should this be a standing rule?" Put several corrections in one question. A one-off fix, such as a typo or a wrong name, needs no question. While the owner is away, the work goes on and the question waits for the next summary they read.

- **Yes:** give the rule one home by step 2 of the loop, and land it by step 3. A rule for the agent's memory needs no pull request.
- **No, or a reply that leaves the question out:** it holds for this work only. Do not ask about it again.

## Signals worth a retro

- More than two review rounds on one PR.
- The same kind of finding on two different PRs.
- A figure, status or rule found stated two ways.
- A tool call that returned far more than the answer needed.

## Done when

Every lesson from the retro, and every correction the owner made a rule, is in one home, merged where it is a file of a repository, and nothing it replaces is left behind.
