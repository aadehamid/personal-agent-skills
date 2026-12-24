#!/usr/bin/env python3
"""Copy a validated projection from the local Neo4j to another Neo4j (Aura included), then prove
the copy is identical by the graph hash.

n10s is not available on Aura, so the projection is built and verified locally (load_verify.py),
and this script copies the result with plain Cypher over the Python driver.

Run: NEO4J_PASSWORD=<local password> uv run --no-project --with rdflib --with neo4j python copy_graph.py \
         --source bolt://127.0.0.1:<port> --target-env <file> --report <projection-report.json> \
         [--batch 1000] [--replace] [--query-timeout <seconds>]

Use --source-env <file> in place of --source to copy from a named source database. Its env file
must include NEO4J_DATABASE. --target-env names a file of KEY=VALUE lines: NEO4J_URI, NEO4J_USERNAME, NEO4J_PASSWORD and
optionally NEO4J_DATABASE (the format of an Aura credentials file). The password is never printed.

What it copies: every :Resource node (labels and properties, the n10s schema nodes included,
because the graph hash and the round trip count them) and every relationship between two :Resource
nodes. It leaves out n10s's own configuration nodes (_GraphConfig, _NsPrefDef,
_n10sValidatorConfig), which have no Resource label. It creates the n10s uniqueness constraint on
:Resource(uri) on the target first, then writes nodes and relationships in batches with UNWIND and
dynamic labels and types (Cypher 5.26 and later; Aura runs current versions).

--report is required: the projection report load_verify.py wrote. The script reads it before it
touches either database and stops (exit 2) unless the report earns its pass: passed alone is not
trusted, and build.report_earned rechecks every field check-report checks except the fingerprints
(the numbers, equal hashes, a passing case for every compiled row, the mutant). It also stops on an
unknown flag, such as the old --expect-hash, and (exit 1, before any write or delete) when the
target is the source database, compared by the id db.info() returns on both. It then hashes the source and stops (exit 1), before writing or deleting anything on
the target, unless that hash equals the report's determinism_hash_sorted: only the verified graph is
copied. It refuses a target that holds any node unless --replace is given, which deletes everything
on the target first (in batches). After the copy it hashes the target exactly as load_verify.py
does and fails unless it equals the source hash. Every printed value is shell-quoted.

Exit 0 when the hashes match, 1 when a copy or check fails, 2 on bad input.
"""
import os
import sys

import build
from shell import Refusal, error_line, q, redact, unverified_report
import load_verify as lv

CONFIG_LABELS = ("_GraphConfig", "_NsPrefDef", "_n10sValidatorConfig")
NODES = ("MATCH (n:Resource) RETURN n.uri AS uri, labels(n) AS labels, properties(n) AS props "
         "ORDER BY n.uri SKIP $skip LIMIT $limit")
EDGES = ("MATCH (a:Resource)-[r]->(b:Resource) RETURN a.uri AS s, type(r) AS t, b.uri AS o, properties(r) AS props "
         "ORDER BY s, t, o, r.uri SKIP $skip LIMIT $limit")
WRITE_NODES = "UNWIND $rows AS row CREATE (n:$(row.labels)) SET n = row.props"
WRITE_EDGES = ("UNWIND $rows AS row MATCH (a:Resource {uri: row.s}), (b:Resource {uri: row.o}) "
               "CREATE (a)-[r:$(row.t)]->(b) SET r = row.props")


def read_env_file(path):
    """KEY=VALUE lines; blank lines and # comments ignored; quotes around a value removed."""
    values = {}
    with open(path, encoding="utf-8") as f:
        for number, line in enumerate(f, 1):
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            key, sep, value = line.partition("=")
            if not sep:
                raise Refusal(f"the env file: line {number} is not KEY=VALUE")
            values[key.strip()] = value.strip().strip('"').strip("'")
    if "NEO4J_DATABASE" in values:
        values["NEO4J_DATABASE"] = values["NEO4J_DATABASE"].strip()
        if not values["NEO4J_DATABASE"]:
            raise Refusal("NEO4J_DATABASE is present but empty in the env file")
    missing = [k for k in ("NEO4J_URI", "NEO4J_USERNAME", "NEO4J_PASSWORD") if not values.get(k, "").strip()]
    if missing:
        raise Refusal(f"the env file lacks {', '.join(missing)}")
    return values


def describe_target(values):
    """The target as it may be printed: never the password, every value shell-quoted."""
    uri = redact(values["NEO4J_URI"])
    if values.get("NEO4J_DATABASE"):
        return f"{q(uri)} as {q(values['NEO4J_USERNAME'])} (database {q(values['NEO4J_DATABASE'])})"
    return f"{q(uri)} as {q(values['NEO4J_USERNAME'])}"


def verified_hash(report_path):
    """The determinism_hash_sorted of a report that earned its pass, or ValueError. passed alone is
    not trusted: build.report_earned recomputes every check that needs no manifest (the numbers,
    equal hashes, a passing case for every compiled row, the mutant)."""
    import json
    with open(report_path, encoding="utf-8") as f:
        rep = json.load(f)
    fails = build.report_earned(rep)
    if fails:
        raise unverified_report(fails)
    return rep["determinism_hash_sorted"]


def database_identity(session):
    """The id Neo4j gives the database a session opens (db.info()): the same database answers with
    the same id whatever URI, host alias or scheme reached it."""
    return session.run("CALL db.info() YIELD id RETURN id").single()["id"]


def batches(session, query, size):
    skip = 0
    while True:
        rows = session.run(query, skip=skip, limit=size).data()
        if not rows:
            return
        yield rows
        skip += size


def graph_hash(session):
    return lv.hash_graph(session)[0]


def count_nodes(session):
    return session.run("MATCH (n) RETURN count(n) AS n").single()["n"]


def empty_target(session, size):
    session.run(f"MATCH (n) CALL (n) {{ DETACH DELETE n }} IN TRANSACTIONS OF {int(size)} ROWS").consume()


def copy(source, target, size):
    copied = {"nodes": 0, "relationships": 0}
    target.run("CREATE CONSTRAINT n10s_unique_uri IF NOT EXISTS FOR (r:Resource) REQUIRE r.uri IS UNIQUE").consume()
    for rows in batches(source, NODES, size):
        target.run(WRITE_NODES, rows=[{"labels": r["labels"], "props": r["props"]} for r in rows]).consume()
        copied["nodes"] += len(rows)
    for rows in batches(source, EDGES, size):
        target.run(WRITE_EDGES, rows=rows).consume()
        copied["relationships"] += len(rows)
    return copied


def main(argv):
    try:
        opts, rest = build.options(argv, flags=("--replace",))
        build.need(opts, "--target-env", "--report")
        if ("--source" in opts) == ("--source-env" in opts):
            raise Refusal("give exactly one of --source or --source-env")
        unknown = sorted(set(opts) - {"--source", "--source-env", "--target-env", "--report", "--replace", "--batch", "--query-timeout"})
        if rest or unknown:
            # Counted, never shown: an unknown option or a stray value is text the user supplied.
            raise Refusal(f"unknown option(s) or argument(s): {len(rest) + len(unknown)}; the flags are --source, --source-env, "
                          "--target-env, --report, --replace, --batch, --query-timeout")
        try:
            size = int(opts.get("--batch", 1000))
        except ValueError:
            raise Refusal("--batch needs a whole number") from None
        timeout = lv.query_timeout(opts)
        source_database = None
        if "--source-env" in opts:
            values = read_env_file(opts["--source-env"])
            source_uri = values["NEO4J_URI"]
            source_auth = (values["NEO4J_USERNAME"], values["NEO4J_PASSWORD"])
            source_database = values.get("NEO4J_DATABASE")
            if not source_database:
                raise Refusal("the source credentials must name NEO4J_DATABASE")
        else:
            password = os.environ.get("NEO4J_PASSWORD")
            if not password:
                raise Refusal("set NEO4J_PASSWORD to the local (source) password")
            source_uri, source_auth = opts["--source"], ("neo4j", password)
        target_values = read_env_file(opts["--target-env"])
        expected = verified_hash(opts["--report"])
    except (OSError, ValueError) as exc:
        print(f"ERROR {q(error_line('the arguments, the --target-env file or the report could not be read', exc))}",
              file=sys.stderr)
        return 2
    from neo4j import GraphDatabase
    try:
        with GraphDatabase.driver(source_uri, auth=source_auth) as src_driver, \
                GraphDatabase.driver(target_values["NEO4J_URI"],
                                     auth=(target_values["NEO4J_USERNAME"], target_values["NEO4J_PASSWORD"])) as dst_driver:
            database = target_values.get("NEO4J_DATABASE") or None
            source_session = src_driver.session(database=source_database) if source_database else src_driver.session()
            with source_session as raw_source, dst_driver.session(database=database) as raw_target:
                # Every statement on either side carries the server-side timeout (load_verify.Timed).
                source, target = lv.Timed(raw_source, timeout), lv.Timed(raw_target, timeout)
                # Compared by the server's own database id, before anything is written or deleted:
                # bolt://127.0.0.1 and bolt://localhost, or neo4j:// and bolt://, can reach one database.
                if database_identity(source) == database_identity(target):
                    print("FAIL the target is the source database (same db.info() id); --replace would delete "
                          "the verified graph. Nothing was written.")
                    return 1
                source_hash = graph_hash(source)
                if source_hash != expected:
                    print(f"FAIL the source graph hash {q(source_hash)} is not the report's {q(expected)}; "
                          "nothing was written to the target")
                    return 1
                present = count_nodes(target)
                if present and not opts.get("--replace"):
                    print(f"FAIL the target {describe_target(target_values)} holds {q(present)} nodes; "
                          "pass --replace to delete them first")
                    return 1
                if present:
                    empty_target(target, size)
                copied = copy(source, target, size)
                target_hash = graph_hash(target)
    except Exception as exc:  # a driver, network or Cypher error
        # The driver's own text can carry a URI with its password, so only the type is printed.
        print(f"FAIL the copy stopped on a driver, network or Cypher error ({q(type(exc).__name__)}); "
              "the target may hold a partial copy")
        return 1
    print(f"copied {q(copied['nodes'])} nodes and {q(copied['relationships'])} relationships to "
          f"{describe_target(target_values)}")
    if target_hash != source_hash:
        print(f"FAIL the target hash {q(target_hash)} differs from the source hash {q(source_hash)}")
        return 1
    print(f"the target hash equals the source hash: {q(source_hash)}")
    return 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):   # the same bytes on every computer
        stream.reconfigure(encoding="utf-8", errors=stream.errors)
    sys.exit(main(sys.argv[1:]))
