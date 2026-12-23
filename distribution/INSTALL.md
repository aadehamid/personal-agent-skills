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
4. Link or copy each folder under `skills/` into your agent's skills folder.

Use the candidate as it is. When Python runs a script it may write `__pycache__` beside it, and `check` reports
such files: set `PYTHONDONTWRITEBYTECODE=1`, or check before the first use.

## Optional profiles

Each optional profile is a candidate of its own, with its own folder. Install it the same way, with the tool in the
core folder: `python3 -B tools/release_candidate.py check <profile folder> --reviewed <digest>`. To remove a profile,
delete its links and its folder. The core does not read it, so it goes on working.
