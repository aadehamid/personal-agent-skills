"""Say which billed order lines have enough receipt evidence, from permitted records and a policy, and show the evidence.

    uv run --no-project --python=">=3.11" python receipts.py SETUP.toml --report REPORT.json

SETUP (receipt-evidence/1, templates/receipt-evidence.toml) names:
  layout            which system's tables the files hold (one of LAYOUTS), and product and release, as the reviewer
                    confirmed them for these files.
  permitted_by      who permitted this use of the records and the policy, and reviewer, who checks the result.
  [[file]]          one for each table: table, path (inside the setup's folder) and sha256.
  [policy]          title, path and sha256 of the policy, a UTF-8 text file.
  [[policy.passage]] optional: a passage that a person says applies. kind (one of KINDS), quote (word for word, in one
                    place of the policy), by (who says so) and orders (the ids of the order lines it is about; without
                    it, all of them).
  [mentions]        optional: report, a report of ontology-discovery's terms.py on this same policy, its sha256, and
                    [mentions.kinds], which kind each of its concepts is.

Every order line that a billed line names is compared once, with all the lines billed to it: a shortage is not given to
one of two invoice lines, because no record says whose it is. The answer is one of:
  enough            at least as much was received as is billed.
  not enough        less was received; short gives the difference.
  nothing billed    no live invoice line is left on it.
  unknown           with every reason why. Data that is missing is unknown. It is zero only when the records themselves
                    say up to which date the receipts are complete.
Records that contradict each other give unknown: a total on the order that the receipts or the invoice lines do not add
up to, two units without a conversion on record, a kind of receipt this tool does not know, an id used twice.

What the report never does: it applies no tolerance, exception or price rule of the policy. It quotes the passage beside
the difference, and the reviewer applies it. A difference is no hold: a hold is stated only when a hold record says so.
A kind of passage that was not found is reported as not found, which does not show that the policy has none.

No network and no model is used. The report repeats values from the records, so treat it as they are treated.

Exit codes: 0 every order line has enough, or nothing billed; 1 written, with something short or unknown; 2 invalid input
or an existing report: nothing is written.
"""
import argparse
import csv
import hashlib
import io
import json
import os
import re
import sys
import tomllib
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path

VERSION, REPORT = "receipt-evidence/1", "receipt-evidence-report/1"
KINDS = ("invoice", "order", "receipt", "threshold", "unit", "authority", "exception", "hold")
ENOUGH, SHORT, NOTHING, UNKNOWN = "enough", "not enough", "nothing billed", "unknown"
LAYOUTS = {"oracle-fusion-26d": "oracle_fusion_26d"}
MAX_BYTES = 64 * 1024 * 1024
NOTE = ("A difference is not a hold. This report applies no tolerance or exception of the policy: the passages are "
        "quoted for the reviewer.")


class Invalid(Exception):
    """An input that cannot be used."""


# --- the decision, on whole numbers or decimals

def settle(billed, received, problems, rows, complete, stated):
    """(answer, received, short). problems: how many reasons there are to trust neither total. rows: receipt records seen.
    complete: whether the records say that no receipt is missing. stated: the total received that the order gives, or None.
    test_receipts.settle_rule states what must hold, and CrossHair confirms it."""
    if problems:
        return UNKNOWN, None, None
    if billed <= 0:
        return NOTHING, None, 0
    if (rows == 0 and not complete) or (stated is not None and stated != received):
        return UNKNOWN, None, None
    return (ENOUGH, received, 0) if received >= billed else (SHORT, received, billed - received)


def net(events):
    """(what stayed, the problems). events: id to {parent, effect, quantity}. effect is +1 for goods that came in, -1 for
    goods that left again, 0 for a move that changes nothing, None for a kind that is not known, and "correct" for a
    change to its parent, whose sign its quantity carries."""
    total, problems = Decimal(0), []
    for i, e in events.items():
        effect, seen, at = e["effect"], {i}, e
        while effect == "correct":
            parent = at["parent"]
            if parent in seen or parent not in events:
                problems.append(f"{e['at']}: it corrects a record that is not among these receipts")
                effect = None
                break
            seen.add(parent)
            at = events[parent]
            effect = at["effect"]
        else:
            if effect is None:
                problems.append(f"{at['at']}: {at['kind']!r} is not a kind of receipt record that this tool knows")
        if effect and e["quantity"] is not None:
            total += effect * e["quantity"]
    return total, problems


# --- reading

def words(value, where):
    if not isinstance(value, str) or not value.strip():
        raise Invalid(f"{where} must be a text")
    return value


def table(value, where, needs, may=()):
    if not isinstance(value, dict):
        raise Invalid(f"{where} must be a table")
    for k in needs:
        if k not in value:
            raise Invalid(f"{where}: {k} is missing")
    for k in value:
        if k not in needs and k not in may:
            raise Invalid(f"{where}: unknown key {k!r}")
    return value


def rows_of(value, where):
    if not isinstance(value, list) or not value:
        raise Invalid(f"{where} must be a list of tables that is not empty")
    return value


def pinned(folder, entry, where):
    """The bytes of a file inside the setup's folder, when they are the ones that the setup names."""
    name = words(entry["path"], f"{where}: path")
    try:
        real = (folder / name).resolve()
    except (OSError, ValueError) as exc:
        raise Invalid(f"{where}: cannot read {name!r}: {type(exc).__name__}") from None
    if Path(name).anchor or not real.is_relative_to(folder):
        raise Invalid(f"{where}: path must stay in the setup's folder")
    try:
        with open(real, "rb") as f:
            data = f.read(MAX_BYTES + 1)
    except OSError as exc:
        raise Invalid(f"{where}: cannot read {name}: {type(exc).__name__}") from None
    if len(data) > MAX_BYTES:
        raise Invalid(f"{where}: {name} is over {MAX_BYTES // 1024 // 1024} MiB")
    if hashlib.sha256(data).hexdigest() != entry["sha256"]:
        raise Invalid(f"{where}: {name} is not the file that the setup names (sha256)")
    return data


def text_of(data, where):
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        raise Invalid(f"{where} is not UTF-8 text") from None


class Row(dict):
    """One record. at says where it stands: the table and the row, counting the header as row 1."""

    def __init__(self, values, at):
        super().__init__(values)
        self.at = at


def records(name, data, needs):
    reader = csv.reader(io.StringIO(text_of(data, name).removeprefix("\ufeff"), newline=""), strict=True)
    try:
        head, *body = list(reader) or [[]]
    except csv.Error as exc:
        raise Invalid(f"{name} is not a CSV table: {exc}") from None
    missing = [c for c in needs if c not in head]
    if missing or len(set(head)) != len(head):
        raise Invalid(f"{name}: " + (f"no column {missing[0]}" if missing else "a column stands there twice"))
    found = []
    for n, r in enumerate(body, 2):
        if not r:
            continue
        if len(r) != len(head):
            raise Invalid(f"{name} row {n} has {len(r)} values for {len(head)} columns")
        found.append(Row({c: v.strip() for c, v in zip(head, r)}, f"{name} row {n}"))
    return found


def number(row, column, problems, blank=None):
    """The exact number in a column. A blank gives blank; one that must be there is a problem."""
    value = row.get(column, "")
    if value == "":
        if blank is not None:
            problems.append(f"{row.at}: {column} is empty")
        return None
    try:
        n = Decimal(value) if re.fullmatch(r"-?\d{1,18}(\.\d{1,12})?", value, re.A) else None
    except InvalidOperation:
        n = None
    if n is None:
        problems.append(f"{row.at}: {column} is not a plain number")
    return n


def day(row, column, problems):
    value = row.get(column, "")
    if not value:
        return None
    try:
        return date.fromisoformat(value) if re.fullmatch(r"\d{4}-\d\d-\d\d", value, re.A) else problems.append(
            f"{row.at}: {column} is not a date such as 2026-11-30")
    except ValueError:
        problems.append(f"{row.at}: {column} is not a date")


# --- one order line

def compare(order):
    """The finding for one order line, as the layout read it."""
    problems = list(order["problems"])
    came, more = net(order["events"])
    problems += more
    if came < 0:
        problems.append(f"the receipts add up to less than zero ({plain(came)}): more went back than came")
    live = [b for b in order["bills"] if b["live"]]
    billed = sum((b["quantity"] for b in live if b["quantity"] is not None), Decimal(0))
    units = {b["unit"] for b in live} | {order["unit"]} | {e["unit"] for e in order["events"].values() if e["effect"] != 0}
    if len(units) > 1:
        problems.append("the units differ and no conversion is on record: " + ", ".join(sorted(u or "none" for u in units)))
    elif units == {""}:
        problems.append("no record gives a unit")
    if live and order["billed"] is not None and order["billed"] != billed:
        problems.append(f"the order says {plain(order['billed'])} billed, and the invoice lines here add up to {plain(billed)}")
    complete = order["complete_to"] is not None
    answer, received, short = settle(billed, came, len(problems), len(order["events"]), complete, order["received"])
    why = problems
    if answer == UNKNOWN and not problems:
        if order["events"] or complete:
            why = [f"the order and the receipts disagree: the order says {plain(order['received'])} received, "
                   f"and the receipts add up to {plain(came)}"]
        else:
            why = ["receipt records are missing: there are none for this order line, and nothing says that they are "
                   "complete. This does not show that nothing was delivered"]
    notes = []
    if answer in (ENOUGH, SHORT):
        if complete:
            notes.append(f"the receipts are complete to {order['complete_to']}, so this holds as of that date")
        elif order["received"] is None:
            notes.append("nothing says that the receipts are complete, so more may have come than these records show")
        for receipt in sorted({b["receipt"] for b in live if b["receipt"]}):
            if receipt not in order["events"]:
                notes.append(f"an invoice line names receipt {receipt}, which is not among the records of this order line")
    holds = order["holds"]
    open_, released = [h for h in holds if not h["released"]], [h for h in holds if h["released"]]
    if open_:
        hold = "on record"
    elif released:
        hold = "released"
    else:
        hold = "none on record"
    return {"order_line": order["id"], "answer": answer, "ordered": plain(order["ordered"]), "received": plain(received),
            "billed": plain(billed), "short": plain(short), "unit": order["unit"] or None, "why": why, "notes": notes,
            "hold": hold, "holds": holds,
            "invoice_lines": [{"invoice": b["invoice"], "line": b["line"], "quantity": plain(b["quantity"]),
                               "counted": b["live"], "source": b["at"]} for b in order["bills"]],
            "receipts": [{"id": i, "kind": e["kind"], "quantity": plain(e["quantity"]), "date": e["date"], "source": e["at"]}
                         for i, e in order["events"].items()],
            "source": order["at"]}


def plain(n):
    """A number as a person writes it, without an exponent or closing zeros."""
    if n is None:
        return None
    text = format(Decimal(n), "f")
    return (text.rstrip("0").rstrip(".") if "." in text else text) or "0"


# --- the policy

def lines(text, a, b):
    return [text.count("\n", 0, a) + 1, text.count("\n", 0, max(a, b - 1)) + 1]


def read_policy(setup, folder):
    policy = table(setup["policy"], "policy", ("title", "path", "sha256"), ("passage",))
    text, found = text_of(pinned(folder, policy, "policy"), "the policy"), []
    for n, p in enumerate(rows_of(policy["passage"], "policy.passage") if "passage" in policy else (), 1):
        where = f"policy.passage {n}"
        table(p, where, ("kind", "quote", "by"), ("orders",))
        if p["kind"] not in KINDS:
            raise Invalid(f"{where}: kind must be one of {', '.join(KINDS)}")
        quote = words(p["quote"], f"{where}: quote")
        if text.count(quote) != 1:
            raise Invalid(f"{where}: the quote stands in the policy {text.count(quote)} times, not once")
        orders = p.get("orders")
        if orders is not None and (not isinstance(orders, list) or not orders or not all(isinstance(o, str) for o in orders)):
            raise Invalid(f"{where}: orders must be a list of ids")
        a = text.index(quote)
        found.append({"kind": p["kind"], "quote": quote, "lines": lines(text, a, a + len(quote)),
                      "by": words(p["by"], f"{where}: by"), "orders": orders})
    return policy, text, found


def read_mentions(setup, folder, policy, text):
    """Where the approved vocabulary's words stand in the policy, by kind; each is looked up again in the policy."""
    if "mentions" not in setup:
        return None
    entry = table(setup["mentions"], "mentions", ("path", "sha256", "kinds"))
    kinds = entry["kinds"]
    if not isinstance(kinds, dict) or not kinds or not all(k in KINDS for k in kinds.values()):
        raise Invalid(f"mentions.kinds must give concepts one of the kinds {', '.join(KINDS)}")
    raw = text.encode("utf-8")
    try:
        report = json.loads(text_of(pinned(folder, entry, "mentions"), "the report of terms.py"))
        if report["terms"] != "ontology-terms-report/1" or report["source"]["sha256"] != policy["sha256"]:
            raise Invalid("mentions: this is not a report of terms.py on this policy")
        if report["matching"] != "done":
            raise Invalid("mentions: terms.py did not finish that report, so what it does not list shows nothing")
        found = {k: [] for k in KINDS if k in kinds.values()}
        for item in report["items"]:
            a, b = item["bytes"]
            if type(a) is not int or type(b) is not int or not 0 <= a < b or raw[a:b] != item["text"].encode("utf-8"):
                raise Invalid(f"mentions: {item['text']!r} does not stand where the report says")
            for kind in {kinds[c["concept"]] for c in item["candidates"] if c["concept"] in kinds}:
                at = len(raw[:a].decode("utf-8"))
                found[kind].append({"text": item["text"], "lines": lines(text, at, at + len(item["text"]))})
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise Invalid(f"mentions: the report cannot be used: {type(exc).__name__}") from None
    return found


# --- the run

def check(path):
    folder = Path(path).resolve().parent
    try:
        setup = tomllib.loads(text_of(Path(path).read_bytes(), "the setup"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise Invalid(f"cannot read the setup: {exc}") from None
    table(setup, "the setup", ("check", "layout", "product", "release", "permitted_by", "reviewer", "file", "policy"), ("mentions",))
    if setup["check"] != VERSION:
        raise Invalid(f"check must be {VERSION!r}")
    for k in ("product", "release", "permitted_by", "reviewer"):
        words(setup[k], k)
    if words(setup["layout"], "layout") not in LAYOUTS:
        raise Invalid(f"layout must be one of {', '.join(LAYOUTS)}")
    layout = __import__(LAYOUTS[setup["layout"]])
    if (setup["product"], setup["release"]) != (layout.PRODUCT, layout.RELEASE):
        raise Invalid(f"layout {setup['layout']} is for {layout.PRODUCT}, release {layout.RELEASE}, and not for the product "
                      "and release that the setup names")
    tables, files = {}, []
    for n, entry in enumerate(rows_of(setup["file"], "file"), 1):
        where = f"file {n}"
        name = words(table(entry, where, ("table", "path", "sha256"))["table"], f"{where}: table")
        if name in tables or name not in layout.TABLES:
            raise Invalid(f"{where}: {name} is " + ("there twice" if name in tables else "no table of this layout"))
        tables[name] = records(name, pinned(folder, entry, where), layout.TABLES[name])
        files.append({"table": name, "path": entry["path"], "sha256": entry["sha256"], "rows": len(tables[name])})
    absent = [t for t in layout.REQUIRED if t not in tables]
    if absent:
        raise Invalid(f"no file for the table {absent[0]}")
    policy, text, passages = read_policy(setup, folder)
    mentions = read_mentions(setup, folder, policy, text)
    orders, loose = layout.read(tables, number, day)
    results = [compare(o) for o in orders]
    ids = {r["order_line"] for r in results}
    for p in passages:
        unknown = sorted(set(p["orders"] or ()) - ids)
        if unknown:
            raise Invalid(f"a passage names order line {unknown[0]}, which no invoice line names")
    for r in results:
        r["passages"] = [{k: v for k, v in p.items() if k != "orders"} for p in passages if p["orders"] is None or r["order_line"] in p["orders"]]
    missing = [] if mentions is None else [k for k, v in mentions.items() if not v]
    return {"report": REPORT, "product": setup["product"], "release": setup["release"], "layout": setup["layout"],
            "permitted_by": setup["permitted_by"], "reviewer": setup["reviewer"], "note": NOTE, "files": files,
            "policy": {k: policy[k] for k in ("title", "path", "sha256")}, "mentions": mentions,
            "kinds_not_found": missing, "results": results, "invoice_lines_without_an_order_line": loose}


def summary(report):
    for r in report["results"]:
        numbers = f"billed {r['billed']}" + (f", received {r['received']}" if r["received"] is not None else "")
        yield f"{r['answer'].upper()} order line {r['order_line']}: {numbers}" + (
            f", short by {r['short']}" if r["answer"] == SHORT else "") + f"; hold: {r['hold']}"
        yield from (f"  why: {w}" for w in r["why"])
        yield from (f"  note: {w}" for w in r["notes"])
        yield from (f"  policy, line {p['lines'][0]}, {p['kind']}: {' '.join(p['quote'].split())}" for p in r["passages"])
    for b in report["invoice_lines_without_an_order_line"]:
        yield f"UNKNOWN invoice {b['invoice']} line {b['line']}: {b['why']}"
    for k in report["kinds_not_found"]:
        yield f"NOT FOUND in the policy by the vocabulary: {k}. This does not show that the policy has none."
    yield report["note"]


def main(argv=None):
    parser = argparse.ArgumentParser(description="Which billed order lines have enough receipt evidence?")
    parser.add_argument("setup")
    parser.add_argument("--report", required=True)
    args = parser.parse_args(argv)
    try:
        report = check(args.setup)
        body = json.dumps(report, indent=2, ensure_ascii=False) + "\n"
        try:
            with open(args.report, "x", encoding="utf-8", newline="\n") as f:
                try:
                    f.write(body)
                    f.flush()
                    os.fsync(f.fileno())
                except OSError:
                    os.unlink(args.report)
                    raise
        except OSError as exc:
            raise Invalid(f"cannot write the report: {type(exc).__name__}") from None
    except Invalid as exc:
        print(f"ERROR {exc}", file=sys.stderr)
        return 2
    for line in summary(report):
        print(line)
    good = all(r["answer"] in (ENOUGH, NOTHING) for r in report["results"]) and not report["invoice_lines_without_an_order_line"]
    return 0 if good else 1


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):   # the same bytes on every computer
        stream.reconfigure(encoding="utf-8", errors=stream.errors)
    sys.exit(main())
