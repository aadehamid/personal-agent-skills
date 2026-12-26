# Install a staged candidate

A candidate is a folder, or a ZIP that unpacks to the same folder. It holds one profile. `candidate.json` lists
every file with its digest, the licences, and the tools and packages the profile was tested with. Staging is not
certification: `candidate.json` says `"certified": false` until the clean-computer tests have passed.

Get two things from the person who reviewed the candidate: the folder or ZIP, and the digest of `candidate.json`.
Take the digest from them and not from the candidate.

1. Look before you install. From the unpacked folder:

   ```sh
   python3 -B tools/release_candidate.py check . --reviewed <digest>
   python3 -B tools/release_candidate.py tools .
   ```

   `tools` names each missing program and package, and what you cannot do without it. It installs nothing. Before
   step 2 it ends with `BLOCKED`, because the pinned packages are not there yet.
2. If you use the scripts that need a package, make one environment with the pinned packages. This downloads them
   from PyPI, so do it only where that is allowed:

   ```sh
   uv venv --python 3.12 <environment>
   VIRTUAL_ENV=<environment> uv pip sync --require-hashes requirements.txt
   ```

   Without a network, collect the wheels on another computer of the same kind and add
   `--no-index --find-links <wheels>`. Then run the second command of step 1 again with
   `--python <environment>/bin/python`: it has to end with `READY`. With `--wheels <wheels>` it also says whether that
   folder alone could provide every pinned package, and names a file in it that is not the pinned one.
3. Set `VIRTUAL_ENV=<environment>` where the agent runs. The commands in the skills, such as
   `uv run --no-project --with rdflib …`, then use the pinned versions. Without it, uv takes the newest ones.
4. Link each folder under `skills/` into your agent's skills folder, or copy it there. The steps below say what each
   way needs later. For Grok Build, copy the folders when the skills folder belongs to a project: version 2.0.21 does
   not offer a skill there through a link that leads out of the project, and `check` cannot see that.

Use the candidate as it is. When Python runs a script it may write `__pycache__` beside it, and `check` reports
such files: set `PYTHONDONTWRITEBYTECODE=1`, or check before the first use.

## Upgrade, go back, remove

Keep each version in a folder of its own, with an environment of its own. The links or copies in your agent's skills
folder decide which skills are in use, and `VIRTUAL_ENV` decides which packages.

1. Unpack the new version beside the old one. Check it as in step 1 above, with its own digest. If `check` ends with
   `REFUSED`, stop: the old version is still in use, and nothing has changed.
2. Make the environment of the new version (step 2 above).
3. In your agent's skills folder, delete the links or copies of the old version's skills, and no other folder. Then
   link or copy the new version's skills, the same way as before, and set `VIRTUAL_ENV` to the new environment. Ask
   what is installed: `python3 -B tools/release_candidate.py check . --reviewed <digest> --installed <skills folder>`.
4. To go back, do step 3 the other way round: the old version's skills in place of the new ones, and `VIRTUAL_ENV`
   set back. Delete the old version only when you no longer need this way back.

If you move a version to another folder, make its links again. The old links lead nowhere, and `check` refuses them.
Copies stay as they are.

To remove a version that is not in use, delete its folder and its environment, and leave your agent's skills folder
alone: the links or copies there belong to the version in use. To remove the version in use, delete its links or
copies too, and no other folder. When you install into a project, its skills folder is the only part of the project
that these steps read or change.

## Optional profiles

Each optional profile is a candidate of its own, with its own folder. Install it the same way, with the tool in the
core folder: `python3 -B tools/release_candidate.py check <profile folder> --reviewed <digest>`. To remove a profile,
delete its links or copies, its folder, and the environment that you made for it. If `VIRTUAL_ENV` names that
environment, set it back to the core's. The core does not read the profile, so it goes on working.
