# Staging a release candidate that holds nothing private or undeclared

Status: Decided  
Date: 2026-12-23  
Answers: [2026-12-23-release-candidate-answers.md](2026-12-23-release-candidate-answers.md)

## Context

`stage_ontology_skills.py` copies skills from an exact commit and finds a copy that changed. It copied whatever was tracked: on a test repository it passed on a chat transcript, an access token, a home folder, an import nobody had declared and a broken link. With clear-writing it also copied the owner's personal calibration. It had no ZIP, no licence record and no list of the tools a computer needs.

The owner had approved extending this script with a reviewed manifest, explicit dependencies, exclusion of personal files and licence checks, for the repository and the ZIP alike. The answers file quotes this.

## Decision

The design below is the agent's, made under a standing delegation from the owner for this work; the owner can reverse it.

- **One declaration for each profile, in `distribution/`.** The core holds the nine ontology skills and clear-writing. Three optional profiles stand apart: the interview skills by Matt Pocock, five formal-verification skills from pstack, and spaCy for local language rules. The core neither reads them nor needs them.
- **The lock is what a person reviews.** It lists every file with its digest, and the commits, licences, packages, tools, fetches, accepted findings and what is not offered. Staging builds it again and goes on only when the result is the lock with the digest that the reviewer gave. The declaration is read from the commit, not from the working tree.
- **The Git route and the ZIP route give the same folder.** The ZIP is written in one fixed way, so a ZIP that differs from its own content in any byte is refused. The checker travels inside the core and needs no repository.
- **Upstream skills stay original.** Each is pinned by commit and by one digest for its folder, and its licence text by its own digest. Work that a licence does not let us pass on stays out of the candidate; the lock then says where to get it and checks the installed copy.
- **A mode brings only the skills it uses,** and only the tools and fetches declared for it. Every other skill of the same source that they call has to be named with what to do without it. An upstream skill is taken whole.
- **A program or package that a document tells the agent to run counts like one in a script.** Programs that a person may run in an optional step are declared as such.
- **Packages are pinned with hashes, and never installed by the tool.** The commands in the skills leave most versions open. An environment made from the pinned list makes them use the tested versions, with no change to the skills. uv ignored a constraints file for these commands.
- **A missing tool or package is named before anything is installed.** It blocks a profile only when the profile requires it. A wheel that is not the pinned file is named too, because uv notices that only when it installs. Without an environment to look at, no package counts as installed.
- **A refusal does not repeat what is private,** also when it is part of a file name or of what Git says. A harmless file name that looks private can be accepted, for that one file.
- **The core has to pass at every commit.** The repository's own tests lock it, so a new import, a broken path or a key fails the check of the pull request that brings it.

- **The installation is rehearsed by a script, on machines that nobody set up.** GitHub starts a new macOS and a new Linux machine for each run. The script gives the candidate a home folder of its own and denies it the network, and it tests that denial. It deletes the checkout on those machines; on a person's Mac it denies the reading of it. A step that needs a person or a signed-in agent is reported as not run. (Added on 24 December 2026.)

## Consequences

- This repository has no licence. A candidate can go to the owner's own computers only, and the check refuses any other audience until the owner chooses one.
- A project's facts in ordinary words look like any other text. The list of private names, which stays outside the repository, and the reviewer's look at new files have to catch those. CI does not have that list.
- Staging is not certification. A session with a real agent, and a second agent host, are still to be tested. The Plannotator program is pinned as an optional tool; its own skills are not in a profile yet.
- A trained language pipeline, GLiNER and Lean are listed as not offered, because no install of them has been tested.
- The search for programs and fetches reads the text. It does not see a program that a sentence names, nor a library that is handed an address at run time. A path to a script counts as held when the same paragraph names a skill that holds it. The script's docstring lists these limits.
- Only the executable bit of a file is compared, as in Git. Whoever unpacks a ZIP decides the other bits.
- Running a script may leave `__pycache__` in the folder, and the check reports it.

## Alternatives considered

- **Keep the lock in the repository.** Every change to a skill would change it, and the commit it names could never be the one that holds it.
- **Copy pstack whole.** Five of its skills are used; the rest brings agents and automations that nobody asked for.
- **Pin every version in the skills' own commands.** That is a change to nine skills and to people who use them with other versions.
- **Accept a ZIP when the files inside are right.** Readers disagree about a ZIP with two entries of one name or bytes around it, so two people could unpack two things.
