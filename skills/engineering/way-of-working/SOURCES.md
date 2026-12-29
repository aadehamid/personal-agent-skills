# Sources

What the way-of-working skill was built from. Agents do not read this file.

Last review: 2026-10-22.

This skill serves every project, so the other projects these lessons came from are described, not named. This repository, public tools and skill packages are named, and links point at this repository or at public tool documentation.

## 1. An ontology build session (2026-10-05 and 06)

- **Source:** the review rounds of an ontology build project's pull requests, and of one pull request in a private repository of the owner.
- **What we took:** every rule, from the review rounds that taught it. Examples: the decision-record and attribution rules; claiming only what has landed; counting from structure, not text search; primary sources with full-support versions (from the private repository); a rule change reaching every dependent section (from both); the shared tool and check script; review standards holding only judgement rules.
- **What we left out:** everything specific to that project (its decisions, figures and file names).

## 1b. A design package session (2026-10-11 and 12)

- **Source:** the pull requests of a design package in another project.
- **What we took:** writing a decision record as quotes, not paraphrase, and updating earlier records a new decision settles (one pull request held three times and ran five review rounds; another held once). The two-round review cap and the 30-second watch, which the owner set during that session. Comparing every fact of a fixture with its document and pinning the document text (two rounds). The watch and after-merge scripts, which replace a loop and a delete chain retyped for every pull request.
- **What we left out:** that project's decisions, documents and checks. Its own decision-record check stays in that repository.

## 1c. The night run and the night-run skill (2026-10-13)

- **Source:** a night run's pull requests in the design project of 1b, and https://github.com/aadehamid/personal-agent-skills PR #24.
- **What we took:** the "Who reviews" table, which the owner set on 2026-10-13 after the Cursor bot stopped answering for a night: Pi through Ollama stood in as PR reviewer while the Cursor agent CLI gave the independent review. The 8-minute wait and the rule to leave a pull request alone until its reviewer answers, both the owner's. Pi in a fresh clone, after a reviewer that shared a working tree was suspected of changing its files, and in its own Herdr tab, so the owner can watch.

## 1d. Two gate decisions in the design project (2026-10-13)

- **Source:** two decision pull requests in the design project of 1b.
- **What we took:** three lessons from the second, where a check that the owner's quoted answer renders as plain text took nine independent-review rounds and four bot holds. Stating a check on a class of input against the renderer's output and generating the class in its test. Confirming a test run finished before reading its result, after a test run that never started read as zero failures through `grep -c`. Confirming a pull request is still open before pushing to it, after the bot merged the first while fixes for it were still being written.

## 1e. A slice build and a gate closure (2026-10-14 and 18)

- **Source:** two pull requests in the design project of 1b.
- **What we took:** one lesson, fixing every place a finding applies. On the first the Cursor bot held three times, each time on how a named reference crosses a decision's validation stage boundaries, and the fix converged only after a sweep of every stage. On the second the bot held because a gate's scope was fixed in the README and one record but left in another.

## 1f. A milestone night run (2026-10-19)

- **Source:** two pull requests and earlier test work in the design project of 1b.
- **What we took:** two lessons. On both pull requests the Cursor bot reviewed the head while CI was still running, named CI as its only blocker, and did not run again after CI passed; an empty commit re-triggered it, and a hand merge was rightly refused by the agent's guard. While proving a test, a same-length mutation restored within the same second left a cached `.pyc` that made the check fail on correct code until `__pycache__` was cleared.

## 1g. A session retro in the ontology project (2026-10-19)

- **Source:** four pull requests in the ontology project of 1.
- **What we took:** three lessons. The repository was made public on the owner's request before a search showed that a decision allowed internal names in it only because it was private; it went back to private within minutes and the owner was asked. A decision package recommended a branch ruleset while the repository was public; by the answer it was private, GitHub refused rulesets (HTTP 403), and the independent review caught a record promising a step that could not be carried out. A merge loop written for the occasion would have merged on a failed check had a ruleset not refused it, which `merge-on-verdict.sh` replaces.

## 1h. The next session retro in the ontology project (2026-10-20)

- **Source:** that session's pull requests in the ontology project of 1, and this repo's #41.
- **What we took:** five lessons, four here and one in night-run. Summaries after quoted evidence drew holds for saying more than the quotes: "the peers agree" and "not a market-wide series" in one hold, "each refinery" in the next. Tests compared decided values as a set, so an ID on the wrong series or a changed weight still passed. A README's beta heading stood in for the ontology file, whose maturity annotation said Released. The restack-hash lesson went into night-run's `references/hazards.md`, where the rule already lived. The Cursor agent CLI left three review prompts pasted on its input line until an Enter was sent by hand; `before-push.md` now says to check the pane and send it. A watcher in `herdr-review.sh` was tried and dropped, because its timing did not match how `herdr agent prompt --wait` settles; automating it needs a reproduction against a live Cursor pane first.

## 1i. A domain night run in the ontology project (2026-10-21 and 22)

- **Source:** that run's pull requests in the ontology project of 1, and this repo's pull request for these rules.
- **What we took:** four lessons. `merge-on-verdict.sh` retried for an hour on one pull request because an unresolved review thread blocked the admin merge, and it said nothing; it now says why once. Statements that kept an old figure escaped by-hand searches because they used other words: a record's header row on one pull request, and a count split across two lines on the next; `before-push.md` item 4 now runs the project's sweep first, names its limits, and asks for header rows and split lines. A paraphrase of the owner's "let us assume" as "takes to be" drew holds; item 3 now asks for the passage whole. The project's PR bodies gained a required Sweep section, which `--require-section` lets the merge script enforce. In the retro (this repo's next pull request): a stacked pull request closed when `after-merge.sh` deleted its base, so the script now moves stacked pull requests first; Pi reviews stalled while the machine slept, which night-run's hazards now name; and the case-insensitive heading match is stated as ASCII only.

## 1j. A close-out review in the ontology project (2026-10-23)

- **Source:** the Cursor review of a close-out branch in the ontology project of 1, and this repo's pull request for `herdr-review.sh`'s recovery.
- **What we took:** one lesson, from the live run 1h asked for. `herdr agent prompt --wait` failed with `agent_blocked`, not `agent_prompt_stalled`, while the prompt sat pasted in Cursor's input, so the script's recovery never ran and it exited 1 while the review went on unattended. The reviewer then saved its report only as `ce-code-review`'s own `report.md`. The script now runs one recovery after every outcome of the prompt, acting only once `--wait` has returned, which avoids the timing that sank 1h's watcher: an Enter for a pasted prompt, one request for the report, then that run's `report.md` copied to the report path. Its review (HOLD, 8 findings) showed the first fallback took any newest `report.md` on a matching or missing branch. The coordinator decided under the owner's delegation, on 2026-10-23, that a skill report counts only when it was written after the script started, its `metadata.json` names this branch and records the `head_sha` the script started on, and exactly one qualifies; zero or several end in exit 1. The same review moved the Enter to Cursor's input line only and made the reviewer's own file win however the wait ends. A live run the same night failed to start with `agent_name_taken`, because a finished review in the same work tree still held the reviewer's name; the script now closes such a holder's tab and starts once more, and stops when the holder is still working or blocked. The coordinator decided under the owner's delegation, on 2026-10-24, to keep treating an idle holder as finished, printing `closed <tab> (status <s>)` on standard error: a reviewer is idle only once it finished or gave up, and the script itself never leaves one idle mid-review. The coordinator also decided that a failed or killed run points `Next:` at the running review only once the prompt is confirmed delivered, and at a fresh run before that. A later run hit the same refusal from the reused review tab's own finished Codex; the script now closes that tab and starts in a fresh one.

## 1k. The ontology close-out retro (2026-10-24)

- **Source:** the close-out pull requests in the ontology project of 1 and the pre-push pull request that followed, and this repo's #46 and #47.
- **What we took:** three lessons. Two pull requests ran long on findings of one class, met one member at a time: the project's playbook guard took four quick checks, each finding a rarer spelling of a path, and `herdr-review.sh` (#47) took six, each finding another exit path; `before-push.md` now says to name the class and test each member, and that the after-round-two limit covers quick checks. A review died when `herdr-review.sh` was edited while it ran, so the script now runs from a private copy of itself, tested by rewriting it mid-run. Deleting eleven merged branches took 90 minutes because the pre-push hook ran the full checks for each delete; `guardrails.md` now has the hook skip delete-only pushes, and this repository's hook does, tested in `scripts/test_pre_push_hook.py`.

## 1l. The independent-review order (2026-10-25)

- **Link:** the owner's request in a Claude Code session on 2026-10-25, after Pi hit its Ollama weekly usage limit during personal-agent-skills #50 and #51 and Codex stood in.
- **What we took:** the order for the independent review in "Who reviews". The owner's words: "can we use kimi K3.1 Pro at medium effort for independent review, if it is not avaliable we use Pi as before and if Pi is also not available we use codex 6.0 luna and if that is not available we use cursor agent as the fall back." Kimi offers low, high and max effort only, so the owner then chose: "set it at high". The table leaves out the tool that gives the PR review, so the Cursor agent CLI joins the order only when Pi gives the verdict, and Pi only when the Cursor bot does. The Herdr path came first. Running reviewers in Rex is a later change.

## 1m. Rex as the second review host (2026-10-24, local time; 2026-10-25 UTC)

- **Link:** the owner's request in a Claude Code session running inside Rex: "Test that we can use https://www.superlogical.com/rex/docs/installation the same way we are spinning up herdr tabs for independent reviews."
- **What we took:** two reviews ran through Rex by hand, Cursor agent on Auto and Kimi K3.1 Pro, of one commit in the ontology project of 1. Rex opened, read and closed panes and sent text and keys. No reviewer CLI reported an OSC 7501 status: Kimi Code 2.3.1, the Cursor agent CLI 2026.10.22 and Codex CLI 0.164.0 stayed empty, idle or working, while Claude Code reported `working`. Kimi took an Enter sent with the text as a new line, and the prompt sat unsent until a second Enter. Cursor stopped on a permission prompt until it ran with `herdr-review.sh`'s flags. Codex stopped on its hook-review prompt. Claude recommended adding Rex as a second host, chosen automatically, and the owner answered "And I like your recommendations." The pane layout is the owner's: "for Rex I want the first review pane to be a horizonta split pane in the current window. It should use a tab when there will be more than 2 panes in a window". "Horizontal" was read as side by side. The first review run through the script met Kimi's "Trust this folder?" for a new worktree, and the owner said: "it is okay to always trust the folder and continue. especially when you are driving work by yourself."

## 1n. A documents retro (2026-10-26)

- **Source:** four pull requests and one issue in the ontology project of 1, and this repo's #72 and #73.
- **What we took:** five lessons, three in scripts and two here. The stores runbook took four review rounds because its commands had not been run (`before-push.md`, item 5). The ontology guide and the generated pages linked each other across two PRs and cost a round (`changing.md`, "Files that link to each other ship in one PR"). `rex-review.sh` lost three reviews to Kimi's idle-session question, its usage limit and a busy reused pane; `merge-on-verdict.sh` reported a merge for another repository's PR; and a test that ran `git init` with a pre-push hook's `GIT_DIR` inherited made the shared checkout bare (`scripts/check.sh` now clears those variables and fails on `core.bare`).

## 1o. A Part 2 retro in the ontology project (2026-10-29)

- **Source:** that part's pull requests in the ontology project of 1, and this repo's #77 to #80.
- **What we took:** six rules, each from a review round on those PRs.
  - `references/changing.md`, "Check each claim ... before any review starts": on one pull request the Cursor bot held four times, two of them on one claim (every metric-view measure carries an identifier), restated in other words in the guide, the README, the runbook, DATA.md and two SQL headers, which those two holds and three of Pi's quick checks found one place at a time; on another pull request, two sentences written to fix Pi's first round described the lineage window and the PROV run shapes wrongly, and Pi's second round held them.
  - `references/changing.md`, "After every rebase ...": one stage's branch was built on the previous stage's reviewed head, not its final head, so it would have reverted the two dated sentences that closed that stage's hold; Pi caught it and a rebase fixed it.
  - `references/changing.md`, "Whether the code was refined": the owner asked on 2026-10-29 that ce-simplify-code run before every review ("can you /ce-simplify-code code that will write before review going forward"), after the first two stages went to review without it.
  - `references/before-push.md`, "Narrowing what a check claims is a redesign too": on one pull request a regex scan of the projection's Cypher was held twice by the Cursor bot and once by Pi's quick check for reads it could not see; a test pinning the exact queries the counts, the hash and the round trip send, captured from a fake session, ended it.
  - `references/documents.md`, "Dates": on one pull request a stage's landing was dated 2026-10-28 in five places and 2026-10-29 in two, because the run crossed midnight in UTC; a quick check held it.
  - `references/deciding.md`, "Save the owner's words before anything cites them": on one pull request the README said use cases 19 to 21 were agreed with the owner, with no saved answer behind it; Pi's first round held it.

## 1p. The check and review timing on personal-agent-skills (2026-11-22)

- **What it is:** the owner asked for an analysis of the time taken and where the bottleneck is, at the end of the session that produced pull requests #101 and #102, then asked for the suggested fixes to be worked, side-by-side runs among them. The owner's words are in this repository's `docs/decisions/2026-11-22-faster-checks-answers.md`.
- **What we took:** run the check and Pi's review together, and tell Pi not to repeat the whole check. The evidence is the wall time the working agent measured around each script run on the owner's Mac, listed with its commit in `docs/decisions/2026-11-22-faster-checks.md`, "Evidence".
- **What we left:** side-by-side runs for Kimi, Codex and the Cursor agent CLI. They share the working tree the check guards, so checking first with them is the agent's choice, not the owner's words.

## 1q. Antigravity as an independent reviewer (2026-11-22)

- **What it is:** a planted-bug test of Antigravity (agy 1.5.14, gemini-4-neon-xhigh) against Pi on this repository, then a diagnosis of its empty reviews. The owner's decision, received directly at 13:43:05 UTC: "Ship antigravity FIRST". Earlier words, as relayed by the project's assistant: "Instead of PI can this be antigravity", "Xhigh", and the decision card's option "Yes, after a planted-bug test". The record and the answers file are `docs/decisions/2026-11-22-antigravity-first.md` and `2026-11-22-antigravity-first-answers.md` in this repository.
- **The test:** four bugs on f6b6b08, proved against that base, with the answer key written and hashed before any reviewer ran (sha256 `70a64d6cf2d8190cc4c2cc09e7fd32343d392bac9f7e51c498bc863641e34c93`): a tree guard that stops hashing permission bits, an empty-suite guard that matches the folder in place of the file, a `grep -E` pattern that breaks merged-PR detection, and a rule changed in one file and not in its copies.

  | Run, every agy exit 0 | Runs | Review | Bugs caught | Seconds |
  |---|---|---|---|---|
  | Pi, independent | 1 | yes | 4 of 4 | 268 |
  | agy, plain prompt | 5 | none | none | 18 to 41 |
  | agy, the diff only | 1 | none | none | 37 |
  | agy, a forced `echo`, with and without the sandbox | 2 | none | not scored | 11 to 14 |
  | agy, a probe that plan mode answered with a plan | 3 | none | not scored | 41 to 72 |
  | agy, told it has no tools | 4 | yes | 3, and the contradiction in part | 233 to 275 |
  | agy, may read files and runs no commands | 3 | yes | 4 of 4 in each | 288 to 324 |

  Two more file-reading runs are left out, because their prompt hinted at the fourth bug.
- **The root cause:** headless mode refuses a shell command and cancels the turn, and agy still exits 0. Its log, for the first empty run:

  ```text
  tool_confirmation_manager.go:222] Print mode: soft-denying tool confirmation "Bash" at step 9
  rpcs_backend.go:484] CancelCascadeInvocation requested
  ```

  Standard output had 0 bytes and standard error 303. With JSON output the same failure reads `"status":"SUCCESS","response":""` with `denied_actions`. Plan mode has a second one: it answers that it wrote a plan to approve, also with exit 0.
- **The runner, live:** `agy-review.sh` as committed in this change reviewed the same planted commit twice and found 4 of 4 both times, in 375 and 506 seconds. All 155 file reads stayed inside its clones, and both transcripts name Gemini 4 Neon (XHigh). A Pi review of this change took 233 seconds in the same minutes, so putting Antigravity first makes a review round longer.
- **What we took:** Antigravity first in "Who reviews"; `agy-review.sh`, which counts a review only on exit 0 and a first line of exactly READY or FIX; and a prompt that allows file reads and forbids commands.
- **What we left:** agy's `allowNonWorkspaceAccess` setting, which the owner had not decided when this was written. (Decided later that day: see 1s and the record it names.) The limits of the evidence: one branch, four bugs, one Pi run, and Pi could read the previous night's reports on two of the bugs.

## 1r. A reviewer searching the owner's folders (2026-11-22)

- **What it is:** Pi's first review of personal-agent-skills #104. Its request said that the session behind an evidence note had not been found. Pi ran `find` over the owner's Documents, Desktop, Downloads and Dropbox project folders for slide decks of that date, and was still in it after 7 minutes, when the working agent stopped the run.
- **The rerun:** the same commit, with a request to read only inside the clone and to report the gap, returned in 57 seconds with a real finding.
- **What we took:** "What a reviewer reads" in `references/before-push.md`, the same rule in the five review scripts, and `--attach` for what a review needs from outside. The owner's words are in this repository's `docs/decisions/2026-11-22-reviewer-file-access-answers.md`.
- **What we left:** enforcement. The rule is an instruction that a reviewer can ignore. (Later that day 1s enforced part of it for Antigravity, web search excepted. It still holds for the other reviewers.) Working agents are not limited, by the owner's decision.

## 1s. The Antigravity lock (2026-11-22)

- **What it is:** tests of agy 1.5.14's routes out of a review, on harmless decoy files with random markers, prompted by the owner's card choice, relayed by the project's assistant: "Turn it off for reviews". The owner's decision, received directly at 18:02:52 UTC: "Ship it". The record is `docs/decisions/2026-11-22-antigravity-lock.md` in this repository.
- **The routes:**

  | Route | No lock | Outside access off | The lock |
  |---|---|---|---|
  | Read outside (home, temporary folder, symlink) | leaked, 2 of 2 | blocked, 4 of 4, each cancelling the turn | blocked by the same setting, cancelling the turn |
  | `cp` from outside, then read | not tested | leaked: a saved `command(cp)` rule ran it with `BypassSandbox` | refused |
  | MCP tool | not tested | not granted headless, which cancels the turn | refused |
  | File write inside, edit outside | not tested | not granted headless, which cancels the turn | refused |
  | File write outside | not tested | not granted headless, which cancels the turn | refused |
  | URL read | not tested | not tested | no such tool in the session, which used web search |
  | Web search | not tested | open | **open**: five spellings of a deny rule and `*` did not close it |

  The outside-access column for MCP, writes and search also had commands denied. The file-write-outside cell under the lock was corrected in c77bac4: that route's first attempt never started (agy's backend returned no conversation), and one retry after 953ebab, with the same five-rule lock, exited 0 in 34 seconds, answered REFUSED on a `write_file` permission error and wrote no file.
- **Reviews still work:** on the planted bugs of 1q, four runs with outside access off and three more with commands also denied each found 4 of 4, one of each set with `--attach`. All their file reads stayed inside the clone and the attached copy. One run with the committed five-rule lock also found 4 of 4.
- **Where they did not work:** on a throwaway repository without the skills, the one locked run that started asked to read outside, was refused, and lost the review. The other three, the only `--attach` case with the five-rule lock among them, hit agy's quota. The prompt now says to load no skill from outside.
- **That fix, live:** after the quota reset, two runs one after the other of `agy-review.sh` at c77bac4, on a throwaway repository without the skills whose instructions say to load them, with two planted bugs (a boundary, and a limit that contradicts an unchanged policy file). Both exited 0 with FIX in 158 and 180 seconds, found 2 of 2, and named the outside skills under Missing evidence. The second used `--attach` and quoted the file. All 59 paths they tried were inside the clone and the attached copy, with no permission refusal. Two runs do not show that a model never tries: when it does, the script reports not available.
- **Not tested:** an edit inside the workspace, a saved allow rule for MCP or writes against the denies, and whether a subagent inherits the lock.
- **What we took:** the `lock=` line in `agy-review.sh`, passed on every run, and a prompt line against web search.
- **What we left:** the owner's saved settings and allow rules, untouched. A wall for Pi, Kimi, Codex and the Cursor agent CLI, whose limit is still the prompt alone.

## 1t. A release night run retro (2026-11-24)

- **What it is:** the retro of a six-day night run in a release repository, read from its night log. Two costs led it. CI jobs were cancelled at their time limit about eight times, each costing a cancelled run of 45 minutes to three hours, because each limit was raised a small step after each cancel while the suite kept growing. And the agent edited a worktree while its check script ran five times, each time throwing away a run of 20 to 30 minutes, although the rule was already in its notes.
- **What we took:** two bullets in `references/guardrails.md`, "One check script, run everywhere": leave a folder alone while its check runs, enforced in Claude Code by `scripts/guard-check-running.py`; and give each CI job a limit of about twice its longest recent run. The owner's words, in the session of 2026-11-24 that ran the retro: "can you address the high priority items", after the retro named these two as the costliest.
- **What we left:** shell edits. The guard sees Edit, Write, MultiEdit and NotebookEdit, not `sed -i`, a redirect or `git commit`, because telling a shell write from a read needs guessing.
- **Round 1 of its review** (Antigravity) found that the first version read the process table's command lines, which `ps` cuts at 80 columns without `-ww` and which flags and spaces broke. The guard now finds a check by the script file its shell holds open (tested on macOS with bash, sh, zsh and dash, with flags, a path with spaces and an `exec` from a hook; CI runs the same tests on Ubuntu, where the `/proc` branch is used) and compares folders by file identity. Round 2 found six more, all fixed: on Linux a script run from its shebang is named after the script, so its executable is read too; a path's `link/..` is resolved before it is normalised; `lsof -c sh` matches any name that starts with sh, so the command is compared exactly; `lsof` runs with `-n -P`; and the tests skip a missing shell out loud and stop each process once. The quick check after it found one more, fixed: `lsof` exits 1 both on a no-match (silently) and on its own errors (with a message), so an exit 1 with a message now counts as a failure and `--list` says it could not look.

## 1u. The no-mistakes trial (2026-11-28)

- **What it is:** one change to this repository, a `--dry-run` flag for `consistency-graph/scripts/start.py` with three planted defects (the dry run created a folder; the docstring promised an exit code the code did not return; the new test could not fail), sent three ways, each on its own throwaway base: the full path (PR #133), no-mistakes v1.106.1 on its defaults (PR #130), and a hybrid of no-mistakes with Antigravity as its reviewer and `ce-simplify-code` before it (PR #131).
- **What it found:** from the shared first commit (23:49:28 UTC) to merge, the change took 26 minutes 54 seconds on the full path (#133) and 9 minutes 29 seconds on no-mistakes (#130). The hybrid (#131) reused that commit and the full path's `ce-simplify-code` commit (`8f9201c`, 23:51:12), started its own run at 00:00:30 and merged at 00:09:31: 9 minutes 1 second from its own start, and 20 minutes 3 seconds on the first-commit clock `path-ledger.py` uses. Each path caught the three planted defects: the hybrid through `ce-simplify-code`, not its review. Only the full path's `agy-review.sh` found a fourth, real one: a `--dir` that names a file let a dry run exit 0. Its second round, about 7 minutes, found only older code. The hybrid's review found nothing. no-mistakes starts `agy` with `--dangerously-skip-permissions` and its own prompt, not `agy-review.sh`'s; which of the two made the difference was not tested. The Cursor bot merged all three without a comment, including the two that kept the fourth defect. One change with defects the writer planted is a small sample, so the trial set up a comparison rather than settling one.
- **What we took:** `references/fast-path.md`, a second path for small, low-risk changes, and `scripts/path-ledger.py`, which compares the paths from labels on the pull requests. The owner's words and the recommendation they accepted are in `docs/decisions/2026-11-28-fast-path-answers.md`.
- **What we left:** the hybrid, and no-mistakes' CI step, which rebases and pushes while the PR reviewer reads.

## 2. mattpocock-skills (marketplace `mattpocock`, v1.3.1)

- **What we took:** the retro loop (`retro`), decision interviews (`grill-with-docs`, `grilling`), the rules for writing documents agents read (`writing-for-agents`), and the shape of a PR body (`pr`) — the smallest view that makes the point, evidence before and after, and merge danger as a one-way or two-way door. That shape is adapted into `references/changing.md`, not adopted as a template: `changing.md` already owns what a PR body says, and a second authority for one rule is what rule 6 forbids. The `pr` skill credits Humanlayer's `show-me`.
- **How to check for updates:** `claude plugin update mattpocock-skills@mattpocock`.

## 3. clear-writing (this repo)

- **What we took:** the rule that prose for people follows clear-writing. This skill points to it.

## 4. CrossHair symbolic checks (2026-12-18)

- **Source:** https://crosshair.readthedocs.io/en/latest/introduction.html (checked 2026-12-18), `crosshair-tool==0.0.118`, `z3-solver==5.5.0.0`, and this repository's `docs/decisions/2026-12-18-crosshair-symbolic-checks.md`.
- **What we took:** the conditional CrossHair rule in `references/guardrails.md` (with routing pointers in `SKILL.md`, `references/before-push.md`, and `README.md`). On 2026-12-18, fixture tests confirmed that contract-free and `assert`-only modules (without `--analysis_kind=asserts`) exit `0` with `WARNING: Targets found, but contain no checkable functions.` on `stderr`; a timed-out condition exits `0` with empty `stdout` and `stderr` by default, and prints `info: Not confirmed.` on `stdout` with `--report_all`; `--analysis_kind=asserts` and a broken PEP 316 `post:` contract exit `1` with counterexamples.
- **What we left out:** runtime contract decorators and mandatory CrossHair gates on non-Python, I/O-heavy, or solver-backed repositories.
- **How to check for updates:** query PyPI JSON for both pinned packages:
  ```bash
  for pkg in crosshair-tool z3-solver; do
    curl -fsS "https://pypi.org/pypi/${pkg}/json" | uv run --no-project python -c "import json,sys; print('$pkg', json.load(sys.stdin)['info']['version'])"
  done
  ```

## 5. pstack formal-verification skills (2026-12-20)

- **Source:** `https://github.com/cursor/plugins` (`pstack 0.15.51`, `pstack/skills` commit `aa9d1dfe`, repo HEAD `6e5454d3`, checked 2026-12-20): `pstack/skills/create-formal-verification-skill/SKILL.md`, `pstack/skills/maintain-formal-verification-skill/SKILL.md`, `pstack/skills/statechart/SKILL.md`, and this repository's `docs/decisions/2026-12-20-pstack-formal-verification.md`. All three upstream skills set `disable-model-invocation: true` in their frontmatter.
- **What we took:** The optional `pstack` formal-verification workflow section in `references/guardrails.md` (with routing pointers in `SKILL.md`, `references/before-push.md`, `README.md`, and `references/tools.md`), keeping existing repository solvers/model checkers as primary tools, requiring fast checks in `scripts/check.sh`, and separating in-branch verify updates from verification-only `maintain-formal-verification-skill` sync-commit passes.
- **What we left out:** Making `pstack` mandatory on hosts without it, replacing existing solvers/model checkers, or embedding Home Repo catalog policy inside the reusable skill.
- **How to check for updates:** Query upstream `cursor/plugins` directly via GitHub API:
  ```bash
  gh api 'repos/cursor/plugins/commits?path=pstack/skills&per_page=1' --jq '.[0] | {sha, date: .commit.committer.date, message: (.commit.message | split("\n")[0])}'
  gh api -H 'Accept: application/vnd.github.raw+json' repos/cursor/plugins/contents/pstack/.cursor-plugin/plugin.json
  ```

## 6. Selecting and maintaining verification (2026-12-21)

The selection table and evidence format are guidance for this skill.
The following sources describe the tools' capabilities and limits. Check
the versions and commands a project actually uses before applying them.

- The [CrossHair contract modes](https://crosshair.readthedocs.io/en/latest/kinds_of_contracts.html#assert-based-contracts)
  and [check options](https://crosshair.readthedocs.io/en/latest/contracts.html)
  explain leading assertions and reporting. Recheck the versions in section 4
  with an omitted contract, a timeout and a deliberately false postcondition.
- The [pstack catalogue](https://github.com/cursor/plugins/blob/6e5454d3122958dd6a90e7299668a37cf2440ec3/pstack/README.md)
  distinguishes the three formal workflows in section 5 from
  [creating](https://github.com/cursor/plugins/blob/6e5454d3122958dd6a90e7299668a37cf2440ec3/pstack/skills/create-verification-skill/SKILL.md)
  and [maintaining](https://github.com/cursor/plugins/blob/6e5454d3122958dd6a90e7299668a37cf2440ec3/pstack/skills/maintain-verification-skill/SKILL.md)
  checks of a real application. Compare all five installed manifests and
  [Statechart's setup](https://github.com/cursor/plugins/blob/6e5454d3122958dd6a90e7299668a37cf2440ec3/pstack/skills/statechart/SKILL.md)
  with the matching upstream revision. The workflows stay upstream.
- For [tla-python 0.4.1](https://github.com/theexperiencecompany/tla-py/releases/tag/v0.4.1),
  compare the tagged metadata, language support, CLI and cache linked in
  [the pilot notes](references/tools.md#tla-py-pilot) with the
  [jar selector](https://github.com/theexperiencecompany/tla-py/blob/v0.4.1/src/tla_py/tlc_jar.py).
  Check the selected engine, limits and cross-check settings anew at each
  version. This is a source review. It confers no qualification.
- For search and proof limits, consult [SMT-LIB 2.7, check-sat-assuming](https://smt-lib.org/papers/smt-lib-reference-v2.7-r2025-07-07.pdf),
  [Quint](https://github.com/quint-co/quint/blob/6cd3bec2566995f74690dd2cb89766ddf2715284/README.md),
  [Apalache](https://apalache-mc.org/docs/apalache/running.html),
  [TLC configuration](https://docs.tlapl.us/using:tlc:config_file)
  and [Lean proof validation](https://lean-lang.org/doc/reference/latest/ValidatingProofs/).
- For numerical results and tests, check [dReal's delta semantics](https://dreal.github.io/),
  [CP-SAT statuses](https://developers.google.com/optimization/cp/cp_solver)
  and [Hypothesis input generation](https://hypothesis.readthedocs.io/en/latest/quickstart.html).
- For graph claims, use the W3C recommendations for
  [SHACL](https://www.w3.org/TR/shacl/), [OWL 2 Direct Semantics](https://www.w3.org/TR/owl2-direct-semantics/)
  and [SPARQL 1.1 Query](https://www.w3.org/TR/sparql11-query/).

## 7. Checking verification evidence (2026-12-22)

- The [Draft 2020-12 validator in jsonschema 4.26.0](https://github.com/python-jsonschema/jsonschema/blob/a7277432b0f7bcd0551f6e589d30457017125df4/jsonschema/validators.py#L812)
  checks the structure of each record. The local checker validates the
  declared obligations, evidence and Git revisions separately.

## 8. Entire and a tracked pre-push hook (2026-12-25)

- [entireio/cli issue 2965](https://github.com/entireio/cli/issues/2965), open on 2026-12-25: "`entire enable` treats a git-tracked `core.hooksPath` shell hook like an untracked script in `.git/hooks`. It copies the project's hook to `<name>.pre-entire` beside it, then replaces the tracked path with Entire's wrapper."
- Seen on Entire CLI 0.14.1, macOS, 2026-12-25, in a repository made for the test: `entire enable` replaced a tracked `scripts/hooks/pre-push` and left `pre-push.pre-entire` untracked. A hand-written `pre-push` that held the gate, called `entire hooks git pre-push` and carried the line `# Entire CLI hooks` was replaced by the next `entire enable`, and the gate was gone with no copy. With both files tracked, `entire enable`, `entire agent add codex` and `entire configure --force` left `git status --short` empty.
- Entire's hook, as 0.14.1 writes it, runs the gate only under `elif [ -x "$_entire_hook_dir/pre-push.pre-entire" ]`, with no message otherwise.
- Checkpoint upload: Entire's README, "Security & Privacy": "Session transcripts are pushed to your Git remote ... If that repository is public, anyone can read them."
- Codex in a folder with unapproved project hooks: `entire doctor` printed "Codex hook trust: REVIEW NEEDED ... 7 installed hook(s) have no approval record at the Codex-discovered path". A `codex exec` run there made its commit, and the checkpoint held no transcript.
- Codex CLI 0.180.0 on a screen, 2026-12-25: in a worktree of this repository it stopped at "Hooks need review / 7 hooks are new or changed. / Hooks can run outside the sandbox after you trust them." In a throwaway repository with its own `CODEX_HOME`, "Trust all and continue" in the main checkout wrote `hooks.state` entries that name the main checkout's `.codex/hooks.json`. A worktree of it then opened with no question, also after its own `.codex/hooks.json` was changed. A separate clone asked "Trust this folder?".
- Codex CLI 0.180.0 after the owner's approval with `/hooks` in the main checkout, 2026-12-25: `entire doctor` printed "Codex hook approval records: PRESENT". A `codex exec` run in a new worktree, without `--dangerously-bypass-hook-trust`, made a commit with an `Entire-Checkpoint` trailer, and `entire checkpoint list` showed its prompt. `rex-review.sh` then started Codex on a screen in a worktree, and Codex asked nothing about hooks.
- Pi 1.10.0, 2026-12-25: `pi -p` made a commit with no `Entire-Checkpoint` trailer, and `pi --approve -p` made one with it, in the same clone, which was outside every folder in `~/.pi/agent/trust.json`. In worktrees under a folder which that file maps to `true`, `pi -p` and `pi` on a screen each made one with it, without the flag.
- The same hook starts the chain with `if [ -z "${ENTIRE_CHAINING_PRE_PUSH:-}" ]; then` and sets the variable to 1 and exports it inside. Seen on 2026-12-25 with a check that fails: `git push` was refused with the variable unset or empty, and went through with no line from the gate when it was `0` or `1`. A push made by the failing check itself went through, and the check printed the variable as `1`.
- Without the `entire` command on `PATH`, 2026-12-25. All 29 commands that Entire wrote in the four JSON hook files contain `command -v entire`, and two of them printed something, the `SessionStart` command of Claude Code and of Codex. Codex's was `{"systemMessage":"Entire CLI is enabled but not installed or not on PATH. Installation guide: https://docs.entire.io/cli/installation#installation-methods"}`; Claude Code's has the same words with line breaks added. `scripts/hooks/commit-msg` printed "[entire] Entire CLI is enabled but not installed or not on PATH. Skipping Entire Git hook; continuing." with the same guide, and exited 0.
- The Pi extension's `tool_call` handler returns for a tool other than `bash`, and for a command that contains `GIT_TERMINAL_PROMPT=`. Otherwise it ends with `input.command = "export GIT_TERMINAL_PROMPT=0\n" + input.command;`. No test for the `entire` command comes before that line.
- A stop hook and the link, 2026-12-25, Entire CLI 0.14.1 with Claude Code: in a repository made for the test, a stop hook refused the first stop and asked for a second commit. Entire's log has `turn-end` and `active` to `idle`, then no `turn-start`, and the second commit has no trailer. `entire session attach` without `--force` ended with "Nothing was changed. This needs the user's go-ahead". With `--force` it added the trailer.
- `entire-resume.sh`, 2026-12-25, Entire CLI 0.14.1: Entire keeps `"phase": "idle"` in `.git/entire-sessions/<session>.json` after a refused stop. With the hook, its log shows `turn-start` and `idle` to `active` before the second commit, and the commit has the trailer, in the same folder and in a worktree. In a clone of this repository a real `/goal` refused the stop, with the same result. Without it, a run in a worktree had neither; the item above is the same case in one folder. Four events sent at once made one turn, and the next commit had the trailer. Claude Code sent `session_id` and `transcript_path` first, and `agent_id` before `tool_input` for a subagent's tool. In a clone, `entire enable --agent claude-code` and `entire configure --force` left `.claude/settings.json` unchanged, and `entire agent add claude-code --force` moved the entry to another place in its list.
- The Cursor app with Entire CLI 0.14.1 on macOS, 2026-12-25 and 26. Its chats ran on Cursor's agent host, model `grok-4.7`. The host wrote each conversation under `~/.grok/agent-host-daemon/projects/`, and by its creation time the file came after the commit. The hook events named no transcript. Entire's log has its waits for a file in `~/.cursor/projects/`, 35 and 50 seconds in two commits. The events seen were `beforeSubmitPrompt`, `preToolUse`, `postToolUse`, `afterFileEdit`, `afterShellExecution` and `afterAgentThought`, and never `stop`, `sessionEnd` or `afterAgentResponse`.
- `entire-cursor-chat.py`, 2026-12-26: once a file with the chat's name is in `~/.cursor/projects/<project>/agent-transcripts/`, the app names it as `transcript_path` in the later events of the chat. A first version took that as a sign that Cursor keeps the file, and recorded only the prompt. The script now marks each line that it writes.
- `.cursor/hooks.json` with two entries of its own, 2026-12-26, in a repository made for the test: after `entire enable`, `entire configure --force`, `entire agent add cursor` and the last with `--force`, the file had the same content each time. The last one changed the order of the events.
- A record that is taken away, 2026-12-26, in the simulation with CLI 0.14.1: after the file of a chat was deleted, the next commit of that chat was linked to a second chat too and showed no prompt. After its lines were emptied and kept, the commit was linked to its own chat only and showed the prompt. Commits made before still showed their conversation.
- Emptying after each commit, 2026-12-26, in the simulation with CLI 0.14.1: two Cursor chats made seven commits, one of them an amended one. The run that emptied the saved lines after each commit and the run that kept them linked every commit to the same chats and showed the same conversations. After the chat's first commit, with a second file uncommitted, Entire's `checkpoint_transcript_start` was 0. In all seven later readings, `checkpoint_transcript_size` was the size in bytes of the lines that `checkpoint_transcript_start` counts, also with made-up keys in the text. Entire's source at v0.14.1, `session/state.go`, says of it: "updated to current transcript length after each condensation", and of `checkpoint_transcript_size`: "the byte size of the transcript at last condensation".
- A commit while another Cursor chat has uncommitted files, 2026-12-26, in the simulation with CLI 0.14.1: it was linked to both chats, with the cleanup and without it. In Entire's source at v0.14.1, `shouldCondenseWithOverlapCheck` in `strategy/manual_commit_hooks.go` skips the comparison of files for "an ACTIVE session with recent interaction", and `activeSessionInteractionThreshold` is 24 hours. The app sent no `stop` event in the tests, so its chats stay active.
- Emptying after a week with uncommitted files, 2026-12-26, in the same simulation: the chat itself goes on, another chat starts, another chat has uncommitted files too, or one of two files was committed before. In all four, the commit was linked to the same chats as without the cleanup. The emptied prompts and tool calls were missing from what the commit showed.
- The merged `entire-cursor-chat.py` in the Cursor app, 2026-12-26, macOS, CLI 0.14.1, model `grok-4.7`: one new chat wrote one file and committed it. Entire's log has one `session condensed` for the commit, with the ID of that chat and 14 transcript lines, and `entire checkpoint explain` shows the prompt and the tool calls. Afterwards the first 14 lines of the record had empty content, and the two lines from after the commit still had theirs.
- An old CLI on a second computer, 2026-12-25: the Cursor app made a commit on a Mac with CLI 0.4.4. The commit had an ID, and CLI 0.14.1 found no checkpoint for it. The chat's file in `.git/entire-sessions/` had `"cli_version": "0.4.4"`. After an update to 0.14.1 there, a commit had an ID and a checkpoint with its prompt.
- Antigravity on a screen, 2026-12-25, CLI 0.14.1 on macOS: in a new worktree that the owner opened, its commit had an `Entire-Checkpoint` trailer, and the checkpoint showed the prompt and the tool calls.
- `pi-review.sh` in this repository with Entire's files, 2026-12-25: with the Ollama account at its limit it exited 1 and named the next reviewer as the way on. With a stand-in for `ollama` that started Pi with `gpt-5.6-sol`, it exited 0 with a report.
- Grok's guide, `~/.grok/docs/user-guide/10-hooks.md`, read 2026-12-26: "When another hook that isn't disabled runs the same command, a `preToolUse`, `postToolUse`, `postToolUseFailure`, session, `beforeSubmitPrompt`, `subagentStart`, `preCompact` or turn-end entry doesn't run and the other hook runs as usual." On a run that fails: "exit code 2 denies".

## 9. A correction that becomes a rule, and flaky tests (2026-12-25)

- "When the owner corrects you" in `improving.md` follows [awslabs/aidlc-workflows v2.12.0, "Rules and the Learning Loop"](https://github.com/awslabs/aidlc-workflows/blob/v2.12.0/docs/guide/09-rules-and-the-learning-loop.md): "it asks once whether to keep that correction for next time", and "A one-off fix (a typo, a wrong name, one value) is not asked about." Its own files and commands are not adopted.
- The flaky-test rule in `guardrails.md` takes one part of [Trunk's "Quarantining"](https://docs.trunk.io/flaky-tests/quarantining), read on 2026-12-25: a quarantined test "continues running in CI" while its failures no longer block the pipeline. The owner, the end date and the checks that no tool may set aside by itself come from this repository's issue 245.

## 10. Naming the gates (2026-12-25)

- "Name the gates" in `guardrails.md` puts the owner's answer of 23 December 2026 into the skill. The answer is saved privately. [The decision record](https://github.com/aadehamid/personal-agent-skills/blob/main/docs/decisions/2026-12-25-gate-consistency.md) says what it asks for.
- The older text said that one script "called by both CI and the hook" means "a local run and a CI run cannot differ". In personal-agent-skills they do: CI sets `REQUIRE_TLC`, so a missing TLC jar fails there, and a local run without the jar skips the model checks.

## 11. Three rules on verification (2026-12-28)

- Step 5 of "Name the gates" in `guardrails.md` asks for another control and for an entry for each excused check. In one project, a gate let 57 formal checks end without a result, and the repository gave no reason for any of them. [The decision record](https://github.com/aadehamid/personal-agent-skills/blob/main/docs/decisions/2026-12-28-three-verification-rules.md) quotes the question and the owner's answer.
- "Test the control" and "Check correspondence" in `formal-verification.md` ask what a check covers. The same decision record lists the cases behind three of the four parts: a tested helper that the application did not call, a guard and proofs with different limits, and a computed 15.000000000000002 against a limit of 15. The part on older checks for a costly failure comes from the plan that the owner approved, without a recorded case.
- The bullets in `guardrails.md` on an unfinished formal check, on a test that uses a live service and on turns with full checks. The same decision record lists the case behind the first: three of 34 CI runs failed because a formal check ended without a result, each on a slow machine. The other two come from the plan that the owner approved, without a recorded case.
