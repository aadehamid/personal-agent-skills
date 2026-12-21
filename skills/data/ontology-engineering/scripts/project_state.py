"""Assess a project record against the files as they are now. Pure: no file access, no clock, no network.

resume.py reads and checks the record, hashes every file it names, then calls assess(). Everything the
resume report says comes from here, so the same record and the same files give the same report on any host.
"""
import hashlib
import json

ROLES = ("evidence", "definitions", "instances", "memory")
CHECK_RESULTS = ("pass", "fail", "blocked")


def canonical_sha256(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def topological(after):
    """The checks in an order where each comes after every check it runs after. Iterative, so a long chain
    cannot reach the recursion limit. Raises ValueError naming a check that runs after itself."""
    order, done, active = [], set(), set()
    for root in sorted(after):
        if root in done:
            continue
        active.add(root)
        stack = [(root, iter(sorted(after[root])))]
        while stack:
            node, upstream = stack[-1]
            nxt = next(upstream, None)
            if nxt is None:
                stack.pop()
                active.discard(node)
                done.add(node)
                order.append(node)
            elif nxt in active:
                raise ValueError(f"check {nxt} runs after itself")
            elif nxt not in done:
                active.add(nxt)
                stack.append((nxt, iter(sorted(after[nxt]))))
    return order


def stale_checks(direct, after):
    """Every stale check and why. A check is stale when it is directly stale (direct[check] lists the reasons:
    an input that changed or went missing since it ran) or when it runs after a stale check."""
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
    changed = [a["id"] for a in artifacts if a["state"] in ("changed", "missing")]

    checks = {c["id"]: c for c in record["checks"]}
    stale = stale_checks({c: input_reasons(checks[c]["inputs"], current) for c in checks},
                         {c: checks[c]["after"] for c in checks})
    check_rows = [{"id": c["id"], "result": c["result"], "state": "stale" if c["id"] in stale else "current",
                   "reasons": stale.get(c["id"], [])} for c in record["checks"]]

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
        else:
            row["evidence_changed"] = [e for e in d["evidence"] if e in changed]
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
    nxt = {"action": record["next"]["action"], "status": "blocked" if reasons else "ready", "reasons": reasons}

    invalidated = sorted(changed) + sorted(stale) + sorted(a["id"] for a in approvals if a["state"] == "stale")
    return {"baseline": baseline, "next": nxt, "artifacts": artifacts, "checks": check_rows,
            "approvals": approvals, "decisions": decisions, "invalidated": invalidated}


def summary(record_sha256, found):
    """What a memory store may keep about this resume: a copy that can be checked against the records later."""
    return {"summary": "ontology-project-summary/1", "record_sha256": record_sha256,
            "baseline_sha256": found["baseline"]["sha256"],
            "next_action": found["next"]["action"], "next_status": found["next"]["status"],
            "open_decisions": [d["id"] for d in found["decisions"] if d["status"] == "open"],
            "unresolved_approvals": [a["id"] for a in found["approvals"] if a["state"] != "granted"],
            "stale": found["invalidated"]}


SUMMARY_FIELDS = ("summary", "record_sha256", "baseline_sha256", "next_action", "next_status",
                  "open_decisions", "unresolved_approvals", "stale")


def reconcile(memory, fresh):
    """Where a memory summary disagrees with the summary the records give now. The records win: the caller
    reports the differences and never takes a value from memory."""
    differences = [{"field": f, "memory": memory[f], "records": fresh[f]} for f in SUMMARY_FIELDS[2:]
                   if memory[f] != fresh[f]]
    return {"record_matches": memory["record_sha256"] == fresh["record_sha256"], "differences": differences}
