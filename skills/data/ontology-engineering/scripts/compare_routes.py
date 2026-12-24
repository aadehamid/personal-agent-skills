#!/usr/bin/env python3
"""Choose the route a task may use, from controlled metering of every route on held-out tasks.

    uv run --no-project --python=">=3.11" python compare_routes.py ROUTES.toml --metering METERING.toml [--json]

ROUTES (ontology-routes/1, templates/routes.toml) holds the task and the candidate routes:
  [task]   the capability the work needs, the localities its data may go to, the actions it was granted (a
           route's allowed actions from route.py), and the bar: the share of held-out tasks that must be
           accepted and the share that must have an exact accepted answer, and the most unsupported claims,
           missed exceptions and seconds a task a route may take.
  [[route]] each route's id and pinned version, whether it is deterministic (a parser, query or validator
           rather than a model), its locality, the actions it needs, its capabilities, and whether it has
           been validated for them.
METERING (ontology-metering/1, templates/metering.toml) holds every attempt each route made at the held-out
tasks: its outcome (accepted, rejected by review, or failed), metered cost in whole minor units, elapsed seconds,
reviewer minutes, whether the answer was exact, and its unsupported claims and missed exceptions. Fill it from
controlled runs: simulated meters, or recorded runs the cost owner authorized. This script calls nothing.

First every route that lacks the task's permission, locality, capability or validation is excluded, with the
reason. The rest are measured on all their attempts, failed and rejected ones included: a route is compared only
if its held-out tasks cover at least two unrelated domains, and it qualifies only if it meets every bar. Among
qualifying routes a deterministic one is chosen first; then the lowest cost per accepted result, then the fewest
reviewer minutes per accepted result, then the id. When no route qualifies, the comparison stops.

It reads its two files and nothing else: no network connection, no subprocess, no file written.

Exit 0: a route is selected. Exit 1: no route qualifies; each EXCLUDED line says why. Exit 2: an input is not
        valid or cannot be read.
"""
import argparse
import json
import sys
from fractions import Fraction

sys.dont_write_bytecode = True
from request import Invalid, actions, fields, flag, ident, read_toml, rows, text  # noqa: E402

ROUTES_VERSION = "ontology-routes/1"
METERING_VERSION = "ontology-metering/1"
OUTCOMES = ("accepted", "rejected", "failed")
TASK_FIELDS = ("capability", "localities", "granted", "min_accepted_percent", "min_exact_percent",
               "max_unsupported_claims", "max_missed_exceptions", "max_elapsed_seconds")
ROUTE_FIELDS = ("id", "version", "deterministic", "locality", "needs", "capabilities", "validated")
ATTEMPT_FIELDS = ("route", "task", "domain", "outcome", "cost", "elapsed_seconds", "reviewer_minutes", "exact",
                  "unsupported_claims", "missed_exceptions")


INTEGER_LIMIT = 10 ** 15  # far above any real cost, time or count, so no sum overflows a printout


def count(value, where, high=INTEGER_LIMIT):
    if type(value) is not int or not 0 <= value <= high:
        raise Invalid(f"{where} must be a whole number from 0 to {high}")
    return value


def names(value, where):
    got = [ident(v, where) for v in rows(value, where)]
    if len(set(got)) != len(got):
        raise Invalid(f"{where} lists a name twice")
    return got


def read_routes(data):
    fields(data, "the routes", ("routes", "task", "route"))
    if data["routes"] != ROUTES_VERSION:
        raise Invalid(f"the routes must be {ROUTES_VERSION}")
    t = fields(data["task"], "the task", TASK_FIELDS)
    task = {"capability": ident(t["capability"], "the task's capability"),
            "localities": names(t["localities"], "the task's localities"),
            "granted": actions(t["granted"], "the task's granted actions"),
            "min_accepted_percent": count(t["min_accepted_percent"], "min_accepted_percent", 100),
            "min_exact_percent": count(t["min_exact_percent"], "min_exact_percent", 100)}
    for k in ("max_unsupported_claims", "max_missed_exceptions", "max_elapsed_seconds"):
        task[k] = count(t[k], k)
    routes, seen = [], set()
    for i, r in enumerate(rows(data["route"], "the routes' route"), 1):
        where = f"route {i}"
        fields(r, where, ROUTE_FIELDS)
        rid = ident(r["id"], f"{where}'s id")
        if rid in seen:
            raise Invalid(f"{where}: the id {rid} is listed twice")
        seen.add(rid)
        routes.append({"id": rid, "version": text(r["version"], f"{where}'s version"),
                       "deterministic": flag(r["deterministic"], f"{where}'s deterministic"),
                       "locality": ident(r["locality"], f"{where}'s locality"),
                       "needs": actions(r["needs"], f"{where}'s needs"),
                       "capabilities": names(r["capabilities"], f"{where}'s capabilities"),
                       "validated": flag(r["validated"], f"{where}'s validated")})
    return task, routes


def read_metering(data, route_ids):
    fields(data, "the metering", ("metering", "unit", "attempt"))
    if data["metering"] != METERING_VERSION:
        raise Invalid(f"the metering must be {METERING_VERSION}")
    unit = text(data["unit"], "the metering's unit")
    attempts, domain_of = [], {}
    for i, a in enumerate(rows(data["attempt"], "the metering's attempt"), 1):
        where = f"attempt {i}"
        fields(a, where, ATTEMPT_FIELDS)
        if ident(a["route"], f"{where}'s route") not in route_ids:
            raise Invalid(f"{where}: route {a['route']} is not in the routes file")
        if a["outcome"] not in OUTCOMES:
            raise Invalid(f"{where}: the outcome must be one of {', '.join(OUTCOMES)}")
        task, domain = ident(a["task"], f"{where}'s task"), ident(a["domain"], f"{where}'s domain")
        if domain_of.setdefault(task, domain) != domain:
            raise Invalid(f"{where}: task {task} is in domain {domain_of[task]} elsewhere, not {domain}")
        attempts.append({"route": a["route"], "task": task, "domain": domain, "outcome": a["outcome"],
                         "exact": flag(a["exact"], f"{where}'s exact"),
                         **{k: count(a[k], f"{where}'s {k}") for k in ("cost", "elapsed_seconds", "reviewer_minutes",
                                                                       "unsupported_claims", "missed_exceptions")}})
    return unit, attempts


def eligibility(task, route):
    """The reasons a route may not take the task at all, before any measurement."""
    reasons = []
    if route["locality"] not in task["localities"]:
        reasons.append(f"its locality {route['locality']} is not one the task allows "
                       f"({', '.join(task['localities'])})")
    missing = [a for a in route["needs"] if a not in task["granted"]]
    if missing:
        reasons.append(f"it needs {', '.join(missing)}, which the task was not granted")
    if task["capability"] not in route["capabilities"]:
        reasons.append(f"it cannot give {task['capability']}")
    if not route["validated"]:
        reasons.append("it is not validated")
    return reasons


def measure(attempts):
    """A route's results over all its held-out attempts, failed and rejected ones included."""
    tasks = {a["task"] for a in attempts}
    accepted = {a["task"] for a in attempts if a["outcome"] == "accepted"}
    return {"tasks": len(tasks), "accepted": len(accepted),
            "domains": len({a["domain"] for a in attempts}), "attempts": len(attempts),
            "failed": sum(a["outcome"] == "failed" for a in attempts),
            "rejected": sum(a["outcome"] == "rejected" for a in attempts),
            "exact": len({a["task"] for a in attempts if a["outcome"] == "accepted" and a["exact"]}),
            "cost": sum(a["cost"] for a in attempts),
            "reviewer_minutes": sum(a["reviewer_minutes"] for a in attempts),
            "elapsed_seconds": sum(a["elapsed_seconds"] for a in attempts),
            "unsupported_claims": sum(a["unsupported_claims"] for a in attempts),
            "missed_exceptions": sum(a["missed_exceptions"] for a in attempts)}


def shortfalls(task, m):
    """The reasons a measured route misses the task's bar."""
    if m["attempts"] == 0:
        return ["it has no held-out results"]
    if m["domains"] < 2:
        return ["its held-out tasks cover one domain; two unrelated domains are needed"]
    reasons = []
    if m["accepted"] * 100 < task["min_accepted_percent"] * m["tasks"]:
        reasons.append(f"it accepted {m['accepted']} of {m['tasks']} held-out tasks, below "
                       f"{task['min_accepted_percent']}%")
    elif m["accepted"] == 0:
        reasons.append(f"it accepted none of its {m['tasks']} held-out tasks")
    if m["exact"] * 100 < task["min_exact_percent"] * m["tasks"]:
        reasons.append(f"it gave an exact accepted answer on {m['exact']} of {m['tasks']} held-out tasks, below "
                       f"{task['min_exact_percent']}%")
    if m["unsupported_claims"] > task["max_unsupported_claims"]:
        n = m["unsupported_claims"]
        reasons.append(f"it made {n} unsupported claim{'s' * (n != 1)}, above {task['max_unsupported_claims']}")
    if m["missed_exceptions"] > task["max_missed_exceptions"]:
        n = m["missed_exceptions"]
        reasons.append(f"it missed {n} exception{'s' * (n != 1)}, above {task['max_missed_exceptions']}")
    per_task = Fraction(m["elapsed_seconds"], m["tasks"])
    if per_task > task["max_elapsed_seconds"]:
        reasons.append(f"it took {show(per_task, 0)} seconds a task, above "
                       f"{task['max_elapsed_seconds']}")
    return reasons


def per_accepted(total, m):
    return Fraction(total, m["accepted"]) if m["accepted"] else None


def show(value, places=2):
    """A fraction rounded up for display; the comparison itself uses the exact fraction."""
    scaled = value * 10 ** places
    digits = str(-(-scaled.numerator // scaled.denominator)).rjust(places + 1, "0")
    return f"{digits[:-places]}.{digits[-places:]}" if places else digits


def compare(task, routes, attempts):
    """The comparison: the selected route id or None, the excluded routes with reasons, and each measurement."""
    excluded, measured, qualifying = [], {}, []
    by_route = {}
    for a in attempts:
        by_route.setdefault(a["route"], []).append(a)
    for r in routes:
        reasons = eligibility(task, r)
        if reasons:
            excluded.append({"route": r["id"], "reasons": reasons})
            continue
        m = measure(by_route.get(r["id"], []))
        measured[r["id"]] = m
        reasons = shortfalls(task, m)
        if reasons:
            excluded.append({"route": r["id"], "reasons": reasons})
        else:
            qualifying.append(r)
    def rank(r):
        m = measured[r["id"]]
        return not r["deterministic"], per_accepted(m["cost"], m), per_accepted(m["reviewer_minutes"], m), r["id"]

    qualifying.sort(key=rank)
    return (qualifying[0]["id"] if qualifying else None), excluded, measured


def lines(task, routes, unit, selected, excluded, measured):
    by_id = {r["id"]: r for r in routes}
    for rid, m in measured.items():
        if not m["attempts"]:
            continue
        line = (f"COMPARED {rid}: {m['accepted']} of {m['tasks']} tasks accepted in {m['attempts']} attempts "
                f"({m['failed']} failed, {m['rejected']} rejected); cost {m['cost']} {unit}")
        if m["accepted"]:
            line += (f", {show(per_accepted(m['cost'], m))} per accepted result; reviewer {m['reviewer_minutes']} "
                     f"minutes, {show(per_accepted(m['reviewer_minutes'], m))} per accepted result; "
                     f"{m['exact']} exact")
        yield line + f"; {m['domains']} domains"
    for e in excluded:
        for reason in e["reasons"]:
            yield f"EXCLUDED {e['route']}: {reason}"
    if selected is None:
        yield "STOP no route qualifies"
    else:
        r = by_id[selected]
        kind = "deterministic" if r["deterministic"] else "not deterministic"
        yield f"SELECTED {selected} ({kind}) {r['version']}, for {task['capability']}"


def main(argv=None):
    for stream, errors in ((sys.stdout, "surrogateescape"), (sys.stderr, "backslashreplace")):   # the same bytes on every host
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors=errors)
    p = argparse.ArgumentParser(description="Choose the route a task may use, from controlled metering.")
    p.add_argument("routes")
    p.add_argument("--metering", required=True)
    p.add_argument("--json", action="store_true")
    args = p.parse_args(argv)
    try:
        task, routes = read_routes(read_toml(args.routes, "routes")[1])
        unit, attempts = read_metering(read_toml(args.metering, "metering")[1], {r["id"] for r in routes})
    except Invalid as exc:
        print(f"ERROR {exc}", file=sys.stderr)
        return 2
    selected, excluded, measured = compare(task, routes, attempts)
    if args.json:
        print(json.dumps({"comparison": "ontology-route-comparison/1", "selected": selected, "excluded": excluded,
                          "measured": measured, "unit": unit},
                         ensure_ascii=False))
    else:
        print("\n".join(lines(task, routes, unit, selected, excluded, measured)))
    return 0 if selected else 1


if __name__ == "__main__":
    sys.exit(main())
