#!/usr/bin/env python3
"""Report the readiness of each intended use of a candidate, from answer-check evidence on its exact digests.

Run: uv run --no-project --python=">=3.11" --with rdflib python check_readiness.py --profile <readiness.toml>
     --evidence <report.json> [--evidence ...] [--exceptions <exceptions.toml>] [--authorization <authorization.toml>]
     [--as-of YYYY-MM-DD] [--report <readiness-report.json>] <candidate>...

check_answer.py checks one contract at a time. This script weighs those reports for each use the profile names and
gives each use one status:
  blocked                  a use has no held-out case, or a critical or held-out check did not pass
  pilot-only               every required check passes, but a noncritical check did not pass and no valid
                           exception excuses it
  ready-for-authorization  every required check passes and every noncritical check passes or is excused
  authorized               ready for authorization, and a recorded authorization names this use, this baseline
                           and these exact candidate digests
Passing checks never authorize a use: only the authorization record does, and it never lifts a blocked use.

It reads no candidate RDF; it needs rdflib only because it reads each contract with check_answer.py. It hashes the
candidates, the profile, and each contract and its query, and counts a report result only when it was produced from
those exact bytes, with each candidate read in the same format and against the same base IRI (its name and folder
decide both, and the same bytes elsewhere can hold other triples). A report must have the shape check_answer.py
writes (its parse_report): one unambiguous JSON value with every field in its place, an exit that agrees with its
results, one list of candidates, and a format each candidate's path selects. A result from the current contract
and query must carry the contract's fields and the remedy check_answer.py gives, and a pass must be the verdict
check_answer.py's own judgement gives for the observations it records (its recorded_problem). This check relies on
these fields of a result: its question, contract and query digests and status, each candidate's digests, format
and base IRI, and for a current pass its observations and contract fields. A report edited so that those fields
agree with each other cannot be told from a genuine one, so produce the evidence you rely on with check_answer.py
yourself.

The outcome of a check is pass, fail or blocked from its results, or the reason none counts: missing-evidence,
stale-evidence (the contract or query changed after the run),
changed-digest (the run read other candidate content or the same bytes in another context, or a candidate
changed during it) or conflicting-evidence
(results that count disagree).

The profile is a TOML file, frozen before evaluation:
  profile      "readiness/1"
  basis        who agreed the profile and when
  [[use]]      one table per intended use, with exactly these keys:
    id           the use's name
    critical     contract files, relative to the profile, whose checks must pass
    held_out     contract files for held-out cases, kept out of the build and labelled independently; they must
                 pass, and a use with none is blocked
    noncritical  contract files that, when they do not pass, an exception may excuse
A contract file may serve several uses, but only one role in each use. One question has one contract file.

The exceptions file holds exceptions = "readiness-exceptions/1" and one [[exception]] table each, with question,
use, owner, justification, impact, mitigation and retest_trigger (non-empty strings), expires (a TOML date; the
exception holds through that day) and candidate_sha256 (the digests it was granted for). An exception counts only
for a noncritical check of its use, through its expiry date, on exactly those digests. Every check outcome other
than pass counts as not passing, a missing or stale report included. IDs compare exactly, spaces included.

The authorization file holds authorization = "readiness-authorization/1", who, words and recorded_in (the owner's
recorded decision), uses (the use IDs it authorizes), baseline_sha256 and candidate_sha256. The baseline digest
covers the profile's bytes and the digest of every contract and query it lists, so changing what a check asks, under
the same file names, makes an authorization stale. check_readiness.py prints it and writes it to its report.

Exit 0: every use is ready for authorization or authorized. Exit 1: a use is blocked or pilot only. Exit 2: an
input cannot be read; the ERROR line says which.
"""
import argparse
import os
from collections import Counter
import hashlib
import json
import platform
import re
import sys
import tomllib
from datetime import date, datetime, timezone
from pathlib import Path

from check_answer import (Invalid, check_report_path, parse_context, parse_report, read_contract, recorded_problem,
                          refuse_repeated_candidates, write_report)
from readiness import OUT_OF_SCOPE, STATUSES, check_outcome, exception_state, identity, judge_use, same_digests

PROFILE_VERSION = "readiness/1"
EXCEPTIONS_VERSION = "readiness-exceptions/1"
AUTHORIZATION_VERSION = "readiness-authorization/1"
REPORT_VERSION = "readiness-report/1"
ROLES = {"critical": "critical", "held_out": "held-out", "noncritical": "noncritical"}
EXCEPTION_TEXT = ("question", "use", "owner", "justification", "impact", "mitigation", "retest_trigger")
AUTHORIZATION_TEXT = ("who", "words", "recorded_in")
SHA256 = re.compile(r"[0-9a-f]{64}")


def digest(path, what):
    try:
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()
    except (OSError, ValueError) as exc:
        raise Invalid(f"cannot read {what} {path}: {exc}") from None


def read_toml(path, what):
    try:
        return tomllib.loads(Path(path).read_bytes().decode("utf-8"))
    except Exception as exc:
        raise Invalid(f"cannot read {what} {path}: {exc}") from None


def refuse_unknown(data, allowed, where):
    unknown = sorted(set(data) - set(allowed))
    if unknown:
        raise Invalid(f"{where}: unknown keys: {', '.join(unknown)}")


def text(data, key, where):
    if key not in data:
        raise Invalid(f"{where}: missing {key}")
    value = data[key]
    if not isinstance(value, str) or not value.strip():
        raise Invalid(f"{where} has no {key}")
    return value


def digest_list(data, key, where):
    value = data.get(key)
    if not isinstance(value, list) or not value or not all(isinstance(d, str) and SHA256.fullmatch(d) for d in value):
        raise Invalid(f"{where}: {key} must be a non-empty list of SHA-256 digests in lower-case hex")
    return value


def read_profile(path):
    """The profile's uses, its digest, and for each contract file it names, the question, contract and query digests.

    The digest is taken from the same bytes that were parsed, so it names exactly the profile that was read.
    """
    try:
        raw = Path(path).read_bytes()
        data = tomllib.loads(raw.decode("utf-8"))
    except Exception as exc:
        raise Invalid(f"cannot read profile {path}: {exc}") from None
    refuse_unknown(data, ("profile", "basis", "use"), f"profile {path}")
    if data.get("profile") != PROFILE_VERSION:
        raise Invalid(f"profile must be {PROFILE_VERSION!r}, got {data.get('profile')!r}")
    text(data, "basis", f"profile {path}")
    uses = data.get("use")
    if not isinstance(uses, list) or not uses:
        raise Invalid(f"profile has no use: {path}")
    contracts, questions, seen, checked = {}, {}, set(), []
    for i, use in enumerate(uses, 1):
        if not isinstance(use, dict) or not isinstance(use.get("id"), str) or not use["id"].strip():
            raise Invalid(f"use {i} has no id")
        refuse_unknown(use, ("id", *ROLES), f"use {use['id']}")
        if use["id"] in seen:
            raise Invalid(f"use {use['id']} is listed twice")
        seen.add(use["id"])
        roles = {"id": use["id"]}
        for key in ROLES:
            files = use.get(key)
            if not isinstance(files, list) or not all(isinstance(f, str) for f in files):
                raise Invalid(f"use {use['id']}: {key} must be a list of contract files")
            roles[key] = []
            for f in files:
                check = read_check(Path(path).parent / f)
                contracts.setdefault(check["identity"], check)
                roles[key].append(check["identity"])
        listed = [k for key in ROLES for k in roles[key]]
        repeated = sorted(k for k, n in Counter(listed).items() if n > 1)
        if repeated:
            raise Invalid(f"use {use['id']} lists {contracts[repeated[0]]['contract_file']} twice")
        for key_path in listed:
            question = contracts[key_path]["question"]
            other = questions.setdefault(question, key_path)
            if other != key_path:
                raise Invalid(f"question {question} has two contracts: {contracts[other]['contract_file']} and "
                              f"{contracts[key_path]['contract_file']}")
        checked.append(roles)
    profile_sha256 = hashlib.sha256(raw).hexdigest()
    return checked, contracts, profile_sha256, baseline_digest(profile_sha256, contracts)


def baseline_digest(profile_sha256, contracts):
    """One digest for the frozen baseline: the profile's bytes and each listed contract's and query's digests."""
    checks = sorted([c["question"], c["contract_sha256"], c["query_sha256"]] for c in contracts.values())
    canonical = json.dumps({"profile_sha256": profile_sha256, "checks": checks}, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def read_check(contract_path):
    """One check: its question, its files, their digests, and its identity.

    The identity is the device and inode of the contract and of the query it resolves to, the way check_answer.py
    resolves it: beside the contract as it is named. So every spelling of one file (./a, x/../a, a link, a hard
    link, a case variant) is one check, and the same contract reached from a folder with another query is another.
    """
    fields, expectation, contract_sha256 = read_contract(contract_path)
    query = Path(contract_path).parent / fields["query"]
    return {"question": fields["question"], "contract_file": Path(contract_path).as_posix(), "contract_sha256": contract_sha256,
            "query": query.as_posix(), "query_sha256": digest(query, "query"),
            "identity": (file_identity(contract_path, "contract"), file_identity(query, "query")),
            "fields": fields, "expectation": expectation}


def refuse_impossible_results(evidence, contracts):
    """Refuse a result from a current contract and query that check_answer.py could not have written for them
    (check_answer.recorded_problem): above all a pass its own judgement of the recorded observations does not give.
    A result from another contract or query never counts, so it needs no second look."""
    for c in contracts.values():
        for result in evidence.get(c["question"], []):
            if (result["contract_sha256"], result["query_sha256"]) != (c["contract_sha256"], c["query_sha256"]):
                continue
            try:
                problem = recorded_problem(c["fields"], c["expectation"], c["query"], result)
            except Invalid as exc:
                problem = str(exc)
            if problem:
                raise Invalid(f"evidence: the result for {c['question']} {problem}; run check_answer.py again "
                              "(step 4) instead of editing a report")


def file_identity(path, what):
    try:
        st = os.stat(path)
    except (OSError, ValueError) as exc:
        raise Invalid(f"cannot read {what} {path}: {exc}") from None
    return st.st_dev, st.st_ino


def read_evidence(paths):
    """Every result of every answer-check report, by question. check_answer.parse_report refuses anything that is
    not exactly a report that script writes."""
    by_question = {}
    for path in paths:
        try:
            raw = Path(path).read_bytes()
        except (OSError, ValueError) as exc:
            raise Invalid(f"cannot read evidence {path}: {exc}") from None
        try:
            data = parse_report(raw)
        except Invalid as exc:
            raise Invalid(f"evidence {path} {exc}") from None
        for result in data["results"]:
            by_question.setdefault(result["question"], []).append(result)
    return by_question


def read_exceptions(path):
    data = read_toml(path, "exceptions")
    refuse_unknown(data, ("exceptions", "exception"), f"exceptions {path}")
    if data.get("exceptions") != EXCEPTIONS_VERSION:
        raise Invalid(f"exceptions must be {EXCEPTIONS_VERSION!r}, got {data.get('exceptions')!r}")
    entries = data.get("exception")
    if not isinstance(entries, list):
        raise Invalid(f"exceptions {path} has no [[exception]] table")
    exceptions = []
    for i, entry in enumerate(entries, 1):
        where = f"exception {i}"
        if not isinstance(entry, dict):
            raise Invalid(f"{where} is not a table")
        refuse_unknown(entry, (*EXCEPTION_TEXT, "expires", "candidate_sha256"), where)
        exc = {key: text(entry, key, where) for key in EXCEPTION_TEXT}
        if not isinstance(entry.get("expires"), date) or isinstance(entry.get("expires"), datetime):
            raise Invalid(f"{where}: expires must be a date, such as 2027-03-31, without quotes")
        exc.update(expires=entry["expires"], candidate_sha256=digest_list(entry, "candidate_sha256", where))
        exceptions.append(exc)
    return exceptions


def read_authorization(path):
    data = read_toml(path, "authorization")
    refuse_unknown(data, ("authorization", *AUTHORIZATION_TEXT, "uses", "baseline_sha256", "candidate_sha256"),
                   f"authorization {path}")
    if data.get("authorization") != AUTHORIZATION_VERSION:
        raise Invalid(f"authorization must be {AUTHORIZATION_VERSION!r}, got {data.get('authorization')!r}")
    auth = {key: text(data, key, "authorization") for key in AUTHORIZATION_TEXT}
    uses = data.get("uses")
    if not isinstance(uses, list) or not uses or not all(isinstance(u, str) and u.strip() for u in uses):
        raise Invalid("authorization names no use")
    baseline_sha256 = data.get("baseline_sha256")
    if not isinstance(baseline_sha256, str) or not SHA256.fullmatch(baseline_sha256):
        raise Invalid("authorization: baseline_sha256 must be a SHA-256 digest in lower-case hex")
    auth.update(uses=uses, baseline_sha256=baseline_sha256,
                candidate_sha256=digest_list(data, "candidate_sha256", "authorization"))
    return auth


def authorization_state(auth, use_id, baseline_sha256, digests):
    if auth is None:
        return "none"
    if use_id not in auth["uses"]:
        return "not-named"
    if auth["baseline_sha256"] != baseline_sha256:
        return "baseline-changed"
    if not same_digests(auth["candidate_sha256"], digests):
        return "changed-digest"
    return "valid"


def shown(exc):
    return {"question": exc["question"], "use": exc["use"], "owner": exc["owner"], "expires": exc["expires"].isoformat()}


NOT_AUTHORIZED = {"none": "no authorization was given", "not-named": "the authorization does not name this use",
                  "baseline-changed": "the authorization names another baseline: the profile, a contract or a query changed (stale)",
                  "changed-digest": "the authorization names other candidate content (stale)"}


def assess(use, contracts, evidence, exceptions, auth, baseline_sha256, digests, identities, as_of):
    """One use's verdict, with every check's outcome, every exception for it and the authorization's state."""
    checks = []
    for key, role in ROLES.items():
        for name in use[key]:
            c = contracts[name]
            outcome, diagnostic = check_outcome(evidence.get(c["question"], []), c["contract_sha256"],
                                                c["query_sha256"], identities)
            checks.append({"question": c["question"], "role": role, "contract_file": c["contract_file"],
                           "outcome": outcome, "diagnostic": diagnostic})
    roles = {c["question"]: c["role"] for c in checks}
    granted = [{**shown(exc), "state": exception_state(roles.get(exc["question"]), exc["expires"], as_of,
                                                        exc["candidate_sha256"], digests)}
               for exc in exceptions if exc["use"] == use["id"]]
    excused = {e["question"] for e in granted if e["state"] == "valid"}
    state = authorization_state(auth, use["id"], baseline_sha256, digests)
    status, reasons = judge_use(
        [(c["question"], c["outcome"]) for c in checks if c["role"] != "noncritical"],
        len(use["held_out"]),
        [(c["question"], c["outcome"], c["question"] in excused) for c in checks if c["role"] == "noncritical"],
        state)
    authorization = {"state": state, "applied": status == "authorized"}
    if state == "valid":
        authorization.update(who=auth["who"], words=auth["words"], recorded_in=auth["recorded_in"])
    return {"id": use["id"], "status": status, "reasons": reasons, "checks": checks, "exceptions": granted,
            "authorization": authorization}


def lines(use):
    reasons = ", ".join(use["reasons"])
    if use["status"] == "blocked":
        yield f"BLOCKED {use['id']}: {reasons}"
    elif use["status"] == "pilot-only":
        yield f"PILOT-ONLY {use['id']}: {reasons}; no valid exception excuses it"
    elif use["status"] == "authorized":
        auth = use["authorization"]
        yield f"AUTHORIZED {use['id']}: by {auth['who']}, recorded in {auth['recorded_in']}"
    else:
        yield (f"READY-FOR-AUTHORIZATION {use['id']}: every required check passes; not authorized: "
               f"{NOT_AUTHORIZED[use['authorization']['state']]}")
    for c in use["checks"]:
        yield f"  {c['question']} {c['role']} {c['outcome']}" + (f" {c['diagnostic']}" if c["diagnostic"] else "")
    state = use["authorization"]["state"]
    if use["status"] in ("blocked", "pilot-only") and state != "none":
        why = f"an authorization never lifts a use that is {use['status']}" if state == "valid" else NOT_AUTHORIZED[state]
        yield f"  authorization not applied: {why}"
    for e in use["exceptions"]:
        if e["state"] == "valid":
            yield f"  {e['question']} excused by exception (owner {e['owner']}, expires {e['expires']})"
        else:
            yield f"  exception for {e['question']} not applied: {e['state']}"


def main(argv):
    p = argparse.ArgumentParser(prog="check_readiness.py", exit_on_error=False)
    p.add_argument("--profile", required=True)
    p.add_argument("--evidence", action="append", default=[])
    p.add_argument("--exceptions")
    p.add_argument("--authorization")
    p.add_argument("--as-of")
    p.add_argument("--report")
    p.add_argument("files", nargs="+")
    try:
        try:
            args = p.parse_args(argv)
        except (argparse.ArgumentError, SystemExit) as exc:
            raise Invalid(f"usage: {p.format_usage().strip()}") from exc
        try:
            as_of = date.fromisoformat(args.as_of) if args.as_of is not None else datetime.now(timezone.utc).date()
        except ValueError:
            raise Invalid(f"--as-of must be a date (YYYY-MM-DD), got {args.as_of!r}") from None
        refuse_repeated_candidates(args.files)
        uses, contracts, profile_sha256, baseline_sha256 = read_profile(args.profile)
        evidence = read_evidence(args.evidence)
        refuse_impossible_results(evidence, contracts)
        exceptions = read_exceptions(args.exceptions) if args.exceptions is not None else []
        auth = read_authorization(args.authorization) if args.authorization is not None else None
        named = [args.profile, *args.evidence, *args.files]
        named += [f for f in (args.exceptions, args.authorization) if f is not None]
        named += [c[k] for c in contracts.values() for k in ("contract_file", "query")]
        try:
            inputs = {Path(f).resolve() for f in named}
        except (OSError, ValueError, RuntimeError) as exc:   # RuntimeError: a symbolic link loop
            raise Invalid(f"cannot resolve an input path: {exc}") from None
        if args.report is not None:
            check_report_path(args.report, inputs)
        digests = [digest(f, "candidate") for f in args.files]
        contexts = [parse_context(f) for f in args.files]
    except Invalid as exc:
        return error(exc)
    identities = [identity(d, *context) for d, context in zip(digests, contexts)]
    assessed = [assess(use, contracts, evidence, exceptions, auth, baseline_sha256, digests, identities, as_of)
                for use in uses]
    use_ids = {use["id"] for use in uses}
    unmatched = [{**shown(e), "state": OUT_OF_SCOPE} for e in exceptions if e["use"] not in use_ids]
    unknown_uses = [u for u in auth["uses"] if u not in use_ids] if auth else []
    ready = STATUSES[STATUSES.index("ready-for-authorization"):]
    code = 0 if all(u["status"] in ready for u in assessed) else 1
    candidates = [{"path": f.replace(os.sep, "/"), "format": context[0], "base_iri": context[1], "sha256": d}
                  for f, d, context in zip(args.files, digests, contexts)]
    if args.report is not None:
        report = {"report": REPORT_VERSION, "exit": code, "profile": args.profile.replace(os.sep, "/"), "profile_sha256": profile_sha256,
                  "baseline_sha256": baseline_sha256,
                  "as_of": as_of.isoformat(), "candidates": candidates, "uses": assessed,
                  "unmatched_exceptions": unmatched, "authorization_unknown_uses": unknown_uses,
                  "tools": {"check_readiness": REPORT_VERSION, "python": platform.python_version()}}
        try:
            write_report(args.report, inputs, json.dumps(report, indent=2) + "\n")
        except Invalid as exc:
            return error(exc)
        except OSError as exc:
            return error(f"cannot write report {args.report}: {exc}")
    for use in assessed:
        for line in lines(use):
            print(line)
    for e in unmatched:
        print(f"exception for {e['question']} names use {e['use']}, which the profile does not list: not applied")
    for u in unknown_uses:
        print(f"authorization names use {u}, which the profile does not list: not applied")
    print(f"profile {args.profile.replace(os.sep, '/')} sha256 {profile_sha256}, baseline sha256 {baseline_sha256}")
    for c in candidates:
        print(f"candidate {c['path']} sha256 {c['sha256']}")
    return code


def error(message):
    print(f"ERROR {message}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):   # the same bytes on every computer
        stream.reconfigure(encoding="utf-8", errors=stream.errors)
    sys.exit(main(sys.argv[1:]))
