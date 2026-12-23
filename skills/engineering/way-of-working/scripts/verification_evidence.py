"""Check a reviewed verification plan against local Git inputs and retained evidence.

Use a trusted, stable checkout and private evidence directory. The caller
supplies independent pins. The machine cannot authenticate a reviewer, read
the meaning of a log or discover undeclared dependencies.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import sys

SCHEMA = Path(__file__).resolve().parents[1] / "schemas/verification-evidence.json"
SUCCESS = ("PROVED", "VERIFIED_WITHIN_BOUNDS", "TESTED")
NOT_EXECUTED = ("BLOCKED", "NOT_RUN", "NOT_APPLICABLE")


def acceptable(method: str, required: bool, outcome: str) -> bool:
    """Only a matching assurance or an optional gap can satisfy this decision.

    post: not __return__ or outcome not in ("FAILED", "COUNTEREXAMPLE_FOUND")
    post: (__return__ and outcome == "PROVED") == (method == "proof" and outcome == "PROVED")
    post: (outcome != "VERIFIED_WITHIN_BOUNDS") or (__return__ == (method in ("model", "symbolic")))
    post: (outcome != "TESTED") or (__return__ == (method in ("test", "behavior", "semantic")))
    post: (outcome not in ("INCONCLUSIVE", "TIMEOUT", "UNSUPPORTED", "BLOCKED", "NOT_RUN", "NOT_APPLICABLE")) or (__return__ == (not required))
    """
    if outcome == "TESTED":
        return method in ("test", "behavior", "semantic")
    if outcome == "VERIFIED_WITHIN_BOUNDS":
        return method in ("symbolic", "model")
    if outcome == "PROVED":
        return method == "proof"
    return not required and outcome in (*NOT_EXECUTED, "TIMEOUT", "UNSUPPORTED", "INCONCLUSIVE")


def digest(data):
    return hashlib.sha256(data).hexdigest()


class InvalidDocument(ValueError):
    """The input could not be decoded or failed the structural schema."""


def unique(items):
    result = {}
    for key, value in items:
        if key in result:
            raise InvalidDocument(f"duplicate key {key!r}")
        result[key] = value
    return result


def parse(kind, raw):
    from jsonschema import Draft202012Validator

    try:
        record = json.loads(raw.decode("utf-8"), object_pairs_hook=unique)
    except (ValueError, RecursionError) as error:
        raise InvalidDocument(f"{kind}: {error}") from error
    definitions = json.loads(SCHEMA.read_text(encoding="utf-8"))["$defs"]
    validator = Draft202012Validator({"$defs": definitions, "$ref": f"#/$defs/{kind}"})
    error = next(validator.iter_errors(record), None)
    if error:
        raise InvalidDocument(f"{kind} {error.json_path}: {error.message}")
    return record


def obligations(plan):
    for name, prop in plan["properties"].items():
        if not any(check["required"] for check in prop["checks"].values()):
            raise ValueError(f"{name} needs a required check")
        for ident, check in prop["checks"].items():
            key = f"{name}/{ident}"
            if check["method"] in ("symbolic", "model", "proof") and not check["control_required"]:
                raise ValueError(f"{key} needs a negative control")
            if check["method"] == "model" and "model" not in check["inputs"]:
                raise ValueError(f"{key} needs a model input")
            yield key, prop, check


def local_file(root, name):
    """Open only ordinary files through canonical, relative paths."""
    parts = name.split("/")
    if "\\" in name or ":" in name or "\0" in name or any(part in ("", ".", "..") for part in parts):
        raise ValueError(f"invalid path {name!r}")
    path = root
    for part in parts:
        path /= part
        if path.is_symlink():
            raise ValueError(f"link at {name!r}")
    if path.resolve(strict=True) != path or not path.is_file():
        raise ValueError(f"not a regular file: {name!r}")
    return path


def git(repo, *args):
    result = subprocess.run(["git", "--no-replace-objects", "-C", repo, *args],
                            env={k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
                            capture_output=True)
    if result.returncode:
        raise ValueError(f"git {args[0]} could not establish revision correspondence")
    return result.stdout


class Snapshot:
    """Compare committed inputs and live bytes, once per file and revision."""

    def __init__(self, repo):
        self.root = repo.resolve(strict=True)
        if Path(os.fsdecode(git(self.root, "rev-parse", "--show-toplevel").rstrip(b"\n"))) != self.root:
            raise ValueError("expected a checkout root")
        self.head = git(self.root, "rev-parse", "--verify", "HEAD^{commit}").decode().strip()
        self.trees = {}
        self.checked = set()

    def tree(self, revision):
        if revision not in self.trees:
            if revision != self.head:
                if (len(revision) != len(self.head)
                        or git(self.root, "cat-file", "-t", revision) != b"commit\n"):
                    raise ValueError("expected a full commit ID")
                git(self.root, "merge-base", "--is-ancestor", revision, self.head)
            rows = git(self.root, "ls-tree", "-rz", "--full-tree", revision)
            self.trees[revision] = {os.fsdecode(path): info.decode("ascii") for info, _, path in
                                    (row.partition(b"\t") for row in rows.split(b"\0") if row)}
        return self.trees[revision]

    def fingerprint(self, revision, key, prop, check):
        tree = self.tree(revision)
        inputs = {}
        for names in check["inputs"].values():
            for name in names:
                entry = tree.get(name, "")
                if not entry.startswith(("100644 blob ", "100755 blob ")):
                    raise ValueError(f"missing committed input {name}")
                if revision == self.head and name not in self.checked:
                    path = local_file(self.root, name)
                    if path.read_bytes() != git(self.root, "cat-file", "blob", entry.split()[2]):
                        raise ValueError(f"uncommitted content {name}")
                    if os.name != "nt" and bool(path.stat().st_mode & stat.S_IXUSR) != entry.startswith("100755"):
                        raise ValueError(f"uncommitted mode {name}")
                    self.checked.add(name)
                inputs[name] = entry
        material = ["verification-plan/1", key, prop["requirement"], prop["criticality"], check, inputs]
        return digest(json.dumps(material, sort_keys=True, separators=(",", ":")).encode())


def fingerprints(repo, plan):
    source = Snapshot(repo)
    return {"revision": source.head,
            "checks": {key: source.fingerprint(source.head, key, prop, check)
                       for key, prop, check in obligations(plan)}}


def artifact(folder, item, seen):
    path = local_file(folder, item["path"])
    with path.open("rb") as stream:
        info = os.fstat(stream.fileno())
        identity = (info.st_dev, info.st_ino)
        if identity in seen:
            raise ValueError(f"repeated artifact {item['path']}")
        seen.add(identity)
        if not info.st_size or hashlib.file_digest(stream, "sha256").hexdigest() != item["sha256"]:
            raise ValueError(f"empty or changed artifact {item['path']}")


def inspect_run(folder, run, check):
    """Return the hashes of the run logs so a review must supply its own report."""
    outcome = run["outcome"]
    if outcome in NOT_EXECUTED:
        if "execution" in run or "control" in run:
            raise ValueError("unattempted check claims an execution")
        return set()
    execution = run.get("execution")
    if not execution:
        raise ValueError("execution missing")
    for key in ("tool", "version", "runtime", "configuration"):
        if execution[key] != check[key]:
            raise ValueError(f"{key} differs from plan")
    seen = set()
    for item in execution["artifacts"]:
        artifact(folder, item, seen)
    hashes = {item["sha256"] for item in execution["artifacts"]}
    if outcome in SUCCESS:
        if not execution["fresh"]:
            raise ValueError("cached result")
        if check["control_required"] and "control" not in run:
            raise ValueError("missing negative control")
    if "control" in run:
        control = run["control"]
        for part in ("failure", "rerun"):
            artifact(folder, control[part], seen)
        failure, rerun = control["failure"]["sha256"], control["rerun"]["sha256"]
        if failure == rerun or (outcome in SUCCESS and failure in hashes):
            raise ValueError("failure and success use the same evidence")
        hashes.update((failure, rerun))
        if not (control["detected"] and control["restored"]):
            raise ValueError("negative control or restoration failed")
    return hashes


def inspect_review(folder, review, head, plan_pin, results_hash, carried, run_logs):
    if (review["revision"], review["plan_sha256"], review["results_sha256"]) != (head, plan_pin, results_hash):
        raise ValueError("review covers different inputs")
    if review["decision"] != "ACCEPT" or not review["correspondence"] or review["unresolved"]:
        raise ValueError("unresolved review or correspondence")
    if set(review["carried"]) != carried:
        raise ValueError("earlier runs need explicit reassessment")
    if review["report"]["sha256"] in run_logs | {plan_pin, results_hash}:
        raise ValueError("independent review requires a separate report")
    artifact(folder, review["report"], set())


def evaluate(repo, folder, plan_bytes, approved_plan, results_bytes, review_bytes=None, trusted_review=None):
    plan = parse("plan", plan_bytes)
    runs = parse("results", results_bytes)["runs"]
    review = parse("review", review_bytes) if review_bytes is not None else None
    source = Snapshot(repo)
    folder = folder.resolve(strict=True)
    problems, stale, unmet = [], [], []
    outcomes, carried = {}, set()
    run_logs = set()
    plan_hash = digest(plan_bytes)
    if plan_hash != approved_plan:
        problems.append("plan differs from the trusted baseline")
    for key, prop, check in obligations(plan):
        run = runs.get(key)
        if run is None:
            outcomes[key] = "MISSING"
            if check["required"]:
                problems.append(f"{key}: missing result")
                unmet.append(key)
            continue
        outcome = outcomes[key] = run["outcome"]
        if not acceptable(check["method"], check["required"], outcome):
            unmet.append(key)
        try:
            current = source.fingerprint(source.head, key, prop, check)
            previous = source.fingerprint(run["revision"], key, prop, check)
            if run["fingerprint"] != previous or current != previous:
                raise ValueError("changed obligation or inputs")
        except (ValueError, OSError) as error:
            stale.append(key)
            problems.append(f"{key}: {error}")
            continue
        if outcome in SUCCESS and run["revision"] != source.head:
            carried.add(key)
        try:
            hashes = inspect_run(folder, run, check)
            if plan_hash in hashes:
                raise ValueError("the plan cannot serve as an execution or control log")
            run_logs.update(hashes)
        except (ValueError, OSError) as error:
            problems.append(f"{key}: {error}")
        if check["required"] and outcome in NOT_EXECUTED:
            problems.append(f"{key}: no execution")
    for extra in sorted(runs.keys() - outcomes.keys()):
        problems.append(f"{extra}: unplanned result")
    complete = not problems
    met = complete and not unmet
    review_error = None
    try:
        if not review:
            raise ValueError("independent review missing")
        if digest(review_bytes) != trusted_review:
            raise ValueError("independent review lacks a matching trusted digest")
        inspect_review(folder, review, source.head, approved_plan, digest(results_bytes), carried, run_logs)
    except (ValueError, OSError) as error:
        review_error = str(error)
    return {"schema_valid": True, "revision": source.head, "complete": complete,
            "requirements_met": met, "eligible": met and review_error is None, "outcomes": outcomes,
            "stale": stale, "unmet": unmet, "carried": sorted(carried),
            "problems": problems, "review_error": review_error}


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(dest="operation", required=True)
    describe = commands.add_parser("describe", allow_abbrev=False, help="list current check fingerprints")
    check = commands.add_parser("check", allow_abbrev=False, help="check evidence and independent review")
    for cmd in (describe, check):
        cmd.add_argument("--repo", type=Path, default=Path("."))
        cmd.add_argument("--plan", type=Path, required=True)
    check.add_argument("--approved-plan", required=True, help="independently trusted plan SHA-256")
    check.add_argument("--results", type=Path, required=True)
    check.add_argument("--review", type=Path)
    check.add_argument("--trusted-review", help="independently trusted review SHA-256")
    args = parser.parse_args()
    try:
        raw = args.plan.read_bytes()
        if args.operation == "describe":
            print(json.dumps(fingerprints(args.repo, parse("plan", raw)), indent=2))
            return 0
        report = evaluate(args.repo, args.results.parent, raw, args.approved_plan, args.results.read_bytes(),
                          args.review.read_bytes() if args.review else None, args.trusted_review)
    except (ValueError, OSError, RecursionError) as error:
        valid = None if isinstance(error, (OSError, RecursionError)) else not isinstance(error, InvalidDocument)
        print(json.dumps({"schema_valid": valid, "eligible": False, "error": str(error)}))
        return 2
    print(json.dumps(report, indent=2))
    return 0 if report["eligible"] else 1


if __name__ == "__main__":
    sys.exit(main())
