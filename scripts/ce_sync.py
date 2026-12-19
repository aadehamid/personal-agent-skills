"""Sync only unchanged copies installed by update-ce.sh. Never infer ownership from a name."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import sys
import tempfile


RECEIPT = ".ce-install.json"


def snapshot(folder):
    """Include local additions, empty directories, mode changes and link targets."""
    info = folder.stat()
    entries = {}

    def visit(directory):
        for path in directory.iterdir():
            if path == folder / RECEIPT:
                continue
            mode = path.lstat().st_mode
            if stat.S_ISLNK(mode):
                value = os.readlink(path)
            elif stat.S_ISDIR(mode):
                visit(path)
                value = None
            elif stat.S_ISREG(mode):
                value = hashlib.sha256(path.read_bytes()).hexdigest()
            else:
                raise ValueError(f"unsupported file: {path}")
            entries[str(path.relative_to(folder))] = [mode, value]

    visit(folder)
    return {"device": info.st_dev, "inode": info.st_ino, "mode": info.st_mode, "entries": entries}


def managed(folder):
    receipt = folder / RECEIPT
    if folder.is_symlink() or receipt.is_symlink() or not receipt.is_file():
        return False
    try:
        record = json.loads(receipt.read_text(encoding="utf-8"))
        return record == {"skill": folder.name, "snapshot": snapshot(folder)}
    except (OSError, ValueError):
        return False


def points_to(link, expected):
    """Compare link paths without following the final component, even if dangling."""
    if not link.is_symlink():
        return False
    target = link.parent / os.readlink(link)
    return target.parent.resolve() / target.name == expected.parent.resolve() / expected.name


def install(source, dest):
    # Finish copying before touching the last usable version.
    with tempfile.TemporaryDirectory(prefix=".ce-stage-", dir=dest.parent) as tmp:
        stage = Path(tmp) / "new"
        shutil.copytree(source, stage, symlinks=True)
        with (stage / RECEIPT).open("x", encoding="utf-8") as stream:
            json.dump({"skill": dest.name, "snapshot": snapshot(stage)}, stream, sort_keys=True)
        replace_copy(dest, stage)


def replace_copy(dest, stage=None):
    """Move an unchanged copy out of service before replacing or retiring it."""
    if not os.path.lexists(dest):
        if stage is not None:
            stage.rename(dest)
        return
    if not managed(dest):
        raise RuntimeError(f"copy changed during sync: {dest}")
    backup = None
    try:
        backup = Path(tempfile.mkdtemp(prefix=".ce-backup-", dir=dest.parent))
        dest.rename(backup / "old")
        if stage is not None:
            stage.rename(dest)
    except BaseException:
        # Even an interrupted rollback must leave the original recoverable.
        if backup is not None:
            old = backup / "old"
            if os.path.lexists(old) and not os.path.lexists(dest):
                old.rename(dest)
            if not os.path.lexists(old):
                backup.rmdir()
        raise
    # After commit, interrupted cleanup can only affect the hidden backup.
    shutil.rmtree(backup)


def sync(src, shared, dry, agents):
    shared_root = shared.resolve()
    agents = [agent for agent in agents if agent.resolve() != shared_root
              and not (shared.exists() and agent.exists() and agent.samefile(shared))]
    if not dry:
        for folder in [shared, *agents]:
            folder.mkdir(parents=True, exist_ok=True)
    installed = 0
    active = set()
    for source in sorted(src.iterdir()):
        name = source.name
        if name.startswith("."):
            continue
        dest = shared / name
        skill = source / "SKILL.md"
        if source.is_symlink() or skill.is_symlink() or not skill.is_file():
            print(f"skip {source}: not a standalone CE skill")
            continue
        active.add(name)
        if os.path.lexists(source / RECEIPT):
            print(f"skip {source}: reserved receipt name")
            continue
        if os.path.lexists(dest) and not managed(dest):
            print(f"skip {dest}: unmarked, modified or owned elsewhere")
            continue
        if dry:
            print(f"would install {dest}")
        else:
            install(source, dest)
        installed += 1
        for agent in agents:
            link = agent / name
            if os.path.lexists(link):
                if not points_to(link, dest):
                    print(f"skip {link}: owned elsewhere")
                continue
            if dry:
                print(f"would link {link}")
            else:
                link.symlink_to(os.path.relpath(dest.parent.resolve() / name, agent.resolve()))

    for dest in shared.iterdir() if shared.is_dir() else ():
        if dest.name in active or dest.name.startswith("."):
            continue
        legacy_link = points_to(dest, src / dest.name)
        if not legacy_link and not managed(dest):
            continue
        for agent in agents:
            link = agent / dest.name
            if points_to(link, dest):
                print(f"{'would remove' if dry else 'removing'} {link}")
                if not dry:
                    link.unlink()
        print(f"{'would remove' if dry else 'removing'} {dest}")
        if not dry:
            if legacy_link:
                dest.unlink()
            else:
                replace_copy(dest)
    print(f"{'would install' if dry else 'installed'} {installed} CE skills")


if __name__ == "__main__":
    if len(sys.argv) < 5 or sys.argv[3] not in ("true", "false"):
        sys.exit("usage: ce_sync.py SOURCE SHARED true|false AGENT [AGENT ...]")
    sync(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3] == "true", list(map(Path, sys.argv[4:])))
