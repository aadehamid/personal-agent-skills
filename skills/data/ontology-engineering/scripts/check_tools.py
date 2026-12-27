#!/usr/bin/env python3
"""Compare a project's tools profile with the skills installed on this host.

    uv run --no-project --python=">=3.11" python check_tools.py TOOLS.toml [--skills FOLDER]

A route prints the skill versions that the tools profile records, and reads nothing else. When a skill is updated, the
profile stays as it was, and so a newer rule can stop a request without warning. This check finds that before a
route does. It changes nothing and opens no network connection.

TOOLS is the profile that route.py reads (ontology-tools/1). FOLDER holds one folder for each installed skill; without
it, the check looks where this copy of ontology-engineering is installed.

One line for each skill, checker, companion and workflow in the profile:
  SAME         the installed version is the one recorded
  MOVED        the commit is another one, but the skill's own files are as they were at the recorded commit
  CHANGED      the installed skill differs from the one recorded. For a skill in a git checkout, the line counts the
               changed files, and up to ten commit subjects say what happened
  MISSING      no such skill is installed there
  UNKNOWN      the installed version cannot be read, or the recorded commit is not in the checkout: compare by hand
  NOT CHECKED  a checker, companion or workflow: this check reads skills only
and NOT LISTED for an installed skill that routes or serves requests and that the profile leaves out.

A skill's version is read from its git checkout, or from candidate.json when it is linked from a staged package. A skill
that was copied out of either has neither, and is UNKNOWN.

Exit 0: every listed skill is SAME or MOVED. Exit 1: at least one is CHANGED, MISSING or UNKNOWN: read what changed,
        route each open request again, and then record the installed versions. Exit 2: the profile is not valid, or
        the folder cannot be read.
"""
import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

if str(Path(__file__).parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).parent))
import request  # noqa: E402

COMMIT = re.compile(r"[0-9a-f]{7,40}")
SUBJECTS = 10


def git(folder, *args):
    """The output of a git command that only reads, or None when it fails or git is not there."""
    # A variable such as GIT_DIR, set by a git hook, would point git at another repository.
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    try:
        done = subprocess.run(["git", "--no-optional-locks", "-C", str(folder), *args], capture_output=True, env=env, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return done.stdout.decode("utf-8", "replace") if done.returncode == 0 else None


def packaged(folder):
    """The version of the staged package that holds this skill as skills/<name>, or None."""
    try:
        lock = json.loads((folder.parent.parent / "candidate.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    version = lock.get("version") if isinstance(lock, dict) else None
    return version if isinstance(version, str) else None


def compare(folder, recorded):
    """The state of one installed skill against its recorded version, and what a person needs to know about it."""
    folder = folder.resolve()
    version = packaged(folder)
    if version is not None:
        return ("SAME", version) if version == recorded else ("CHANGED", f"recorded {recorded}, installed {version}")
    # A folder that git does not track, inside some other repository, has no version there.
    head = git(folder, "rev-parse", "HEAD") if git(folder, "ls-files", "--", "SKILL.md") else None
    if head is None:
        return "UNKNOWN", "the installed copy is in no git checkout and no staged package, so it has no version to compare"
    head = head.strip()
    if not COMMIT.fullmatch(recorded) or git(folder, "cat-file", "-e", f"{recorded}^{{commit}}") is None:
        return "UNKNOWN", f"installed {head[:12]}; the recorded version is not a commit of that checkout"
    changed = git(folder, "diff", "--name-only", "--relative", recorded, "--", ".")
    new = git(folder, "ls-files", "--others", "--exclude-standard", "--", ".")
    if changed is None or new is None:
        return "UNKNOWN", f"installed {head[:12]}; git cannot compare it with the recorded commit"
    count = len(set(changed.splitlines()) | set(new.splitlines()))
    if not count:
        return ("SAME", head[:12]) if head.startswith(recorded) else ("MOVED", f"recorded {recorded[:12]}, installed {head[:12]}; "
                                                                      "the skill's files are the same")
    what = f"recorded {recorded[:12]}, installed {head[:12]}; {count} file{'s' * (count != 1)} differ{'s' * (count == 1)}"
    if git(folder, "status", "--porcelain", "--", ".") != "":
        what += ", with changes that are not committed"
    subjects = (git(folder, "log", "--no-merges", "--format=%s", f"{recorded}..HEAD", "--", ".") or "").splitlines()
    more = [f"... and {len(subjects) - SUBJECTS} more commits"] if len(subjects) > SUBJECTS else []
    return "CHANGED", "\n  ".join([what, *subjects[:SUBJECTS], *more])


def check(tools, skills):
    """Every line of the report, and whether each listed skill is as recorded."""
    out, good = [], True
    for name, recorded in tools["skill"].items():
        folder = skills / name
        state, why = compare(folder, recorded) if (folder / "SKILL.md").is_file() else ("MISSING", f"recorded {recorded}")
        good = good and state in ("SAME", "MOVED")
        out.append(f"{state} {name}: {why}")
    for name in (*request.SERVES, "ontology-engineering"):
        if name not in tools["skill"] and (skills / name / "SKILL.md").is_file():
            out.append(f"NOT LISTED {name}: installed, and the profile does not name it")
    for section in ("checker", "companion", "workflow"):
        out += [f"NOT CHECKED {section} {name}: recorded {version}" for name, version in tools[section].items()]
    if not good:
        out.append("NEXT read what changed, route each open request again, and then record the installed versions")
    return out, good


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("tools", help="the project's tools profile (ontology-tools/1)")
    parser.add_argument("--skills", type=Path, help="the folder that holds the installed skills")
    for stream, errors in ((sys.stdout, "backslashreplace"), (sys.stderr, "backslashreplace")):   # the same bytes on every host
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors=errors)
    args = parser.parse_args(argv)
    skills = args.skills or Path(os.path.abspath(__file__)).parents[2]
    try:
        tools = request.read_tools(request.read_toml(args.tools, "tools profile")[1])
        if not skills.is_dir():
            raise request.Invalid(f"the skills folder {skills} cannot be read")
    except request.Invalid as exc:
        print(f"ERROR {exc}", file=sys.stderr)
        return 2
    out, good = check(tools, skills)
    for line in out:
        print("\n".join(request.ONE_LINE_BREAKERS.sub("?", part) for part in line.split("\n")))
    return 0 if good else 1


if __name__ == "__main__":
    sys.exit(main())
