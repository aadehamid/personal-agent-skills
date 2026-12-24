# Sources

This file lists what the ontology-engineering skill draws on: what the skill took from each, the version or date used, and how to check for a newer one. Agents do not read it. All text in the skill is our own wording.

## 1. The owner's decisions

- **What it is:** `docs/decisions/2026-12-21-ontology-project-record.md`, `docs/decisions/2026-12-21-ontology-request-routing.md`, `docs/decisions/2026-12-21-ontology-spend-limits.md` and `docs/decisions/2026-12-22-governed-reader.md` in this repository, each with the owner's words and the recommendations they approved in its answers file.
- **What the skill took:** a versioned project record that any agent can resume from without the conversation or a memory store; routing that sends each kind of request to its own skill, allows only the actions asked for, permitted for the kind and granted by someone the authority roster allows, and stops when no route qualifies; and spending held within the cost owner's limits, with reservations before parallel calls, no blind retry, and routes compared on held-out tasks; and one read-only service that decides every request by caller and purpose, at every interface.
- **How to check for an update:** read `docs/decisions/README.md` for a later record that changes the skill's scope.

## 2. Interview companions

The skill offers these by name and never runs them. It reads only their names and the versions a host's tools profile lists.

| Source | Version | Where used | What was taken |
|---|---|---|---|
| grill-with-docs, `skills/engineering/grill-with-docs/SKILL.md` in https://github.com/mattpocock/skills | commit `abeeaf9`, installed 2026-11-20 | `scripts/request.py`, `interview` | The name, and its use: one interview that sharpens a plan and records decisions as it goes. Offered when the decisions fit one session. |
| wayfinder, `skills/engineering/wayfinder/SKILL.md` in the same repository | the revision installed 2026-12-19; the install lock records no commit | `scripts/request.py`, `interview` | The name, and its use: a map of decision tickets that spans sessions. Offered when decisions span sessions or depend on each other. |

How to check for updates: compare each skill's `SKILL.md` at the repository's head with the installed copy. A changed name or purpose means `interview` and `templates/tools.toml` need the same change.

## 3. Formal checkers and pstack workflows

The skill routes each property to a checker and offers the pstack workflows that apply. It runs none of them. A missing checker blocks its claim; a missing workflow is still offered, marked not installed.

| Source | Version | Where used | What was taken |
|---|---|---|---|
| CrossHair, https://crosshair.readthedocs.io/ | 0.0.118 with z3-solver 5.5.0.0 | `scripts/request.py`, `VERIFIER`; the contracts in `scripts/test_route.py`, `scripts/test_resume.py` and `scripts/test_budget.py` (`reservation_arithmetic` and `settlement_arithmetic`), run by `scripts/check.sh` | The checker for a pure function and a bounded theorem. The repository's own pin, from `docs/decisions/2026-12-18-crosshair-symbolic-checks.md`. |
| TLC, the TLA+ model checker, https://github.com/tlaplus/tlaplus | 1.7.4, `tla2tools.jar` with sha256 `936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88`, the pin pstack's statechart workflow installs with mise; run on Java 11 or later | `scripts/request.py`, `VERIFIER`; `formal/Budget.tla` and `formal/Access.tla`, checked by `scripts/test_budget.py` and `scripts/test_reader.py` when `TLA2TOOLS` is set, as the repository's CI sets it | The checker for a race between agents or processes, and the model checks of the spending ledger and of a withdrawn permission. |
| Lean 4, https://lean-lang.org/ | not pinned; a route pins the version the tools profile lists | `scripts/request.py`, `VERIFIER` | The checker for a general theorem, used only when the property warrants it. |
| pstack (`cursor/plugins`): create-formal-verification-skill, maintain-formal-verification-skill, statechart | 0.15.51, commit `6e5454d3`, from `docs/decisions/2026-12-20-pstack-formal-verification.md` | `scripts/request.py`, `WORKFLOWS` | The workflow names and which checker each serves. A workflow is offered, and runs only after the caller says yes. |

How to check for updates: read the pstack decision record for a later version, and the CrossHair decision record for a new pin. For TLC, compare the pin in pstack's `skills/statechart/scripts/run.ts` with the one above, and rerun `test_budget.Model` on a new one. `test_budget.TLC_SHA256` holds the same sha256 and the repository's `.github/workflows/ci.yml` downloads the same version, so change both with this row; `test_budget.TlcPin` fails when the test's sha256 and the one in this row differ. Lean is not run by this repository, so nothing here needs a newer version.

## 4. The reading service

| Source | Version | Where used | What was taken |
|---|---|---|---|
| rdflib, https://github.com/RDFLib/rdflib | tested with 7.6.0; not pinned | `scripts/reader.py` | Parsing, SPARQL and the result formats. Tested: `FROM` loads a file or a page, and `SERVICE` calls another host, so the service refuses both. Also tested: `GRAPH` with a name that is not in the dataset is evaluated as an empty graph, so the service gives it no solutions through `CUSTOM_EVALS`. |
| owlrl, https://pypi.org/project/owlrl/ | tested with 7.6.2; not pinned | `scripts/reader.py`, `Reader.dataset` | The RDFS conclusions. Statements whose subject is a literal are removed. |
| SPARQL 1.1 Protocol, https://www.w3.org/TR/sparql11-protocol/ | W3C Recommendation, 21 March 2013 | `scripts/reader.py`, `Handler.request_fields` | The three ways to send a query, and the parameters that name graphs. |

How to check for updates: run `test_reader` with the newest rdflib and owlrl; the repository's check does so. `test_a_query_reaches_nothing_outside` fails when a new version names these parts of a query differently.

## 5. Files on Windows

| Source | Version | Where used | What was taken |
|---|---|---|---|
| Windows API documentation, https://learn.microsoft.com/en-us/windows/win32/api/ | read on 2026-12-23; the pages carry no version | `scripts/portable.py`, and its copy in ontology-lifecycle | The arguments and results of `CreateFileW`, `CloseHandle`, `GetFileInformationByHandleEx`, `LockFileEx`, `UnlockFileEx`, `GetFinalPathNameByHandleW`, `GetNamedSecurityInfoW`, `CreateDirectoryW`, `GetCurrentProcess`, `OpenProcessToken`, `GetTokenInformation`, `ConvertSidToStringSidW`, the two functions that turn a security descriptor into text and back, and `LocalFree`. |

How to check for updates: these functions are stable. Run `scripts/test_portable.py` on Windows after a change of Python or Windows.
