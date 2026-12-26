# Review standards

Apply the working requirements in `AGENTS.md` and the review process in the
repository's `way-of-working` skill. Read the check result for mechanical gates.
Review the meaning and scope of the change, including whether source claims and
recorded decisions support it.

Add a repository-specific rule below only when an observed defect justifies it,
with evidence of that defect.

## Rules

- **Hold a "CI Win" pull request until a measurement is stated.**
  Evidence: on 25 December 2026, pull request 263 got a MERGE verdict while the
  run that would measure it was still going. That run took 297 seconds, and the
  five newest on `main` took 226 to 270. Decision:
  [2026-12-25-ci-win-measurement.md](docs/decisions/2026-12-25-ci-win-measurement.md).
  The label counts only when a finished, successful `ci` run of the head takes
  less time than the fastest of the five newest successful runs on `main`.
  HOLD until there is such a run or the label is gone.
