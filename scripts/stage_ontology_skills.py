#!/usr/bin/env python3
"""Copy or check the portable skills from an exact commit in the maintained repository."""

from argparse import ArgumentParser
from pathlib import Path, PurePosixPath
import os
import re
import stat
import subprocess
from tempfile import TemporaryDirectory


DEFAULT_SKILLS = ("ontology", "rdf-store", "ontology-to-lpg", "ontology-visualization")
SKILL_PATHS = {name: f"skills/data/{name}" for name in (*DEFAULT_SKILLS, "ontology-change")}
SKILL_PATHS["clear-writing"] = "skills/writing/clear-writing"

# These are the only maintained files or sections omitted from a portable copy.
OMIT_TREES = ("skills/data/rdf-store/docker/", "skills/data/ontology-to-lpg/docker/")
OMIT_SECTIONS = frozenset((
    "skills/data/rdf-store/README.md",
    "skills/data/ontology-to-lpg/references/run-config.md",
))
SECTION_START = b"<!-- maintained-provisioning:start -->"
SECTION_END = b"<!-- maintained-provisioning:end -->"


def git(source, *args):
    return subprocess.check_output(["git", "--no-replace-objects", "-C", str(source), *args])


def portable_bytes(path, contents):
    if path not in OMIT_SECTIONS:
        return contents
    lines = contents.splitlines(keepends=True)
    starts = [index for index, line in enumerate(lines) if line.rstrip(b"\r\n") == SECTION_START]
    ends = [index for index, line in enumerate(lines) if line.rstrip(b"\r\n") == SECTION_END]
    if not starts and not ends:
        return contents
    if len(starts) != 1 or len(ends) != 1 or starts[0] >= ends[0]:
        raise ValueError(f"Expected one complete provisioning section in {path}.")
    return b"".join(lines[:starts[0]] + lines[ends[0] + 1:])


def selection(source, commit, names):
    if not re.fullmatch(r"[a-f0-9]{40}", commit):
        raise ValueError("Pass the full source commit SHA.")
    if git(source, "cat-file", "-t", commit).strip() != b"commit":
        raise ValueError("The source SHA must identify a commit.")
    files = {}
    for name in names:
        origin = SKILL_PATHS[name]
        entries = git(source, "ls-tree", "-rz", commit, "--", origin).split(b"\0")
        for entry in filter(None, entries):
            details, path = entry.decode().split("\t", 1)
            if path.startswith(OMIT_TREES):
                continue
            mode, kind, blob = details.split()
            if kind != "blob" or mode not in {"100644", "100755"}:
                raise ValueError(f"Expected a regular tracked skill file: {path}")
            local = PurePosixPath(path).relative_to(origin)
            if ".." in local.parts or "\\" in path or ":" in path:
                raise ValueError(f"Unsafe path in the source skill: {path}")
            contents = portable_bytes(path, git(source, "cat-file", "blob", blob))
            files[(PurePosixPath(name) / local).as_posix()] = (mode, contents)
        if f"{name}/SKILL.md" not in files:
            raise ValueError(f"Missing skill entry point at {commit}: {origin}/SKILL.md")
    return files


def copy(files, destination):
    if destination.exists() or destination.is_symlink():
        raise ValueError(f"The destination already exists: {destination}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=destination.parent) as scratch:
        staged = Path(scratch) / "skills"
        for path, (mode, contents) in files.items():
            file = staged / path
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(contents)
            file.chmod(0o755 if mode == "100755" else 0o644)
        if destination.exists() or destination.is_symlink():
            raise ValueError(f"The destination already exists: {destination}")
        staged.rename(destination)


def check(files, destination):
    if not destination.is_dir() or destination.is_symlink():
        raise ValueError(f"Expected an existing skills directory: {destination}")
    actual = set()
    for item in destination.rglob("*"):
        name = item.relative_to(destination).as_posix()
        if item.is_symlink() or not (item.is_dir() or item.is_file()):
            raise ValueError(f"Unexpected file type: {name}")
        if item.is_file():
            actual.add(name)
    missing, extra = files.keys() - actual, actual - files.keys()
    if missing or extra:
        raise ValueError(f"Missing files: {', '.join(sorted(missing)) or 'none'}. "
                         f"Extra files: {', '.join(sorted(extra)) or 'none'}.")
    for path, (mode, contents) in sorted(files.items()):
        file = destination / path
        if file.read_bytes() != contents:
            raise ValueError(f"File differs from the portable source: {path}")
        if os.name != "nt" and bool(file.stat().st_mode & stat.S_IXUSR) != (mode == "100755"):
            raise ValueError(f"Executable bit differs from the source Git mode: {path}")


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--commit", required=True, help="full reviewed source commit SHA")
    parser.add_argument("--out", type=Path, required=True, help="destination skills/ directory")
    parser.add_argument("--skill", action="append", choices=SKILL_PATHS, help="repeat to select specific skills")
    parser.add_argument("--check", action="store_true", help="verify an existing tree without writing")
    options = parser.parse_args()
    try:
        names = options.skill or DEFAULT_SKILLS
        files = selection(options.source, options.commit, names)
        if options.check:
            check(files, options.out)
        else:
            copy(files, options.out)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"{error}\n")
    print(f"{'Verified' if options.check else 'Copied'} {len(files)} files from {options.commit}.")


if __name__ == "__main__":
    main()
