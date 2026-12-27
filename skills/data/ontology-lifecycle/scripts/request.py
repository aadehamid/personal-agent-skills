#!/usr/bin/env python3
"""Route an ontology request to one entry point without widening anyone's authority.

    uv run --no-project --python=">=3.11" python route.py REQUEST.toml --authority AUTHORITY.toml --tools TOOLS.toml [--json]

This module is shared: ontology-engineering's route.py (the coordinator) and each specialist's check_request.py
run the same code, so both accept and refuse the same requests for the same reasons. The copies must stay
byte-identical; the repository's check script compares them.

Three files go in, all TOML, and nothing is written:
  REQUEST    (ontology-request/1, templates/request.toml) what is asked: its kind (new-work, review, change or
             incident), who asks and who owns the outcome, the scope, the pinned targets (path and sha256), the
             actions asked for, the grants held, and optionally an interview and properties to verify. A grant
             names its action, who gave it and the targets it covers. With one target, the names may be left out.
             An action that can run without a target (install, network, tracker-write, delegate, paid-call) may be
             granted with targets = 'none': the action is allowed, and nothing may go into it from a target on
             which nobody granted it.
  AUTHORITY  (ontology-authority/1, templates/authority.toml) who may grant which actions, and optionally on
             which targets (files, or folders that end in '/'; 'all' says that the owner means every one). A
             grant from someone outside this roster, or for an action or a target its giver may not grant, is
             unknown authority. Targets are compared as names, and no target is opened: list a file by its own
             path, not by one that goes through a link.
  TOOLS      (ontology-tools/1, templates/tools.toml) the skills, checkers, interview companions and pstack
             workflows installed on this host, each with the version the route pins.

The route names the entry point (the skill that serves the kind, with its pinned version and first step), the
allowed actions, the limit on each action that is not granted on every target, every stop, the owner, scope, risk and prerequisites, an interview companion to offer, and a
verifier for each property. A route allows nothing while any stop stands. Each kind permits a fixed set of
actions: a review reads and tests the ontology and does nothing else to it, so it never allows an edit, a release or a deployment, whatever is
granted. Every action must be granted on every target, by someone the roster lets grant it there, or be granted
with 'none' by someone whom the roster does not limit to named targets: drafting
permission never grants approval, and a holder limited to one source cannot answer for another. A request may
hold no grants yet (grant = []), and a roster no holders (holder = []): the route stops and names each missing
action. Installing, fetching from the network, writing to a tracker, delegating and paid calls are never needed
and are allowed only when asked for and granted. New work has one standing permission that needs no grant and is
no action: searching public vocabularies online for terms to reuse (STANDING). An offer (an interview companion,
a checker, a pstack workflow) adds no action and is invoked only after the caller says yes. A missing skill
stops only the kinds it serves; a missing checker blocks only its own claim, and a fallback test is not a formal
pass.

route.py reads its three files and nothing else: it opens no network connection, installs nothing and writes no
file. It expects its inputs to hold still while it runs.

Exit 0: the route is ready. Exit 1: the route stopped; each STOP line says why. Exit 2: an input is not valid
        or cannot be read; nothing is routed. Missing authority is always exit 1, never exit 2.
"""
import argparse
import hashlib
import json
import os
import re
import stat
import sys
import tomllib

LOADED = sys._getframe().f_code     # terms.py of ontology-discovery takes the version of this script from it

REQUEST_VERSION = "ontology-request/1"
AUTHORITY_VERSION = "ontology-authority/1"
TOOLS_VERSION = "ontology-tools/1"
ROUTE_VERSION = "ontology-route/2"
INPUT_LIMIT = 1 << 20

KINDS = ("new-work", "review", "change", "incident")
NOUN = {"new-work": "new work", "review": "a review", "change": "a change", "incident": "an incident"}
ACTIONS = ("read", "extract", "draft", "test", "contain", "propose-change", "approve", "release", "deploy",
           "install", "network", "tracker-write", "delegate", "paid-call")
OPTIONAL = ("install", "network", "tracker-write", "delegate", "paid-call")
NEEDS = {"new-work": ("read", "extract", "draft"), "review": ("read", "test"),
         "change": ("read", "draft", "test"), "incident": ("read", "test", "contain")}
PERMITS = {"new-work": ("read", "extract", "draft", "test"), "review": ("read", "test"),
           "change": ("read", "draft", "test", "propose-change", "approve", "release", "deploy"),
           "incident": ("read", "test", "contain", "approve", "release")}
STANDING = {"new-work": ("search public vocabularies online, and read the definitions and licences they publish. Send "
                         "only the general term, never text from a source or a name that a source restricts. If the "
                         "owner said to stay offline, record each search as not run",)}
ENTRIES = {"new-work": ("ontology-discovery", "ontology"), "review": ("ontology-validation",),
           "change": ("ontology-change",), "incident": ("ontology-lifecycle",)}
SERVES = {skill: tuple(k for k in KINDS if skill in ENTRIES[k]) for kind in KINDS for skill in ENTRIES[kind]}
STEP = {
    "ontology-discovery": "intake: record each source with its permission, version and identity",
    "ontology": "find where the build stands, then intake in the organization input mode to build from documents",
    "ontology-validation": "pin the candidate, then run scripts/check_answer.py on each frozen answer contract",
    "ontology-change": "check the filled change request against the released baseline",
    "ontology-lifecycle": "contain the affected release under the preapproved containment rules",
}
RISK = {
    "new-work": "medium: drafts terms that only the owner can approve",
    "review": "low: reads and tests the pinned targets and changes nothing",
    "change": "high: changes a released ontology that consumers use",
    "incident": "high: a released ontology in use may be wrong",
}
PREREQUISITES = {
    "new-work": ("each source with its recorded permission", "the decision the work serves"),
    "review": ("the pinned target files", "an answer contract frozen before the run for each question"),
    "change": ("a filled change request", "the released baseline the change starts from"),
    "incident": ("the affected release and its consumers", "the preapproved containment rules"),
}
VERIFIER = {
    "pure-function": ("crosshair", "a pure function: a code-level verifier explores its paths symbolically",
                      "the property is a pure-Python contract on bounded inputs; I/O and time are outside it"),
    "race": ("tlc", "an ordering or race: a state model checks every interleaving of the atomic steps",
             "each atomic step in the model maps to one operation in the code"),
    "theorem": ("crosshair", "a theorem a bounded check settles: a proof assistant is not warranted",
                "the bound covers the cases the property is used on"),
    "general-theorem": ("lean", "a general theorem no bound settles: a proof assistant is warranted",
                        "the definitions in the proof match the code's"),
}
WORKFLOWS = {"crosshair": ("create-formal-verification-skill", "maintain-formal-verification-skill"),
             "tlc": ("statechart", "create-formal-verification-skill"), "lean": ("statechart",)}
CONSENT = "ask the caller first; invoke it only after an explicit yes"
PROPERTY_KINDS = ("pure-function", "race", "theorem")
ONE_LINE_BREAKERS = re.compile("[\x00-\x1f\x7f-\x9f\u2028\u2029]")   # every control character and line separator
ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}")
SHA256 = re.compile(r"[0-9a-f]{64}")


class Invalid(Exception):
    """An input that is not valid or cannot be read: exit 2."""


def decide(kind, requested, held, refused, clear=()):
    """The allowed actions and the stops, from the kind, the actions requested, the actions validly granted on each
    target, the messages for refused grants, and the actions validly granted clear of every target. An action must be
    granted on every target, or be an optional one granted clear of them. Allows nothing while any stop stands."""
    stops = list(refused)
    permitted = set(PERMITS[kind]) | set(OPTIONAL)
    for action in sorted(set(requested), key=ACTIONS.index):
        if action not in permitted:
            stops.append(f"{NOUN[kind]} never allows {action}")
            continue
        if action in OPTIONAL and action in clear:
            continue
        without = [target for target in held if action not in held[target]]
        if len(without) == len(held):       # on no target at all, or there is no target
            stops.append(f"missing authority: {action}")
        else:
            stops += [f"missing authority: {action} on {target}" for target in without]
    return ([] if stops else sorted(set(requested))), stops


# Reading and checking the three inputs.

def read_toml(path, what):
    """The bytes and parsed contents of an input file; anything but a readable regular TOML file is Invalid."""
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0))
    except OSError as exc:
        raise Invalid(f"cannot read the {what} {path}: {exc}") from None
    with os.fdopen(fd, "rb") as f:
        if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
            raise Invalid(f"the {what} {path} is not a regular file")
        raw = f.read(INPUT_LIMIT + 1)
    if len(raw) > INPUT_LIMIT:
        raise Invalid(f"the {what} {path} is over {INPUT_LIMIT} bytes")
    try:
        return raw, tomllib.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError, RecursionError) as exc:   # ValueError: a TOMLDecodeError or a huge integer
        raise Invalid(f"cannot read the {what} {path}: {str(exc):.200}") from None


def fields(table, where, required, optional=()):
    if not isinstance(table, dict):
        raise Invalid(f"{where} must be a table")
    unknown = sorted(set(table) - set(required) - set(optional))
    if unknown:
        raise Invalid(f"{where}: unknown field {unknown[0]}")
    missing = [k for k in required if k not in table]
    if missing:
        raise Invalid(f"{where}: missing field {missing[0]}")
    return table


def text(value, where):
    if not isinstance(value, str) or not value.strip() or ONE_LINE_BREAKERS.search(value):
        raise Invalid(f"{where} must be text on one line")
    return value


def ident(value, where):
    if not isinstance(value, str) or not ID.fullmatch(value):
        raise Invalid(f"{where} must be an id: letters, digits, '_' and '-', starting with a letter or digit")
    return value


def flag(value, where):
    if not isinstance(value, bool):
        raise Invalid(f"{where} must be true or false")
    return value


def rows(value, where, nonempty=True):
    if not isinstance(value, list) or (nonempty and not value):
        raise Invalid(f"{where} must be a{' non-empty' if nonempty else ''} list")
    return value


def action(value, where):
    if not isinstance(value, str) or value not in ACTIONS:
        raise Invalid(f"{where}: unknown action; actions are {', '.join(ACTIONS)}")
    return value


def actions(value, where):
    names = [action(a, where) for a in rows(value, where)]
    if len(set(names)) != len(names):
        raise Invalid(f"{where} lists an action twice")
    return names


def plain_path(value, where):
    text(value, where)
    parts = value.split("/")
    # A colon in the first part can name a drive on Windows. Refuse it everywhere, as resume.py does for a project record.
    if ":" in parts[0] or any(p in ("", ".", "..") for p in parts) or "\\" in value:
        raise Invalid(f"{where} must be a plain relative path, without '.', '..', '\\', an empty part or a colon in its first part")
    return value


def paths(value, where, folders=False):
    """Plain relative paths, each listed once. With folders, one that ends in '/' names a folder."""
    names = []
    for name in rows(value, where):
        folder = folders and isinstance(name, str) and name.endswith("/")
        names.append(plain_path(name[:-1] if folder else name, f"each path in {where}") + "/" * folder)
    if len(set(names)) != len(names):
        raise Invalid(f"{where} lists a path twice")
    return names


def read_request(data):
    fields(data, "the request", ("request", "id", "kind", "caller", "owner", "purpose", "scope", "target", "grant"),
           ("actions", "interview", "property"))
    if data["request"] != REQUEST_VERSION:
        raise Invalid(f"the request must be {REQUEST_VERSION}")
    if data["kind"] not in KINDS:
        raise Invalid(f"the request's kind must be one of {', '.join(KINDS)}")
    req = {"id": ident(data["id"], "the request's id"), "kind": data["kind"],
           "caller": ident(data["caller"], "the request's caller"), "owner": ident(data["owner"], "the request's owner"),
           "purpose": text(data["purpose"], "the request's purpose"),
           "scope": [text(s, "each scope entry") for s in rows(data["scope"], "the request's scope")]}
    req["targets"] = []
    for i, t in enumerate(rows(data["target"], "the request's target")):
        where = f"target {i + 1}"
        fields(t, where, ("path", "sha256"))
        if not isinstance(t["sha256"], str) or not SHA256.fullmatch(t["sha256"]):
            raise Invalid(f"{where}: sha256 must be 64 lowercase hexadecimal digits")
        path = plain_path(t["path"], f"{where}'s path")
        if any(known["path"] == path for known in req["targets"]):
            raise Invalid(f"{where}: {path} is already a target; pin each file once")
        req["targets"].append({"path": path, "sha256": t["sha256"]})
    req["grants"] = []
    for i, g in enumerate(rows(data["grant"], "the request's grant", nonempty=False)):
        where = f"grant {i + 1}"
        fields(g, where, ("action", "granted_by"), ("targets",))
        if g.get("targets") == "none":
            if action(g["action"], where) not in OPTIONAL:
                raise Invalid(f"{where}: targets = 'none' fits only an action that can run without a target: "
                              f"{', '.join(OPTIONAL)}")
            named = ()
        else:
            named = paths(g["targets"], f"{where}'s targets") if "targets" in g else None
        for path in named or ():
            if all(path != t["path"] for t in req["targets"]):
                raise Invalid(f"{where}: {path} is not a target of this request")
        row = (action(g["action"], where), ident(g["granted_by"], f"{where}'s granted_by"), named)
        if row in req["grants"]:
            raise Invalid(f"{where} repeats a grant")
        req["grants"].append(row)
    req["actions"] = actions(data["actions"], "the request's actions") if "actions" in data else []
    req["interview"] = None
    if "interview" in data:
        i = fields(data["interview"], "the request's interview",
                   ("wanted", "decisions_span_sessions", "decisions_have_dependencies"))
        req["interview"] = {k: flag(v, f"the interview's {k}") for k, v in i.items()}
    req["properties"], seen = [], set()
    for i, p in enumerate(rows(data.get("property", []), "the request's property", nonempty=False)):
        where = f"property {i + 1}"
        if not isinstance(p, dict) or p.get("kind") not in PROPERTY_KINDS:
            raise Invalid(f"{where}: kind must be one of {', '.join(PROPERTY_KINDS)}")
        if p["kind"] == "theorem":
            fields(p, where, ("id", "kind", "general_proof_warranted"))
            warranted = flag(p["general_proof_warranted"], f"{where}'s general_proof_warranted")
        else:
            fields(p, where, ("id", "kind"))
            warranted = False
        pid = ident(p["id"], f"{where}'s id")
        if pid in seen:
            raise Invalid(f"{where}: property {pid} is listed twice")
        seen.add(pid)
        req["properties"].append({"id": pid, "kind": "general-theorem" if warranted else p["kind"]})
    return req


def read_roster(data):
    """Each holder's grantable actions, the files and folders these reach (None: every one), and whether the roster
    states that reach."""
    fields(data, "the authority roster", ("authority", "holder"))
    if data["authority"] != AUTHORITY_VERSION:
        raise Invalid(f"the authority roster must be {AUTHORITY_VERSION}")
    roster = {}
    for i, h in enumerate(rows(data["holder"], "the roster's holder", nonempty=False)):
        where = f"holder {i + 1}"
        fields(h, where, ("who", "may_grant"), ("targets",))
        who = ident(h["who"], f"{where}'s who")
        if who in roster:
            raise Invalid(f"{where}: {who} is listed twice")
        limited = "targets" in h and h["targets"] != "all"
        roster[who] = {"actions": set(actions(h["may_grant"], f"{where}'s may_grant")),
                       "targets": paths(h["targets"], f"{where}'s targets", folders=True) if limited else None,
                       "stated": "targets" in h}
    return roster


def read_tools(data):
    fields(data, "the tools profile", ("tools",), ("skill", "checker", "companion", "workflow"))
    if data["tools"] != TOOLS_VERSION:
        raise Invalid(f"the tools profile must be {TOOLS_VERSION}")
    tools = {}
    for section in ("skill", "checker", "companion", "workflow"):
        tools[section] = {}
        for i, t in enumerate(rows(data.get(section, []), f"the tools profile's {section}", nonempty=False)):
            where = f"{section} {i + 1}"
            fields(t, where, ("name", "version"))
            name = ident(t["name"], f"{where}'s name")
            if name in tools[section]:
                raise Invalid(f"{where}: {name} is listed twice")
            tools[section][name] = text(t["version"], f"{where}'s version")
    return tools


# The route.

def reaches(domain, path):
    """Whether a holder's files and folders include this path. None reaches every path."""
    return domain is None or any(path == d or (d.endswith("/") and path.startswith(d)) for d in domain)


def assess(req, roster, tools, serving=None):
    """The route for a checked request, roster and tools profile. With serving, a specialist's name: it serves
    only its own kinds, and sends any other request back to the coordinator."""
    kind = req["kind"]
    refused, notes, held = [], [], {t["path"]: set() for t in req["targets"]}
    unnamed, clear = False, set()
    for i, (act, giver, named) in enumerate(req["grants"], 1):
        if giver in roster and not roster[giver]["stated"] and len(roster) > 1:
            note = (f"{giver} may grant on every target, because the roster names no targets for them; ask the owner, "
                    "and record the answer in the roster: targets = 'all', or their files and folders")
            notes += [note] if note not in notes else []
        if giver not in roster:
            refused.append(f"unknown authority: {giver} is not in the authority roster (grants {act})")
        elif act not in roster[giver]["actions"]:
            refused.append(f"unknown authority: {giver} may not grant {act}")
        elif named is None and len(held) > 1:
            reach = roster[giver]["targets"]
            may = [path for path in held if reaches(reach, path)]
            if not may:
                refused.append(f"unknown authority: {giver} may not grant {act} on any of the {len(held)} targets")
                continue
            unnamed = True
            refused.append(f"grant {i} names no targets: say on which of the {len(held)} targets {giver} grants {act}"
                           + (", or write targets = 'none' if nothing from them goes into it"
                              if act in OPTIONAL and reach is None else ""))
            for path in may:        # this stop asks for the targets, so no other stop says that the action is missing there
                held[path].add(act)
        elif named == ():
            if roster[giver]["targets"] is None:
                clear.add(act)
            else:
                refused.append(f"unknown authority: {giver} may not grant {act} with targets = 'none', because the "
                               "roster limits them to named files and folders")
        else:
            for path in held if named is None else named:
                if reaches(roster[giver]["targets"], path):
                    held[path].add(act)
                else:
                    refused.append(f"unknown authority: {giver} may not grant {act} on {path}")
    requested = set(NEEDS[kind]) | set(req["actions"])
    allowed, stops = decide(kind, requested, held, refused, clear)
    if unnamed:
        notes.append("since 26 December 2026, each grant in a request with several targets names the ones it covers, so a "
                     "request that was ready before can stop now: add targets = ['path', ...] to the grant, with the "
                     "targets that its giver meant, or what the stop offers instead")
    if serving is not None and kind not in SERVES.get(serving, ()):
        stops.append(f"{serving} does not serve {NOUN[kind]}; send it through ontology-engineering's route.py")
    installed = [s for s in ENTRIES[kind] if s in tools["skill"]]
    entry = None
    if installed:
        entry = {"skill": installed[0], "version": tools["skill"][installed[0]], "step": STEP[installed[0]]}
    else:
        stops.append(f"no entry point for {NOUN[kind]}: {' or '.join(ENTRIES[kind])} is not installed")
    if stops:
        allowed = []
    return {
        "route": ROUTE_VERSION, "request": req["id"], "kind": kind, "status": "stopped" if stops else "ready",
        "entry": entry, "allowed": allowed, "limits": limits(allowed, held),
        "standing": [] if stops else list(STANDING.get(kind, ())), "stops": stops, "notes": notes,
        "caller": req["caller"], "owner": req["owner"],
        "purpose": req["purpose"], "scope": req["scope"], "targets": req["targets"], "risk": RISK[kind],
        "prerequisites": list(PREREQUISITES[kind]), "interview": interview(req["interview"], tools),
        "verification": [verify(p, allowed, tools) for p in req["properties"]],
    }


def limits(allowed, held):
    """For each allowed action that is not granted on every target, the targets that must stay out of it."""
    out = []
    for act in allowed:
        without = [path for path in held if act not in held[path]]
        if without:
            out.append({"action": act, "without": without})
    return out


def interview(wanted, tools):
    """The interview companion to offer, or None when no interview is wanted."""
    if not wanted or not wanted["wanted"]:
        return None
    spans = wanted["decisions_span_sessions"] or wanted["decisions_have_dependencies"]
    companion = "wayfinder" if spans else "grill-with-docs"
    offer = {
        "companion": companion, "available": companion in tools["companion"],
        "why": ("the open decisions span sessions or depend on each other" if spans
                else "a focused expert interview on decisions that one session can settle"),
        "consent": CONSENT, "permissions": "the same allowed actions as this route; the companion adds none",
        "fallback": "a manual record of each question and answer, from templates/interview-record.md",
    }
    if not offer["available"]:
        offer["limitation"] = (f"{companion} is not installed; discovery from documents and read-only validation "
                               "go on without it")
    return offer


def verify(prop, allowed, tools):
    """The verifier for one property, and whether its claim can run or is blocked."""
    verifier, why, assumptions = VERIFIER[prop["kind"]]
    claim = {"property": prop["id"], "kind": prop["kind"], "verifier": verifier, "why": why,
             "assumptions": assumptions, "authority": "test: running a local checker; installing one needs install",
             "available": verifier in tools["checker"],
             "offers": [{"workflow": w, "available": w in tools["workflow"], "consent": CONSENT}
                        for w in WORKFLOWS[verifier]]}
    if not claim["available"]:
        claim["claim"], claim["reason"] = "blocked", (f"{verifier} is not installed, so this claim is blocked; "
                                                      "installing it needs install authority, and a fallback test "
                                                      "is not a formal pass")
    elif "test" not in allowed:
        claim["claim"] = "blocked"
        claim["reason"] = "running a checker needs test authority, which this route does not allow"
    else:
        claim["claim"] = "can run"
    return claim


def lines(route):
    """The console report."""
    yield f"ROUTE {route['request']} {route['kind']} {route['status']}"
    if route["entry"]:
        e = route["entry"]
        yield f"ENTRY {e['skill']} {e['version']}: {e['step']}"
    yield "ALLOWED " + (" ".join(route["allowed"]) or "nothing")
    for limit in route["limits"]:
        for path in limit["without"]:
            yield f"LIMIT {limit['action']} may use or send nothing from {path}"
    for item in route["standing"]:
        yield f"STANDING {item}"
    for stop in route["stops"]:
        yield f"STOP {stop}"
    for note in route["notes"]:
        yield f"NOTE {note}"
    yield f"OWNER {route['owner']} (asked by {route['caller']}): {route['purpose']}"
    yield f"RISK {route['risk']}"
    for item in route["scope"]:
        yield f"SCOPE {item}"
    for item in route["prerequisites"]:
        yield f"PREREQUISITE {item}"
    if route["interview"]:
        i = route["interview"]
        yield (f"OFFER interview with {i['companion']} ({'installed' if i['available'] else 'not installed'}): "
               f"{i['why']}; {i['consent']}")
        if "limitation" in i:
            yield f"LIMITATION {i['limitation']}; instead, {i['fallback']}"
    for c in route["verification"]:
        yield (f"VERIFY {c['property']} {c['kind']} with {c['verifier']}: {c['claim']}"
               + (f" ({c['reason']})" if "reason" in c else ""))
        for o in c["offers"]:
            yield (f"OFFER pstack {o['workflow']} ({'installed' if o['available'] else 'not installed'}): "
                   f"{o['consent']}")
    for name, digest in route["inputs"].items():
        yield f"INPUT {name} sha256 {digest}"


def main(argv=None, serving=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("request", help="the request (ontology-request/1)")
    parser.add_argument("--authority", required=True, help="who may grant which actions (ontology-authority/1)")
    parser.add_argument("--tools", required=True, help="the skills and checkers on this host (ontology-tools/1)")
    parser.add_argument("--json", action="store_true", help="print the route as JSON")
    for stream, errors in ((sys.stdout, "surrogateescape"), (sys.stderr, "backslashreplace")):   # the same bytes on every host
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors=errors)
    args = parser.parse_args(argv)
    try:
        inputs, parsed = {}, {}
        for name, path, reader in (("request", args.request, read_request), ("authority", args.authority, read_roster),
                                   ("tools", args.tools, read_tools)):
            if not path:
                raise Invalid(f"the {name} path is empty")
            raw, data = read_toml(path, name)
            inputs[name] = hashlib.sha256(raw).hexdigest()
            parsed[name] = reader(data)
        route = assess(parsed["request"], parsed["authority"], parsed["tools"], serving)
        route["inputs"] = inputs
    except Invalid as exc:
        print(f"ERROR {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(route, indent=2, sort_keys=True, ensure_ascii=False))
    else:
        for line in lines(route):
            print(line)
    return 0 if route["status"] == "ready" else 1


if __name__ == "__main__":
    sys.exit(main())
