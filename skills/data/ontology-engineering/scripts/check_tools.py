#!/usr/bin/env python3
"""Compare a project's tools profile with the skills installed on this host.

    uv run --no-project --python=">=3.11" python check_tools.py TOOLS.toml --skills FOLDER

A route prints the skill versions that the tools profile records, and reads nothing else. When a skill is updated, the
profile stays as it was, and so a newer rule can stop a request without warning. This check finds that before a
route does. It changes nothing and opens no network connection.

TOOLS is the profile that route.py reads (ontology-tools/1). FOLDER is where the agent finds its skills, with one folder
or link for each.

One line for each skill, checker, companion and workflow in the profile:
  SAME         the installed version is the one recorded
  MOVED        the commit is another one, but the skill's own files are as they were at the recorded commit
  CHANGED      the installed skill differs from the one recorded. For a skill in a git checkout, the line counts the
               files that differ, and up to ten commit subjects on each side say what happened
  MISSING      no such skill is installed there
  UNKNOWN      the installed copy has no version, or the recorded one names no single commit there: compare by hand
  NOT CHECKED  a checker, companion or workflow: this check reads skills only
and NOT LISTED for an installed skill that routes or serves requests and that the profile leaves out.

A skill's version is the commit of its git checkout, or the commit in candidate.json when it is linked from a staged
package. Two packages may have the same version number, so that number is not enough. A skill that was copied out of
either has no version, and is UNKNOWN.

The installed files are read here and compared byte for byte with the recorded commit, or with the package's list. Git
only reads its own record of commits, so no setting of the checkout runs a program, fetches, or hides an edited or
absent file. A file that is in neither the recorded nor the installed commit, and that git is told to ignore, such as a
local copy of a licensed document, is not a change of the skill: the line gives the number of them. Folders named
__pycache__, .DS_Store files and git's own .git are left out, and file modes do not count.

Exit 0: every listed skill is SAME or MOVED. Exit 1: at least one is CHANGED, MISSING or UNKNOWN: read what changed,
        route each open request again, and then record the installed versions. An edit that is not committed has no
        version to record: commit it or undo it first, or install the package again.
Exit 2: the profile is not valid, or the folder cannot be read.
"""
import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

sys.dont_write_bytecode = True   # importing request must write no __pycache__ beside the scripts
if str(Path(__file__).parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).parent))
import request  # noqa: E402

COMMIT = re.compile(r"[0-9a-f]{7,64}")
WHOLE_COMMIT = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
SUBJECTS = 10
PACKAGE = "ontology-candidate/1"
NOT_COMMITTED = "with changes that are not committed"
OWN_LIST = "from the package's own list"
HEADER = re.compile(rb"\A(?:\xef\xbb\xbf)?---[ \t]*\r?\n(.*?)^---[ \t]*\r?$", re.DOTALL | re.MULTILINE)
NAMED = re.compile(rb"""^(["']?)name\1[ \t]*:[ \t]*(["']?)([A-Za-z0-9][A-Za-z0-9_-]*)\2[ \t]*(?:[ \t]#.*)?\r?$""", re.MULTILINE)


def git(folder, *args):
    """The output of a git command that only reads its record of commits, or None when it fails or git is not there."""
    # A variable such as GIT_DIR, set by a git hook, would point git at another repository. The ones set here stop a
    # partial clone from fetching what it lacks.
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env |= {"GIT_NO_LAZY_FETCH": "1", "GIT_ALLOW_PROTOCOL": "none", "GIT_OPTIONAL_LOCKS": "0"}
    try:
        done = subprocess.run(["git", "--no-replace-objects", "-c", "core.fsmonitor=false", "-C", str(folder), *args],
                              stdin=subprocess.DEVNULL, capture_output=True, env=env, timeout=60)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None
    return done.stdout.decode("utf-8", "surrogateescape") if done.returncode == 0 else None


def commit_of(folder, recorded):
    """The one commit whose id starts with the recorded version, or None. A branch or a tag of that name does not count."""
    if not COMMIT.fullmatch(recorded):
        return None
    found = [one for one in (git(folder, "rev-parse", f"--disambiguate={recorded}") or "").split()
             if (git(folder, "cat-file", "-t", one) or "").strip() == "commit"]
    return found[0] if len(found) == 1 else None


def compared(path):
    """Whether a file counts. Python, the Finder and git write the others beside any copy."""
    parts = path.split("/")
    return "__pycache__" not in parts[:-1] and parts[-1] != ".DS_Store" and parts[0] != ".git"


def files_at(folder, commit, prefix):
    """For each file of the skill at a commit, whether it is a link, and its id. None when git cannot tell."""
    listed = git(folder, "ls-tree", "-r", "-z", "--full-tree", commit, *(["--", prefix] if prefix else []))
    if listed is None:
        return None
    out = {}
    for entry in listed.split("\0")[:-1]:
        about, path = entry.split("\t", 1)
        mode, kind, oid = about.split(" ")
        if kind != "blob":          # another repository inside the skill, whose files this one does not hold
            return None
        out[path.removeprefix(prefix)] = (mode == "120000", oid)
    return {path: about for path, about in out.items() if compared(path)}


def files_in(folder):
    """The path of each installed file that counts, and of each folder that cannot be listed. Nothing is read yet."""
    out = set()

    def add(path):
        short = os.path.relpath(path, folder).replace(os.sep, "/")
        if compared(short):
            out.add(short)
    for at, folders, names in os.walk(folder, onerror=lambda error: add(error.filename)):
        links = [name for name in folders if os.path.islink(os.path.join(at, name))]
        folders[:] = [name for name in folders if name not in ("__pycache__", ".git")]
        for name in names + links:
            add(os.path.join(at, name))
    return out


def content(folder, path):
    """Whether an installed file is a link, and its bytes: for a link, the text of where it leads."""
    path = folder / path
    if path.is_symlink():
        return True, os.fsencode(os.readlink(path).replace(os.sep, "/"))
    if not path.is_file():      # a pipe or a device could keep the check waiting
        raise PermissionError
    return False, path.read_bytes()


def is_blob(data, oid):
    """Whether git stores this content under this id."""
    make = hashlib.sha1 if len(oid) == 40 else hashlib.sha256
    return make(b"blob %d\0" % len(data) + data).hexdigest() == oid


def differing(folder, installed, wanted, same):
    """How many files are in one of the two only, or differ. wanted gives for each whether it is a link, and its digest."""
    def differs(path):
        (link, data), (as_link, digest) = content(folder, path), wanted[path]
        return link != as_link or not same(data, digest)
    return len(installed ^ wanted.keys()) + sum(map(differs, installed & wanted.keys()))


def files_differ(count):
    return f"{count} file{'s' * (count != 1)} differ{'s' * (count == 1)}"


def packaged(folder):
    """The version and the commit of the staged package that lists this skill, and its digest of each file of the skill,
    or None. A package keeps its skills in its folder skills, so a copy that stands elsewhere is none of them."""
    if folder.parent.name != "skills":
        return None
    try:
        path = folder.parent.parent / "candidate.json"      # a link to the list is as good as the list
        if not path.is_file():      # a pipe or a device could keep the check waiting
            return None
        lock = json.loads(path.read_bytes().decode("utf-8"))
        if lock["format"] != PACKAGE or folder.name not in lock["skills"] or not (
                isinstance(lock["version"], str) and WHOLE_COMMIT.fullmatch(lock["commit"])):
            return None
        prefix = f"skills/{folder.name}/"
        listed = {path.removeprefix(prefix): (False, about["sha256"]) for part in ("files", "external_files")
                  for path, about in lock[part].items() if path.startswith(prefix)}
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
        return None
    return lock["version"], lock["commit"], {path: about for path, about in listed.items() if compared(path)}


def name_in(skill):
    """The name in the header of a SKILL.md, or None. The text below the header is never searched."""
    header = HEADER.match(skill)
    named = header and NAMED.search(header[1])
    return named[3].decode("ascii") if named else None


def compare(folder, recorded):
    """The state of one installed skill against its recorded version, lines on what a person needs to know of it, and,
    when it was edited, which kind of edit."""
    try:
        real = folder.resolve()
        named = name_in(content(real, "SKILL.md")[1])
        if named not in (None, folder.name):
            return "UNKNOWN", ["its SKILL.md gives the name of another skill"]
        if named is None and real.name != folder.name:
            return "UNKNOWN", ["it is a link to a folder of another name, whose SKILL.md gives no name that can be read"]
        return compare_files(real, recorded)
    except OSError:
        return "UNKNOWN", ["a file of the installed copy cannot be read"]


def compare_files(folder, recorded):
    installed = files_in(folder)
    prefix, head = git(folder, "rev-parse", "--show-prefix"), git(folder, "rev-parse", "--verify", "HEAD^{commit}")
    prefix, head = (prefix or "").rstrip("\n"), (head or "").strip()
    now = files_at(folder, head, prefix) if head else {}
    if now is None:
        return "UNKNOWN", [f"installed {head[:12]}; git cannot list the skill's files there"]
    if "SKILL.md" not in now:       # git may hold a folder around the skill, but not the skill
        return compare_package(folder, recorded, installed)
    commit = commit_of(folder, recorded)
    if commit is None:
        return "UNKNOWN", [f"installed {head[:12]}; the recorded version names no single commit of that checkout"]
    then = files_at(folder, commit, prefix)
    if then is None:
        return "UNKNOWN", [f"installed {head[:12]}; git cannot list the skill's files at the recorded commit"]
    between = f"recorded {commit[:12]}, installed {head[:12]}"
    local = ignored(folder, installed - then.keys() - now.keys())
    installed -= local
    beside = f"; {len(local)} local file{'s' * (len(local) != 1)} that git ignores" if local else ""
    for path in installed - then.keys():
        content(folder, path)       # a file that cannot be read is told, also when no commit has it
    count = differing(folder, installed, then, is_blob)
    if not count and head == commit:
        return "SAME", [head[:12] + beside]
    edited = differing(folder, installed, now, is_blob) > 0
    edits = f", {NOT_COMMITTED}" if edited else ""
    if not count:
        return "MOVED", [f"{between}; the skill's files are the same{edits}{beside}"], edited and NOT_COMMITTED
    return "CHANGED", [f"{between}; {files_differ(count)}{edits}{beside}", *subjects(folder, commit, head, ""),
                       *subjects(folder, head, commit, "not in the installed copy: ")], edited and NOT_COMMITTED


def ignored(folder, paths):
    """The files among these that the checkout's rules tell git to ignore. Git names an ignored checkout inside this one
    by its folder alone, with a slash at the end."""
    listed = set((git(folder, "ls-files", "-z", "--others", "--ignored", "--exclude-standard") or "").split("\0"))
    checkouts = tuple(path for path in listed if path.endswith("/"))
    return {path for path in paths if path in listed or path.startswith(checkouts)}


def subjects(folder, before, after, note):
    """The subjects of the commits that changed the skill in after and are not in before, the newest first."""
    found = git(folder, "log", "--no-show-signature", "--no-color", "--format=%s", f"{before}..{after}", "--", ".") or ""
    found = found.removesuffix("\n").split("\n") if found else []
    more = [f"... and {len(found) - SUBJECTS} more commits"] if len(found) > SUBJECTS else []
    return [note + s for s in found[:SUBJECTS] + more]


def compare_package(folder, recorded, installed):
    package = packaged(folder)
    if package is None:
        return "UNKNOWN", ["the installed copy is in no git checkout and no staged package, so it has no version to compare"]
    version, commit, listed = package
    count = differing(folder, installed, listed, lambda data, sha256: hashlib.sha256(data).hexdigest() == sha256)
    edited = f"{files_differ(count)} {OWN_LIST}"
    this = f"{version} from commit {commit[:12]}"
    if not WHOLE_COMMIT.fullmatch(recorded):
        return "UNKNOWN", [f"installed {this}; " + (
            edited if count else "another package may have the same version, so record the whole commit")], count and OWN_LIST
    if recorded != commit:
        return "CHANGED", [f"recorded {recorded}, installed {this}" + (f"; {edited}" if count else "")], count and OWN_LIST
    return ("CHANGED", [f"installed {this}; {edited}"], OWN_LIST) if count else ("SAME", [this])


def check(tools, skills):
    """Every line of the report, and whether each listed skill is as recorded."""
    out, good, told = [], True, set()
    for name, recorded in tools["skill"].items():
        folder = skills / name
        state, why, *edit = compare(folder, recorded) if (folder / "SKILL.md").is_file() else (
            "MISSING", [f"recorded {recorded}"])
        good = good and state in ("SAME", "MOVED")
        told |= set(edit)
        out += [f"{state} {name}: {why[0]}", *(f"  {line}" for line in why[1:])]
    for name in (*request.SERVES, "ontology-engineering"):
        if name not in tools["skill"] and (skills / name / "SKILL.md").is_file():
            out.append(f"NOT LISTED {name}: installed, and the profile does not name it")
    for section in ("checker", "companion", "workflow"):
        out += [f"NOT CHECKED {section} {name}: recorded {version}" for name, version in tools[section].items()]
    if NOT_COMMITTED in told:
        out.append("NEXT commit or undo the changes that are not committed: they have no version to record")
    if OWN_LIST in told:
        out.append("NEXT install the package again, or record what was edited in it: an edited copy has no version to record")
    if not good:
        out.append("NEXT read what changed, route each open request again, and then record the installed versions")
    return out, good


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("tools", help="the project's tools profile (ontology-tools/1)")
    parser.add_argument("--skills", type=Path, required=True, help="the folder in which the agent finds its skills")
    for stream, errors in ((sys.stdout, "backslashreplace"), (sys.stderr, "backslashreplace")):   # the same bytes on every host
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors=errors)
    args = parser.parse_args(argv)
    skills = args.skills
    try:
        tools = request.read_tools(request.read_toml(args.tools, "tools profile")[1])
        try:
            os.listdir(skills)
        except OSError:
            raise request.Invalid(f"the skills folder {skills} cannot be read") from None
    except request.Invalid as exc:
        print(f"ERROR {exc}", file=sys.stderr)
        return 2
    out, good = check(tools, skills)
    for line in out:
        print(request.ONE_LINE_BREAKERS.sub("?", line))
    return 0 if good else 1


if __name__ == "__main__":
    sys.exit(main())
