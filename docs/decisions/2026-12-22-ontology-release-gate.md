# Issuing only what was approved

Status: Decided  
Date: 2026-12-22  
Answers: [2026-12-22-ontology-release-gate-answers.md](2026-12-22-ontology-release-gate-answers.md)

## Context

A release is built again from its sources after a candidate was approved. `build_package.py` asks for an approval in words, and nothing ties those words to a candidate. In a trial, a definition was changed after the approval of `1.0.0-rc.1`. The build of `1.0.0` passed every check and carried the old approval.

The owner had approved the agent's recommendations on separate authorities, on readiness for a named use, on renewed assurance after a change, and on extending the construction skill. The answers file quotes them.

## Decision

The design below is the agent's, made under a standing delegation from the owner for this work; the owner can reverse it.

- **`ontology/scripts/release_gate.py` checks and issues one candidate.** `build_package.py` still builds, and the package format stays as it is. A project adopts the gate by writing a gate file.
- **Decisions bind to one digest.** It covers the candidate's manifest, the version and manifest of each package it loads, the uses, the author, the readiness report, the identity ledger, the mappings and the example graphs. When any of them changes, every earlier decision is stale. Asking for a new decision too often costs a few minutes. Missing a change costs a wrong release.
- **Three decisions are needed: technical, domain and release.** The author cannot give the first two. Only a person can give the last two. An owner who made the candidate may still release it, because the other two decisions come from somebody else.
- **The last decision on the current digest stands, for each authority.** A refusal blocks until the same authority approves.
- **The release is compared with the candidate by building the candidate again.** The release answers, with the version, date and approval set back, must give the approved candidate byte for byte. No list of allowed differences is needed.
- **Some things always block:** a failed construction check, a package that differs from a fresh build, an altered dependency or one that is itself a candidate, a match of records that waits for a person, a use with a required question that did not pass or with an exception that has expired, and a question that also read a file outside the release. No decision lifts them.
- **Example graphs are named, and neither declare nor describe a term.** Some questions need records that the ontology must not hold. Without this rule, a question could pass on a term that the release lacks.
- **The inputs are read once more after the release is written.** If one changed since the check, the release is taken back. No tool can prevent a change in the moment after that.
- **Findings that a recorded decision may accept are listed.** The technical decision covers them, because they follow from the candidate.
- **An older package is read and never changed.** The tool says what it records and that it has no technical or domain decision.
- Two pure rules decide what stands and whether to issue. CrossHair checks them. A TLA+ model checks the order of events, and the tests confirm that it fails when an approval leaves out the content, the dependencies or the uses, and when that last look is left out.

## Consequences

- The tool cannot tell whether a quotation is true, or whether a person holds the authority. The reviewer of the release's pull request checks that.
- It reads the readiness report and does not ask the questions again. A forged report passes.
- `build_package.py` alone can still issue a release, as before. The release checklist asks for the gate's report.
- `build_package.py` now writes a blank node that several shapes share under the same name in every build. Before, such a package differed from its own rebuild, so no gate could have passed it. Every other package keeps its bytes.
- The model allows two changes and one check at a time. It leaves out crashes and two runs at once. A release folder is never overwritten, so a second run stops there.

## Alternatives considered

- **Compare the meaning of the two RDF graphs.** It needs a rule for each difference that is allowed, and it would not cover the shapes, the changelog or the catalog record.
- **Store the decisions in the package.** This changes the package format, and older packages would need a migration.
- **Let a decision name only the candidate's version.** A candidate can be built again under the same version, which is the failure in the trial.
