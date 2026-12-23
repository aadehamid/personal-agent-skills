#!/usr/bin/env python3
"""Copy or check the portable skills from an exact commit in the maintained repository."""

from argparse import ArgumentParser
from pathlib import Path, PurePosixPath
import os
import re
import stat
import subprocess
from tempfile import TemporaryDirectory
import unicodedata


DEFAULT_SKILLS = ("ontology", "rdf-store", "ontology-to-lpg", "ontology-visualization")
SKILL_PATHS = {name: f"skills/data/{name}" for name in (
    *DEFAULT_SKILLS, "ontology-change", "ontology-discovery", "ontology-engineering", "ontology-lifecycle",
    "ontology-validation")}
SKILL_PATHS["clear-writing"] = "skills/writing/clear-writing"
# A skill whose links point into other skills, or whose scripts import theirs, brings them along.
REQUIRES = {"ontology-change": ("ontology", "ontology-to-lpg", "ontology-validation", "rdf-store"),
            "ontology-engineering": ("ontology-discovery",),
            "ontology-lifecycle": ("ontology-change", "ontology-discovery"),
            "ontology-to-lpg": ("ontology", "ontology-validation"),
            "ontology-validation": ("ontology",), "ontology-visualization": ("ontology-engineering",),
            "rdf-store": ("ontology-validation",)}

# Omit the optional provisioning subtrees from this file selection.
OMIT_TREES = ("skills/data/rdf-store/docker/", "skills/data/ontology-to-lpg/docker/")
# The owner's personal files. No copy ever holds them.
PERSONAL = ("skills/writing/clear-writing/calibration.md",)
WINDOWS_ILLEGAL = re.compile(r'[\x00-\x1f<>:"\\|?*]')
WINDOWS_RESERVED = re.compile(r"(?:CON|CONIN\$|CONOUT\$|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³])", re.I)


def git(source, *args):
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    # What Git says of a failure stays in the exception: it can name a file that a caller must not print.
    return subprocess.run(["git", "--no-replace-objects", "-C", str(source), *args], env=env, check=True,
                          capture_output=True).stdout


def check_source_path(path, seen):
    for part in path.parts:
        if (part in {".", ".."} or part.endswith((".", " ")) or WINDOWS_ILLEGAL.search(part)
                or WINDOWS_RESERVED.fullmatch(part.partition(".")[0].rstrip(" "))):
            raise ValueError(f"Unsafe path in the source skill: {path}")
    for prefix in (path, *path.parents):
        folded = unicodedata.normalize("NFD", prefix.as_posix()).casefold()
        normalized = unicodedata.normalize("NFC", folded)
        previous = seen.setdefault(normalized, prefix)
        if previous != prefix:
            raise ValueError(f"Paths collide on a case-insensitive filesystem: {previous} and {prefix}")


def with_requirements(names):
    """Add each skill a selected skill links into, and theirs, after the names given, without duplicates."""
    selected = list(dict.fromkeys(names))
    for name in selected:  # the list grows while it is walked, so requirements of requirements are added
        selected += [needed for needed in REQUIRES.get(name, ()) if needed not in selected]
    return tuple(selected)


def pinned(source, commit):
    """Refuse anything but the full SHA of a commit that the repository holds."""
    if not re.fullmatch(r"[a-f0-9]{40}", commit):
        raise ValueError("Pass the full source commit SHA.")
    try:
        resolved = git(source, "rev-parse", "--verify", "--end-of-options", f"{commit}^{{commit}}")
    except subprocess.CalledProcessError:
        raise ValueError("The source SHA must identify a commit.") from None
    if resolved.strip() != commit.encode("ascii"):
        raise ValueError("The source SHA must identify the commit itself.")


def skill_files(source, commit, name, origin, seen):
    """One skill's files at the commit, as {name/path: (mode, bytes)}, without the omitted and personal ones."""
    files = {}
    for entry in filter(None, git(source, "ls-tree", "-rz", commit, "--", origin).split(b"\0")):
        details, path = entry.decode().split("\t", 1)
        if path.startswith(OMIT_TREES) or path in PERSONAL:
            continue
        mode, kind, blob = details.split()
        if kind != "blob" or mode not in {"100644", "100755"}:
            raise ValueError(f"Expected a regular tracked skill file: {path}")
        local = PurePosixPath(name) / PurePosixPath(path).relative_to(origin)
        check_source_path(local, seen)
        files[local.as_posix()] = (mode, git(source, "cat-file", "blob", blob))
    if f"{name}/SKILL.md" not in files:
        raise ValueError(f"Missing skill entry point at {commit}: {origin}/SKILL.md")
    return files


def selection(source, commit, names):
    pinned(source, commit)
    files, seen = {}, {}
    if not names:
        raise ValueError("Select at least one skill.")
    for name in with_requirements(names):
        files |= skill_files(source, commit, name, SKILL_PATHS[name], seen)
    return files


def local_mode(path):
    """Return the entry type without following links or Windows reparse points."""
    info = path.lstat()
    if getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        return 0
    return info.st_mode


def require_absent(path):
    try:
        path.lstat()
    except FileNotFoundError:
        return
    raise ValueError(f"The destination already exists: {path}")


def copy(files, destination):
    if ".." in destination.parts:
        raise ValueError("Use a destination path without a parent-directory component.")
    require_absent(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=destination.parent) as scratch:
        staged = Path(scratch) / "skills"
        for path, (mode, contents) in files.items():
            file = staged / path
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(contents)
            file.chmod(0o755 if mode == "100755" else 0o644)
        require_absent(destination)
        staged.rename(destination)


def check(files, destination):
    try:
        mode = local_mode(destination)
    except FileNotFoundError:
        mode = 0
    if not stat.S_ISDIR(mode):
        raise ValueError(f"Expected an existing skills directory: {destination}")
    actual = set()
    expected_dirs = {parent.as_posix() for name in files for parent in PurePosixPath(name).parents}
    pending = [destination]
    while pending:
        for item in pending.pop().iterdir():
            name = item.relative_to(destination).as_posix()
            mode = local_mode(item)
            if stat.S_ISDIR(mode):
                if name not in expected_dirs:
                    raise ValueError(f"Extra directory: {name}")
                pending.append(item)
            elif stat.S_ISREG(mode):
                actual.add(name)
            else:
                raise ValueError(f"Unexpected file type: {name}")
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
    except subprocess.CalledProcessError as error:
        parser.exit(1, f"{error}\n{error.stderr.decode('utf-8', 'replace')}")
    except (OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")
    print(f"{'Verified' if options.check else 'Copied'} {len(files)} files from {options.commit}.")


if __name__ == "__main__":
    main()
