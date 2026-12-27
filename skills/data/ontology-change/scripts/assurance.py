#!/usr/bin/env python3
"""Say which formally checked properties still match the code, and which must be checked again.

Run: uv run --no-project --python=">=3.11" python assurance.py <verified.toml> --repository <checkout> [--json]

A model that passed goes on passing after the code it describes has changed. This script compares each property's code
with the revision at which its check was last confirmed. It runs no check and writes nothing.

The map (templates/verified.toml is an example) is a TOML file. Paths of code are relative to the checkout's root:
  verified        "verified-properties/1"
  [[property]]    one table per property, with exactly these fields:
    id, says        a short name, and the property in plain words
    invariant       the approved text of the property, in whole lines as the model or the contract states it
    invariant_file  the file that states it
    approved_in     where its approval is recorded
    symbols         the Python functions, methods or classes that carry it out: "src/ledger.py::Ledger.append"
    inputs          other files the check depends on, compared whole: the model, its bounds, code in other languages
    scope           the folders or files where code that can affect the property lives
    touches         names of the state it protects, such as "_rows": every function in scope that uses one is found
    check           the command that checks it
    outcome         what the check gave at that revision: "PROVED", "VERIFIED_WITHIN_BOUNDS" or "TESTED"
    revision        the full commit at which it was confirmed
    evidence        a table from the check's saved output, relative to the map, to its SHA-256

Each property gets one state:
  current   nothing in its scope, its symbols, its inputs or its invariant differs from the confirmed revision
  stale     something it names differs: a symbol changed, was renamed or is gone; an input such as the bounds changed;
            another function now uses the protected state, or one stopped; or the approved invariant is not there.
            Every change of the file that states the invariant goes to its owner, because its meaning rests on it
  unknown   something else in its scope changed, or the comparison could not be made. This is never reported as current.
A stale or unknown property gives no assurance until its check has been run again on the present code, with the model
brought in line with the code first. If the code no longer meets the invariant, the code is wrong or the owner decides;
changing the approved invariant until the check passes is not a repair.

The script takes the outcome from the map. It checks that the saved output is the recorded file, and does not read
what it says; whoever confirms a property does. It reads the code as it is now, committed or not. A link in scope,
and a file there that git ignores, cannot be compared and make the state unknown, except in a __pycache__ folder.
Where git is told that the disk keeps no file modes (core.filemode false), the recorded modes are compared. The
script does not see code outside the scope, or a use of the state through another name.

Exit 0 when every property is current, 1 when any is stale, 3 when none is stale but any is unknown, 2 when the map or
an argument is not valid.
"""
import argparse
import ast
import difflib
import hashlib
import json
import os
import re
import subprocess
import sys
import tomllib
from pathlib import Path, PurePosixPath

VERSION = "verified-properties/1"
CONFIRMED = ("PROVED", "VERIFIED_WITHIN_BOUNDS", "TESTED")
TEXT = ("id", "says", "invariant", "invariant_file", "approved_in", "check", "outcome", "revision")
LISTS = ("symbols", "inputs", "scope", "touches")
COMMIT = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?")
SHA256 = re.compile(r"[0-9a-f]{64}")
SHOWN = 6   # changed lines of an input that a reason quotes


class BadInput(Exception):
    """The map or an argument is not valid: exit 2."""


class Unavailable(Exception):
    """Git cannot give what the comparison needs."""


def state(stale: bool, unknown: bool) -> str:
    """A property's state. test_assurance.state_rule states this rule for CrossHair."""
    return "stale" if stale else "unknown" if unknown else "current"


# ---- the map -----------------------------------------------------------------------------

def is_text(value):
    return isinstance(value, str) and bool(value.strip())


def inside(name):
    """Whether a path stays below the root it is relative to. A colon in the first part can name a drive on
    Windows, so it is refused on every host."""
    parts = name.split("/")
    return not (":" in parts[0] or "\\" in name or "\0" in name or any(p in ("", ".", "..") for p in parts))


def read_map(data, where):
    """The properties of a map, checked."""
    try:
        fields = tomllib.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise BadInput(f"{where}: {exc}") from None
    if fields.get("verified") != VERSION or set(fields) - {"verified", "property"}:
        raise BadInput(f'{where}: must hold verified = "{VERSION}" and [[property]] tables, and nothing else')
    found = fields.get("property")
    if not isinstance(found, list) or not found or not all(isinstance(p, dict) for p in found):
        raise BadInput(f"{where}: needs at least one [[property]]")
    for number, prop in enumerate(found, 1):
        name = f"{where}, property {number}"
        missing = sorted({*TEXT, *LISTS, "evidence"} ^ set(prop))
        if missing:
            raise BadInput(f"{name}: missing or unknown field {', '.join(missing)}")
        for key in TEXT:
            if not is_text(prop[key]):
                raise BadInput(f"{name}: {key} must be a text")
        for key in LISTS:
            value = prop[key]
            if not isinstance(value, list) or not all(map(is_text, value)) or len(set(value)) != len(value):
                raise BadInput(f"{name}: {key} must be a list of different texts")
        if not prop["scope"] or not (prop["symbols"] or prop["inputs"]):
            raise BadInput(f"{name}: needs a scope, and at least one symbol or input")
        paths = [prop["invariant_file"], *prop["inputs"], *prop["scope"]]
        for symbol in prop["symbols"]:
            path, mark, qualified = symbol.partition("::")
            if not mark or not path.endswith(".py") or not all(p.isidentifier() for p in qualified.split(".")):
                raise BadInput(f"{name}: a symbol is written path/to/file.py::name or ::Class.method, not {symbol}")
            paths.append(path)
            if not any(within(path, scope) for scope in prop["scope"]):
                raise BadInput(f"{name}: the scope does not cover {path}")
        for path in paths:
            if not inside(path) and not (path == "." and path in prop["scope"]):
                raise BadInput(f"{name}: {path} must be a path below the checkout's root, with forward slashes")
        if not all(touched.isidentifier() for touched in prop["touches"]):
            raise BadInput(f"{name}: touches holds single names, without dots or brackets")
        if not COMMIT.fullmatch(prop["revision"]):
            raise BadInput(f"{name}: revision must be a full commit ID")
        evidence = prop["evidence"]
        if not isinstance(evidence, dict) or not evidence or not all(
                isinstance(v, str) and SHA256.fullmatch(v) for v in evidence.values()):
            raise BadInput(f"{name}: evidence must name at least one file and its SHA-256")
        for path in evidence:       # ../ is allowed: the saved output may lie beside the folder of the map
            if path.startswith("/") or "\\" in path or ":" in path.split("/")[0]:
                raise BadInput(f"{name}: evidence {path} must be a path relative to the map, with forward slashes and no "
                               "colon in its first part")
    ids = [p["id"] for p in found]
    if len(set(ids)) != len(ids):
        raise BadInput(f"{where}: two properties have the same id")
    return found


def within(path, scope):
    return PurePosixPath(path).is_relative_to(PurePosixPath(scope))


# ---- the two revisions -------------------------------------------------------------------

def git(root, *args, stdin=None):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    try:
        done = subprocess.run(["git", "--no-replace-objects", "--no-optional-locks", "--literal-pathspecs",
                               "-C", str(root), *args], env=env, input=stdin, capture_output=True)
    except OSError as exc:
        raise Unavailable(f"git cannot run: {exc}") from None
    if done.returncode:
        said = done.stderr.decode("utf-8", "replace").strip().splitlines()
        raise Unavailable(said[-1] if said else f"git {args[0]} failed")
    return done.stdout


class Checkout:
    """The files of one checkout: as they are now, and as they were at a commit."""

    def __init__(self, root):
        self.root = Path(root)
        try:
            top = Path(os.fsdecode(git(self.root, "rev-parse", "--show-toplevel").rstrip(b"\n")))
        except Unavailable as exc:
            raise BadInput(f"{root} is not a git checkout: {exc}") from None
        if top.resolve() != self.root.resolve():
            raise BadInput(f"{root} is not the root of its checkout")
        self.read = {}   # every file read now, with its SHA-256, and its mode when it is not a plain file
        self.modes = git(self.root, "config", "--type=bool", "--default=true", "core.filemode").strip() == b"true"
        self.index = {}
        if not self.modes:   # git is told that this disk keeps no modes, so the recorded ones count
            for row in git(self.root, "ls-files", "-sz").split(b"\0"):
                info, _, path = row.partition(b"\t")
                self.index[os.fsdecode(path)] = info[:6].decode()

    def require(self, commit):
        """Refuse a commit that this checkout does not hold or did not grow from."""
        try:
            if git(self.root, "cat-file", "-t", commit).strip() != b"commit":
                raise Unavailable("not a commit")
            git(self.root, "merge-base", "--is-ancestor", commit, "HEAD")
        except Unavailable:
            raise Unavailable(f"revision {commit[:12]} is not in this checkout's history") from None

    def mode(self, path):
        full = self.root / path
        return ("120000" if full.is_symlink() else self.index.get(path, "100644") if not self.modes
                else "100755" if full.stat().st_mode & 0o100 else "100644")

    def now(self, path):
        """A file's bytes, or None when there is no such file."""
        full = self.root / path
        data = full.read_bytes() if full.is_file() else None
        if data is not None or full.is_symlink():
            mode = self.mode(path)
            self.read[path] = " ".join([hashlib.sha256(data or b"").hexdigest(),
                                        *(["mode", mode] if mode != "100644" else []),
                                        *(["to", os.readlink(full)] if full.is_symlink() else [])])
        return data

    def then(self, commit, path):
        try:
            return git(self.root, "cat-file", "blob", f"{commit}:{path}")
        except Unavailable:
            return None

    def differing(self, commit, scope):
        """The paths in scope whose content or mode differs from the commit, all paths now and then, and why others
        cannot be compared. Bytecode and the Finder's own files are left out."""
        old, new = {}, {}
        for row in git(self.root, "ls-tree", "-rz", "--full-tree", commit, "--", *scope).split(b"\0"):
            if row:
                info, _, path = row.partition(b"\t")
                mode, _, blob = info.decode().split()
                old[os.fsdecode(path)] = mode, blob
        listed = git(self.root, "ls-files", "-zco", "--exclude-standard", "--", *scope).split(b"\0")
        present = sorted({os.fsdecode(p) for p in listed if p})
        links = [p for p in present if (self.root / p).is_symlink()]
        present = [p for p in present if p not in links and (self.root / p).is_file()]
        if any("\n" in p for p in present):
            raise Unavailable("a file name in scope holds a line break")
        if present:
            ids = git(self.root, "hash-object", "--no-filters", "--stdin-paths",
                      stdin=b"".join(os.fsencode(p) + b"\n" for p in present)).split()
            for path, blob in zip(present, ids, strict=True):
                new[path] = self.mode(path), blob.decode()
        ignored = [os.fsdecode(p) for p in
                   git(self.root, "ls-files", "-zoi", "--exclude-standard", "--", *scope).split(b"\0") if p]
        ignored = sorted(p for p in ignored if not {"__pycache__", ".DS_Store"} & set(p.split("/")))
        for path in (*present, *links, *ignored):
            self.now(path)
        closed = [f"{path} is a link in scope, and what it points to is not compared" for path in links]
        closed += [f"{path} is in scope but ignored by git, so it cannot be compared" for path in ignored[:SHOWN]]
        if ignored[SHOWN:]:
            closed.append(f"{len(ignored) - SHOWN} more files in scope are ignored by git")
        differing = sorted(p for p in (old.keys() | new.keys()) - set(links) if old.get(p) != new.get(p))
        return differing, sorted(new), sorted(old), closed


# ---- the code ----------------------------------------------------------------------------

def definitions(data):
    """Each function, method and class by its dotted name, with its exact source; definitions of one name together."""
    text = data.decode("utf-8")
    found = {}

    def visit(node, prefix):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                name = prefix + child.name
                lines = text.splitlines(keepends=True)
                first = min([child.lineno, *(d.lineno for d in child.decorator_list)])
                found.setdefault(name, []).append((child, "".join(lines[first - 1:child.end_lineno])))
                visit(child, name + ".")
            else:
                visit(child, prefix)

    tree = ast.parse(text)
    visit(tree, "")
    return tree, found


def sources(found):
    return {name: "".join(text for _, text in parts) for name, parts in found.items()}


def users(tree, names):
    """Each use of one of the names, as (dotted name of the function, the name); "<module>" for a use outside any."""
    found = set()

    def visit(node, owner):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            inner = node.name if owner == "<module>" else f"{owner}.{node.name}"
        else:
            inner = owner
        used = (node.id if isinstance(node, ast.Name) else node.attr if isinstance(node, ast.Attribute)
                else node.arg if isinstance(node, (ast.arg, ast.keyword))
                else node.name if isinstance(node, ast.alias)
                else node.value if isinstance(node, ast.Constant) and isinstance(node.value, str) else None)
        if used in names:
            found.add((owner, used))
        for child in ast.iter_child_nodes(node):
            visit(child, inner)

    visit(tree, "<module>")
    return found


def states(data, text):
    """Whether a file holds a text as whole lines."""
    try:
        found = [line.strip() for line in (data or b"").decode("utf-8").splitlines()]
    except UnicodeDecodeError:
        return False
    wanted = [line.strip() for line in text.strip().splitlines()]
    return any(found[start:start + len(wanted)] == wanted for start in range(len(found)))


def without_name(source, name):
    """A definition's text with its own name taken out of its first line, to recognize it under another name."""
    return re.sub(rf"\b(def|class)(\s+){re.escape(name.rpartition('.')[2])}\b", r"\1\2_", source, count=1)


def changed_lines(old, new):
    """The first changed lines of a text file, each with - or +."""
    try:
        before, after = old.decode("utf-8").splitlines(), new.decode("utf-8").splitlines()
    except UnicodeDecodeError:
        return "not a text file"
    lines = [line for line in list(difflib.unified_diff(before, after, lineterm="", n=0))[2:]
             if not line.startswith("@@") and line[1:].strip()]
    more = f" and {len(lines) - SHOWN} more" if len(lines) > SHOWN else ""
    return "; ".join(lines[:SHOWN]) + more if lines else "only spacing or line ends"


def compare(prop, checkout, folder):
    """Why a property is stale, and why it is unknown: two lists of reasons."""
    stale, unknown = [], []
    if prop["outcome"] not in CONFIRMED:
        stale.append(f"its check gave {prop['outcome']}, which confirms nothing")
    for name, pin in prop["evidence"].items():
        try:
            found = checkout.now(Path(os.path.relpath((Path(folder) / name).resolve(), checkout.root.resolve())).as_posix())
        except ValueError:   # on another Windows drive, where saved/a:b leads too
            found = None
        if found is None:
            unknown.append(f"the saved output {name} cannot be read")
        elif hashlib.sha256(found).hexdigest() != pin:
            unknown.append(f"the saved output {name} is not the one that was recorded")
    commit = prop["revision"]
    try:
        checkout.require(commit)
        differing, present, before, closed = checkout.differing(commit, prop["scope"])
    except Unavailable as exc:
        return stale, [*unknown, f"no comparison: {exc}"]
    explained = set()

    text, invariant = prop["invariant"], prop["invariant_file"]
    old, new = checkout.then(commit, invariant), checkout.now(invariant)
    owner = (f"Its approval is in {prop['approved_in']}: the owner decides on a change of the invariant, a passing "
             "check does not")
    if not states(old, text):
        stale.append(f"the approved invariant is not in {invariant} at the confirmed revision, so nothing confirmed it")
    if not states(new, text):
        stale.append(f"{invariant} no longer states the approved invariant. {owner}")
    elif old != new:
        stale.append(f"{invariant} still holds the approved text, and what the text means rests on the rest of that "
                     f"file: look whether the change alters it. {owner}")
    for path in dict.fromkeys([*prop["inputs"], invariant]):
        old, new = checkout.then(commit, path), checkout.now(path)
        if old != new:
            explained.add(path)
        if old is None:
            stale.append(f"{path} was not there at the confirmed revision")
        elif new is None:
            stale.append(f"{path} is gone")
        elif old != new:
            stale.append(f"{path} changed: {changed_lines(old, new)}")

    parsed = {}   # (path, "then" or "now") to (tree, sources)
    for path in sorted({*(p for p in {*present, *before} if p.endswith(".py")),
                        *(s.partition("::")[0] for s in prop["symbols"])}):
        for when, data in (("then", checkout.then(commit, path)), ("now", checkout.now(path))):
            if data is None:
                continue
            try:
                tree, found = definitions(data)
                parsed[path, when] = tree, sources(found)
            except (SyntaxError, ValueError, RecursionError) as exc:
                unknown.append(f"{path} cannot be read as Python: {exc}")
    for symbol in prop["symbols"]:
        path, _, name = symbol.partition("::")
        was = parsed.get((path, "then"), (None, {}))[1].get(name)
        now = parsed.get((path, "now"), (None, {}))[1].get(name)
        if was is None:
            stale.append(f"{symbol} was not there at the confirmed revision")
        elif now is None:
            same = sorted(f"{p}::{n}" for (p, when), (_, found) in parsed.items() if when == "now"
                          for n, source in found.items() if without_name(source, n) == without_name(was, name)
                          and n not in parsed.get((p, "then"), (None, {}))[1])
            stale.append(f"{symbol} is gone" + (f"; {' and '.join(same)} has the same steps, so it was renamed or moved"
                                                if same else ""))
        elif was != now:
            stale.append(f"{symbol} changed, so its steps may no longer be the ones that were checked: "
                         f"{changed_lines(was.encode(), now.encode())}")
    if prop["touches"]:
        names = set(prop["touches"])
        using = {when: {(f"{path}::{owner}", name) for (path, w), (tree, _) in parsed.items() if w == when
                        for owner, name in users(tree, names)} for when in ("then", "now")}
        for owner, name in sorted(using["now"] - using["then"]):
            stale.append(f"{owner} now uses {name}, which it did not at the confirmed revision")
        for owner, name in sorted(using["then"] - using["now"]):
            stale.append(f"{owner} no longer uses {name}")
        for name in sorted(names - {name for _, name in using["then"]}):
            unknown.append(f"nothing in scope used {name} at that revision: check the names")
    for path in differing:
        if path not in explained:
            unknown.append(f"{path} changed in scope" if path in present else f"{path} was removed from the scope")
    return stale, unknown + closed


def assess(data, where, root, folder):
    """Every property of a map with its state and reasons, and the SHA-256 of every file that was read."""
    checkout = Checkout(root)
    found = []
    for prop in read_map(data, where):
        stale, unknown = compare(prop, checkout, folder)
        found.append({"id": prop["id"], "says": prop["says"], "state": state(bool(stale), bool(unknown)),
                      "stale": stale, "unknown": unknown, "revision": prop["revision"], "outcome": prop["outcome"],
                      "check": prop["check"], "symbols": prop["symbols"], "inputs": prop["inputs"]})
    return found, dict(sorted(checkout.read.items()))


def lines(found):
    out = []
    for prop in found:
        out.append(f"{prop['state'].upper()} {prop['id']}: {prop['says']} "
                   f"({prop['outcome']} at {prop['revision'][:12]})")
        out.extend(f"  - {reason}" for reason in [*prop["stale"], *prop["unknown"]])
        if prop["state"] != "current":
            out.append(f"  To confirm it again, bring the model in line with the code, then run: {prop['check']}")
    return out


def main(argv):
    parser = argparse.ArgumentParser(prog="assurance.py", description=__doc__.split("\n")[0], allow_abbrev=False)
    parser.add_argument("map")
    parser.add_argument("--repository", required=True)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    try:
        try:
            data = Path(args.map).read_bytes()
        except OSError as exc:
            raise BadInput(f"cannot read {args.map}: {exc.strerror}") from None
        found, _ = assess(data, args.map, args.repository, Path(args.map).parent)
    except BadInput as exc:
        print(f"assurance.py: {exc}", file=sys.stderr)
        return 2
    print(json.dumps({"properties": found}, indent=2, ensure_ascii=False) if args.json else "\n".join(lines(found)))
    states = {p["state"] for p in found}
    return 1 if "stale" in states else 3 if "unknown" in states else 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):   # the same bytes on every computer
        stream.reconfigure(encoding="utf-8", errors=stream.errors)
    sys.exit(main(sys.argv[1:]))
