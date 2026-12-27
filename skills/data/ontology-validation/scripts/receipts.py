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
                    [mentions.kinds], which kind each of its concepts is. The words are looked up again at their
                    place; that terms.py wrote the report, with the vocabularies it names, is taken on trust.

Every order line that an invoice line names, or whose own total says that something was billed, is compared once, with
all the lines billed to it: a shortage is not given to one of two invoice lines, because no record says whose it is. The
answer is one of:
  enough            at least as much was received as is billed.
  not enough        less was received; short gives the difference.
  nothing billed    no live invoice line is left on it.
  unknown           with every reason why. Data that is missing is unknown. An answer needs two counts that agree, for
                    what was billed and for what was received: the total that the order gives, and the sum of the
                    records. Where a second count can be missing, a written date has to say that the receipts are
                    complete: for an order line without any receipt, and for goods that came without an order, because
                    the order's total does not say how much of them came. A shortage is unknown while a receipt record
                    here names no order line, unless the records show that all its goods were matched to
                    order lines, in every unit that it gives.
All records are put together before any order line is judged, so a contradiction counts for every order line it touches.
These give unknown: a total on the order that the receipts or the invoice lines do not add up to, two units without a
conversion on record, a kind of receipt this tool does not know, an id used twice, a receipt that is about a record on
another order line or about one that is missing, more goods back than came, more matched to orders than came without one,
goods without an order whose records give the item's own units only in part,
a line that still counts on a cancelled invoice or on one that is no ordinary one, and a line that is not billed by quantity.
A hold stands where its record puts it: on the whole invoice, or on one invoice line, order line or receipt of it. One
that fits nowhere here is listed under holds_not_placed, and goods that came in without any order line, and any
other receipt record that should name one and does not, under receipts_not_placed. Two hold records with one id make the hold unclear.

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
from bisect import bisect_right
from datetime import date
from decimal import Context, Decimal, Inexact, InvalidOperation, localcontext
from pathlib import Path

VERSION, REPORT = "receipt-evidence/1", "receipt-evidence-report/1"
KINDS = ("invoice", "order", "receipt", "threshold", "unit", "authority", "exception", "hold")
ENOUGH, SHORT, NOTHING, UNKNOWN = "enough", "not enough", "nothing billed", "unknown"
LAYOUTS = {"oracle-fusion-26d": "oracle_fusion_26d"}
MAX_BYTES = 64 * 1024 * 1024
EXACT = Context(prec=100, traps=[Inexact, InvalidOperation])   # sums are exact: a rounded one could hide a shortage
NOTE = ("A difference is not a hold. This report applies no tolerance or exception of the policy: the passages are "
        "quoted for the reviewer.")


class Invalid(Exception):
    """An input that cannot be used."""


# --- the decision, on whole numbers or decimals

def settle(live, billed, received, billing, receiving, rows, complete, stated, said):
    """(answer, received, short) for one order line.

    live: how many invoice lines count. billing, receiving: how many reasons there are to doubt what was billed, and what
    was received. rows: how many records say that goods came in. complete: whether the records say that no receipt is
    missing. stated: the total received that the order gives, or None. It must agree with the receipts, and only an
    order line without any can do without it. said: the total billed that the order gives, or None. It must agree with
    the invoice lines. test_receipts.settle_rule says in full which answer each case must get, and CrossHair confirms
    it."""
    if billing or said != billed:
        return UNKNOWN, None, None
    if not live:
        return NOTHING, None, 0
    if receiving or stated != received and (rows or stated is not None) or not (rows or complete):
        return UNKNOWN, None, None
    return (ENOUGH, received, 0) if received >= billed else (SHORT, received, billed - received)


# --- putting the records together, all of them before any order line is judged

def families(receipts):
    """The receipt records in groups: a record, what it is about, and what is about it."""
    first, at = {}, list(range(len(receipts)))

    def top(n):
        while at[n] != n:
            at[n] = n = at[at[n]]
        return n

    for n, r in enumerate(receipts):
        if r["id"]:
            at[top(n)] = top(first.setdefault(r["id"], n))
    for n, r in enumerate(receipts):
        if r["parent"] in first:
            at[top(n)] = top(first[r["parent"]])
    groups = {}
    for n, r in enumerate(receipts):
        groups.setdefault(top(n), []).append(r)
    return list(groups.values())


def corrected(r, known):
    """The record that r changes in the end, r itself when it is no correction, or None when there is none."""
    seen = set()
    while r is not None and r["effect"] == "correct":
        if r["id"] in seen:
            return None
        seen.add(r["id"])
        r = known.get(r["parent"])
    return r


def circle(r, known):
    """Whether following what each record is about never ends."""
    seen = set()
    while r is not None and id(r) not in seen:
        seen.add(id(r))
        r = known.get(r["parent"])
    return r is not None


def measure(r, unit, doubts):
    """(quantity, unit) of a receipt record, in the order's unit when the record gives it."""
    doubts += r["amount_doubts"]
    first, ordered, *_ = r["amounts"]
    given = [first] + [x for x in r["amounts"][1:] if x != (None, "")]
    if first[0] is None:
        return first
    if any(q is None or not u for q, u in given[1:]):
        doubts.append(f"{r['at']}: one of its quantities has no number or no unit")
    elif len({(q > 0) - (q < 0) for q, _ in given}) > 1 or len(set(given)) != len({u for _, u in given}):
        doubts.append(f"{r['at']}: its quantities contradict each other: " + " and ".join(f"{plain(q)} {u}" for q, u in given))
    elif ordered[1] not in ("", unit):
        doubts.append(f"{r['at']}: it gives {ordered[1]} as the order's unit, and the order says {unit or 'none'}")
    return next(((q, u) for q, u in given if u == unit), first)


def tally(group, unit):
    """What one family of receipt records says: (came in less went back, how many records say that goods came in, the
    units of what was counted, the doubts). A doubt is about every order line that the family names."""
    known, doubts, left, units = {}, [], {}, set()   # left: what each record brought or took, after its corrections
    for r in group:
        doubts += r["doubts"]
        if not r["id"]:
            doubts.append(f"{r['at']}: the record has no id")
        elif r["id"] in known:
            doubts.append(f"{r['at']}: receipt record {r['id']} is there twice")
        known.setdefault(r["id"], r)
    names = sorted({r["order"] for r in group if r["order"]})
    if len(names) > 1:
        doubts.append(f"{group[0]['at']}: records that belong together name different order lines: {', '.join(names)}")
    for r in group:
        base, about = corrected(r, known), known.get(r["parent"])
        unordered = base is not None and base["first"] and not base["effect"]
        if r["effect"] is None:
            doubts.append(f"{r['at']}: {r['kind']!r} is not a kind of receipt record that this tool knows")
        if not r["order"] and not unordered:
            doubts.append(f"{r['at']}: the record names no order line, and others of its family do")
        if r["parent"] and about is None:
            doubts.append(f"{r['at']}: it is about receipt record {r['parent']}, which is not among these")
        if not r["parent"] and not r["first"] and r["effect"] is not None:
            doubts.append(f"{r['at']}: a {r['kind']} has to name the record that it is about")
        if r["about"] and about is not None and about["kind"] != r["about"]:
            doubts.append(f"{r['at']}: a {r['kind']} has to be about an {r['about']} record, and {r['parent']} is a {about['kind']}")
        if circle(r, known):
            doubts.append(f"{r['at']}: what the records are about leads round in a circle")
        if base is None or not (unordered or base["effect"] in (1, -1)):
            continue
        quantity, its = measure(r, unit, doubts)
        if not unordered:
            units.add(its)
        if quantity is not None:
            if quantity < 0 and r is base:
                doubts.append(f"{r['at']}: a {r['kind']} below zero is not understood")
            if not unordered:   # over() counts these, unit by unit
                left[id(base)] = left.get(id(base), 0) + quantity
    total, rows = Decimal(0), 0
    for r in group:
        if left.get(id(r), 0) < 0:
            doubts.append(f"{r['at']}: after its corrections, less than nothing is left of this {r['kind']}")
        if r["effect"] in (1, -1):
            total += r["effect"] * left.get(id(r), 0)
            rows += r["effect"] == 1
        if matched := [m for m in group if m["about"] and known.get(m["parent"]) is r]:
            doubts += over(r, matched, group, known)
        elif r["first"] and not r["effect"]:
            doubts.append(f"{r['at']}: the goods came without an order, and no record matches them to this order line")
    if total < 0:
        doubts.append(f"{group[0]['at']}: more went back than came ({plain(total)})")
    return total, rows, units, doubts


def amounts(bases, group, known):
    """For each of these records and its corrections, what it counts in each unit."""
    return [{u: q for q, u in r["amounts"] if q is not None and u} for r in group if any(corrected(r, known) is b for b in bases)]


def left_over(group):
    """The first record of a family that can stand for goods which no order line has yet, or None. Goods that came
    without an order count as placed only when their records show it: each record has an id of its own, and in every
    unit that the receipt gives, all of them say how much, and the matches to order lines took everything."""
    known, nameless = {r["id"]: r for r in group}, [r for r in group if not r["order"]]
    for r in nameless:
        base, about = corrected(r, known), r["first"] or r["parent"] in known and not circle(r, known)
        if base is None or base["effect"] != 0 or not about:   # it brought something itself, or the record of what came is not here
            return r
    sources = [r for r in nameless if r["first"]]
    if not sources:
        return None
    brought = amounts(sources, group, known)
    given = amounts([m for m in group if m["about"] and any(known.get(m["parent"]) is r for r in sources)], group, known)
    units = {u for r in sources for _, u in r["amounts"]}.union(*brought) - {""}
    clear = units and "" not in known and len(known) == len(group) and all((q is None) == (u == "") and (q or 0) >= 0 for r in sources for q, u in r["amounts"])
    placed = clear and all(all(u in r for r in brought + given) and sum((r[u] for r in given), Decimal(0)) >= sum((r[u] for r in brought), Decimal(0))
                           for u in units)
    return None if placed else sources[0]


def over(source, matched, group, known):
    """The doubts when more was given to order lines than the unordered receipt brought, in any unit that says all of
    what it brought and some of what was given."""
    brought, given = amounts([source], group, known), amounts(matched, group, known)
    whole = set.intersection(*map(set, brought)) if brought else set()
    if not whole.intersection(*map(set, given)):
        return [f"{source['at']}: what came without an order and what was matched have no unit in common"]
    sums = [(sum((r[u] for r in given if u in r), Decimal(0)), sum((r[u] for r in brought), Decimal(0)), u)
            for u in sorted(whole.intersection(set().union(*given)))]
    own = {u for r in group if any(corrected(r, known) is b for b in [source, *matched]) for q, u in r["amounts"][2:] if q is not None and u}
    part = sorted(u for u in own if not all(u in r for r in brought + given))   # a blank can hide that more was given than came
    return [f"{source['at']}: {plain(a)} {u} was matched to orders, and only {plain(b)} {u} came" for a, b, u in sums if a > b] or [
        f"{source['at']}: only some of the records about these goods give a quantity in {u}, so nothing shows that no more was matched than came" for u in part]


def join(records):
    """(the order lines that an invoice line names or that say that something was billed, the invoice lines that are not compared, the holds without a place,
    the receipts without an order line)."""
    known, lines, loose, spots, bills, receipts, heads, adrift = {}, {}, [], [], {}, {}, {}, []
    for o in records["orders"]:
        known.setdefault(o["id"], []).append(o)
    for r in records["receipts"]:
        receipts.setdefault(r["id"], []).append(r)
    for h in records["invoices"]:
        heads.setdefault(h["id"], []).append(h)
    for b in records["bills"]:
        bills.setdefault((b["invoice"], b["line"]), []).append(b)

    def line_of(o):
        return lines.setdefault(o["id"], {**o, "billing": list(o["billing_doubts"]), "receiving": list(o["doubts"]), "bills": [], "receipts": [],
                                          "total": Decimal(0), "rows": 0, "units": set(), "complete_to": None, "holds": [], "notes": [], "spare": None})
    for b in records["bills"]:
        twice = len(bills[b["invoice"], b["line"]]) > 1
        doubts = b["doubts"] + [f"{b['at']}: this invoice line is there {len(bills[b['invoice'], b['line']])} times"] * twice
        if not b["invoice"] or not b["line"]:
            doubts.append(f"{b['at']}: the invoice line has no invoice or no number")
        elif b["live"]:
            head = heads.get(b["invoice"], [])
            doubts += head[0]["doubts"] if len(head) == 1 else [f"{b['at']}: its invoice {b['invoice']} is there {len(head)} times"]
        why = b["other"] or (None if b["order"] in known and b["order"] else
                             f"order line {b['order']} is not among the records" if b["order"] else "it names no order line")
        if why:
            loose.append({"invoice": b["invoice"], "line": b["line"], "why": "; ".join([why, *doubts]), "source": b["at"], "holds": []})
            spots.append((loose[-1], b))
            continue
        line = line_of(known[b["order"]][0])
        line["bills"].append(b)
        spots.append((line, b))
        line["billing"] += doubts
        if b["live"]:
            if b["quantity"] is not None and b["quantity"] <= 0:
                line["billing"].append(f"{b['at']}: it bills {plain(b['quantity'])}, and this check compares only what is billed, not what is credited")
            named = receipts.get(b["receipt"], []) if b["receipt"] else None
            if named == []:
                line["receiving"].append(f"{b['at']}: it names receipt record {b['receipt']}, which is not among these, so receipts are missing")
            elif named and any(r["order"] != b["order"] for r in named):
                line["receiving"].append(f"{b['at']}: it names receipt record {b['receipt']}, which is on another order line")
    for _, b in spots:
        for i in {r["order"] for r in receipts.get(b["receipt"], []) if b["receipt"] and b["live"] and not b["other"]} & lines.keys() - {b["order"]}:
            lines[i]["billing"].append(f"{b['at']}: it names receipt record {b['receipt']} of this order line, and is billed to {'order line ' + b['order'] if b['order'] else 'none'}")
    for o in records["orders"]:
        if o["billed"] or o["billing_doubts"]:   # also when no invoice line here names it
            line_of(o)
    for i, line in lines.items():
        if len(known[i]) > 1:
            line["billing"].append(f"order line {i} is there {len(known[i])} times")
    groups = families(records["receipts"])
    for group in groups:
        if any(r["order"] for r in group):
            apart = [r for r in group if not r["order"] and r["effect"] in (1, -1)]
        else:
            apart = [r for r in group if r["parent"] not in receipts] or group[:1]   # a circle has no top
        adrift += [{"id": r["id"], "kind": r["kind"], "source": r["at"]} for r in apart]
        for i in {r["order"] for r in group} & lines.keys():
            line = lines[i]
            total, rows, units, doubts = tally(group, line["unit"])
            line["total"], line["rows"], line["units"] = line["total"] + total, line["rows"] + rows, line["units"] | units
            line["receiving"] += doubts
            line["receipts"] += group
    spare = next((r for r in map(left_over, groups) if r), None)
    for line in lines.values():
        line["spare"] = spare
    for c in records["complete"]:
        if c["order"] in lines:
            line = lines[c["order"]]
            line["receiving"] += c["doubts"]
            if line["complete_to"] and c["to"] and c["to"] != line["complete_to"]:
                line["receiving"].append(f"{c['at']}: a second date for the same order line")
            line["complete_to"] = line["complete_to"] or c["to"]
    return list(lines.values()), loose, place(records["holds"], spots, receipts, lines), adrift


def place(holds, spots, receipts, lines):
    """Put each hold on the invoice lines that its record is about, and return those that fit no invoice line here."""
    left, seen = [], [h["id"] for h in holds if h["id"]]
    for h in holds:
        scope = [(f"{what} {h[k]}") for k, what in (("order", "order line"), ("line", "invoice line"), ("receipt", "receipt record")) if h[k]]

        def fits(b):
            if b["invoice"] != h["invoice"] or h["order"] not in ("", b["order"]) or h["line"] not in ("", b["line"]):
                return False
            if h["line"] or h["order"] or h["receipt"] in ("", b["receipt"]):
                return True
            return not b["receipt"] and b["order"] in {r["order"] for r in receipts.get(h["receipt"], []) if r["order"]}
        found = h | {"on": ", ".join(scope) or "the whole invoice", "repeated": seen.count(h["id"]) > 1}
        at = {id(x): x for x, b in spots if h["invoice"] and fits(b)}
        for x in at.values():
            x["holds"].append(found)
        if not at:
            why = f"no invoice line here is of invoice {h['invoice']}" + "".join(f", {x}" for x in scope) if h["invoice"] else "it names no invoice"
            left.append(found | {"why": why})
            if h["order"] in lines:
                lines[h["order"]]["notes"].append(f"hold {h['id'] or 'without an id'} names this order line, but {why}: see holds_not_placed")
    return left


def state(holds):
    if any(h["repeated"] for h in holds):
        return "unclear"   # two records with one id, of which one can be released and the other not
    return "on record" if any(not h["released"] for h in holds) else "released" if holds else "none on record"


# --- one order line

def compare(line):
    """The finding for one order line."""
    billing, receiving, notes = list(line["billing"]), list(line["receiving"]), list(line["notes"])
    live = [b for b in line["bills"] if b["live"]]
    billed = None if any(b["quantity"] is None for b in live) or len({b["unit"] for b in live}) > 1 else sum((b["quantity"] for b in live), Decimal(0))
    came, stated, to = line["total"], line["received"], line["complete_to"]
    said = line["billed"]
    if said is None and not line["billing_doubts"]:
        billing.append("the order gives no total billed, so nothing confirms that every invoice line is here")
    elif None not in (said, billed) and said != billed and not {b["unit"] for b in live} - {line["unit"]}:
        billing.append(f"the order says {plain(said)} billed, and the invoice lines here add up to {plain(billed)}")
    for doubts, units in ((billing, {b["unit"] for b in live}), (receiving, line["units"])):
        if units - {line["unit"]}:
            doubts.append("the units differ and no conversion is on record: " + ", ".join(sorted(u or "none" for u in units | {line["unit"]})))
    if any(r["about"] for r in line["receipts"]) and (to is None or any(r["date"] and r["date"] > to for r in line["receipts"])):
        receiving.append("goods that came without an order are matched to this order line, and no date says that the records about them are complete, "
                         "so nothing confirms how much came")
    if line["spare"] and (billed is None or came < billed):   # the order's total does not have these goods yet either
        receiving.append(f"{line['spare']['at']}: receipt record {line['spare']['id']} names no order line, so it may belong to this one")
    if {b["unit"] for b in live} | {line["unit"]} | line["units"] == {""}:
        receiving.append("no record gives a unit")
    answer, received, short = settle(len(live), billed or 0, came, len(billing), len(receiving), line["rows"], to is not None, stated, said)
    why = billing + (receiving if live else [])
    if live and line["rows"] == 0 and to is None:
        why.append("receipt records are missing: there are none for this order line, and nothing says that they are "
                   "complete. This does not show that nothing was delivered")
    if live and line["rows"] and stated is None:
        why.append("the order gives no total received, so nothing confirms the count of the receipts")
    if live and stated is not None and stated != came and not line["units"] - {line["unit"]}:
        why.append(f"the order and the receipts disagree: the order says {plain(stated)} received, and the receipts add up to {plain(came)}")
    if answer in (ENOUGH, SHORT):
        if not line["rows"]:
            notes.append(f"the records say that they hold every receipt up to {to}. What came later is not here")
    return {"order_line": line["id"], "answer": answer, "ordered": plain(line["ordered"]), "received": plain(received),
            "billed": None if billing else plain(billed), "short": plain(short), "unit": line["unit"] or None, "why": list(dict.fromkeys(why)) if answer == UNKNOWN else [],
            "notes": notes, "hold": state(line["holds"]), "holds": line["holds"],
            "invoice_lines": [{"invoice": b["invoice"], "line": b["line"], "quantity": plain(b["quantity"]),
                               "counted": b["live"], "source": b["at"]} for b in line["bills"]],
            "receipts": [{"id": r["id"], "kind": r["kind"], "quantity": plain(r["amounts"][0][0]), "unit": r["amounts"][0][1], "date": r["date"], "source": r["at"]}
                         for r in line["receipts"]],
            "source": line["at"]}


def plain(n):
    """A number as a person writes it, without an exponent or closing zeros."""
    if n is None:
        return None
    text = format(Decimal(n), "f")
    return (text.rstrip("0").rstrip(".") if "." in text else text) or "0"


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
    if name.startswith("/") or "\\" in name or ":" in name.split("/")[0]:   # a drive on Windows; the same on every host
        raise Invalid(f"{where}: path must stay in the setup's folder, with '/' and no colon in its first part")
    try:
        real = (folder / name).resolve()
    except (OSError, ValueError, RuntimeError) as exc:   # a link that leads to itself is a RuntimeError before 3.13
        raise Invalid(f"{where}: cannot read {name!r}: {type(exc).__name__}") from None
    if not real.is_relative_to(folder):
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


def number(row, column, doubts, needed=False):
    """The exact number in a column. None when it is empty, and a doubt when it is needed or no plain number."""
    value = row[column]
    if re.fullmatch(r"-?\d{1,18}(\.\d{1,12})?", value, re.A):
        return Decimal(value)
    if value or needed:
        doubts.append(f"{row.at}: {column} is " + ("not a plain number" if value else "empty"))
    return None


def day(row, column, doubts, needed=False):
    """The date in a column as 2026-11-30, without a time of day that stands behind it. None as for number."""
    value = row[column]
    try:
        if re.fullmatch(r"\d{4}-\d\d-\d\d([T ][0-9:.+Z-]*)?", value, re.A):
            return date.fromisoformat(value[:10]).isoformat()
    except ValueError:
        pass
    if value or needed:
        doubts.append(f"{row.at}: {column} is " + ("not a date such as 2026-11-30" if value else "empty"))
    return None


# --- the policy

def lines(text, a, b):
    """The first and the last line of text[a:b]. A line ends at LF, CRLF or a lone CR, as terms.py counts them."""
    ends = [m.end() for m in re.finditer(r"\r\n|\r|\n", text)]
    return [bisect_right(ends, a) + 1, bisect_right(ends, max(a, b - 1)) + 1]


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
        json.dumps(report, ensure_ascii=False, allow_nan=False).encode()   # what this report could not repeat is refused here
        if report["terms"] != "ontology-terms-report/1" or report["source"]["sha256"] != policy["sha256"]:
            raise Invalid("mentions: this is not a report of terms.py on this policy")
        if report["matching"] != "done":
            raise Invalid("mentions: terms.py did not finish that report, so what it does not list shows nothing")
        used = {k: report["matcher"][k] for k in ("version", "sha256", "vocabularies")}
        if not all(isinstance(x, list) for x in (report["items"], report["skipped"], used["vocabularies"], *(i["candidates"] for i in report["items"]))):
            raise TypeError
        if not re.fullmatch("[0-9a-f]{64}", used["sha256"]) or not isinstance(used["version"], str) or not all(isinstance(v, dict) for v in used["vocabularies"]) \
                or not all(isinstance(x, str) for x in report["skipped"]):
            raise ValueError
        found = {k: [] for k in KINDS if k in kinds.values()}
        for item in report["items"]:
            a, b = item["bytes"]
            if type(a) is not int or type(b) is not int or not 0 <= a < b or raw[a:b] != item["text"].encode("utf-8"):
                raise Invalid(f"mentions: {item['text']!r} does not stand where the report says")
            for kind in {kinds[c["concept"]] for c in item["candidates"] if c["concept"] in kinds}:
                at = len(raw[:a].decode("utf-8"))
                found[kind].append({"text": item["text"], "lines": lines(text, at, at + len(item["text"]))})
    except (ValueError, KeyError, TypeError, AttributeError, RuntimeError) as exc:
        raise Invalid(f"mentions: the report cannot be used: {type(exc).__name__}") from None
    return {"found": found, "matcher": used, "skipped": report["skipped"]}


# --- the run

def check(path):
    try:
        folder = Path(path).resolve().parent
        setup = tomllib.loads(text_of(Path(path).read_bytes(), "the setup"))
    except (OSError, ValueError, RuntimeError) as exc:   # nested too deep is a RuntimeError
        raise Invalid(f"cannot read the setup: {type(exc).__name__}: {str(exc)[:200]}") from None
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
    with localcontext(EXACT):
        orders, loose, unplaced, adrift = join(layout.read(tables, number, day))
        results = [compare(o) for o in orders]
    if not results and not loose:
        raise Invalid("no order line here is billed, so there is nothing to check")
    ids = {r["order_line"] for r in results}
    for p in passages:
        unknown = sorted(set(p["orders"] or ()) - ids)
        if unknown:
            raise Invalid(f"a passage names order line {unknown[0]}, which no invoice line names")
    for r in results:
        r["passages"] = [{k: v for k, v in p.items() if k != "orders"} for p in passages if p["orders"] is None or r["order_line"] in p["orders"]]
    missing = [] if mentions is None else [k for k, v in mentions["found"].items() if not v]
    return {"report": REPORT, "product": setup["product"], "release": setup["release"], "layout": setup["layout"],
            "permitted_by": setup["permitted_by"], "reviewer": setup["reviewer"], "note": NOTE, "files": files,
            "policy": {k: policy[k] for k in ("title", "path", "sha256")}, "mentions": mentions,
            "kinds_not_found": missing, "results": results,
            "invoice_lines_not_compared": [x | {"hold": state(x["holds"])} for x in loose], "holds_not_placed": unplaced,
            "receipts_not_placed": adrift}


def summary(report):
    for r in report["results"]:
        numbers = f"billed {r['billed'] or 'unknown'}" + (f", received {r['received']}" if r["received"] is not None else "")
        yield f"{r['answer'].upper()} order line {r['order_line']}: {numbers}" + (
            f", short by {r['short']}" if r["answer"] == SHORT else "") + f"; hold: {r['hold']}"
        yield from (f"  why: {w}" for w in r["why"])
        yield from (f"  note: {w}" for w in r["notes"])
        yield from (f"  policy, line {p['lines'][0]}, {p['kind']}: {' '.join(p['quote'].split())}" for p in r["passages"])
    for b in report["invoice_lines_not_compared"]:
        yield f"UNKNOWN invoice {b['invoice']} line {b['line']}: {b['why']}; hold: {b['hold']}"
    for h in report["holds_not_placed"]:
        yield f"HOLD NOT PLACED {h['id']} ({h['source']}): {h['why']}"
    for r in report["receipts_not_placed"]:
        yield f"RECEIPT NOT PLACED {r['id']}, {r['kind']} ({r['source']}): it names no order line, so it counts for none"
    for k in report["kinds_not_found"]:
        yield f"NOT FOUND in the policy by the vocabulary: {k}. This does not show that the policy has none." + (
            f" {len(report['mentions']['skipped'])} parts of the policy were not searched." if report["mentions"]["skipped"] else "")
    yield report["note"]


def main(argv=None):
    parser = argparse.ArgumentParser(description="Which billed order lines have enough receipt evidence?")
    parser.add_argument("setup")
    parser.add_argument("--report", required=True)
    args = parser.parse_args(argv)
    try:
        report = check(args.setup)
        body = json.dumps(report, indent=2, ensure_ascii=False) + "\n"
        made = False
        try:
            with open(args.report, "x", encoding="utf-8", newline="\n") as f:
                made = True
                f.write(body)
                f.flush()
                os.fsync(f.fileno())
        except OSError as exc:
            if made:   # after the file is closed, because Windows deletes no open file
                Path(args.report).unlink(missing_ok=True)
            raise Invalid(f"cannot write the report: {type(exc).__name__}") from None
    except Invalid as exc:
        print(f"ERROR {exc}", file=sys.stderr)
        return 2
    for line in summary(report):
        print(line)
    good = all(r["answer"] in (ENOUGH, NOTHING) for r in report["results"]) and not report["invoice_lines_not_compared"]
    return 0 if good else 1


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):   # the same bytes on every computer
        stream.reconfigure(encoding="utf-8", errors=stream.errors)
    sys.exit(main())
