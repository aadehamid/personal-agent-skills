# ontology-engineering

Coordinates ontology work. `route.py` routes a request to the one skill that serves it, with exactly the
actions its grants allow. `budget.py` holds billable work within the cost owner's limits, and `compare_routes.py`
chooses a route for a task from held-out results. `reader.py` answers agents and applications from the graphs and
passages that each may read. `resume.py` keeps the project resumable on any computer with Linux, macOS or Windows.

A request (new work, a read-only review, a change or an incident) names who asks, who owns the outcome, the
pinned targets and each grant with who gave it. `route.py` checks it against an authority roster (who may grant
what) and a tools profile (what this host has installed), and prints the entry point with its pinned version,
the allowed actions, every stop, the owner, scope, risk and prerequisites, an interview companion to offer and a
verifier for each property. It reads those three files and nothing else, and writes nothing. A specialist that
can start directly, ontology-validation or ontology-discovery, runs a byte-identical copy of `request.py` and
gives a request it serves the same answer.

A portable project record links to the project's authoritative
files by relative path and sha256, and records its decisions, approvals, checks, next action and the steps of the skills that were done, skipped or left open. `resume.py`
hashes the files again and reports the approved baseline, the next action and whether it is ready, the open
decisions, the unresolved approvals, the steps that somebody has to look at, and every recorded result that a changed or missing file has made stale. It
needs only the Python standard library: no network, no memory store and no conversation history.

## Start a new ontology

Open an agent in the folder where the ontology will live, with the documents in it, and say, with your own words in
place of the brackets:

> Use the ontology-engineering skill. I want to build an ontology for [area], so that we can answer: [three to five
> questions]. The sources are in [folder]. I am [name], the owner, and I approve the meanings. You may read the
> documents, take terms and claims out of them, draft, and test. You may not release.

New work needs the first three permissions; without one of them the route stops and names it. The fourth lets the
agent try its queries. The agent stops for you at each meaning that the documents leave open.

The agent may search public vocabularies online without asking you. It sends only general terms, never text from your
documents. If you want none of that, add: "Stay offline."

## Files

| File | What it does |
|---|---|
| `SKILL.md` | The steps and rules an agent follows. |
| `README.md` | This file: what each file does, and the skill's status. |
| `SOURCES.md` | The decisions, companions, checkers and workflows the skill names, their versions, and how to check for updates. |
| `scripts/route.py` | The coordinator's entry: routes a request (`ontology-request/1`) against an authority roster (`ontology-authority/1`) and a tools profile (`ontology-tools/1`), and prints the route (`ontology-route/2`). |
| `scripts/request.py` | The routing rules and formats, shared byte for byte with each specialist that can start directly; `scripts/test_shared_request.py` at the repository root keeps the copies equal. Its docstring holds the formats and exit codes. |
| `scripts/test_route.py` | The routing tests, and six bounded contracts CrossHair checks: one per kind (`new_work_never_widens` and the like), one for two targets, and one for a grant without a target. |
| `templates/request.toml` | A commented request to copy. |
| `templates/authority.toml` | A commented authority roster: who may grant which actions. |
| `scripts/check_tools.py` | Compares the skill versions in a tools profile with the skills installed on this host, and names what changed. It needs git for skills in a checkout, and changes nothing. |
| `scripts/test_check_tools.py` | Its tests, on real git checkouts and staged packages in temporary folders. |
| `templates/tools.toml` | A commented tools profile: the skills, checkers, companions and workflows a host has installed. |
| `templates/interview-record.md` | The manual record to keep when an interview companion is missing or declined. |
| `scripts/portable.py` | What `budget.py`, `reader.py` and `resume.py` need from the system, the same on Linux, macOS and Windows: locks, opening a file without following a link, replacing a file, and folders. ontology-lifecycle ships an identical copy. |
| `scripts/test_portable.py` | Tests for it on the system that runs them, with locks between separate processes. |
| `scripts/budget.py` | The spending ledger (`ontology-budget/1`): the cost owner's limits, and reserve, settle, timeout and release under one lock. |
| `scripts/test_budget.py` | The ledger tests, a race between two processes, the replay of the model's failing interleaving, an enumeration of every operation on every small ledger, the TLC model check, and two arithmetic contracts CrossHair checks. |
| `scripts/compare_routes.py` | Chooses a route for a task (`ontology-routes/1`) from controlled metering on held-out tasks (`ontology-metering/1`), and says why each other route was excluded. |
| `scripts/test_compare_routes.py` | The comparison tests. |
| `templates/routes.toml` | A commented task and three candidate routes. |
| `templates/metering.toml` | Commented held-out results for those routes in two domains. |
| `formal/Budget.tla` | The TLA+ model of workers sharing one allowance; each action is one ledger operation. |
| `formal/Budget.cfg` | The model with an atomic reservation: TLC finds no error. |
| `formal/BudgetBroken.cfg` | The model with the reservation split into a read and a write: TLC finds two workers overspending. |
| `scripts/reader.py` | The reading service: puts an access file (`ontology-access/1`) in force and answers each caller from what it permits, on 127.0.0.1. Needs rdflib and owlrl, and the ontology-discovery skill beside this one for passages. Its docstring holds the format, the interfaces and the replies. |
| `scripts/test_reader.py` | Tests on the running service, the replay of the model's three counterexamples, the TLC model check, and two contracts CrossHair checks (`one_role_at_a_time` and `premises_up_to_three`). |
| `templates/access.toml` | A commented access file to copy. |
| `formal/Access.tla` | The TLA+ model of two callers, changing permissions and kept answers. |
| `formal/Access.cfg` | The model with every safeguard: TLC finds no error. |
| `formal/AccessNoLastLook.cfg`, `formal/AccessOneKey.cfg`, `formal/AccessNoLock.cfg` | The model with one safeguard off: TLC finds a closed answer that leaves. |
| `formal/AccessServed.cfg` | Checks that the model hands a permitted answer over: TLC finds the steps that end with it. |
| `scripts/resume.py` | Reads and checks the record (`ontology-project/1`), hashes every artifact it names, writes the report (`ontology-project-resume/1`) and the memory summary (`ontology-project-summary/1`), and compares a summary from a memory store with the records. Its docstring holds the formats and exit codes. |
| `scripts/project_state.py` | The pure assessment: which results are stale and why, the baseline, the next action's status, and the reconciliation of a memory summary. No file access, clock or network. |
| `scripts/test_resume.py` | The tests, and `stale_up_to_three`, the bounded contract CrossHair checks. |
| `templates/project.toml` | A commented record to copy into a project folder. |

## How a route is decided

Each kind needs some actions and permits a fixed set: new work needs read, extract and draft, and may also test;
a review needs read and test, and may do nothing else to the ontology; a change needs read, draft and test, and may propose,
approve, release and deploy; an incident needs read, test and contain, and may approve and release. Installing,
network fetches, tracker writes, delegation and paid calls are never needed, and any kind may have them only
when asked for and granted. An action is allowed only when the request asks for it, the kind permits it, and
someone the roster lets grant it did, on every target or with `targets = 'none'`. A grant from anyone else is unknown authority. Any stop, a
missing entry skill included, allows nothing.

With more than one target, each grant names the targets it covers. An action that needs no target, such as opening
web pages, may be granted with `targets = 'none'`. The route then allows it and prints a `LIMIT` for each target that
the action has no grant on: nothing from that target may go into it. With one target, a grant without `targets` covers that target, so write
`'none'` there too when the giver meant only work that uses no target. Only a holder whom the roster does not limit to
named files can give such a grant, and it fits only the five actions that a kind never needs. The roster can limit a holder to files and
folders, so that the steward of one source cannot grant on another's. The tool cannot know that a limit was
forgotten: when the roster has several holders and the entry of one named in a grant has no
`targets`, the route prints a `NOTE`.
The agent asks the owner before it goes on, and records the answer in the roster: `targets = 'all'`, or the
holder's files and folders. Two more things are outside what the tool can see. It records
grants and no refusals, so another holder with authority over the same source could still grant what its steward
refused. It compares names and opens no target, so a link inside a steward's folder can lead out of it. `SKILL.md`
tells the agent what to do about both.

A request may hold no grants yet, and a roster no holders. Without grants, the route exits 1 and names each
permitted action that is missing. A grant while the roster is empty is unknown authority.
Exit 2 always means that a file is not valid.

One thing needs no grant: new work may search public vocabularies online for terms to reuse. The route prints it as
`STANDING`, beside the allowed actions and not among them. Any other fetch still needs a `network` grant.

CrossHair confirms over all paths, for every kind and action and whether it is requested, granted and granted
validly, that the action is allowed exactly when all three hold and the kind permits it
(one contract per kind, such as `test_route.review_never_widens`, run by `scripts/check.sh`). A fifth contract,
`each_target_needs_its_own_grant`, confirms for two targets that an action is allowed exactly when the kind permits it and
it is granted on both. A sixth, `only_an_optional_action_runs_clear_of_the_targets`, confirms that
a checked grant with `targets = 'none'` allows an optional action and no other. Unit tests cover the rest: reading the
grant, the roster's limits and the `LIMIT` lines. A test enumerates every set of up to three
actions with every combination of those flags, 769,216 cases, and checks that any stop allows nothing. Another does the same for every pair of actions
on two targets, 23,296 cases.

Interview companions and checkers are offered, not used. A focused interview offers grill-with-docs; decisions
that span sessions or depend on each other offer wayfinder. A pure function goes to CrossHair, a race to a TLA+
state model checked by TLC, and a theorem to Lean only when the request says a general proof is warranted;
otherwise CrossHair checks it on a bound. A missing companion names its limitation and points at the manual
record; a missing checker blocks its claim, and the route says a fallback test is not a formal pass.

## How spending is held within limits

Held is every reserved or unknown amount, and committed is every settled cost. A reservation is admitted only if
held + committed + its amount stays within the limit, and settling at a cost no higher than the reservation
never raises the sum, so no operation takes the ledger past its limit. CrossHair confirms both rules over every
integer (`test_budget.reservation_arithmetic` and `test_budget.settlement_arithmetic`, run by
`scripts/check.sh`). A test applies every operation to every valid ledger of up to two entries with a limit of
0 to 6, 47,160 cases, and checks the limit and one open attempt per step after each.

The model, `formal/Budget.tla`, ties each action to one ledger operation: Reserve is `reserve`, Timeout is
`timeout`, Settle is `settle` and Release is `release`, each run by `budget.transact` under the ledger's lock.
ReadBudget followed by WriteReserve is the same reserve rule with no lock, and Interrupt stops a worker
between them. A worker that restarts holds nothing in memory, so resuming is the same actions on the ledger; a
repeated delivery changes nothing, so it is a stutter step, and the tests check the ledger's bytes instead. TLC
1.7.4 checks the invariants WithinLimit (held + committed never passes the limit), NoBlindRetry (a later attempt
exists only once every earlier one is settled or released) and TypeOK. With two workers, two attempts each, a
limit of 3 and reservations of 2, the atomic model has 412 distinct states and no error. Without the lock, TLC
finds ReadBudget, ReadBudget, WriteReserve, WriteReserve: both workers read 0 and both reserve 2.
`test_budget.Race` replays that order through `budget.load`, `budget.apply` and `budget.store` with no lock:
both reservations are granted and the second write loses the first. The same order through `budget.transact`
refuses the second. Two processes racing for the last allowance, twelve rounds, never both win.

The model does not cover costs that vary per attempt, more than two workers or attempts, the elapsed and
locality limits (checked by the tests), or a file system whose locks do not work, as on some network drives. To check the model, set
`TLA2TOOLS` to `tla2tools.jar` 1.7.4 and run `test_budget.Model`; without it those two tests are skipped, which
is not a pass. The tests refuse a jar whose sha256 is not the pin in `SOURCES.md`. CI installs that jar
and sets `REQUIRE_TLC=1`, which turns a missing jar into a failure.

## How a withdrawn permission takes effect

A role gives a purpose, an interface and graphs or sources together. A caller may read a graph for a purpose
through an interface only when one of its roles gives all three, and a graph of conclusions only when the caller
may read every graph that it was drawn from. CrossHair confirms both rules over all paths, for two roles and for
three graphs with every pattern of `derived_from` (`test_reader.one_role_at_a_time` and
`test_reader.premises_up_to_three`).

Each answer is built from the permitted graphs alone and, but for a passage, kept under exactly those graphs. Before it leaves, as an
answer or as an error, the access file in force is read again under a shared lock that is held until the answer is handed over. `apply` takes
that lock alone. So a withdrawal takes effect when `apply` returns.

The model, `formal/Access.tla`, has two callers who ask the same question and up to three changes of permission.
TLC 1.7.4 checks that no answer leaves for a caller who may not read, at that moment, everything it was built from
(15,018 distinct states, no error). With one safeguard off, TLC finds a closed answer that leaves, and
`test_reader.Order` replays each case on the running service, with and without the safeguard:

| Safeguard off | What TLC finds |
|---|---|
| The last look at the permission | The permission is withdrawn while the answer is built, and the answer leaves. |
| The permitted graphs in the key | One caller's kept answer is found by another caller with the same question. |
| The lock | The permission is withdrawn between the last look and the handing over. |

The model covers the order of these steps only. It is no proof that access is closed everywhere. It leaves out:

- whoever can read the graph files, the state folder, the service's memory or another store directly, and any
  process of the same user;
- an answer that was delivered earlier, and copies made of it;
- how long an answer takes, which may tell a caller something about the size of the permitted graphs or about
  whether an answer was kept;
- several hosts: the lock needs one computer whose file system supports locks;
- what a permitted graph itself says about a closed one. A passage that repeats six words of a closed source, or
  its id, title or path, is refused, and that refusal can tell a caller that something is closed. Search and query
  do not compare texts.

A graph that was loaded with the named digest goes on answering when its file changes later: it is still the approved
content. Until a new access file names the new digest, anything that has to be read again gives 503. A passage gives
503 also when a closed source cannot be read or has changed, because nobody can then tell whether the passage repeats
it, and when it comes from a compiled copy whose words are not its original's. Passages are looked up again each time.
The reply does not say which file it was, but a caller may guess.

One query is worked out at a time, so a slow one makes other callers wait. It does not hold up `apply`. rdflib's
SPARQL client sends its default graph's name unless it is opened with `Dataset(store, default_union=True)`; without
that, the answer is empty.

## How staleness is decided

A check records the digest of each input it ran on and, for each check it runs after, the run digest of the run
it relied on. A run digest identifies the recorded state of a run, which identical runs share: its id,
input digests, result and the runs it ran after. A check is directly stale when an input's file now has another digest or is missing, or when a check it
ran after has another run digest now: it was run again with other inputs, another result or after other runs.
A rerun that changes none of these keeps its run digest, since nothing a later check relied on changed. It is stale when it is directly stale or runs after
a stale check. A granted approval is stale when its file no longer has the approved digest. An accepted decision
records the digest of each piece of evidence it was made on; when one no longer matches, the decision is flagged
for review and blocks a next action that needs it, and is never reopened. A failed or blocked check, a pending
approval and an open decision block the next action that needs them, but invalidate nothing.

CrossHair confirms over all paths, for three checks with every set of directly stale checks and every `after`
edge to an earlier check, that a check is stale exactly when it is directly stale or runs after a stale check
(`test_resume.stale_up_to_three`, run by `scripts/check.sh`). A test checks the same rule in 1,024 cases: every set
of directly stale checks on each of the 64 graphs of four checks whose `after` edges point to an earlier check.
Another checks that the result does not depend on the order the record lists checks in, and another that a chain
of 5,000 checks does not reach Python's recursion limit.

## On Windows

On each change, CI runs the tests of these scripts on Windows Server 2025 with Python 3.11, in an account without administrator rights. It also starts the scripts in Windows PowerShell, by the commands that this skill prints. Neither WSL nor Docker is used. Windows 10 and 11 have not been tried.

- `portable.py` has tests of its own for what Windows does differently: locks, links, private folders and paths.
- Skipped there: the tests that put a named pipe in a folder, make a second process with `fork` or set a limit on open files. Python offers none of the three on Windows. The TLA+ models and the CrossHair conditions are checked on Linux.

## Status

- Resuming added on 2026-12-21. Decided in `docs/decisions/2026-12-21-ontology-project-record.md`. Since 2026-12-28 the
  record can hold a table for each step of a skill, and `resume.py` prints each step that is open, skipped, not listed, or
  done with a proof that does not hold now.
- Spending limits added on 2026-12-21. Decided in `docs/decisions/2026-12-21-ontology-spend-limits.md`. The tests
  hold a reservation within the limit and refuse one beyond it, free what a settlement did not spend, keep a cost
  above its reservation from settling, make a worker wait for the lock and decide on what the holder wrote, race
  two processes for the last allowance, replay the model's failing interleaving, block every retry of a step whose
  outcome is unknown until the meter settles it, allow one open attempt per step and no more attempts than the
  limit, take a repeated operation, a late timeout after settlement included, as a duplicate that changes nothing
  and refuse a reused key, refuse a locality outside the ledger, work past the elapsed limit and a worker beyond
  the delegation limit, read a restarted worker's open reservation, leave no ledger when a crash interrupts its
  creation, refuse 17 kinds of malformed ledger (an entry in a locality the ledger does not allow, an attempt
  after an unknown one, a field given twice, an unpaired surrogate and an integer above 10^15 among them), refuse
  a reservation, or a ledger, that leaves too little room to settle every open reservation within 4 MiB, keep a
  compact ledger written elsewhere readable after a settlement, take a reservation in a folder that cannot be
  read, a ledger over 4 MiB, a ledger through a link and bad arguments, and write nothing but the ledger and its
  lock. The comparison tests exclude a route for its locality, permission, capability or validation, count failed
  and rejected attempts and reviewer time per accepted result, choose a deterministic route that meets the bar
  over a cheaper model, exclude a route below each bar, exact answers included, with no accepted task even when
  the bar allows none, or with held-out tasks from one domain, stop when none qualifies, and refuse malformed
  inputs, one task in two domains among them.
- Reading service added on 2026-12-22. Decided in `docs/decisions/2026-12-22-governed-reader.md`. The tests warm
  the kept answers, withdraw a role and ask again through query, conclusions, search, passages and export, with a
  caller who keeps the role as the control; compare every refusal byte by byte; compare a closed graph and source
  with ones that never existed; use rdflib's own SPARQL client as a second consumer; refuse FROM, SERVICE and
  updates without a connection; withdraw a role while an error is being found; give a graph a new name; conclude
  inside each named graph and across all of them; ask about a graph that is not there; show a compiled copy only while
  it matches its original; hold a caller who does not read to the time limit; and check that a suggestion
  writes one file in the intake folder and changes nothing else.
- Routing added on 2026-12-21. Decided in `docs/decisions/2026-12-21-ontology-request-routing.md`. The tests
  route each kind to its own entry point, fall back from ontology-discovery to ontology for new work, stop an
  incident while ontology-lifecycle is missing and still route a review, refuse an edit, approval, release or
  deployment on a review whatever is granted, stop on missing and unknown authority, stop when one of two sources'
  stewards withholds an action, stop an intake with no grants and an empty roster and name what is missing, keep approval from a
  drafting grant, need a grant for an install or network fetch, offer each companion and checker without adding
  an action, block a claim whose checker is missing or whose route lacks test authority, give a specialist and
  the coordinator the same answer, refuse 30 kinds of malformed request, an integer too long to read and 11 of malformed roster or profile,
  open no network connection and write no file. ontology-validation's `test_check_request.py` runs a real
  read-only review through the specialist's entry and checks that nothing but the report is written;
  ontology-discovery's does the same for new work, tracing a claim to its pinned document.
- The tests resume a copy of the project in another folder, with the original deleted, from a process whose
  environment holds only a `PATH` with Python on it and an empty home folder, and check that the report is
  identical and holds no absolute path. They cover a changed source, changed approved definitions, a missing file,
  a changed instance file, a missing approved file, a check run on an older file
  than the one recorded, a check run on the current file while the record's entry lags, an upstream check run
  again before the checks after it, an approval of a digest the record has moved past, a decision whose evidence
  changed and whose artifact entry was then updated, a failed check, a pending approval and an open decision; a
  stale memory summary, one that claims a blocked action is ready, one from a record changed only in a comment, a
  current one, and 14 kinds of malformed one; memory named as a check input, decision evidence or approval
  subject, and a memory summary or report listed as evidence, with or without `--memory`, over 1 MiB
  or re-serialized, also behind a byte order mark; approvals of evidence or instances; one file under two roles, also through a hard link;
  names that match only in another case or Unicode form, which read as missing, including a misspelled name
  that is a link; an identical rerun and a rerun with a new result; 74 kinds of malformed record, 17 of them in a step table; text that is
  not a record, and values too large or too deep to print; a name too long, an unreadable folder and a folder
  that cannot be searched; a named pipe as the record or the memory summary; links on artifact paths (absolute,
  climbing out, inside the project, missing, to themselves, to a folder), all refused; a file or folder replaced
  by a link during the walk, and the project folder replaced after the record is read; the same path listed
  twice; empty arguments; output paths that name an input (directly, through a hard link, a
  case variant, a missing folder or a missing input) or each other, and pairs of names a folder may treat as one
  file, which never overwrite each other; output paths read as the operating system reads them (a trailing `/`,
  `..` after a link); an output folder changed after the check; an input moved onto an output's name, before
  or after the output's earlier content is moved aside, which is never overwritten; a write that fails part way, which leaves every
  output as it was, and a rollback that fails too (a link, a removal or a lookup), which keeps the earlier
  content and names where and which output is still in place; the same console report whichever name reaches
  the record, whatever the console's encoding, whatever encoding the locale gives file names, and on every
  Python version; and no bytecode written.
- Cross-host: the reviewed branch's lookups were compared on macOS and two Linux containers over 300 random
  project trees (10,140 lookups of names in other cases and Unicode forms), with identical answers.
- Open, each with what it needs:
  - A rehearsal on a second physical host: the tests change folder, environment and home; a run in a Linux
    container is recorded in the pull request that added this skill.
  - Writing the record: `resume.py` reads it; an agent writes it by hand from the template. A helper that records
    a check's input digests as it runs would remove the hand step.
  - An incident stops until ontology-lifecycle is installed. It, ontology-validation and ontology-discovery ship
    specialist entries.
  - The tools profile is written by hand. A helper that lists what a host has installed would remove that step.
  - `formal/Budget.tla` and `formal/Access.tla` are kept in step with `budget.py` and `reader.py` by hand. CI runs
    TLC on the models, but nothing checks that a model still matches the code: when the operations change, update
    the model with them.
  - The reading service holds its graphs in memory and listens on 127.0.0.1 only. A use from other hosts needs a
    proxy with TLS in front of it, and a large graph needs a store with the same decision in front.
