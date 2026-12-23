# Recorded answers, 2026-12-20: staging a release candidate

This entry is copied from the owner's design interview for the ontology skills, which the owner keeps privately with the rest of that design. The agent's questions and recommendations are quoted in full, without the labels of that list, except where the list number is part of the text. The owner's words are exact.

## The agent, 20 December 2026, Round 11

```text
Portable distribution. Ship one installable ZIP containing all ontology skills and their required supporting skills.
Shared dependencies. Include clear-writing and Plannotator skills, using official upstream executables and tested dependency versions.
Enterprise installation. Support standard and offline installation packages, subject to licensing and platform compatibility.
Installation certification. Require clean-environment installation and end-to-end functional tests before releasing any distribution.
```

## The owner, 20 December 2026

> yes to all as you recommended

> Also follow up on the last question oninstallation. we should also be able to install from the repo as well as the zip

## The agent, 20 December 2026, Round 14

```text
94. Should repository and ZIP installation extend the existing staging script?
Recommendation: Yes. Retain exact-commit copying and drift checks. Add a reviewed distribution manifest, explicit dependencies, personal-file exclusions, licensing checks and host-specific setup. Keep development links optional. Verify both install sources, offline prerequisites, upgrade and rollback on clean hosts.
```

## The owner, 20 December 2026

> Approve Round 14 Q86 to Q94 as recommended and update the architecture and graph
