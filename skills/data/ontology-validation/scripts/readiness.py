"""The pure part of a readiness check: weigh the evidence for one check, an exception and one intended use.

It reads no files. check_readiness.py reads the profile, the answer-check reports, the exceptions and the
authorization, hashes the files, and calls these functions with what it read.
"""
from datetime import date
from typing import Optional

STATUSES = ("blocked", "pilot-only", "ready-for-authorization", "authorized")
OUT_OF_SCOPE = "out-of-scope"
STALE_AUTHORIZATION = ("baseline-changed", "changed-digest")


def same_digests(a: list, b: list) -> bool:
    """Whether two lists name the same candidates, as a multiset in any order: of digests, or of identities."""
    return sorted(a) == sorted(b)


def identity(sha256: str, rdf_format: str, base_iri: str) -> tuple[str, str, str]:
    """What a candidate is to a check: its bytes, and the format and base IRI they are read with. The same bytes
    read under another name can be another format or resolve their relative IRIs to other IRIs."""
    return sha256, rdf_format, base_iri


def check_outcome(results: list[dict], contract_sha256: str, query_sha256: str,
                  identities: list[tuple[str, str, str]]) -> tuple[str, Optional[str]]:
    """The outcome of one check from every report result for its question, and the diagnostic behind it.

    A result counts only when it was produced from the contract and query as they are now and from exactly the
    candidates under assessment, read with the same format and base IRI, unchanged during its run. The outcome
    names the first test that left no result: missing-evidence, stale-evidence (the contract or query changed after
    the run), changed-digest (the run read other candidate content, or the same bytes in another context). Results
    that still count must agree, or the outcome is conflicting-evidence.
    """
    if not results:
        return "missing-evidence", None
    current = [r for r in results if r.get("contract_sha256") == contract_sha256
               and r.get("query_sha256") == query_sha256]
    if not current:
        return "stale-evidence", None
    same = [r for r in current if (found := run_identities(r)) is not None and same_digests(found, identities)]
    if not same:
        return "changed-digest", None
    verdicts = {(r.get("status"), r.get("diagnostic")) for r in same}
    if len(verdicts) > 1:
        return "conflicting-evidence", None
    status, diagnostic = verdicts.pop()
    if status not in ("pass", "fail", "blocked"):
        return "conflicting-evidence", None
    return status, diagnostic


def run_identities(result: dict) -> Optional[list[tuple[str, str, str]]]:
    """The identities of the candidates a result was produced from, or None when one changed during its run."""
    candidates = result.get("candidates")
    if not isinstance(candidates, list) or not candidates:
        return None
    found = []
    for c in candidates:
        if not isinstance(c, dict) or c.get("sha256_before") != c.get("sha256_after"):
            return None
        found.append(identity(c.get("sha256_before"), c.get("format"), c.get("base_iri")))
    return found


def exception_state(role: Optional[str], expires: date, as_of: date, bound: list[str],
                    digests: list[str]) -> str:
    """Whether an exception may excuse its check for its use: 'valid', or the reason it may not.

    role is the check's role in the named use (critical, held-out, noncritical) or None when the use does not list
    the check. Only a noncritical check is eligible. The exception holds through its expiry date and only for the
    exact candidate digests it names.
    """
    if role is None:
        return OUT_OF_SCOPE
    if role != "noncritical":
        return "not-eligible"
    if expires < as_of:
        return "expired"
    if not same_digests(bound, digests):
        return "changed-digest"
    return "valid"


def judge_use(required: list[tuple[str, str]], held_out: int, noncritical: list[tuple[str, str, bool]],
              authorization: str) -> tuple[str, list[str]]:
    """The readiness of one intended use, and the reasons for it.

    required holds (question, outcome) for every critical and held-out check; held_out counts the held-out checks;
    noncritical holds (question, outcome, excused by a valid exception); authorization is 'valid', a state in
    STALE_AUTHORIZATION, or any other state, which means no authorization applies to this use. A use with no held-out case, or with a required check that did not pass, is blocked. A noncritical
    check that did not pass and has no valid exception leaves the use pilot only. Otherwise the use is ready for
    authorization, and authorized only by a valid authorization: passing checks never authorize a use.
    """
    reasons = [] if held_out else ["no-held-out-case"]
    reasons += [f"{q} {outcome}" for q, outcome in required if outcome != "pass"]
    if reasons:
        return "blocked", reasons
    reasons = [f"{q} {outcome}" for q, outcome, excused in noncritical if outcome != "pass" and not excused]
    if reasons:
        return "pilot-only", reasons
    if authorization == "valid":
        return "authorized", []
    return "ready-for-authorization", ["stale-authorization"] if authorization in STALE_AUTHORIZATION else []
