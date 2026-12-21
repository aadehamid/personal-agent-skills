#!/usr/bin/env python3
"""Resume an ontology project from its portable record, without the original conversation or a memory store.

    uv run --no-project python resume.py PROJECT.toml [--report REPORT.json] [--summary SUMMARY.json] [--memory SUMMARY.json]

The record (contract ontology-project/1, templates/project.toml) links to the project's authoritative files
by relative path and sha256, and records its decisions, approvals, checks and next action. resume.py hashes
every file again, then reports the approved baseline, the next action and whether it is ready, the open
decisions, the unresolved approvals, and every result a changed or missing file has invalidated. It changes
no file it reads and uses no network, clock or memory store, so the same record and files give the same
report on any host.

--summary writes what a memory store may keep about this resume. --memory compares such a summary with the
records and lists where it disagrees; the records always win, and memory changes no result.

Each artifact path is hashed. The other text the record holds (a decision's or approval's recorded_in, a
check's report, a memory locator) is a locator for people: resume.py never opens it. To have a decision
record checked, list it as an evidence artifact and name it in the decision's evidence.

Exit 0: every file matches the record and every recorded result is current (the next action may still
        wait on a check that failed, a pending approval or an open decision).
Exit 1: a file's digest differs from the record's or the file is missing, or a check or approval is stale
        (it was recorded on another digest of a file); the report names each.
Exit 2: the record, the memory summary or an argument is not valid; nothing is reported or written.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import sys
import tempfile
import tomllib

sys.dont_write_bytecode = True   # importing project_state must write no __pycache__ beside the scripts
from project_state import (CHECK_RESULTS, NEXT_STATUSES, ROLES, SUMMARY_FIELDS, SUMMARY_VERSION,  # noqa: E402
                           assess, reconcile, summary, topological)

RECORD_VERSION = "ontology-project/1"
REPORT_VERSION = "ontology-project-resume/1"
SHA256 = re.compile(r"[0-9a-f]{64}")
IDENT = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,127}")
MAX_DEPTH = 16   # a summary nests two levels deep


class Invalid(Exception):
    """An input error: the record, the memory summary or an argument cannot be used."""


def text(table, key, where, required=True):
    value = table.get(key)
    if value is None and not required:
        return None
    if not isinstance(value, str) or not value.strip():
        raise Invalid(f"{where}: {key} must be non-empty text")
    return value


def ident(value, where):
    if not isinstance(value, str) or not IDENT.fullmatch(value):
        raise Invalid(f"{where}: id must be letters, digits, '.', '_' or '-', starting with a letter or digit")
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


def tables(data, key, required=False):
    value = data.get(key, None if required else [])
    if not isinstance(value, list) or not all(isinstance(t, dict) for t in value) or (required and not value):
        raise Invalid(f"the record needs a list of [[{key}]] tables" if required
                      else f"[[{key}]] must be a list of tables")
    return value


def only(table, allowed, where):
    unknown = sorted(set(table) - set(allowed))
    if unknown:
        raise Invalid(f"{where}: unknown key {unknown[0]}")


def safe_path(value, where):
    """A relative POSIX path inside the project folder: no root, drive, backslash, '..' or empty part."""
    if not isinstance(value, str) or not value or "\\" in value or "\x00" in value:
        raise Invalid(f"{where}: path must be a relative path with '/' separators")
    path = PurePosixPath(value)
    if not path.parts or path.is_absolute() or ":" in path.parts[0] or ".." in path.parts:
        raise Invalid(f"{where}: path must be a relative path inside the project folder, got {value!r}")
    return str(path)   # sources/./policy.md and sources/policy.md name one file


def read_record(path):
    """The record's bytes, checked contents and (device, inode)."""
    raw, identity = read_input(path, "record")
    try:
        data = tomllib.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, tomllib.TOMLDecodeError, RecursionError, ValueError) as exc:
        raise Invalid(f"cannot read record {path}: {exc}") from None
    only(data, ("project", "name", "artifact", "decision", "approval", "check", "next"), "the record")
    if data.get("project") != RECORD_VERSION:
        raise Invalid(f"the record's project must be {RECORD_VERSION!r}, got {data.get('project')!r}")
    text(data, "name", "the record", required=False)
    seen = {}

    def claim(identifier, kind, where):
        ident(identifier, where)
        if identifier in seen:
            raise Invalid(f"{where}: id {identifier} is used twice")
        seen[identifier] = kind

    artifacts, paths = [], {}
    for i, a in enumerate(tables(data, "artifact", required=True), 1):
        where = f"artifact {a.get('id', i)}"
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
        rel = safe_path(a.get("path"), where)
        if rel in paths:
            raise Invalid(f"{where}: {rel} is already artifact {paths[rel]}; a file holds one role")
        paths[rel] = a["id"]
        artifacts.append({"id": a["id"], "role": a["role"], "path": rel, "sha256": digest(a, "sha256", where)})
    role = {a["id"]: a["role"] for a in artifacts}

    def artifact_ref(identifier, where, allowed=("evidence", "definitions", "instances")):
        if identifier not in role:
            raise Invalid(f"{where}: unknown artifact {identifier}")
        if role[identifier] == "memory":
            raise Invalid(f"{where}: {identifier} is memory, which cannot stand as evidence, input or definition")
        if role[identifier] not in allowed:   # only an approval narrows the roles, to definitions
            raise Invalid(f"{where}: an approval approves only definitions, and {identifier} is "
                          f"{role[identifier]}")

    decisions = []
    for i, d in enumerate(tables(data, "decision"), 1):
        where = f"decision {d.get('id', i)}"
        only(d, ("id", "status", "question", "answer", "recorded_in", "waiting_on", "evidence"), where)
        claim(d.get("id"), "decision", where)
        row = {"id": d["id"], "status": d.get("status"), "question": text(d, "question", where),
               "evidence": id_list(d, "evidence", where)}
        for e in row["evidence"]:
            artifact_ref(e, where)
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
        where = f"approval {a.get('id', i)}"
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
        where = f"check {c.get('id', i)}"
        only(c, ("id", "inputs", "after", "result", "report", "description"), where)
        claim(c.get("id"), "check", where)
        inputs = c.get("inputs")
        if not isinstance(inputs, dict) or not inputs:
            raise Invalid(f"{where}: inputs must be a table of artifact id = sha256 it ran on")
        for name in inputs:
            artifact_ref(name, where)
            digest(inputs, name, f"{where} input")
        if c.get("result") not in CHECK_RESULTS:
            raise Invalid(f"{where}: result must be one of {', '.join(CHECK_RESULTS)}")
        text(c, "report", where, required=False)
        text(c, "description", where, required=False)
        checks.append({"id": c["id"], "inputs": dict(inputs), "after": id_list(c, "after", where),
                       "result": c["result"]})
    for c in checks:
        for up in c["after"]:
            if seen.get(up) != "check":
                raise Invalid(f"check {c['id']}: after names unknown check {up}")
    try:
        topological({c["id"]: c["after"] for c in checks})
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
    return raw, record, identity


def resolve(path, where):
    """path with every link followed. A link loop is an input error (Python 3.12 raises RuntimeError for it,
    3.13 and later OSError, or leave the loop for the open that follows to report)."""
    try:
        return Path(path).resolve()
    except (OSError, RuntimeError) as exc:
        raise Invalid(f"{where}: cannot follow {path}: {exc}") from None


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
    return os.fdopen(fd, "rb"), (info.st_dev, info.st_ino)


def read_input(path, where):
    """The bytes of an input file and its (device, inode); anything but a readable regular file is an error."""
    try:
        f, identity = open_regular(path)
        if f is None:
            raise Invalid(f"{where} {path} is not a regular file")
        with f:
            return f.read(), identity
    except OSError as exc:
        raise Invalid(f"cannot read {where} {path}: {exc}") from None


def hash_files(record_file, artifacts):
    """Each file artifact's sha256 now, or None when it is missing, and the (device, inode) of each file found.
    record_file is the record's resolved path. A path that resolves outside the project folder, names
    something other than a regular file or cannot be read, or two artifacts that are one file under different
    names (a link, a hard link, a case variant), is an input error."""
    root = record_file.parent
    current, owner = {}, {}
    for a in artifacts:
        if a["role"] == "memory":
            continue
        where = f"artifact {a['id']}"
        resolved = resolve(root / a["path"], where)
        if not resolved.is_relative_to(root):
            raise Invalid(f"{where}: {a['path']} leads outside the project folder")
        try:
            f, identity = open_regular(resolved)
        except (FileNotFoundError, NotADirectoryError):
            current[a["id"]] = None
            continue
        except OSError as exc:
            raise Invalid(f"{where}: cannot read {a['path']}: {exc}") from None
        if f is None:
            raise Invalid(f"{where}: {a['path']} is not a file")
        with f:
            try:
                current[a["id"]] = hashlib.file_digest(f, "sha256").hexdigest()
            except OSError as exc:
                raise Invalid(f"{where}: cannot read {a['path']}: {exc}") from None
        if identity in owner:
            raise Invalid(f"{where}: {a['path']} is the same file as artifact {owner[identity]}; "
                          "a file holds one role")
        owner[identity] = a["id"]
    return current, set(owner)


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

    raw, identity = read_input(path, "memory summary")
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
    return data, identity


def output_target(target, inputs):
    """The resolved path to write an output to, and the (device, inode) of the file there, if any. A link, a
    non-regular file or any input, under whatever name (a case variant, a hard link), is refused."""
    if not target:
        raise Invalid("an output path must not be empty")
    try:
        info = os.lstat(target)
    except FileNotFoundError:
        info = None
    except OSError as exc:
        raise Invalid(f"cannot use {target}: {exc}") from None
    identity = None
    if info is not None:
        if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
            raise Invalid(f"{target} is a link or not a regular file; give a new path")
        identity = (info.st_dev, info.st_ino)
        if identity in inputs:
            raise Invalid(f"{target} would overwrite an input; give a new path")
    return resolve(target, "the output"), identity


def write_outputs(outputs):
    """Write each (path, value) as JSON. Every output is written to a temporary file in its folder first and
    then renamed into place, so a failed write leaves no partial output."""
    temps = []
    try:
        for path, value in outputs:
            fd, temp = tempfile.mkstemp(dir=path.parent, prefix=".resume-", suffix=".json")
            temps.append(temp)
            with os.fdopen(fd, "w", encoding="utf-8") as out:
                out.write(json.dumps(value, indent=2, sort_keys=True) + "\n")
        for (path, _), temp in zip(outputs, temps):
            os.replace(temp, path)
    except OSError as exc:
        for temp in temps:
            if os.path.lexists(temp):
                os.unlink(temp)
        raise Invalid(f"cannot write {path}: {exc}") from None


def lines(record_name, record_sha256, found, memory):
    b = found["baseline"]
    yield f"RECORD {record_name} sha256 {record_sha256}"
    yield (f"BASELINE {b['sha256']} ({len(b['approved'])} approved)"
           + ("" if b["intact"] else " NOT INTACT: an approved file changed"))
    for a in found["artifacts"]:
        if a["role"] == "memory":
            yield f"ARTIFACT {a['id']} memory {a['locator']} (a pointer; not relied on)"
        else:
            state = {"unchanged": "unchanged", "missing": "MISSING"}.get(a["state"], f"CHANGED to {a['current']}")
            yield f"ARTIFACT {a['id']} {a['role']} {a['path']} {state}"
    for c in found["checks"]:
        yield f"CHECK {c['id']} {c['result']} " + ("current" if c["state"] == "current"
                                                    else "STALE: " + "; ".join(c["reasons"]))
    for a in found["approvals"]:
        yield f"APPROVAL {a['id']} {a['subject']} for {a['use']!r} {a['state']}" + (
            f": {a['reason']}" if "reason" in a else "")
    for d in found["decisions"]:
        if d["status"] == "open":
            yield f"DECISION {d['id']} open, waiting on {d['waiting_on']}: {d['question']}"
        else:
            yield f"DECISION {d['id']} accepted" + (
                f"; its evidence changed since: {', '.join(d['evidence_changed'])}" if d["evidence_changed"] else "")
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
    if hasattr(sys.stdout, "reconfigure"):   # a console that cannot show a character shows its escape instead
        sys.stdout.reconfigure(errors="backslashreplace")
    try:
        if args.memory == "":
            raise Invalid("--memory must name a file")
        raw, record, record_identity = read_record(args.record)
        record_file = resolve(args.record, "the record")
        current, inputs = hash_files(record_file, record["artifacts"])
        inputs.add(record_identity)
        memory = None
        if args.memory is not None:
            memory, memory_identity = read_memory(args.memory)
            inputs.add(memory_identity)
        targets = [(name, output_target(path, inputs)) for name, path in (("report", args.report),
                                                                         ("summary", args.summary))
                   if path is not None]
        if len(targets) == 2:
            (_, (first, first_id)), (_, (second, second_id)) = targets
            if str(first).casefold() == str(second).casefold() or (first_id and first_id == second_id):
                raise Invalid("--report and --summary name the same file; give two paths")
        record_sha256 = hashlib.sha256(raw).hexdigest()
        found = assess(record, current)
        fresh = summary(record_sha256, found)
        reconciled = reconcile(memory, fresh) if memory else None
        code = 1 if found["changed_files"] or found["stale_results"] else 0
        values = {"report": {"report": REPORT_VERSION, "exit": code, "record_sha256": record_sha256, **found,
                             "memory": reconciled},
                  "summary": fresh}
        write_outputs([(path, values[name]) for name, (path, _) in targets])
    except Invalid as exc:
        print(f"ERROR {exc}", file=sys.stderr)
        return 2
    for line in lines(Path(args.record).name, record_sha256, found, reconciled):
        print(line)
    return code


if __name__ == "__main__":
    sys.exit(main())
