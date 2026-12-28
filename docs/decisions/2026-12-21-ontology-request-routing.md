# Routing an ontology request without widening authority

Status: Decided  
Date: 2026-12-21  
Answers: [2026-12-21-ontology-request-routing-answers.md](2026-12-21-ontology-request-routing-answers.md)

## Context

The ontology skills have one coordinator, ontology-engineering, and specialists that each own their methods: ontology (construction), ontology-validation (checks), ontology-change (changes to a release), and, still to build, ontology-discovery and ontology-lifecycle. A request can arrive at the coordinator or straight at a specialist. Until now nothing decided which skill takes a request, which actions it may take, or who may allow them, so a specialist started directly and the coordinator could treat the same request differently, and drafting work could drift into approving or releasing it.

The owner's design interview for the ontology skills settled the rules on 19 and 20 December 2026. The answers file quotes the questions, the recommendations and the owner's words.

## Decision

The owner approved Round 2, which holds questions 2 and 5, as recommended (19 December 2026):

> Yes, agree with all four recommendations (Q2 through Q5)

2. Should a dedicated coordinator guide the workflow while each specialist skill remains directly callable?

> Yes. The coordinator reads project status, identifies the next unmet requirement and routes work. Specialists own their methods and checks.

5. Should agents proceed through reversible work but stop for owner decisions about meaning and release?

> Yes. Allow extraction, drafting and testing within the authorized scope. Require owner approval for scope, disputed meanings, rule changes and release unless explicitly delegated.

The owner approved Round 12, which holds questions 69 and 70, as recommended (20 December 2026):

> Approve Round 12 Q68 to Q76 as recommended and update the architecture and graph

69. Should the system use deterministic tools before asking a model?

> Yes. Use parsers, queries, reasoners and validators for work with explicit rules. Use models for interpretation and proposals. A model cannot waive a failed check or approve its own proposal.

70. Should routing depend on the task and data policy rather than a fixed model for each skill?

> Yes. First exclude destinations that lack permission, locality, capability or validation. Then choose the least costly route that meets the task’s quality and latency requirements. Pin the actual tool, model and policy versions. Stop if no route qualifies.

The owner approved Round 14, which holds questions 86, 87 and 90, as recommended (20 December 2026):

> Approve Round 14 Q86 to Q94 as recommended and update the architecture and graph

86. Should we preserve the five existing data skills and add four entry points?

> Yes. Retain ontology, ontology-change, rdf-store, ontology-to-lpg and ontology-visualization. Add ontology-engineering, ontology-discovery, ontology-validation and ontology-lifecycle. Keep every specialist callable independently. One distribution does not mean every run requires all tools.

87. Should the coordinator and specialists share one versioned project record?

> Yes. Give ontology-engineering responsibility for planning, routing, limits, prerequisites and resume. Let specialists own their checks. Use versioned files, not chat or Relate alone, for authoritative state. Keep the consumer register separate from conversational memory.

90. Should ontology-validation be a separately callable companion?

> Yes. Reuse existing checks and add typed answer comparisons, named graph and inference profiles where required, consumer replay and a use-specific evidence report. Preserve presence checks for questions that only ask about existence. No independent release authority.

## How it is carried out

This is the agent's design, made under a standing delegation from the owner for this work; the owner can reverse it.

- A request is a TOML file (`ontology-request/1`) with its kind (new work, review, change or incident), who asks, who owns the outcome, the pinned targets and each grant with who gave it. An authority roster (`ontology-authority/1`) says who may grant which actions; a tools profile (`ontology-tools/1`) pins what a host has installed. ontology-engineering's `route.py` reads the three and prints the route. It writes nothing and opens no network connection.
- Each kind needs some actions and permits a fixed set. A review only reads and tests, so it never edits, releases or deploys (question 90: no release authority). An action is allowed only when asked for, permitted for the kind, and granted by someone the roster lets grant it; drafting never grants approval (question 5). Since 26 December 2026 it must also be granted on every target: see [the amendment](#amendment-26-december-2026-a-grant-names-its-targets). Since 27 December 2026, a grant to install, use the network, write to a tracker, delegate or make a paid call may name no target instead, with a limit on each target left out: see [the second amendment](#amendment-27-december-2026-a-grant-for-an-action-that-uses-no-target). Installing, network fetches, tracker writes, delegation and paid calls need their own grant. Any stop allows nothing (question 70: stop if no route qualifies).
- Each kind has its own entry: ontology-discovery, then ontology, for new work; ontology-validation for a review; ontology-change for a change; ontology-lifecycle for an incident. A missing skill stops only its own kinds (question 86).
- The routing rules live in one file, `request.py`. Each specialist that can start directly ships a byte-identical copy, so it gives a request it serves the same answer as the coordinator (question 2); a repository test compares the copies and runs both entries on the same requests. Code cannot be imported across skills, since each is installed on its own.
- Interview companions (grill-with-docs, wayfinder), formal checkers (CrossHair, TLC, Lean) and pstack workflows are offered by name with a reason, invoked only after the caller says yes, and add no action. A missing checker blocks its claim; a fallback test is not a formal pass.

## Alternatives considered

These are the agent's summary, not the owner's words.

- **Import the coordinator's module from each specialist.** One copy, but a specialist would then need ontology-engineering installed, against question 86.
- **Let each specialist write its own request check.** Each stays small, but the checks drift, and the same request could be allowed by one entry and refused by another.
- **Treat a grant as the permission itself.** Simpler, but anyone could write a grant; the roster makes unknown authority detectable.

## Amendment, 26 December 2026: a grant names its targets

This is the agent's account. A project that uses the skills reported two problems, and the agent reproduced both:

- A grant named an action and its giver, but no target. With two sources and a steward for each, the grants of one steward made the route ready for both, although the other steward had allowed reading only. Splitting the request in two did not help while both parts used one roster.
- A request with no grants yet, or a roster with no holders, ended with exit 2, the code for a file that is not valid. Nothing told the person which actions to ask for.

The owner approved the fixes on 26 December 2026. [The answers file](2026-12-21-ontology-request-routing-answers.md#the-owner-26-december-2026) has the question and the exact words. The question named one effect: a request with several sources stops unless its grants name the sources they cover. The other details are the agent's:

- A grant and a roster holder may list `targets`. A grant lists targets of its own request. A holder lists files, or folders that end in `/`.
- An action is allowed only when it is granted on every target. This holds for installs, network fetches, delegation and paid calls too, because some of them send a source's text elsewhere. (Note, 27 December 2026: such an action may now also be granted with `targets = 'none'`, and nothing from a target left out may go into it: see [the next amendment](#amendment-27-december-2026-a-grant-for-an-action-that-uses-no-target).)
- With one target, a grant may leave `targets` out, so earlier requests with one target keep their answer. With several targets, a grant without them stops the route.
- A holder without `targets` may grant on every target, as before. The tool cannot know whether a limit was forgotten. When the roster has several holders, the route prints a `NOTE` with the name of each such person named in a grant. The agent asks the owner before it goes on and records the answer in the roster, where `targets = 'all'` says that every target is meant. The same rule is in each skill that can start directly.
- The tool records grants and no refusals, and it compares the names of targets without opening them. The skill therefore tells the agent never to fill one steward's refusal with another person's grant, and to list each file by its own path and not through a link.
- A ruling on a term (`reuse.py`) and a vocabulary profile (`terms.py`) need an approver whom the roster does not limit to named files.
- `grant = []` and `holder = []` are valid. Without grants, the route stops with exit 1, allows nothing and names each permitted action that is missing. Exit 2 always means that a file is not valid.
- The formats keep their names, `ontology-request/1` and `ontology-authority/1`. An older copy of `request.py` refuses the new field with exit 2, so it cannot misread it.

## Amendment, 27 December 2026: a grant for an action that uses no target

This is the agent's account. A project that uses the skills reported two effects of the amendment above, and the agent reproduced both:

- Two requests that were ready before stopped, and nothing said that the rule was new. After each stop about targets, the route also printed `missing authority`, although the owner had granted the action.
- The owner had granted opening web pages. The route asked on which of five local files they granted it, which means nothing for a web page.

These details are the agent's, under the owner's standing approval to fix reported problems. The rule that the owner approved stays: a request with several sources stops unless its grants name the sources they cover.

- A grant to install, use the network, write to a tracker, delegate or make a paid call may say `targets = 'none'`. The route then allows the action and prints a `LIMIT` for each target that the action has no grant on: nothing from that target may go into it. A person or an agent keeps to the limit; the tool cannot enforce it.
- The grant has to say `'none'`. In a request with several targets, a grant without `targets` still stops the route, because the tool cannot know whether the giver meant that a source may be sent out. With one target, it still covers that target, as the amendment above says.
- Only a holder whom the roster does not limit to named files can give such a grant. No other action may have one, since reading, drafting and the rest act on targets.
- When a grant names no targets, the route no longer adds `missing authority` for the same action on the targets that the giver may grant on. A `NOTE` says when the rule came in and how to correct the request.
- The report is now `ontology-route/2`, because a program that reads the allowed actions has to read the limits too. `ontology-request/1` keeps its name: every request that was valid is still valid, and an older copy of `request.py` refuses `'none'` with exit 2.

Not chosen: reading a grant without targets as covering every target when the roster has one holder. That holder may have said yes to one source only, and the request would not show it.

## Amendment, 27 December 2026: a check of the tools profile

This is the agent's account. A project that uses the skills worked for days with a tools profile that named an older commit than the one installed. It learned of the update only when a newer rule stopped its requests. The route reads three files and nothing else, and that stays so. The owner has approved fixing reported problems: "please you have my approval to always fix issues reported." [The answers file](2026-12-22-ontology-dated-conclusions-answers.md#the-owner-26-december-2026-on-reported-problems) has the exact words. The details are the agent's:

- A separate script, `check_tools.py`, compares the skill versions in the profile with the installed skills. For a skill in a git checkout, it says whether the skill's own files changed and lists the commits. It runs when a project resumes and after an update.
- It compares the installed files by content, and asks git only for the record of commits. The independent review showed that git's own comparison can run a program that the checkout names, fetch from the network, and leave out a hidden edit.
- For a skill from a staged package, the profile records the package's commit. Two packages can have the same version number.
- What it cannot compare is `UNKNOWN`, never the same. It names checkers, companions and workflows as not checked.
- It does not update the profile. A person or an agent reads what changed, routes the open requests again, and then records the new versions. An edit that is not committed has to be committed or undone first.
