#!/usr/bin/env python3
"""Hold spending within a limit the cost owner set before any external work, across workers and restarts.

    uv run --no-project python budget.py LEDGER init --owner WHO --limit N --unit UNIT --locality L [--locality L]
                                                     --max-elapsed SECONDS --max-workers N --max-attempts N
                                                     [--start EPOCH]
    uv run --no-project python budget.py LEDGER reserve KEY --step STEP --worker WHO --locality L --amount N
    uv run --no-project python budget.py LEDGER settle KEY --cost N --meter RECORD
    uv run --no-project python budget.py LEDGER timeout KEY
    uv run --no-project python budget.py LEDGER release KEY
    uv run --no-project python budget.py LEDGER status [--json]

The ledger (ontology-budget/1) is one JSON file. The cost owner creates it with init: the limit in whole minor
units (cents, say), the localities work may run in, the elapsed time allowed from the start, how many workers may
hold reservations at once (the delegation limit), and how many attempts each step may take. init never replaces
a ledger. Every amount is an integer; no rule uses floating point.

A worker reserves an amount before each billable call and settles it from the meter afterwards:
  reserve  holds the amount if held + committed + amount stays within the limit, the locality is allowed, the
           elapsed limit has not passed, the delegation limit leaves room for this worker, and the step has no
           open attempt and attempts left. The amount must be the call's hard ceiling.
  settle   records the metered cost of a reserved or unknown reservation, with the meter record that shows it.
           A cost above the reservation is refused and the reservation stays held: stop and ask the cost owner.
  timeout  marks a reservation whose outcome is unknown. It stays held, and its step takes no other attempt
           until settle records what the meter shows, even a cost of 0. An unknown outcome is never retried blind.
  release  frees a reservation whose call never started. It does not count as an attempt.
Held is every reserved or unknown amount; committed is every settled cost. No operation lets held + committed
pass the limit. Each reservation has a key: delivering the same operation again changes nothing (DUPLICATE),
and reusing a key for different terms is refused.

Each operation reads, decides and writes under one exclusive lock on LEDGER.lock, so two workers racing for the
last of the allowance cannot both win. The ledger is created and replaced atomically, so an interrupted worker
leaves no ledger, the old one or the new one, and a worker that restarts reads its open reservations with status. The ledger, its lock
and a temporary file while it is replaced are the only files written; nothing opens a network connection. The
lock needs a file system that supports locks: flock on macOS and Linux, LockFileEx on Windows. Nothing else may write the ledger
while workers use it.

Exit 0: done, or a duplicate that changed nothing. Exit 1: refused; the REFUSED line says why and nothing
        changed. Exit 2: an argument or the ledger is not valid, or the ledger cannot be read or written;
        nothing changed.
"""
import argparse
import copy
import json
import os
import re
import secrets
import stat
import sys
import time

sys.dont_write_bytecode = True   # importing portable must write no __pycache__ beside the scripts
import portable  # noqa: E402

LEDGER_VERSION = "ontology-budget/1"
INPUT_LIMIT = 4 << 20
SETTLE_ROOM = 2048  # bytes a settlement can add to an entry: a cost and a meter record of 256 characters
INTEGER_LIMIT = 10 ** 15  # far above any real cost or time, so no sum or printout overflows
STATES = ("reserved", "unknown", "settled", "released")
OPEN = ("reserved", "unknown")
FIELDS = ("ledger", "owner", "unit", "limit", "started_at", "max_elapsed_seconds", "localities", "max_workers",
          "max_attempts", "entries")
ENTRY_FIELDS = ("key", "step", "worker", "locality", "amount", "state", "cost", "meter")
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:@/-]{0,127}")
BREAKS = re.compile("[\x00-\x1f\x7f-\x9f\u2028\u2029]")
SURROGATE = re.compile("[\ud800-\udfff]")


class Invalid(Exception):
    """An argument or the ledger is not valid; nothing changes."""


# The rules: pure functions of a ledger.

def admit(limit, held, committed, amount):
    """Whether a reservation of amount fits: a positive amount that keeps held + committed within the limit."""
    return amount > 0 and held + committed + amount <= limit


def settles(amount, cost):
    """Whether a metered cost can settle a reservation of amount: no less than 0 and no more than was held."""
    return 0 <= cost <= amount


def totals(ledger):
    """(held, committed): every reserved or unknown amount, and every settled cost."""
    held = sum(e["amount"] for e in ledger["entries"] if e["state"] in OPEN)
    committed = sum(e["cost"] for e in ledger["entries"] if e["state"] == "settled")
    return held, committed


def result(status, message, entry=None):
    return {"status": status, "message": message, "entry": entry}


def apply(ledger, op, now):
    """Apply one operation to a ledger at time now (epoch seconds). Returns (ledger after, result).

    The ledger passed in is never changed. A refused or duplicate operation returns an equal ledger."""
    after = copy.deepcopy(ledger)
    found = [e for e in after["entries"] if e["key"] == op["key"]]
    current = found[0] if found else None
    if op["op"] == "reserve":
        return reserve(after, current, op, now)
    if current is None:
        return after, result("refused", f"no reservation has the key {op['key']}")
    key, state = current["key"], current["state"]
    if op["op"] == "settle":
        if state == "settled":
            if (current["cost"], current["meter"]) == (op["cost"], op["meter"]):
                return after, result("duplicate", f"{key} is already settled at {op['cost']}", current)
            return after, result("refused", f"{key} is already settled at {current['cost']} from "
                                            f"{current['meter']}", current)
        if state == "released":
            return after, result("refused", f"{key} was released, so it has no cost to settle", current)
        if not settles(current["amount"], op["cost"]):
            return after, result("refused", f"the meter shows {op['cost']}, more than was reserved for {key} "
                                            f"({current['amount']}): stop and ask the cost owner", current)
        current.update(state="settled", cost=op["cost"], meter=op["meter"])
        return after, result("done", f"SETTLED {key} {op['cost']} from {op['meter']}", current)
    if op["op"] == "timeout":
        if state == "unknown":
            return after, result("duplicate", f"{key} is already unknown", current)
        if state == "settled":
            return after, result("duplicate", f"{key} is already settled at {current['cost']}", current)
        if state == "released":
            return after, result("refused", f"{key} was released as never started, so it cannot time out",
                                 current)
        current["state"] = "unknown"
        return after, result("done", f"UNKNOWN {key}: it stays held until settle records the meter", current)
    if op["op"] == "release":
        if state == "released":
            return after, result("duplicate", f"{key} is already released", current)
        if state == "unknown":
            return after, result("refused", f"the outcome of {key} is unknown: settle it from the meter, "
                                            f"even at a cost of 0", current)
        if state == "settled":
            return after, result("refused", f"{key} is settled, so it cannot be released", current)
        current["state"] = "released"
        return after, result("done", f"RELEASED {key} {current['amount']}", current)
    raise Invalid(f"unknown operation {op['op']}")


def reserve(after, current, op, now):
    """The reserve rule; after is the caller's own copy of the ledger."""
    terms = {k: op[k] for k in ("step", "worker", "locality", "amount")}
    if current is not None:
        if {k: current[k] for k in terms} == terms:
            return after, result("duplicate", f"{op['key']} is already {current['state']}", current)
        return after, result("refused", f"the key {op['key']} is already used for other terms", current)
    entries = after["entries"]
    if op["locality"] not in after["localities"]:
        return after, result("refused", f"locality {op['locality']} is not allowed "
                                        f"(allowed: {', '.join(after['localities'])})")
    elapsed = now - after["started_at"]
    if elapsed > after["max_elapsed_seconds"]:
        return after, result("refused", f"the elapsed limit has passed: {elapsed} of "
                                        f"{after['max_elapsed_seconds']} seconds")
    workers = {e["worker"] for e in entries if e["state"] in OPEN} | {op["worker"]}
    if len(workers) > after["max_workers"]:
        noun = "worker" if after["max_workers"] == 1 else "workers"
        return after, result("refused", f"the delegation limit is {after['max_workers']} {noun} holding "
                                        f"reservations at once")
    attempts = [e for e in entries if e["step"] == op["step"] and e["state"] != "released"]
    for e in attempts:
        if e["state"] == "unknown":
            return after, result("refused", f"the outcome of {e['key']} is unknown: settle it from the meter "
                                            f"before step {op['step']} takes another attempt")
        if e["state"] == "reserved":
            return after, result("refused", f"{e['key']} is still open for step {op['step']}")
    if len(attempts) >= after["max_attempts"]:
        return after, result("refused", f"step {op['step']} has used its {after['max_attempts']} attempts")
    held, committed = totals(after)
    if not admit(after["limit"], held, committed, op["amount"]):
        return after, result("refused", f"held {held} + committed {committed} + {op['amount']} exceeds the "
                                        f"limit {after['limit']}")
    new = {"key": op["key"], **terms, "state": "reserved", "cost": None, "meter": None}
    entries.append(new)
    if not has_room(after):
        entries.pop()
        return after, result("refused", "the ledger is too large for another reservation: settle the open ones "
                                        "and ask the cost owner to start a new ledger")
    return after, result("done", f"RESERVED {op['key']} {op['amount']}: held {held + op['amount']} + committed "
                                 f"{committed} of {after['limit']}", new)


# Reading, checking and writing a ledger.

def integer(value, what, low=0):
    if type(value) is not int or not low <= value <= INTEGER_LIMIT:
        raise Invalid(f"{what} must be an integer from {low} to {INTEGER_LIMIT}")
    return value


def name(value, what):
    if not isinstance(value, str) or not NAME.fullmatch(value):
        raise Invalid(f"{what} must be 1 to 128 letters, digits or ._:@/- starting with a letter or digit")
    return value


def text(value, what):
    if (not isinstance(value, str) or not value.strip() or len(value) > 256 or BREAKS.search(value)
            or SURROGATE.search(value)):
        raise Invalid(f"{what} must be one line of text, at most 256 characters")
    return value


def check(ledger):
    """Return the ledger if it is a well-formed ontology-budget/1 ledger within its own limit; else raise."""
    if not isinstance(ledger, dict) or set(ledger) != set(FIELDS):
        raise Invalid(f"the ledger must have exactly the fields {', '.join(FIELDS)}")
    if ledger["ledger"] != LEDGER_VERSION:
        raise Invalid(f"the ledger must be {LEDGER_VERSION}")
    text(ledger["owner"], "the owner")
    text(ledger["unit"], "the unit")
    for field in ("limit", "started_at", "max_elapsed_seconds"):
        integer(ledger[field], field)
    for field in ("max_workers", "max_attempts"):
        integer(ledger[field], field, 1)
    locs = ledger["localities"]
    if not isinstance(locs, list) or not locs:
        raise Invalid("localities must be a non-empty list")
    for loc in locs:
        name(loc, "a locality")
    if len(set(locs)) != len(locs):
        raise Invalid("localities must be distinct")
    if not isinstance(ledger["entries"], list):
        raise Invalid("entries must be a list")
    keys = set()
    for i, e in enumerate(ledger["entries"], 1):
        where = f"entry {i}"
        if not isinstance(e, dict) or set(e) != set(ENTRY_FIELDS):
            raise Invalid(f"{where} must have exactly the fields {', '.join(ENTRY_FIELDS)}")
        for field in ("key", "step", "worker", "locality"):
            name(e[field], f"{where}'s {field}")
        if e["locality"] not in locs:
            raise Invalid(f"{where}'s locality {e['locality']} is not one the ledger allows")
        if e["key"] in keys:
            raise Invalid(f"{where} repeats the key {e['key']}")
        keys.add(e["key"])
        integer(e["amount"], f"{where}'s amount", 1)
        if e["state"] not in STATES:
            raise Invalid(f"{where}'s state must be one of {', '.join(STATES)}")
        if e["state"] == "settled":
            if integer(e["cost"], f"{where}'s cost") > e["amount"]:
                raise Invalid(f"{where}'s cost is more than its amount")
            text(e["meter"], f"{where}'s meter")
        elif e["cost"] is not None or e["meter"] is not None:
            raise Invalid(f"{where} has a cost or a meter record but is not settled")
    held, committed = totals(ledger)
    if held + committed > ledger["limit"]:
        raise Invalid(f"the ledger holds {held} + {committed}, more than its limit {ledger['limit']}")
    entries = ledger["entries"]
    by_step = {}
    for e in entries:
        by_step.setdefault(e["step"], []).append(e)
    for step, history in by_step.items():
        if any(e["state"] in OPEN for e in history[:-1]):
            raise Invalid(f"step {step} has an attempt after one that is still open or unknown")
        if sum(e["state"] != "released" for e in history) > ledger["max_attempts"]:
            raise Invalid(f"step {step} has more attempts than max_attempts")
    if len({e["worker"] for e in entries if e["state"] in OPEN}) > ledger["max_workers"]:
        raise Invalid("more workers hold reservations than max_workers allows")
    if not has_room(ledger):
        raise Invalid(f"the ledger leaves too little room under {INPUT_LIMIT} bytes to settle its open reservations")
    return ledger


def no_repeats(pairs):
    names = [k for k, _ in pairs]
    if len(set(names)) != len(names):
        raise ValueError("a field appears twice in one object")
    return dict(pairs)


def no_constant(value):
    raise ValueError(f"{value} is not a number")


def parse(raw):
    if len(raw) > INPUT_LIMIT:
        raise Invalid("the ledger is larger than 4 MiB")
    try:
        data = json.loads(raw.decode("utf-8"), parse_constant=no_constant, object_pairs_hook=no_repeats)
    except (UnicodeDecodeError, ValueError, RecursionError) as exc:
        raise Invalid(f"the ledger is not valid JSON: {str(exc):.200}") from None
    return check(data)


def read_bytes(path):
    try:
        fd = portable.open_plain(path, os.O_RDONLY)
    except OSError as exc:
        raise Invalid(f"cannot open the ledger {path}: {exc.strerror}") from None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise Invalid(f"the ledger {path} is not a regular file")
        raw = os.read(fd, INPUT_LIMIT + 1)
        while len(raw) <= INPUT_LIMIT and (more := os.read(fd, INPUT_LIMIT + 1 - len(raw))):
            raw += more
        return raw  # parse refuses anything over INPUT_LIMIT
    finally:
        os.close(fd)


def load(path):
    """Read and check the ledger at path. Holds no lock: transact calls it under the lock."""
    return parse(read_bytes(path))


def encode(ledger):
    return (json.dumps(ledger, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")


def has_room(ledger):
    """Whether every open reservation can still be settled without the ledger passing INPUT_LIMIT.

    Each operation keeps this true: a settlement adds at most SETTLE_ROOM bytes and closes one open entry,
    timeout and release add nothing, and reserve refuses a reservation that would break it."""
    open_count = sum(e["state"] in OPEN for e in ledger["entries"])
    return len(encode(ledger)) + SETTLE_ROOM * open_count <= INPUT_LIMIT


def write_all(fd, data):
    view = memoryview(data)
    while view:
        view = view[os.write(fd, view):]
    os.fsync(fd)


def write_temporary(path, ledger):
    """Write the whole ledger to a temporary file beside path; return the folder and the temporary file."""
    folder = os.path.dirname(os.path.abspath(path))
    tmp = os.path.join(folder, f".{os.path.basename(path)}.{secrets.token_hex(8)}.tmp")
    fd = portable.open_plain(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o644)
    try:
        write_all(fd, encode(ledger))
    except BaseException:
        os.close(fd)
        os.unlink(tmp)
        raise
    os.close(fd)
    return folder, tmp


def sync_folder(folder):
    """Flush the folder entry after a rename. Best effort: the change has already landed, and some folders
    cannot be opened for reading or synced."""
    try:
        dfd = os.open(folder, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(dfd)
    except OSError:
        pass
    finally:
        os.close(dfd)


class Locked:
    """An exclusive lock on LEDGER.lock, held for one read, decide and write."""

    def __init__(self, path):
        self.path = f"{path}.lock"

    def __enter__(self):
        try:
            self.fd = portable.open_plain(self.path, os.O_RDWR | os.O_CREAT, 0o644, steady=True)
        except OSError as exc:
            raise Invalid(f"cannot open the lock {self.path}: {exc.strerror}") from None
        try:
            if not stat.S_ISREG(os.fstat(self.fd).st_mode):
                raise Invalid(f"the lock {self.path} is not a regular file")
            portable.lock(self.fd)
        except BaseException:
            os.close(self.fd)
            raise
        return self

    def __exit__(self, *exc):
        try:
            portable.unlock(self.fd)
        finally:
            os.close(self.fd)


def one_place(path):
    """The path with its folder's own name in place of any link to it, so that the lock and the ledger stay beside each
    other when somebody points the link elsewhere meanwhile."""
    folder, name = os.path.split(path)
    return os.path.join(os.path.realpath(folder or "."), name)


def transact(path, op, now=None):
    """Read the ledger, apply one operation and write the result, all under the ledger's lock."""
    path = one_place(path)
    with Locked(path):
        ledger = load(path)
        after, outcome = apply(ledger, op, int(time.time()) if now is None else now)
        if outcome["status"] == "done":
            store(path, check(after))
        return outcome


def store(path, ledger):
    """Replace the ledger at path atomically. Holds no lock: transact calls it under the lock."""
    folder, tmp = write_temporary(path, ledger)
    portable.replace(tmp, path)
    sync_folder(folder)


def init(path, values):
    """Create the ledger whole or not at all; an existing file, or a link, at path is never replaced."""
    ledger = check({"ledger": LEDGER_VERSION, **values, "entries": []})
    path = one_place(path)
    with Locked(path):
        try:
            folder, tmp = write_temporary(path, ledger)
        except OSError as exc:
            raise Invalid(f"cannot create the ledger {path}: {exc.strerror}") from None
        try:
            os.lstat(path)
        except FileNotFoundError:
            pass  # every writer takes the lock, so nothing creates the ledger between this check and the rename
        except OSError as exc:
            os.unlink(tmp)
            raise Invalid(f"cannot create the ledger {path}: {exc.strerror}") from None
        else:
            os.unlink(tmp)
            raise Invalid(f"the ledger {path} already exists; init never replaces one")
        try:
            portable.replace(tmp, path)
        except OSError as exc:
            os.unlink(tmp)
            raise Invalid(f"cannot create the ledger {path}: {exc.strerror}") from None
        sync_folder(folder)


def status_lines(ledger, now):
    held, committed = totals(ledger)
    open_ = [e for e in ledger["entries"] if e["state"] in OPEN]
    yield f"LIMIT {ledger['limit']} {ledger['unit']}, owner {ledger['owner']}"
    yield f"HELD {held}"
    yield f"COMMITTED {committed}"
    yield f"AVAILABLE {ledger['limit'] - held - committed}"
    yield f"LOCALITY {', '.join(ledger['localities'])}"
    yield f"ELAPSED {max(now - ledger['started_at'], 0)} of {ledger['max_elapsed_seconds']} seconds"
    yield f"WORKERS {len({e['worker'] for e in open_})} of {ledger['max_workers']}"
    yield f"ATTEMPTS at most {ledger['max_attempts']} per step"
    for e in open_:
        if e["state"] == "unknown":
            yield (f"UNKNOWN {e['key']} {e['amount']} by {e['worker']} for {e['step']}: settle it from the meter "
                   f"before any retry")
        else:
            yield f"OPEN {e['key']} reserved {e['amount']} by {e['worker']} for {e['step']}"


class ArgumentError(Exception):
    pass


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise ArgumentError(message)


def parser():
    p = Parser(description="Hold spending within the cost owner's limit.")
    p.add_argument("ledger")
    sub = p.add_subparsers(dest="op", required=True, parser_class=Parser)
    i = sub.add_parser("init")
    i.add_argument("--owner", required=True)
    i.add_argument("--limit", type=int, required=True)
    i.add_argument("--unit", required=True)
    i.add_argument("--locality", action="append", required=True)
    i.add_argument("--max-elapsed", type=int, required=True)
    i.add_argument("--max-workers", type=int, required=True)
    i.add_argument("--max-attempts", type=int, required=True)
    i.add_argument("--start", type=int)
    r = sub.add_parser("reserve")
    r.add_argument("key")
    r.add_argument("--step", required=True)
    r.add_argument("--worker", required=True)
    r.add_argument("--locality", required=True)
    r.add_argument("--amount", type=int, required=True)
    s = sub.add_parser("settle")
    s.add_argument("key")
    s.add_argument("--cost", type=int, required=True)
    s.add_argument("--meter", required=True)
    for op in ("timeout", "release"):
        sub.add_parser(op).add_argument("key")
    sub.add_parser("status").add_argument("--json", action="store_true")
    return p


def operation(args):
    op = {"op": args.op, "key": name(args.key, "the key")}
    if args.op == "reserve":
        op.update(step=name(args.step, "the step"), worker=name(args.worker, "the worker"),
                  locality=name(args.locality, "the locality"), amount=integer(args.amount, "the amount", 1))
    elif args.op == "settle":
        op.update(cost=integer(args.cost, "the cost"), meter=text(args.meter, "the meter record"))
    return op


def main(argv=None):
    for stream, errors in ((sys.stdout, "surrogateescape"), (sys.stderr, "backslashreplace")):   # the same bytes on every host
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors=errors)
    try:
        args = parser().parse_args(argv)
        if args.op == "init":
            init(args.ledger, {"owner": args.owner, "unit": args.unit,
                               "limit": args.limit,
                               "started_at": int(time.time()) if args.start is None else args.start,
                               "max_elapsed_seconds": args.max_elapsed, "localities": args.locality,
                               "max_workers": args.max_workers, "max_attempts": args.max_attempts})
            print(f"CREATED {args.ledger}")
            return 0
        if args.op == "status":
            ledger = load(args.ledger)
            held, committed = totals(ledger)
            if args.json:
                print(json.dumps({"ledger": ledger, "held": held, "committed": committed}, ensure_ascii=False))
            else:
                print("\n".join(status_lines(ledger, int(time.time()))))
            return 0
        outcome = transact(args.ledger, operation(args))
    except (Invalid, ArgumentError) as exc:
        print(f"ERROR {exc}", file=sys.stderr)
        return 2
    except OSError as exc:  # raised before the ledger is replaced, so nothing changed
        print(f"ERROR cannot use the ledger: {exc.strerror or exc}", file=sys.stderr)
        return 2
    if outcome["status"] == "refused":
        print(f"REFUSED {outcome['message']}")
        return 1
    print(outcome["message"] if outcome["status"] == "done" else f"DUPLICATE {outcome['message']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
