#!/usr/bin/env python3
"""Resume an ontology project from its portable record, without the original conversation or a memory store.

    uv run --no-project python resume.py PROJECT.toml [--report REPORT.json] [--summary SUMMARY.json] [--memory SUMMARY.json]

The record (contract ontology-project/1, templates/project.toml) links to the project's authoritative files
by relative path and sha256, and records its decisions, approvals, checks and next action. resume.py hashes
every file again, then reports the approved baseline, the next action and whether it is ready, the open
decisions, the unresolved approvals, every result a changed or missing file or a changed check run has made stale,
and every accepted decision whose evidence has changed. It prints each check's run digest, which a check that
runs after it records in its after table. It changes no file it reads and uses no network, clock or memory
store, so the same record and files give the same report on any host.

--summary writes what a memory store may keep about this resume. --memory compares such a summary with the
records and lists where it disagrees; the records always win, and memory changes no result.

Each artifact path is hashed. The other text the record holds (a decision's or approval's recorded_in, a
check's report, a memory locator) is a locator for people: resume.py never opens it. To have a decision
record checked, list it as an evidence artifact and name it in the decision's evidence.

Exit 0: every file matches the record and every recorded result is current (the next action may still
        wait on a check that failed, a pending approval or an open decision).
Exit 1: a file's digest differs from the record's or the file is missing; a check is stale (an input no
        longer has the digest it ran on, or a check it ran after has another run digest now); an approval is
        stale (its file no longer has the approved digest); or an accepted decision's evidence no longer
        has the digest it was made on. The report names each.
Exit 2: the record, the memory summary, an argument or an output path is not valid, or an output could not
        be written; no output is written. If an output cannot be put back after a failed write, the error
        names it and the file that keeps its earlier content.

resume.py walks each artifact path one name at a time. Each name, and each name in a link it follows, must
match the name on disk byte for byte; otherwise the file reads as missing, on every host. A link must have a
relative target that stays inside the project folder; a link to an absolute path, or one that climbs above
the folder, is refused, since it names a different place on each host. The console report is UTF-8
whatever the console's encoding, so its bytes too are the same on any host.
"""
import argparse
import contextlib
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import sys
import tempfile
import tomllib
import unicodedata

sys.dont_write_bytecode = True   # importing project_state must write no __pycache__ beside the scripts
from project_state import (CHECK_RESULTS, NEXT_STATUSES, ROLES, SUMMARY_FIELDS, SUMMARY_VERSION,  # noqa: E402
                           assess, reconcile, summary, topological)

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


def read_record(path):
    """The record's bytes, checked contents and (device, inode)."""
    raw, record_file = read_input(path, "record")
    try:
        data = tomllib.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, tomllib.TOMLDecodeError, RecursionError, ValueError) as exc:
        raise Invalid(f"cannot read record {path}: {exc}") from None
    only(data, ("project", "name", "artifact", "decision", "approval", "check", "next"), "the record")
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
                raise Invalid(f"{where}: {row['subject']} is granted twice for {row['use']!r} "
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

    nxt = data.get("next")
    if not isinstance(nxt, dict):
        raise Invalid("the record needs a [next] table with action and needs")
    only(nxt, ("action", "needs"), "[next]")
    needs = id_list(nxt, "needs", "[next]", required=True)
    for need in needs:
        if seen.get(need) not in ("check", "approval", "decision"):
            raise Invalid(f"[next]: needs names {need}, which is {'an artifact' if need in role else 'unknown'};"
                          " it needs checks, approvals or decisions")
    record = {"artifacts": artifacts, "decisions": decisions, "approvals": approvals, "checks": checks,
              "next": {"action": text(nxt, "action", "[next]"), "needs": needs}}
    return raw, record, record_file


def identity(info):
    return info.st_dev, info.st_ino


def open_regular(path):
    """The open binary file at path and its (device, inode), or (None, None) when path is not a regular file.
    The file is opened without blocking, so a named pipe is refused rather than waited on. Raises OSError as
    os.open does."""
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0))
    try:
        info = os.fstat(fd)
    except OSError:
        os.close(fd)
        raise
    if not stat.S_ISREG(info.st_mode):
        os.close(fd)
        return None, None
    return os.fdopen(fd, "rb"), identity(info)


def read_input(path, where):
    """The bytes of an input file and its (device, inode); anything but a readable regular file is an error."""
    try:
        f, found = open_regular(path)
        if f is None:
            raise Invalid(f"{where} {path} is not a regular file")
        with f:
            return f.read(), found
    except OSError as exc:
        raise Invalid(f"cannot read {where} {path}: {exc}") from None


def name_keys(path):
    """Every spelling a folder that ignores case or Unicode normalization could treat as path: its absolute
    path and its path with links followed, each normalized and case-folded. Two paths that share a key may be
    one file, so an output that shares one with an input is refused even when neither file exists yet."""
    forms = {os.path.abspath(path)}
    try:
        forms.add(os.path.realpath(path))
    except (OSError, RuntimeError):
        pass
    return {key([form]) for form in forms}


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
        data = json.loads(f.read().decode("utf-8"))
    except (UnicodeError, ValueError, RecursionError):
        return False
    return isinstance(data, dict) and (data.get("summary") == SUMMARY_VERSION
                                       or data.get("report") == REPORT_VERSION)


MAX_LINKS = 40   # as POSIX systems allow, so a loop of links stops here


def key(parts):
    """A file's name for comparison: normalized and case-folded, so names that one folder treats as one file
    and another treats as two compare equal on every host."""
    return unicodedata.normalize("NFD", unicodedata.normalize("NFD", "/".join(parts)).casefold())


def locate(folder, rel, where):
    """Walk rel below folder one name at a time, as the record states it, and return (found, parts): found is
    True when a regular file is there, and parts its canonical path below folder, with every link expanded.

    Each name must appear byte for byte in its folder's listing, so a name that matches only in another case
    or Unicode form is missing on every host, before any link in it is followed. A link is expanded from its
    stored target, which must be relative and must not climb above the project folder: an absolute target or
    one that leaves the folder names a different place on each host. A missing name gives (False, the parts
    walked so far and the rest unwalked). A loop of links, an unreadable folder, or a final name that is not a
    regular file, is an input error."""
    pending, parts, links = list(PurePosixPath(rel).parts), [], 0
    while pending:
        name = pending.pop(0)
        if name in ("", "."):
            continue
        if name == "..":
            if not parts:
                raise Invalid(f"{where}: {rel} follows a link that climbs above the project folder")
            parts.pop()
            continue
        here = os.path.join(folder, *parts)
        try:
            listed = name in os.listdir(here)
            info = os.lstat(os.path.join(here, name)) if listed else None
        except (FileNotFoundError, NotADirectoryError):
            listed = False
        except OSError as exc:
            raise Invalid(f"{where}: cannot read {rel}: {exc}") from None
        if not listed:
            return False, parts + [name] + pending
        if stat.S_ISLNK(info.st_mode):
            links += 1
            if links > MAX_LINKS:
                raise Invalid(f"{where}: {rel} follows a loop of links")
            try:
                target = os.readlink(os.path.join(here, name))
            except OSError as exc:
                raise Invalid(f"{where}: cannot read {rel}: {exc}") from None
            if target.startswith("/"):
                raise Invalid(f"{where}: {rel} follows a link to an absolute path, which names another place on "
                              "each host; give the link a relative target inside the project folder")
            pending = target.split("/") + pending
            continue
        parts.append(name)
        if pending and not stat.S_ISDIR(info.st_mode):
            return False, parts + pending   # a file where a folder should be: nothing is there
    if not parts:
        raise Invalid(f"{where}: {rel} names the project folder, not a file")
    if not stat.S_ISREG(info.st_mode):
        raise Invalid(f"{where}: {rel} is not a file")
    return True, parts


def hash_files(folder, artifacts):
    """Each file artifact's sha256 now, or None when it is missing; the (device, inode) of each file found,
    mapped to its artifact id; and the name keys of every artifact path, found or not, for output protection.

    folder is the record's folder as the caller named it. locate() decides, once per artifact, whether the
    file is there and what it is called; everything else uses that answer. Two artifacts whose canonical
    names compare equal, or that are one file (a hard link), are an input error, as is a file that cannot
    be read."""
    current, owner, named, names = {}, {}, {}, set()
    for a in artifacts:
        if a["role"] == "memory":
            continue
        where = f"artifact {a['id']}"
        found, parts = locate(folder, a["path"], where)
        same = named.setdefault(key(parts), a["id"])
        if same != a["id"]:
            raise Invalid(f"{where}: {a['path']} may be the same file as artifact {same} (a link, or a name "
                          "that differs only in case or Unicode form); a file holds one role")
        names |= name_keys(folder / a["path"]) | name_keys(folder.joinpath(*parts))
        if not found:
            current[a["id"]] = None
            continue
        try:
            f, file_id = open_regular(folder.joinpath(*parts))
        except FileNotFoundError:
            current[a["id"]] = None
            continue
        except OSError as exc:
            raise Invalid(f"{where}: cannot read {a['path']}: {exc}") from None
        if f is None:
            raise Invalid(f"{where}: {a['path']} is not a file")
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
    return current, owner, names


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


def output_target(target, files, names):
    """The path to write an output to, the (device, inode) of the file there, if any, and its name keys. The
    output is written to target exactly as given, so the file checked here is the file written. A link, a
    non-regular file, or anything that is or may be an input (the same file, or a name that shares a key with
    an input's name), is refused."""
    if not target:
        raise Invalid("an output path must not be empty")
    path = Path(target)
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        info = None
    except OSError as exc:
        raise Invalid(f"cannot use {target}: {exc}") from None
    found = None
    if info is not None:
        if not stat.S_ISREG(info.st_mode):
            raise Invalid(f"{target} is a link or not a regular file; give a new path")
        found = identity(info)
    keys = name_keys(path)
    if found in files or keys & names:
        raise Invalid(f"{target} would overwrite an input; give a new path")
    return path, found, keys


def as_json(value):
    """value as JSON with sorted keys, except that its contract key comes first, so own_output() can recognize
    the file from its start."""
    marker = next(k for k in ("report", "summary") if k in value)
    rest = json.dumps({k: v for k, v in value.items() if k != marker}, indent=2, sort_keys=True)
    return "{\n  " + json.dumps(marker) + ": " + json.dumps(value[marker]) + ",\n" + rest[2:]


def write_outputs(outputs):
    """Write each (path, value) as JSON, all or none. Each output goes to a temporary file in its folder
    first. They are then renamed into place one by one, with a hard link keeping any file each replaces; if a
    rename fails, the outputs already in place are put back as they were. If putting one back fails too, its
    earlier content stays in the kept file, and the error names both."""
    temps, done, stuck = [], [], []
    try:
        for path, value in outputs:
            fd, temp = tempfile.mkstemp(dir=path.parent, prefix=".resume-", suffix=".json")
            temps.append(temp)
            with os.fdopen(fd, "w", encoding="utf-8") as out:
                out.write(as_json(value) + "\n")
        for (path, _), temp in zip(outputs, temps):
            kept = None
            if os.path.lexists(path):
                kept = temp + ".old"
                os.link(path, kept)
            os.replace(temp, path)
            done.append((path, kept))
    except OSError as exc:
        failed = path
        for path, kept in reversed(done):
            try:
                if kept:
                    os.replace(kept, path)
                else:
                    os.unlink(path)
            except OSError:
                stuck.append((path, kept))
        if stuck:
            outcome = "could not undo every output: " + "; ".join(
                f"{path} holds new output" + (f", and its earlier content is kept in {kept}" if kept else "")
                for path, kept in stuck)
        else:
            outcome = "no output was written"
        raise Invalid(f"cannot write {failed}: {exc}; {outcome}") from None
    finally:
        keep = {kept for _, kept in stuck}
        for temp in temps:
            for leftover in (temp, temp + ".old"):
                if leftover not in keep:
                    with contextlib.suppress(OSError):
                        os.unlink(leftover)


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
        yield f"APPROVAL {a['id']} {a['subject']} for {a['use']!r} {a['state']}" + (
            f": {a['reason']}" if "reason" in a else "")
    for d in found["decisions"]:
        if d["status"] == "open":
            yield f"DECISION {d['id']} open, waiting on {d['waiting_on']}: {d['question']}"
        else:
            yield f"DECISION {d['id']} accepted" + (
                f"; REVIEW: its evidence changed since: {', '.join(d['evidence_changed'])}"
                if d["evidence_changed"] else "")
    n = found["next"]
    yield f"NEXT {n['status']}: {n['action']}" + (f" ({'; '.join(n['reasons'])})" if n["reasons"] else "")
    if memory is not None:
        if not memory["differences"]:
            yield "MEMORY agrees with the records"
        for d in memory["differences"]:
            yield f"MEMORY STALE {d['field']}: memory says {d['memory']!r}, the records give {d['records']!r}"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("record", help="the project record, ontology-project/1")
    parser.add_argument("--report", help="write the resume report here as JSON")
    parser.add_argument("--summary", help="write a summary a memory store may keep")
    parser.add_argument("--memory", help="a summary from a memory store, to check against the records")
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):   # the console report is UTF-8 on every host, whatever the locale
        sys.stdout.reconfigure(encoding="utf-8", errors="strict")
    try:
        if args.memory == "":
            raise Invalid("--memory must name a file")
        raw, record, record_file = read_record(args.record)
        current, files, names = hash_files(Path(args.record).parent, record["artifacts"])
        if record_file in files:
            raise Invalid(f"artifact {files[record_file]} is the record itself")
        files[record_file] = "the record"
        names |= name_keys(args.record)
        memory = None
        if args.memory is not None:
            memory, memory_file = read_memory(args.memory)
            if memory_file in files:
                raise Invalid(f"the memory summary is {files[memory_file]}; memory cannot stand as another role")
            files[memory_file] = "the memory summary"
            names |= name_keys(args.memory)
        targets = {name: output_target(path, files, names) for name, path in (("report", args.report),
                                                                             ("summary", args.summary))
                   if path is not None}
        if len(targets) == 2:
            (_, first, first_keys), (_, second, second_keys) = targets.values()
            if first_keys & second_keys or (first and first == second):
                raise Invalid("--report and --summary may name the same file; give two distinct paths")
        record_sha256 = hashlib.sha256(raw).hexdigest()
        found = assess(record, current)
        fresh = summary(record_sha256, found)
        reconciled = reconcile(memory, fresh) if memory else None
        code = 1 if found["changed_files"] or found["stale_results"] or found["decisions_to_review"] else 0
        values = {"report": {"report": REPORT_VERSION, "exit": code, "record_sha256": record_sha256, **found,
                             "memory": reconciled},
                  "summary": fresh}
        write_outputs([(path, values[name]) for name, (path, _, _) in targets.items()])
    except Invalid as exc:
        print(f"ERROR {exc}", file=sys.stderr)
        return 2
    for line in lines(record_sha256, found, reconciled):
        print(line)
    return code


if __name__ == "__main__":
    sys.exit(main())
