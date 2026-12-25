# Review standards

Apply the working requirements in `AGENTS.md` and the review process in the
repository's `way-of-working` skill. Read the check result for mechanical gates.
Review the meaning and scope of the change, including whether source claims and
recorded decisions support it.

Add a repository-specific rule below only when an observed defect justifies it,
with evidence of that defect.

## Rules

- **Hold a "CI Win" pull request until a finished run has measured it.** Compare
  the seconds of whole `ci` runs, from `createdAt` to `updatedAt` in
  `gh run list --workflow ci --json databaseId,headSha,conclusion,createdAt,updatedAt`:
  - Before: the five newest successful runs on `main`.
  - After: a finished, successful run of the head under review.

  While the run of the head is still going, give no MERGE. A gain is established
  only when the time after is below the fastest of the five. Otherwise HOLD,
  unless the description says that no gain is established, gives another reason
  to merge, and the label "CI Win" is removed. The description names the six
  runs and their seconds.
  Evidence: on 25 December 2026, pull request 263 got a MERGE verdict while its
  own run was still going. That run took 297 seconds, and the five newest on
  `main` took 226 to 270. Pull request 262 merged on one run, and later runs did not confirm its gain. Decision:
  [2026-12-25-ci-win-measurement.md](docs/decisions/2026-12-25-ci-win-measurement.md).
