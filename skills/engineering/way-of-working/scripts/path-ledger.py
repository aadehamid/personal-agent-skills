#!/usr/bin/env python3
"""Compare the two ways a change reaches main: the full path and the fast path (no-mistakes).

Usage:
  path-ledger.py mark PR --path fast|full --agent NAME [--repo OWNER/NAME]
  path-ledger.py report [--owner LOGIN] [--since YYYY-MM-DD] [--by-agent] [--db FILE.rl]

The record lives on the pull requests, so every agent on every machine writes it the same way:
  - the label path:fast or path:full, and the label agent:NAME, which `mark` adds (creating
    the labels when the repository lacks them);
  - the line "Fixes a defect from #N" (or OWNER/NAME#N), on a line of its own, in the body of
    a pull request that fixes a bug an earlier merged pull request let through, or in a
    comment its author posts on it. Lines inside HTML comments and fenced code do not count.

`report` reads every merged pull request of OWNER (default: the gh user) with a path label,
rebuilds a Relate graph of them in --db (default ~/.agents/way-of-working/path-ledger.rl),
replacing the file each run so it never drifts from GitHub, and prints one row per path, or
per path and agent: pull requests, median minutes from first commit to merge, median lines
changed, PR-review holds per pull request, and escaped defects per pull request. A hold is a
review whose first line, after leading HTML comments, starts with HOLD, **HOLD**, Held. or
**Held.**, as merge-on-verdict.sh reads the Cursor bot, or a comment that starts so and has a
"Reviewed commit: <sha>" line, as pi-review.sh posts; a reply such as "HOLD fixed in abc" is
not one. An escaped defect is a pull
request merged later than this one that names it with the line above. Repository names are
compared without case. A fix pull request with no path label is not read, so its defect is
not counted. The graph stays for other questions:
  relate query --database <db> "MATCH (p:PR) RETURN p.key, p.path, p.minutes"

Exit codes: 0 done, 1 gh or relate failed, 2 bad arguments.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from datetime import datetime

PATHS = ("fast", "full")
DEFAULT_DB = os.path.join(os.path.expanduser("~"), ".agents", "way-of-working", "path-ledger.rl")
DEFECT = re.compile(r"^Fixes a defect from (?:([\w.-]+/[\w.-]+))?#(\d+)[ \t.]*$", re.MULTILINE)
HTML_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
FENCE = re.compile(r"^(`{3,}|~{3,}).*?(^\1\1*?[`~]*[ \t]*$|\Z)", re.DOTALL | re.MULTILINE)
AGENT = re.compile(r"[a-z0-9][a-z0-9._-]*")
HOLD = re.compile(r"(\*\*)?(HOLD\b|Held\.)")
VERDICT_COMMENT = re.compile(r"^Reviewed commit: [0-9a-f]{7,40}\s*$", re.MULTILINE)


class Failed(Exception):
    pass


def run(cmd):
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode != 0:
        raise Failed(f"{' '.join(cmd[:3])} failed: {p.stderr.strip() or p.stdout.strip()}")
    return p.stdout


def gh_json(*args):
    return json.loads(run(["gh", *args]))


def when(text):
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def lf(text):
    """GitHub returns text typed in its web page with CRLF line ends."""
    return (text or "").replace("\r\n", "\n").replace("\r", "\n")


def first_line(body):
    for line in HTML_COMMENT.sub("", lf(body)).splitlines():
        if line.strip():
            return line.strip()
    return ""


def prose(text):
    """Text without HTML comments and fenced code, where a quoted defect line is evidence, not a claim."""
    return FENCE.sub("", HTML_COMMENT.sub("", lf(text)))


def facts(repo, pr):
    """One merged pull request, as the graph stores it."""
    labels = [label["name"] for label in pr.get("labels", [])]
    paths = [n.split(":", 1)[1] for n in labels if n.startswith("path:")]
    agents = [n.split(":", 1)[1] for n in labels if n.startswith("agent:")]
    repo = repo.lower()
    key = f"{repo}#{pr['number']}"
    if len(paths) != 1 or paths[0] not in PATHS:
        raise Failed(f"{key} needs exactly one label of path:fast or path:full, has {paths}")
    if not pr.get("commits"):
        raise Failed(f"{key} lists no commits")
    started = min(when(c["authoredDate"]) for c in pr["commits"])
    merged = when(pr["mergedAt"])
    said = [first_line(r.get("body")) for r in pr.get("reviews", [])]
    said += [first_line(c.get("body")) for c in pr.get("comments", []) if VERDICT_COMMENT.search(lf(c.get("body")))]
    author = (pr.get("author") or {}).get("login")
    own = [pr.get("body")] + [c.get("body") for c in pr.get("comments", [])
                              if author and (c.get("author") or {}).get("login") == author]
    fixes = {f"{(owner_repo or repo).lower()}#{number}"
             for text in own for owner_repo, number in DEFECT.findall(prose(text))} - {key}
    return {
        "key": key,
        "repo": repo,
        "number": pr["number"],
        "path": paths[0],
        "agent": agents[0] if len(agents) == 1 else "unknown",
        "startedAt": started.isoformat(),
        "mergedAt": merged.isoformat(),
        "minutes": round((merged - started).total_seconds() / 60, 1),
        "lines": pr.get("additions", 0) + pr.get("deletions", 0),
        "holds": sum(1 for line in said if HOLD.match(line)),
        "fixes": sorted(fixes),
    }


def collect(owner, since):
    found = set()
    for path in PATHS:
        query = ["search", "prs", "--owner", owner, "--label", f"path:{path}", "--merged",
                 "--limit", "1000", "--json", "repository,number"]
        if since:
            query += ["--merged-at", f">={since}"]
        for hit in gh_json(*query):
            found.add((hit["repository"]["nameWithOwner"], hit["number"]))
    rows = []
    for repo, number in sorted(found):
        pr = gh_json("pr", "view", str(number), "--repo", repo, "--json",
                     "number,author,body,labels,mergedAt,additions,deletions,commits,reviews,comments")
        try:
            rows.append(facts(repo, pr))
        except Failed as err:
            print(f"path-ledger: left out: {err}", file=sys.stderr)
    return rows


BUILD = """
UNWIND $rows AS r
CREATE (:PR {key: r.key, repo: r.repo, number: r.number, path: r.path, agent: r.agent,
             startedAt: datetime(r.startedAt), mergedAt: datetime(r.mergedAt),
             minutes: r.minutes, lines: r.lines, holds: r.holds});
UNWIND $rows AS r
UNWIND r.fixes AS target
MATCH (fix:PR {key: r.key})
MERGE (caused:PR {key: target})
MERGE (fix)-[:FIXES]->(caused)
"""

REPORT = """
MATCH (p:PR) WHERE p.path IS NOT NULL
WITH p, COUNT { (p)<-[:FIXES]-(fix) WHERE fix.mergedAt > p.mergedAt } AS escaped
RETURN p.path AS path, {by} count(*) AS prs,
       percentileCont(p.minutes, 0.5) AS median_minutes,
       percentileCont(p.lines, 0.5) AS median_lines,
       round(1.0 * sum(p.holds) / count(*), 2) AS holds_per_pr,
       round(1.0 * sum(escaped) / count(*), 2) AS escaped_per_pr
ORDER BY path {order}
"""


def relate(db, statement, params=None):
    cmd = ["relate", "query", "--database", db, "--mode", "jsonl", "--max-rows", "0"]
    if params is not None:
        cmd += ["--fetch-params", "rows=" + params]
    out = run(cmd + ["--command", statement])
    return [json.loads(line) for line in out.splitlines() if line.strip()]


def report(args):
    owner = args.owner or run(["gh", "api", "user", "--jq", ".login"]).strip()
    rows = collect(owner, args.since)
    group = ["agent"] if args.by_agent else []
    folder = os.path.dirname(os.path.abspath(args.db))
    os.makedirs(folder, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        fresh = os.path.join(tmp, "new.rl")
        params = os.path.join(tmp, "rows.json")
        with open(params, "w", encoding="utf-8") as fh:
            json.dump(rows, fh)
        relate(fresh, BUILD, params)
        by = "".join(f"p.{c} AS {c}, " for c in group)
        order = "".join(f", {c}" for c in group)
        table = relate(fresh, REPORT.replace("{by}", by).replace("{order}", order))
        os.replace(fresh, args.db)
    columns = ["path", *group,
               "prs", "median_minutes", "median_lines", "holds_per_pr", "escaped_per_pr"]
    print("\t".join(columns))
    for row in table:
        print("\t".join(str(row[c]) for c in columns))
    print(f"{len(rows)} merged pull requests of {owner} with a path label"
          + (f", merged since {args.since}" if args.since else "")
          + f"; graph in {args.db}", file=sys.stderr)


def mark(args):
    repo = ["--repo", args.repo] if args.repo else []
    names = [f"path:{args.path}", f"agent:{args.agent}"]
    have = {x["name"] for x in gh_json("label", "list", *repo, "--limit", "1000", "--json", "name")}
    for name in names:
        if name not in have:
            run(["gh", "label", "create", name, *repo, "--description",
                 "path-ledger: how this pull request reached main" if name.startswith("path:")
                 else "path-ledger: the agent that wrote the change"])
    current = gh_json("pr", "view", args.pr, *repo, "--json", "labels")
    stale = [x["name"] for x in current["labels"]
             if x["name"].split(":", 1)[0] in ("path", "agent") and ":" in x["name"] and x["name"] not in names]
    edit = ["pr", "edit", args.pr, *repo, "--add-label", ",".join(names)]
    if stale:
        edit += ["--remove-label", ",".join(stale)]
    run(["gh", *edit])
    print(f"labelled {args.pr}: {', '.join(names)}")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    m = sub.add_parser("mark", help="label a pull request with its path and agent")
    m.add_argument("pr")
    m.add_argument("--path", choices=PATHS, required=True)
    m.add_argument("--agent", required=True)
    m.add_argument("--repo")
    r = sub.add_parser("report", help="compare the paths over merged pull requests")
    r.add_argument("--owner")
    r.add_argument("--since")
    r.add_argument("--by-agent", action="store_true")
    r.add_argument("--db", default=DEFAULT_DB)
    args = parser.parse_args(argv)
    if args.command == "report" and args.since and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", args.since):
        parser.error("--since must be YYYY-MM-DD")
    if args.command == "report" and not args.db.endswith(".rl"):
        parser.error("--db must name a .rl file, which each run replaces")
    if args.command == "mark" and not AGENT.fullmatch(args.agent):
        parser.error("--agent must be a lower-case name such as claude or codex")
    try:
        (mark if args.command == "mark" else report)(args)
    except Failed as err:
        print(f"path-ledger: {err}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
