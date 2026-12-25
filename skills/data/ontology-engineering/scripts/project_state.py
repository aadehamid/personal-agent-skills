"""Assess a project record against the files as they are now. Pure: no file access, no clock, no network.

resume.py reads and checks the record, hashes every file it names, then calls assess(). Everything the
resume report says comes from here, so the same record and the same files give the same report on any host.
"""
from graphlib import CycleError, TopologicalSorter
import hashlib
import json

ROLES = ("evidence", "definitions", "instances", "memory")
CHECK_RESULTS = ("pass", "fail", "blocked")
NEXT_STATUSES = ("ready", "blocked")


def canonical_sha256(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def run_digest(check):
    """What identifies the recorded state of a check's run: its id, the input digests it ran on, its result and
    the runs it ran after. Identical runs share it. A check that runs after this one records this digest. If this check is run again with other inputs,
    another result or after other runs, its digest changes and that check is stale until it is run again too.
    A rerun that changes none of these keeps the digest, since nothing the later check relied on changed."""
    return canonical_sha256({"check": check["id"], "inputs": check["inputs"], "result": check["result"],
                             "after": check["after"]})


def topological(after):
    """The checks in an order where each comes after every check it runs after. graphlib sorts without
    recursion, so a long chain cannot reach the recursion limit. Raises ValueError naming a check that runs
    after itself, directly or through others."""
    sorter = TopologicalSorter()
    for check in sorted(after):
        sorter.add(check, *after[check])
    try:
        return list(sorter.static_order())
    except CycleError as exc:
        raise ValueError(f"check {exc.args[1][0]} runs after itself") from None


def stale_checks(direct, after):
    """Every stale check and why. A check is stale when it is directly stale (direct[check] lists the reasons:
    an input that changed or went missing since it ran, or a check it ran after that has another run now) or
    when it runs after a stale check. after maps each check to the checks it runs after."""
    stale = {}
    for check in topological(after):
        reasons = list(direct.get(check, ()))
        reasons += [f"it runs after {up}, which is stale" for up in sorted(after[check]) if up in stale]
        if reasons:
            stale[check] = reasons
    return stale


def input_reasons(inputs, current):
    """Why a check's inputs no longer match the files: each input that is missing or has another digest."""
    reasons = []
    for artifact in sorted(inputs):
        now = current[artifact]
        if now is None:
            reasons.append(f"input {artifact} is missing")
        elif now != inputs[artifact]:
            reasons.append(f"input {artifact} changed: it ran on {inputs[artifact][:12]}, the file is now {now[:12]}")
    return reasons


def artifact_row(artifact, current):
    if artifact["role"] == "memory":
        return {"id": artifact["id"], "role": "memory", "locator": artifact["locator"], "state": "not checked"}
    now = current[artifact["id"]]
    state = "missing" if now is None else "unchanged" if now == artifact["sha256"] else "changed"
    return {"id": artifact["id"], "role": artifact["role"], "path": artifact["path"],
            "recorded": artifact["sha256"], "current": now, "state": state}


def approval_row(approval, current):
    row = {"id": approval["id"], "subject": approval["subject"], "use": approval["use"], "state": "pending"}
    if approval["status"] == "granted":
        now = current[approval["subject"]]
        row["state"] = "granted" if now == approval["sha256"] else "stale"
        if row["state"] == "stale":
            row["reason"] = f"{approval['subject']} is {'missing' if now is None else 'changed since it was approved'}"
    return row


def assess(record, current):
    """The resume report's findings. record is what resume.read_record returns; current maps each file
    artifact's id to its sha256 now, or None when the file is missing."""
    artifacts = [artifact_row(a, current) for a in record["artifacts"]]
    changed = {a["id"] for a in artifacts if a["state"] in ("changed", "missing")}

    checks = {c["id"]: c for c in record["checks"]}
    runs = {c: run_digest(checks[c]) for c in checks}
    direct = {c: input_reasons(checks[c]["inputs"], current)
              + [f"it ran after run {ran[:12]} of {up}, which is now run {runs[up][:12]}"
                 for up, ran in sorted(checks[c]["after"].items()) if ran != runs[up]] for c in checks}
    stale = stale_checks(direct, {c: list(checks[c]["after"]) for c in checks})
    check_rows = [{"id": c["id"], "result": c["result"], "run": runs[c["id"]],
                   "state": "stale" if c["id"] in stale else "current", "reasons": stale.get(c["id"], [])}
                  for c in record["checks"]]

    approvals = [approval_row(a, current) for a in record["approvals"]]
    approval_state = {a["id"]: a["state"] for a in approvals}
    granted = [a for a in record["approvals"] if a["status"] == "granted"]
    approved = sorted([a["subject"], a["use"], a["sha256"]] for a in granted)
    baseline = {"sha256": canonical_sha256({"approved": approved}), "approved": approved,
                "intact": all(approval_state[a["id"]] == "granted" for a in granted)}

    decisions = []
    for d in record["decisions"]:
        row = {"id": d["id"], "status": d["status"], "question": d["question"]}
        if d["status"] == "open":
            row["waiting_on"] = d["waiting_on"]
        else:   # against the digest the decision was made on, so updating the artifact entry keeps the flag
            row["evidence_changed"] = [e for e, made_on in sorted(d["evidence"].items()) if current[e] != made_on]
        decisions.append(row)
    decision = {d["id"]: d for d in decisions}

    reasons = []
    for need in record["next"]["needs"]:
        if need in checks:
            if need in stale:
                reasons.append(f"{need} is stale")
            elif checks[need]["result"] != "pass":
                reasons.append(f"{need} is {checks[need]['result']}")
        elif need in approval_state:
            if approval_state[need] != "granted":
                reasons.append(f"{need} is {approval_state[need]}")
        elif decision[need]["status"] == "open":
            reasons.append(f"{need} is open, waiting on {decision[need]['waiting_on']}")
        elif decision[need]["evidence_changed"]:
            reasons.append(f"{need}'s evidence changed since it was accepted, so its decider should review it")
    nxt = {"action": record["next"]["action"], "status": "blocked" if reasons else "ready", "reasons": reasons}

    stale_results = sorted(stale) + sorted(a["id"] for a in approvals if a["state"] == "stale")
    to_review = sorted(d["id"] for d in decisions if d.get("evidence_changed"))
    return {"baseline": baseline, "next": nxt, "artifacts": artifacts, "checks": check_rows,
            "approvals": approvals, "decisions": decisions, "changed_files": sorted(changed),
            "stale_results": stale_results, "decisions_to_review": to_review}


SUMMARY_VERSION = "ontology-project-summary/1"
SUMMARY_FIELDS = ("summary", "record_sha256", "baseline_sha256", "next_action", "next_status",
                  "open_decisions", "unresolved_approvals", "changed_files", "stale_results",
                  "decisions_to_review")


def summary(record_sha256, found):
    """What a memory store may keep about this resume: a copy that can be checked against the records later."""
    return {"summary": SUMMARY_VERSION, "record_sha256": record_sha256,
            "baseline_sha256": found["baseline"]["sha256"],
            "next_action": found["next"]["action"], "next_status": found["next"]["status"],
            "open_decisions": [d["id"] for d in found["decisions"] if d["status"] == "open"],
            "unresolved_approvals": [a["id"] for a in found["approvals"] if a["state"] != "granted"],
            "changed_files": found["changed_files"], "stale_results": found["stale_results"],
            "decisions_to_review": found["decisions_to_review"]}


def reconcile(memory, fresh):
    """Where a memory summary disagrees with the summary the records give now. The records win: the caller
    reports the differences and never takes a value from memory."""
    return {"differences": [{"field": f, "memory": memory[f], "records": fresh[f]} for f in SUMMARY_FIELDS[1:]
                            if memory[f] != fresh[f]]}
