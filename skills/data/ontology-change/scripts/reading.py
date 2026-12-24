"""Read the input files of impact.py and rollout.py: each file once, with its digest, and each table field by field."""
import hashlib
import os
import re
import sys
import tomllib
from datetime import date
from pathlib import Path

from assurance import SHA256, BadInput, is_text

NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")


def sibling(skill, module):
    """A checker of another skill, which must stand beside this one."""
    scripts = Path(__file__).resolve().parents[2] / skill / "scripts"
    if str(scripts) not in sys.path:
        sys.path.append(str(scripts))
    try:
        return __import__(module)
    except ImportError as exc:
        raise BadInput(f"needs the {skill} skill beside this one, at {scripts}: {exc}") from None


class Inputs:
    """Every file this run reads, by its path from the assessment's folder, with the digest of what was read."""

    def __init__(self, home):
        self.home, self.found, self.asked = Path(home).resolve(), {}, {}   # asked: each path as given, to its name

    def name(self, path):
        path = Path(path).resolve()   # a file on another Windows drive has no path from here, so it keeps its own
        return Path(os.path.relpath(path, self.home) if path.drive.lower() == self.home.drive.lower() else path).as_posix()

    def read(self, path, data=None):
        """The content of a file, which counts as read. data is that content when the caller has it already."""
        try:
            data = Path(path).read_bytes() if data is None else data
        except (OSError, ValueError) as exc:
            raise BadInput(f"cannot read {path}: {getattr(exc, 'strerror', None) or exc}") from None
        digest, name = hashlib.sha256(data).hexdigest(), self.name(path)
        if self.asked.setdefault(os.path.abspath(path), name) != name or self.found.setdefault(name, digest) != digest:
            raise BadInput(f"{path} changed while it was being read; run again when nothing writes to it")
        return data

    def digest(self, path, data=None):
        self.read(path, data)
        return self.found[self.name(path)]

    def again(self):
        """The digest of every file now. A path that leads to another file now has changed too."""
        out = {}
        for name in sorted(self.found):
            try:
                out[name] = hashlib.sha256((self.home / name).read_bytes()).hexdigest()
            except OSError:
                out[name] = "missing"
        out |= {name: "elsewhere" for path, name in self.asked.items() if self.name(path) != name}
        return out


def tree(folder):
    """Every path in a folder that is read as a whole. What cannot be seen may be the very file that matters, so a
    folder that is closed, or that a link leads to, is refused."""
    def closed(exc):
        raise BadInput(f"cannot look into {exc.filename}: {exc.strerror}")

    found = []
    for here, folders, files in os.walk(folder, onerror=closed):
        for name in folders:
            if (Path(here) / name).is_symlink():
                raise BadInput(f"{Path(here) / name} is a link to a folder, and what is in it would not be read; put "
                               "the folder itself there")
        found += [Path(here) / name for name in (*folders, *files)]
    return sorted(found)


def table(data, where, version_key, version, fields, optional=()):
    """A TOML table with exactly these fields; fields maps each name to its test and what it must be."""
    found = data
    if isinstance(data, bytes):
        try:
            found = tomllib.loads(data.decode("utf-8"))
        except (UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
            raise BadInput(f"{where}: {exc}") from None
    if not isinstance(found, dict):
        raise BadInput(f"{where}: must be a table")
    if version_key and found.get(version_key) != version:
        raise BadInput(f'{where}: must say {version_key} = "{version}"')
    known = set(fields) | ({version_key} if version_key else set())
    for key in sorted(set(found) - known):
        raise BadInput(f"{where}: unknown field {key}")
    for key, (test, wanted) in fields.items():
        if key not in found:
            if key in optional:
                continue
            raise BadInput(f"{where}: missing {key}")
        if not test(found[key]):
            raise BadInput(f"{where}: {key} must be {wanted}")
    return found


def is_day(value):
    return type(value) is date   # a datetime is a date too, and has no place here


def texts(value):
    return isinstance(value, list) and all(map(is_text, value)) and len(set(value)) == len(value)


def pins(value):
    return isinstance(value, dict) and all(isinstance(v, str) and SHA256.fullmatch(v) for v in value.values())


def tables(value):
    return isinstance(value, list) and all(isinstance(v, dict) for v in value)


def one_of(*values):
    return (lambda v: v in values, "one of " + ", ".join(f'"{v}"' for v in values))


A_TEXT, A_DAY = (is_text, "a text"), (is_day, "a date without quotes, such as 2026-12-01")
A_LIST = (texts, "a list of different texts")
SOME_PINS = (lambda v: pins(v) and bool(v), "a table from each file to its SHA-256, with at least one file")
ANY_PINS = (pins, "a table from each file to its SHA-256; {} says there are none")
A_TABLE = (lambda v: isinstance(v, dict), "a table")
A_NAME = (lambda v: isinstance(v, str) and bool(NAME.fullmatch(v)), "a name of letters, digits, dots, - and _")
