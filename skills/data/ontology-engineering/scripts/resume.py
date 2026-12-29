#!/usr/bin/env python3
"""Resume an ontology project from its portable record, without the original conversation or a memory store.

    uv run --no-project --python=">=3.11" python resume.py PROJECT.toml [--report REPORT.json] [--summary SUMMARY.json] [--memory SUMMARY.json]

The record (contract ontology-project/1, templates/project.toml) links to the project's authoritative files
by relative path and sha256, and records its decisions, approvals, checks and next action. resume.py hashes
every file again, then reports the approved baseline, the next action and whether it is ready, the open
decisions, the unresolved approvals, every result a changed or missing file or a changed check run has made stale,
and every accepted decision whose evidence has changed. It prints each check's run digest, which a check that
runs after it records in its after table. Of the steps of the skills it prints each one that is open, skipped, not listed,
or done with a proof that does not hold now; the report holds all of them. It changes no file it reads and uses no network, clock or memory
store, so the same record and files give the same report on any host.

--summary writes what a memory store may keep about this resume. --memory compares such a summary with the
records and lists where it disagrees; the records always win, and memory changes no result.

A [[step]] table is read since 28 December 2026. An earlier copy of this file, such as one in a project's check script,
refuses it as an unknown key (exit 2): copy resume.py, project_state.py and portable.py again before you add one.

Each artifact path is hashed. The other text the record holds (a decision's or approval's recorded_in, a
check's report, a memory locator) is a locator for people: resume.py never opens it. To have a decision
record checked, list it as an evidence artifact and name it in the decision's evidence.

Exit 0: every file matches the record and every recorded result is current (the next action may still
        wait on a check that failed, a pending approval or an open decision, and steps may be open or skipped).
Exit 1: a file's digest differs from the record's or the file is missing; a check is stale (an input no
        longer has the digest it ran on, or a check it ran after has another run digest now); an approval is
        stale (its file no longer has the approved digest); or an accepted decision's evidence no longer
        has the digest it was made on. The report names each.
Exit 2: the record, the memory summary, an argument or an output path is not valid, or an output could not
        be written; no output is written. If an output cannot be put back after a failed write, the error
        names it and the file that keeps its earlier content.

resume.py walks each artifact path one name at a time, through open folder handles, asking the operating
system at each step. Each name must match the name on disk byte for byte; otherwise the file reads as
missing, on every host. A link anywhere on an artifact path is refused: list the file by its own path.
The record's folder is opened first, and the record and every artifact are read through it. Each output is
written through the folder opened when its path was checked, and installed with a hard link, which never
replaces a file.

resume.py expects the project and output folders to hold still while it runs, as any tool that reads files
and writes a report does. It guards against mistakes in the record and the arguments, not against another
process renaming files during the run: a process that can rename the project's files can delete them.
The console report is UTF-8 whatever the console's encoding, so its bytes too are the same on any host.
"""
import argparse
import contextlib
import hashlib
import json
import os
from pathlib import PurePosixPath
import re
import secrets
import stat
import sys
import tomllib
import unicodedata

sys.dont_write_bytecode = True   # importing them must write no __pycache__ beside the scripts
from portable import Folder, READ_FLAGS, WINDOWS  # noqa: E402
from project_state import (CHECK_RESULTS, NEXT_STATUSES, ROLES, SKILL_STEPS, STEP_STATUSES, SUMMARY_FIELDS,  # noqa: E402
                           SUMMARY_VERSION, assess, reconcile, summary, topological)

RECORD_VERSION = "ontology-project/1"
REPORT_VERSION = "ontology-project-resume/1"
SHA256 = re.compile(r"[0-9a-f]{64}")
IDENT = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}")   # a TOML bare key, so it needs no quotes in a table
OWN_OUTPUT_LIMIT = 1 << 20   # a copy re-serialized without its marker first is parsed only up to this size
OWN_MARKER = re.compile(rb'\A(?:\xef\xbb\xbf)?\s*\{\s*"(?:summary|report)"\s*:\s*"ontology-project-(?:summary|resume)/1"')
MAX_DEPTH = 16   # a summary nests two levels deep


LINE_BREAKS = {"\x85", "\u2028", "\u2029"}


class Invalid(Exception):
    """An input error: the record, the memory summary or an argument cannot be used."""


def shown(value):
    """value as an error message may show it: text cut short and escaped, anything else by its type alone, since
    a huge integer or a deeply nested table cannot be printed safely."""
    if isinstance(value, str):
        return repr(value[:60] + ("..." if len(value) > 60 else ""))
    return f"a {type(value).__name__}"


def label(value, index):
    """How a table is named in messages: its id when the id is valid, else its position."""
    return value if isinstance(value, str) and IDENT.fullmatch(value) else f"#{index}"


def quoted(value):
    """value as JSON on one line. Unlike repr, which escapes by the running Python's Unicode tables, JSON
    escapes the same characters on every version."""
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


def one_line(value):
    return not any(unicodedata.category(ch) == "Cc" or ch in LINE_BREAKS for ch in value)


def text(table, key, where, required=True):
    """Non-empty text on one line: a line break or control character could forge a line of the report."""
    value = table.get(key)
    if value is None and not required:
        return None
    if not isinstance(value, str) or not value.strip():
        raise Invalid(f"{where}: {key} must be non-empty text")
    if not one_line(value):
        raise Invalid(f"{where}: {key} must be one line, with no control characters")
    return value


def ident(value, where):
    if not isinstance(value, str) or not IDENT.fullmatch(value):
        raise Invalid(f"{where}: id must be letters, digits, '_' or '-', starting with a letter or digit")
    return value


def digest(table, key, where, required=True):
    value = table.get(key)
    if value is None and not required:
        return None
    if not isinstance(value, str) or not SHA256.fullmatch(value):
        raise Invalid(f"{where}: {key} must be a lowercase sha256 of 64 hex digits")
    return value


def id_list(table, key, where, required=False):
    value = table.get(key, None if required else [])
    if not isinstance(value, list) or not all(isinstance(v, str) and IDENT.fullmatch(v) for v in value):
        raise Invalid(f"{where}: {key} must be a list of ids")
    if len(set(value)) != len(value):
        raise Invalid(f"{where}: {key} names an id twice")
    return value


def digest_table(table, key, where, refs, required=False):
    """A table of id = sha256, each id checked by refs(id, where); empty when absent and not required."""
    value = table.get(key)
    if value is None and not required:
        return {}
    if not isinstance(value, dict) or (required and not value):
        raise Invalid(f"{where}: {key} must be a table of id = sha256")
    for name in value:
        refs(name, where)
        digest(value, name, f"{where}, {key} {name}")
    return dict(value)


def tables(data, key, required=False):
    value = data.get(key, None if required else [])
    if not isinstance(value, list) or not all(isinstance(t, dict) for t in value) or (required and not value):
        raise Invalid(f"the record needs a list of [[{key}]] tables" if required
                      else f"[[{key}]] must be a list of tables")
    return value


def only(table, allowed, where):
    unknown = sorted(set(table) - set(allowed))
    if unknown:
        raise Invalid(f"{where}: unknown key {shown(unknown[0])}")


def safe_path(value, where):
    """A relative POSIX path inside the project folder, written plainly: no root, drive, backslash, '..', '.',
    empty part or trailing '/', so the path names one file in one spelling."""
    if not isinstance(value, str) or not value or "\\" in value or not one_line(value):
        raise Invalid(f"{where}: path must be a relative path with '/' separators")
    path = PurePosixPath(value)
    if not path.parts or path.is_absolute() or ":" in path.parts[0] or ".." in path.parts:
        raise Invalid(f"{where}: path must be a relative path inside the project folder, got {shown(value)}")
    if str(path) != value:
        raise Invalid(f"{where}: write the path as {shown(str(path))}, a relative path in its plain form")
    if any(len(part.encode("utf-8")) > 255 for part in path.parts):
        raise Invalid(f"{where}: a name in the path is longer than 255 bytes, which common filesystems refuse")
    return value


def read_record(path, folder_fd=None):
    """The record's bytes, checked contents and (device, inode). With folder_fd, path is the record's name in
    that open folder, so the record and its artifacts are read from one folder."""
    raw, record_file = read_input(path, "record", folder_fd)
    try:
        data = tomllib.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, tomllib.TOMLDecodeError, RecursionError, ValueError) as exc:
        raise Invalid(f"cannot read record {path}: {exc}") from None
    only(data, ("project", "name", "artifact", "decision", "approval", "check", "step", "next"), "the record")
    if data.get("project") != RECORD_VERSION:
        raise Invalid(f"the record's project must be {RECORD_VERSION!r}, got {shown(data.get('project'))}")
    text(data, "name", "the record", required=False)
    seen = {}

    def claim(identifier, kind, where):
        ident(identifier, where)
        if identifier in seen:
            raise Invalid(f"{where}: id {identifier} is used twice")
        seen[identifier] = kind

    artifacts = []
    for i, a in enumerate(tables(data, "artifact", required=True), 1):
        where = f"artifact {label(a.get('id'), i)}"
        only(a, ("id", "role", "path", "sha256", "locator", "note"), where)
        claim(a.get("id"), "artifact", where)
        if a.get("role") not in ROLES:
            raise Invalid(f"{where}: role must be one of {', '.join(ROLES)}")
        text(a, "note", where, required=False)
        if a["role"] == "memory":   # a pointer to the memory store, which the record never relies on
            if "path" in a or "sha256" in a:
                raise Invalid(f"{where}: a memory artifact is a locator only, with no path or sha256")
            artifacts.append({"id": a["id"], "role": "memory", "locator": text(a, "locator", where)})
            continue
        if "locator" in a:
            raise Invalid(f"{where}: only a memory artifact has a locator")
        rel = safe_path(a.get("path"), where)   # hash_files refuses a second artifact that is the same file
        same = next((b["id"] for b in artifacts if b.get("path") == rel), None)
        if same:
            raise Invalid(f"{where}: {rel} is already artifact {same}; a file holds one role")
        artifacts.append({"id": a["id"], "role": a["role"], "path": rel, "sha256": digest(a, "sha256", where)})
    role = {a["id"]: a["role"] for a in artifacts}

    def artifact_ref(identifier, where, allowed=("evidence", "definitions", "instances")):
        if identifier not in role:
            raise Invalid(f"{where}: unknown artifact {shown(identifier)}")
        if role[identifier] == "memory":
            raise Invalid(f"{where}: {identifier} is memory, which cannot stand as evidence, input or definition")
        if role[identifier] not in allowed:   # only an approval narrows the roles, to definitions
            raise Invalid(f"{where}: an approval approves only definitions, and {identifier} is "
                          f"{role[identifier]}")

    decisions = []
    for i, d in enumerate(tables(data, "decision"), 1):
        where = f"decision {label(d.get('id'), i)}"
        only(d, ("id", "status", "question", "answer", "recorded_in", "waiting_on", "evidence"), where)
        claim(d.get("id"), "decision", where)
        row = {"id": d["id"], "status": d.get("status"), "question": text(d, "question", where),
               "evidence": digest_table(d, "evidence", where, artifact_ref)}
        if row["status"] == "accepted":
            if "waiting_on" in d:
                raise Invalid(f"{where}: an accepted decision is waiting on no one")
            text(d, "answer", where)
            text(d, "recorded_in", where)
        elif row["status"] == "open":
            if "answer" in d or "recorded_in" in d:
                raise Invalid(f"{where}: an open decision has no answer or recorded_in yet")
            row["waiting_on"] = text(d, "waiting_on", where)
        else:
            raise Invalid(f"{where}: status must be accepted or open")
        decisions.append(row)

    approvals, granted_for = [], {}
    for i, a in enumerate(tables(data, "approval"), 1):
        where = f"approval {label(a.get('id'), i)}"
        only(a, ("id", "subject", "use", "status", "sha256", "who", "recorded_in"), where)
        claim(a.get("id"), "approval", where)
        if not isinstance(a.get("subject"), str):
            raise Invalid(f"{where}: subject must be an artifact id")
        artifact_ref(a["subject"], where, ("definitions",))
        row = {"id": a["id"], "subject": a["subject"], "use": text(a, "use", where), "status": a.get("status")}
        if row["status"] == "granted":
            row["sha256"] = digest(a, "sha256", where)
            text(a, "who", where)
            text(a, "recorded_in", where)
            key = (row["subject"], row["use"])
            if key in granted_for:
                raise Invalid(f"{where}: {row['subject']} is granted twice for {quoted(row['use'])} "
                              f"(also {granted_for[key]}); record one current approval per use")
            granted_for[key] = row["id"]
        elif row["status"] == "pending":
            if "who" in a or "recorded_in" in a:
                raise Invalid(f"{where}: a pending approval has no who or recorded_in yet")
            digest(a, "sha256", where, required=False)
        else:
            raise Invalid(f"{where}: status must be granted or pending")
        approvals.append(row)

    checks = []
    for i, c in enumerate(tables(data, "check"), 1):
        where = f"check {label(c.get('id'), i)}"
        only(c, ("id", "inputs", "after", "result", "report", "description"), where)
        claim(c.get("id"), "check", where)
        inputs = digest_table(c, "inputs", where, artifact_ref, required=True)
        after = digest_table(c, "after", where, ident)   # each name is checked against the checks below
        if c.get("result") not in CHECK_RESULTS:
            raise Invalid(f"{where}: result must be one of {', '.join(CHECK_RESULTS)}")
        text(c, "report", where, required=False)
        text(c, "description", where, required=False)
        checks.append({"id": c["id"], "inputs": inputs, "after": after, "result": c["result"]})
    for c in checks:
        for up in c["after"]:
            if seen.get(up) != "check":
                raise Invalid(f"check {c['id']}: after names unknown check {up}")
    try:
        topological({c["id"]: list(c["after"]) for c in checks})
    except ValueError as exc:
        raise Invalid(str(exc)) from None

    steps, first = [], {}
    for i, s in enumerate(tables(data, "step"), 1):
        where = f"step table #{i}"
        only(s, ("skill", "number", "status", "reason", "proof"), where)
        if not isinstance(s.get("skill"), str) or s["skill"] not in SKILL_STEPS:
            raise Invalid(f"{where}: skill must be one of {', '.join(SKILL_STEPS)}")
        low, high = SKILL_STEPS[s["skill"]]
        number = s.get("number")
        if type(number) is not int or not low <= number <= high:
            raise Invalid(f"{where}: number must be a step of {s['skill']}, {low} to {high}")
        if first.setdefault((s["skill"], number), i) != i:
            raise Invalid(f"{where}: step {number} of {s['skill']} is recorded twice")
        if s.get("status") not in STEP_STATUSES:
            raise Invalid(f"{where}: status must be one of {', '.join(STEP_STATUSES)}")
        reason = text(s, "reason", where, required=s["status"] in ("skipped", "not-applicable"))
        proof = id_list(s, "proof", where)
        for ref in proof:
            if seen.get(ref) == "artifact":
                artifact_ref(ref, where)
            elif ref not in seen:
                raise Invalid(f"{where}: proof names unknown {ref}")
        if s["status"] == "done" and not proof:
            raise Invalid(f"{where}: a done step needs a proof: the id of a file, check, approval or decision")
        if s["status"] != "done" and proof:
            raise Invalid(f"{where}: only a done step has a proof")
        steps.append({"skill": s["skill"], "number": number, "status": s["status"], "reason": reason, "proof": proof})

    nxt = data.get("next")
    if not isinstance(nxt, dict):
        raise Invalid("the record needs a [next] table with action and needs")
    only(nxt, ("action", "needs"), "[next]")
    needs = id_list(nxt, "needs", "[next]", required=True)
    for need in needs:
        if seen.get(need) not in ("check", "approval", "decision"):
            raise Invalid(f"[next]: needs names {need}, which is {'an artifact' if need in role else 'unknown'};"
                          " it needs checks, approvals or decisions")
    record = {"artifacts": artifacts, "decisions": decisions, "approvals": approvals, "checks": checks, "steps": steps,
              "next": {"action": text(nxt, "action", "[next]"), "needs": needs}}
    return raw, record, record_file


def identity(info):
    return info.st_dev, info.st_ino


def open_regular(path, folder=None):
    """The open binary file at path (a name in the open Folder, if given) and its (device, inode), or
    (None, None) when path is not a regular file. The file is opened without blocking, so a named pipe is
    refused rather than waited on. Raises OSError as os.open does."""
    fd = folder.follow(path) if folder else os.open(path, READ_FLAGS)
    try:
        info = os.fstat(fd)
    except OSError:
        os.close(fd)
        raise
    if not stat.S_ISREG(info.st_mode):
        os.close(fd)
        return None, None
    return os.fdopen(fd, "rb"), identity(info)


def read_input(path, where, folder=None):
    """The bytes of an input file and its (device, inode); anything but a readable regular file is an error."""
    try:
        f, found = open_regular(path, folder)
        if f is None:
            raise Invalid(f"{where} {path} is not a regular file")
        with f:
            return f.read(), found
    except OSError as exc:
        raise Invalid(f"cannot read {where} {path}: {exc}") from None


def own_output(f):
    """Whether the open file is a report or summary resume.py wrote. resume.py writes its contract as the first
    key, so its own output is recognized from the start of the file at any size. A copy re-serialized with
    the contract elsewhere is recognized by parsing it, up to OWN_OUTPUT_LIMIT."""
    f.seek(0)
    if OWN_MARKER.match(f.read(4096)):
        return True
    if os.fstat(f.fileno()).st_size > OWN_OUTPUT_LIMIT:
        return False
    f.seek(0)
    try:
        data = json.loads(f.read().decode("utf-8-sig"))   # a byte order mark does not hide a copy
    except (UnicodeError, ValueError, RecursionError):
        return False
    return isinstance(data, dict) and (data.get("summary") == SUMMARY_VERSION
                                       or data.get("report") == REPORT_VERSION)


def walk(root, rel, where):
    """Open the artifact at rel, below the open Folder root, one name at a time, and return (f, file_id,
    place): f is the open file, or None when it is missing; file_id its (device, inode); place the (device,
    inode) of its folder and its name, or None when a folder on the way is missing.

    The operating system answers every question: each step opens the next folder or file relative to the one
    before, without following links, so nothing swapped in during the walk is followed. Each name must also
    appear byte for byte in its folder's listing, so a name that matches only in another case or Unicode form
    is missing on every host. A link anywhere on the path, a folder that cannot be searched or read, or a last
    name that is not a regular file, is an input error."""
    # Each name as the operating system spells the record's UTF-8 bytes, whatever the locale's encoding.
    names = [os.fsdecode(name.encode("utf-8")) for name in rel.split("/")]
    here, held = root, []
    try:
        for i, name in enumerate(names):
            last = i == len(names) - 1
            try:
                listed = name in here.names()
                folder = identity(here.info())
            except OSError as exc:
                raise Invalid(f"{where}: cannot read the folder holding {'/'.join(names[:i + 1])}: {exc}") from None
            if not listed:
                return None, None, (folder, name) if last else None
            try:
                info = here.info(name)
                if stat.S_ISLNK(info.st_mode):
                    raise Invalid(f"{where}: {rel} goes through a link at {'/'.join(names[:i + 1])}; list the "
                                  "file by its own path")
                if not last:
                    if not stat.S_ISDIR(info.st_mode):
                        return None, None, None   # a file where a folder should be: nothing is there
                    here = Folder(name, inside=here)
                    held.append(here)
                    if len(held) > 1 and not WINDOWS:   # there the folders above stay open too: see portable.py
                        held[-2].close()
                    continue
                if not stat.S_ISREG(info.st_mode):
                    raise Invalid(f"{where}: {rel} is not a file")
                file_fd = here.open(name, os.O_RDONLY)
            except FileNotFoundError:
                return None, None, (folder, name) if last else None
            except OSError as exc:
                raise Invalid(f"{where}: cannot read {rel}: {exc}") from None
            info = os.fstat(file_fd)
            if not stat.S_ISREG(info.st_mode):
                os.close(file_fd)
                raise Invalid(f"{where}: {rel} is not a file")
            return os.fdopen(file_fd, "rb"), identity(info), (folder, name)
    finally:
        for folder in reversed(held):
            folder.close()


def hash_files(root, artifacts):
    """Each file artifact's sha256 now, or None when it is missing; the (device, inode) of each file found,
    mapped to its artifact id; and the place (folder identity, name) of each artifact, found or missing.
    root is the record's folder, open. Two artifacts that are one file (a hard link), a report or summary
    resume.py wrote listed as an artifact, or a file that cannot be read, is an input error."""
    current, owner, places = {}, {}, {}
    for a in artifacts:
        if a["role"] == "memory":
            continue
        where = f"artifact {a['id']}"
        f, file_id, place = walk(root, a["path"], where)
        if place is not None:
            places[place] = a["id"]
        if f is None:
            current[a["id"]] = None
            continue
        with f:
            try:
                current[a["id"]] = hashlib.file_digest(f, "sha256").hexdigest()
                if own_output(f):
                    raise Invalid(f"{where}: {a['path']} is a report or memory summary resume.py wrote; "
                                  "memory and reports cannot stand as evidence, definitions or instances")
            except OSError as exc:
                raise Invalid(f"{where}: cannot read {a['path']}: {exc}") from None
        if file_id in owner:
            raise Invalid(f"{where}: {a['path']} is the same file as artifact {owner[file_id]}; "
                          "a file holds one role")
        owner[file_id] = a["id"]
    return current, owner, places


def place_of(path, where):
    """The (device, inode) of path's folder and path's last name, as the operating system resolves it."""
    head, tail = os.path.split(path)
    try:
        return identity(os.stat(head or ".")), tail
    except OSError as exc:
        raise Invalid(f"cannot read the folder of {where} {path}: {exc}") from None


def nesting_depth(body, limit=MAX_DEPTH):
    """How deeply JSON text nests, counting brackets outside strings; stops counting past the limit."""
    depth = deepest = 0
    in_string = escaped = False
    for ch in body:
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
        elif ch == '"':
            in_string = True
        elif ch in "[{":
            depth += 1
            deepest = max(deepest, depth)
            if deepest > limit:
                return deepest
        elif ch in "]}":
            depth -= 1
    return deepest


def read_memory(path):
    """A memory summary that resume.py wrote with --summary, checked field by field, and its (device, inode)."""
    where = f"memory summary {path}"

    def unique(pairs):
        keys = [k for k, _ in pairs]
        if len(set(keys)) != len(keys):
            raise Invalid(f"{where}: a key appears twice")
        return dict(pairs)

    def constant(name):
        raise Invalid(f"{where}: {name} is not a JSON value")

    raw, memory_file = read_input(path, "memory summary")
    try:
        body = raw.decode("utf-8")
        if nesting_depth(body) > MAX_DEPTH:
            raise Invalid(f"{where}: it nests deeper than {MAX_DEPTH} levels")
        data = json.loads(body, object_pairs_hook=unique, parse_constant=constant)
        json.dumps(data, ensure_ascii=False).encode("utf-8")   # a \ud800 escape decodes to text UTF-8 cannot hold
    except (UnicodeError, ValueError, RecursionError) as exc:
        raise Invalid(f"cannot read {where}: {exc}") from None
    if not isinstance(data, dict) or set(data) != set(SUMMARY_FIELDS):
        raise Invalid(f"{where}: it must hold exactly {', '.join(SUMMARY_FIELDS)}")
    if data["summary"] != SUMMARY_VERSION:
        raise Invalid(f"{where}: summary must be {SUMMARY_VERSION!r}")
    for key in ("record_sha256", "baseline_sha256"):
        digest(data, key, where)
    text(data, "next_action", where)
    if data["next_status"] not in NEXT_STATUSES:
        raise Invalid(f"{where}: next_status must be one of {', '.join(NEXT_STATUSES)}")
    for key in SUMMARY_FIELDS[5:]:
        id_list(data, key, where, required=True)
    return data, memory_file


class Output:
    """An output destination, fixed when it is checked: the open folder it goes in and the name in it. It is
    written through that folder, so a link changed after the check cannot move the write elsewhere."""

    def __init__(self, target, files, places):
        if not target:
            raise Invalid("an output path must not be empty")
        head, self.name = os.path.split(target)   # as given: no normalization, so '..' keeps its meaning
        if self.name in ("", ".", ".."):
            raise Invalid(f"{target} does not end in a file name")
        self.shown = target
        try:
            self.folder = Folder(head or ".")
        except OSError as exc:
            raise Invalid(f"cannot use {target}: {exc}") from None
        try:
            self.place = identity(self.folder.info()), self.name
            self.existing = self.lookup()
            if self.existing is False:
                raise Invalid(f"{target} is a link or not a regular file; give a new path")
            if self.existing in files or self.place in places:
                raise Invalid(f"{target} would overwrite an input; give a new path")
        except BaseException:
            self.close()
            raise

    def lookup(self):
        """The (device, inode) of the file at this name now, None when nothing is there, or False when what is
        there is not a regular file."""
        try:
            info = self.folder.info(self.name)
        except FileNotFoundError:
            return None
        except OSError as exc:
            raise Invalid(f"cannot use {self.shown}: {exc}") from None
        return identity(info) if stat.S_ISREG(info.st_mode) else False

    def close(self):
        with contextlib.suppress(OSError):
            self.folder.close()


def as_json(value):
    """value as JSON with sorted keys, except that its contract key comes first, so own_output() can recognize
    the file from its start."""
    marker = next(k for k in ("report", "summary") if k in value)
    rest = json.dumps({k: v for k, v in value.items() if k != marker}, indent=2, sort_keys=True)
    return "{\n  " + json.dumps(marker) + ": " + json.dumps(value[marker]) + ",\n" + rest[2:]


def kind_at(out, name):
    """The (device, inode) of the regular file at name in out's folder, None if nothing is there, or False if
    what is there is not a regular file."""
    try:
        info = out.folder.info(name)
    except FileNotFoundError:
        return None
    return identity(info) if stat.S_ISREG(info.st_mode) else False


def put_back(out, kept):
    """Return the file kept aside to out's name, without replacing anything that has appeared there since.
    True when it is back."""
    try:
        out.folder.link(kept, out.name)
        out.folder.unlink(kept)
        return True
    except OSError:
        return False


def undo(current, done):
    """Put every output back as it was after a stopped write, and say what could not be: an output this run
    installed that is still in place, or earlier content kept under another name."""
    problems = []

    def keep(out, kept):
        if not put_back(out, kept):
            place = os.path.join(os.path.dirname(out.shown), kept).replace(os.sep, "/")
            problems.append(f"the earlier content of {out.shown} is kept in {place}")

    if current is not None:
        keep(*current)
    for out, kept, made in reversed(done):
        try:
            if kind_at(out, out.name) == made:   # remove only the output this run installed
                out.folder.unlink(out.name)
        except OSError as exc:
            problems.append(f"the new {out.shown} is still in place ({exc})")
        if kept:
            keep(out, kept)
    return "no output was written" if not problems else "could not undo every output: " + "; ".join(problems)


def write_outputs(outputs, files):
    """Write each (Output, value) as JSON, all or none, never replacing a file.

    Each value goes to a new temporary file in its folder first. Then, output by output: whatever is at the
    name is moved aside to a kept file and checked; if it is an input, an output already written or not a
    regular file, it is put back and the write stops. The output is then installed with a hard link, which
    fails rather than replace anything at the name. If the write stops or fails, undo() puts every output
    back as it was; whatever it cannot put back, the error names, and no earlier content is deleted."""
    temps, done = [], []
    current = None   # (out, kept) of the output being installed, while its earlier content is aside
    try:
        try:
            for out, value in outputs:
                temp = f".resume-{secrets.token_hex(8)}.json"
                fd = out.folder.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
                temps.append((out, temp, identity(os.fstat(fd))))
                with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
                    stream.write(as_json(value) + "\n")
            for out, temp, made in temps:
                kept = None
                if kind_at(out, out.name) is not None:
                    kept = temp + ".old"
                    out.folder.rename(out.name, kept)
                    current = (out, kept)
                    moved = kind_at(out, kept)
                    if moved is False or moved in files or moved in {m for _, _, m in done}:
                        raise Invalid(f"{out.shown} is an input, another output or not a regular file; "
                                      "no output was written")
                out.folder.link(temp, out.name)
                current = None
                done.append((out, kept, made))
        except (OSError, Invalid) as exc:
            outcome = undo(current, done)
            if isinstance(exc, Invalid):
                raise Invalid(f"{exc}".replace("no output was written", outcome)) from None
            raise Invalid(f"cannot write {out.shown}: {exc}; {outcome}") from None
        for out, kept, _ in done:   # every output is in place: the earlier contents are replaced
            if kept:
                with contextlib.suppress(OSError):
                    out.folder.unlink(kept)
    finally:
        for out, temp, made in temps:   # the temporary names; each output keeps its own name
            with contextlib.suppress(OSError):
                if kind_at(out, temp) == made:
                    out.folder.unlink(temp)
        for out, _ in outputs:
            out.close()


def step_lines(found):
    """The steps of the skills that somebody has to look at, one line of counts for each skill, and the skills without a
    recorded step: the record does not say which skills the project uses, so a person has to compare."""
    for skill, unlisted in found["steps_not_listed"].items():
        rows = [s for s in found["steps"] if s["skill"] == skill]
        for s in rows:
            if s["state"] == "in doubt":
                yield f"STEP {skill} {s['number']} done, PROOF IN DOUBT: {'; '.join(s['reasons'])}"
            elif s["state"] in ("open", "skipped"):
                yield f"STEP {skill} {s['number']} {s['state']}" + (f": {s['reason']}" if s["reason"] else "")
        if unlisted:
            yield f"STEP {skill} {', '.join(map(str, unlisted))} NOT LISTED"
        counts = [(state, sum(s["state"] == state for s in rows)) for state in ("done", "in doubt", "open", "skipped", "not-applicable")]
        yield f"STEPS {skill}: " + ", ".join(f"{n} {state}" for state, n in [*counts, ("not listed", len(unlisted))] if n)
    absent = [skill for skill in SKILL_STEPS if skill not in found["steps_not_listed"]]
    if absent:
        yield f"STEPS none recorded for {', '.join(absent)}: right only for a skill that this project does not use"


def lines(record_sha256, found, memory):
    b = found["baseline"]
    yield f"RECORD sha256 {record_sha256}"
    yield (f"BASELINE {b['sha256']} ({len(b['approved'])} approved)"
           + ("" if b["intact"] else " NOT INTACT: an approved file changed"))
    for a in found["artifacts"]:
        if a["role"] == "memory":
            yield f"ARTIFACT {a['id']} memory {a['locator']} (a pointer; not relied on)"
        else:
            state = {"unchanged": "unchanged", "missing": "MISSING"}.get(a["state"], f"CHANGED to {a['current']}")
            yield f"ARTIFACT {a['id']} {a['role']} {a['path']} {state}"
    for c in found["checks"]:
        yield f"CHECK {c['id']} {c['result']} " + (
            "current" if c["state"] == "current" else "STALE: " + "; ".join(c["reasons"])) + f" [run {c['run']}]"
    for a in found["approvals"]:
        yield f"APPROVAL {a['id']} {a['subject']} for {quoted(a['use'])} {a['state']}" + (
            f": {a['reason']}" if "reason" in a else "")
    for d in found["decisions"]:
        if d["status"] == "open":
            yield f"DECISION {d['id']} open, waiting on {d['waiting_on']}: {d['question']}"
        else:
            yield f"DECISION {d['id']} accepted" + (
                f"; REVIEW: its evidence changed since: {', '.join(d['evidence_changed'])}"
                if d["evidence_changed"] else "")
    yield from step_lines(found)
    n = found["next"]
    yield f"NEXT {n['status']}: {n['action']}" + (f" ({'; '.join(n['reasons'])})" if n["reasons"] else "")
    if memory is not None:
        if not memory["differences"]:
            yield "MEMORY agrees with the records"
        for d in memory["differences"]:
            yield (f"MEMORY STALE {d['field']}: memory says {quoted(d['memory'])}, "
                   f"the records give {quoted(d['records'])}")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("record", help="the project record, ontology-project/1")
    parser.add_argument("--report", help="write the resume report here as JSON")
    parser.add_argument("--summary", help="write a summary a memory store may keep")
    parser.add_argument("--memory", help="a summary from a memory store, to check against the records")
    for stream, errors in ((sys.stdout, "surrogateescape"), (sys.stderr, "backslashreplace")):   # the same bytes on every host
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors=errors)
    args = parser.parse_args(argv)
    try:
        if args.memory == "":
            raise Invalid("--memory must name a file")
        try:   # the record's folder, opened first: the record and every artifact are read through it
            folder = Folder(os.path.dirname(args.record) or ".")
        except OSError as exc:
            raise Invalid(f"cannot read the record's folder: {exc}") from None
        try:
            raw, record, record_file = read_record(os.path.basename(args.record), folder)
            current, files, places = hash_files(folder, record["artifacts"])
            root = identity(folder.info())
        finally:
            folder.close()
        if record_file in files:
            raise Invalid(f"artifact {files[record_file]} is the record itself")
        files[record_file] = "the record"
        places[(root, os.path.basename(args.record))] = "the record"
        memory = None
        if args.memory is not None:
            memory, memory_file = read_memory(args.memory)
            if memory_file in files:
                raise Invalid(f"the memory summary is {files[memory_file]}; memory cannot stand as another role")
            files[memory_file] = "the memory summary"
            places[place_of(args.memory, "the memory summary")] = "the memory summary"
        targets = {}
        try:
            for name, path in (("report", args.report), ("summary", args.summary)):
                if path is not None:
                    targets[name] = Output(path, files, places)
            if len(targets) == 2:
                first, second = targets.values()
                if first.place == second.place or (first.existing and first.existing == second.existing):
                    raise Invalid("--report and --summary name the same file; give two distinct paths")
        except Invalid:
            for out in targets.values():
                out.close()
            raise
        record_sha256 = hashlib.sha256(raw).hexdigest()
        found = assess(record, current)
        fresh = summary(record_sha256, found)
        reconciled = reconcile(memory, fresh) if memory else None
        code = 1 if found["changed_files"] or found["stale_results"] or found["decisions_to_review"] else 0
        values = {"report": {"report": REPORT_VERSION, "exit": code, "record_sha256": record_sha256, **found,
                             "memory": reconciled},
                  "summary": fresh}
        write_outputs([(out, values[name]) for name, out in targets.items()], files)
    except Invalid as exc:
        print(f"ERROR {exc}", file=sys.stderr)
        return 2
    for line in lines(record_sha256, found, reconciled):
        print(line)
    return code


if __name__ == "__main__":
    sys.exit(main())
