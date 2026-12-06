# Optional local projection services

Use the maintained checkout's local runner when your rehearsal needs the Neo4j and Fuseki recipes in this folder. Keep the recipe directory beside the skill. The release copy uses supplied named endpoints.

Run the maintained entry point with the same options as the portable runner. Set the mode, paths and checks in the projection run configuration.

```sh
uv run --no-project --with rdflib python3 docker/run_managed_projection.py --config run.json --plan
uv run --no-project --with rdflib python3 docker/run_managed_projection.py --config run.json
```

The runner creates and removes the local instances. Use these settings to change a port or keep a test instance. The rest of the configuration follows the [portable runner guide](../references/run-config.md).

| Key | Needed by | What it holds |
|---|---|---|
| `neo4j`, `jena`, `explore_fuseki`, `triplestore_fuseki` | managed mode, optional | `{"compose_project", "bolt_port"}` or `{"compose_project", "port"}` for each container. The defaults are `lpg-local` on Bolt 17711, `lpg-jena` on 13031, `lpg-explore` on 13032 and `lpg-triplestore` on 13030. |
| `keep_neo4j` | managed mode, optional | `true` leaves the local Neo4j running at the end; otherwise it is removed. |
| `keep_jena` | managed mode, optional | `true` leaves the `jena` step's Fuseki running, loaded, once its round trip has passed; otherwise it is removed. A failed round trip removes it either way. Its dataset is in memory, so a restart empties it: reload it with `--only jena`. A later run starts it afresh. |


## Manual local load

**Run Neo4j in a container bound to localhost, with the pinned plugins, and remove it once `check-report` has passed, or when you stop.** Use the `neo4j:2025.06.2` image (Community edition), mount a plugins folder holding the checked n10s jar at `/plugins` and the import folder at `/import`, let the image install APOC, allow both procedure namespaces, and bind Bolt to `127.0.0.1` on a non-default port, with a password made for this run.

   **The default way to start it is the skill's compose file**, `docker/compose.yaml`, which pins the image by digest, fetches the n10s jar into the plugins folder and checks its SHA-256 before Neo4j starts, binds Bolt to `127.0.0.1`, and takes the password from `NEO4J_PASSWORD` (never written in the file). It needs the same run folder as below (`LPG_RUN`, holding `plugins/` and `import/`). From the `docker/` folder, with the run folder made as below:

   ```bash
   . "<run folder>/run.env"
   LPG_RUN="$RUN" NEO4J_PASSWORD="$PASSWORD" LPG_BOLT_PORT="$PORT" \
     docker compose -p "$CONTAINER" --profile neo4j up -d   # add --profile fuseki --build for add-on J
   ```

   Wait for the start with `docker compose -p "$CONTAINER" logs neo4j` showing `Started.`, run steps 1 to 3 below, then remove everything with `docker compose -p "$CONTAINER" --profile neo4j --profile fuseki down -v`, which removes the containers and their anonymous `/data` and `/logs` volumes, as `docker rm -f -v` does. Pass `--compose-project "$CONTAINER"` to `load_managed_projection.py` (in place of `--container`), so the clean-up line it prints is that `down -v` line. The manual recipe that follows is the reference for what the compose file does.

   The plugins folder must be writable: the image changes its owner and writes `apoc.jar` into it, so a read-only mount (`:ro`) stops the container. Make new folders for each run, and copy the checked n10s jar into the plugins folder, so the image never writes into the folder that holds your downloads.

   Agent tools often start a fresh shell for every command, so keep the run's settings in a file, not in shell variables: a mode-600 `run.env` in a new run folder, read at the start of each later command and deleted with the folder after removal. Pick a container name and a free host port for this run; the examples use `lpg-projection` and 17687.

   ```bash
   RUN=$(mktemp -d); chmod 711 "$RUN"; echo "$RUN"          # note this path; every later command starts from it
   mkdir -m 755 "$RUN/plugins" "$RUN/import"
   cp <downloads>/neosemantics-2025.06.1.jar "$RUN/plugins/"
   ( umask 077; printf 'CONTAINER=%q\nPORT=%q\nPASSWORD=%q\nRUN=%q\n' lpg-projection 17687 "$(openssl rand -hex 12)" "$RUN" > "$RUN/run.env" )
   . "$RUN/run.env"
   docker run -d --name "$CONTAINER" -p "127.0.0.1:$PORT:7687" \
     -e NEO4J_AUTH="neo4j/$PASSWORD" -e NEO4J_PLUGINS='["apoc"]' \
     -e NEO4J_dbms_security_procedures_unrestricted='apoc.*,n10s.*' \
     -v "$RUN/import":/import -v "$RUN/plugins":/plugins \
     neo4j:2025.06.2@sha256:0347fe5b1126dd328cc68a54449c2cf83636e348e2da1547abf62b2dbfad67f2
   ```

   The `chmod 711` on the run folder and `755` on the two mounted folders matter: a folder only its owner can open (what `mktemp -d` makes) stops the container at once ("Folder /plugins is not accessible for user: neo4j"), while `run.env` itself stays readable by you alone.

   Then wait for the start, and stop on a failure. The check is a function that returns, so a failure ends the command and not your shell:

   ```bash
   . "<run folder>/run.env"
   wait_for_neo4j() {
     for i in $(seq 1 60); do
       docker logs "$CONTAINER" 2>&1 | grep -q 'Started.' && return 0
       [ "$(docker inspect -f '{{.State.Running}}' "$CONTAINER")" = true ] || { docker logs "$CONTAINER" 2>&1 | tail -20; return 1; }
       docker logs "$CONTAINER" 2>&1 | grep -q ' ERROR ' && { docker logs "$CONTAINER" 2>&1 | tail -20; return 1; }
       sleep 3
     done
     echo 'Neo4j did not start in 180 seconds'; return 1
   }
   wait_for_neo4j
   ```

   Then, in this order, each command starting with `. "<run folder>/run.env"`:
   1. run `load_managed_projection.py` as the portable loader describes, with `NEO4J_PASSWORD="$PASSWORD"`, `--bolt "bolt://127.0.0.1:$PORT"`, `--import-dir "$RUN/import"`, `--plugins-dir "$RUN/plugins"`, `--container "$CONTAINER"` (or `--compose-project "$CONTAINER"` when you started it with the compose file) and the configuration, shape, data, `merged.ttl`, `loadable.nt`, `inferred.nt` and `--report` arguments, and `--separator` when the kept graph should use another separator than n10s's (`../references/pipeline.md`, rule 11; give the same value to every later command that reads the names back; `copy_graph.py` takes none). It prints its next step with that container name;
   2. if it exits 1 or 2, stop here and do not run `check-report`. No report exists then; on exit 1 after the database checks, `<report>.failed` holds the values. The run deleted the report path when it started, so if that path is the committed report, restore it (`git restore projection-report.json`) and never stage `<report>.failed`. To try again after a fix (a case with status `no case` needs a manual case in a `--manual-cases` file, `pipeline.md`, rule 14), rerun step 1 while the container is still up; `load_managed_projection.py` empties the database itself. If you stop instead, go to step 4. Every rerun runs every case again;
   3. run `build.py check-report --manifest projection-manifest.json --report projection-report.json`, as in the portable [running guide](../references/running.md); if you copy the graph to another Neo4j, such as Aura (`../references/add-ons.md`, add-on I), do it now, while the container is up;
   4. only then `docker rm -f -v "$CONTAINER"` (with the compose file, `docker compose -p "$CONTAINER" --profile neo4j --profile fuseki down -v`), then delete the run folder with its `run.env`. If you stop before `check-report` passes, do the same anyway; `docker ps -a` then lists no projection container. The `-v` removes the container's anonymous `/data` and `/logs` volumes; without it each run leaves them behind, and after a few runs Docker's disk fills and Neo4j fails to start ("Database name 'system' is invalid"). *Why:* the load script reads `file:///import/...`; Community edition has one user database, so the determinism check empties it between loads (`../references/pipeline.md`, rule 17); and a forgotten container with a known password is an open database on the workstation.


## Tested plugin and image pins

APOC is not downloaded: with `NEO4J_PLUGINS='["apoc"]'` the image copies the APOC jar it bundles into `/plugins` as `apoc.jar` (for `neo4j:2025.06.2`, SHA-256 `4df40cea7444ea193d08f8a679aa998c498196fe149c8c02badb998f1c9580fb`, from `apoc-2025.06.2-core.jar`). So pin the image instead: record its digest (`docker inspect --format '{{index .RepoDigests 0}}' neo4j:2025.06.2`; on 2026-10-23 it was `sha256:0347fe5b1126dd328cc68a54449c2cf83636e348e2da1547abf62b2dbfad67f2`), and let `load_verify.py --plugins-dir` record every jar's SHA-256 in the report. *Why:* a different jar changes which constraints run in the graph and how values round-trip.

## Local Fuseki counts rehearsal

Start the store with the skill's compose file: from `docker/`, `docker compose -p <project> --profile fuseki up -d --build` builds Fuseki 6.2.0 from `docker/fuseki/Dockerfile` (which fetches `jena-fuseki-docker-6.2.0.zip` and the server jar, checks each against a pinned SHA-256, and builds as Jena's own Dockerfile does on base images pinned by digest; `--build` keeps a stale local `lpg-fuseki:6.2.0` from being used) and serves an in-memory `/ds` on `127.0.0.1:13030` (`LPG_FUSEKI_PORT` changes it): `--gsp http://127.0.0.1:13030/ds --query http://127.0.0.1:13030/ds/query`. Remove it with `docker compose -p <project> --profile fuseki down -v`, with the same `-p` (running.md uses `-p "$CONTAINER"` for the projection stack; use it here too when Fuseki runs beside Neo4j).

It exits 0 when every count matches, 1 on a mismatch or a failed request, 2 on bad input. Tested on 2026-10-23 against Apache Jena Fuseki 6.2.0 in Docker, bound to `127.0.0.1`: Jena publishes no prebuilt image, and its Fuseki Docker page (https://jena.apache.org/documentation/fuseki2/fuseki-docker.html) builds one from the `jena-fuseki-docker` package. The test built it from `jena-fuseki-docker-6.2.0.zip` (SHA-256 `7a2dbc918a02adaba2a398c7cebf64c85a42d9a6717ade814acc14ca27d71c66`, checked against Maven Central's SHA-1) with `docker build --build-arg JENA_VERSION=6.2.0` and ran it with `--mem /ds`; `docker/fuseki/Dockerfile` now does the same in one build. The library files loaded as two graphs (100 and 1 triples), all three counts matched, a competency question returned 3 rows, and a changed export count failed the run. On a multi-module ontology, Fuseki loaded 12 named graphs and the per-graph, per-predicate and three-way counts matched for all 176 predicates. Fuseki 6.2.0 refused a `urn:x-` graph name as a relative IRI, which is why the default base has no `x-` namespace. Remove it afterwards with `docker compose -p <project> --profile fuseki down -v` (or `docker rm -f -v` for a container started by hand). The export and the comparison with the source (`multi-store.md`, hop 3) are the `rdf-store` skill's round trip.

## Recipe sources

| Source | Version and date | Where used | Detail |
| --- | --- | --- | --- |
| Fuseki Docker tools, https://jena.apache.org/documentation/fuseki2/fuseki-docker.html, and `jena-fuseki-docker` 6.2.0 on Maven Central | read 2026-10-23; 6.2.0 published 2026-07-31 | `add-ons.md`, add-on J | Jena publishes the Dockerfile, not an image; `docker/fuseki/Dockerfile` fetches the package and checks its SHA-256 (in add-on J), fetches `jena-fuseki-server-6.2.0.jar` and checks its SHA-256 (`2c92c598e65ab69d99820052e05f4277ed1d77980a8845f87545ad35b71a76ee`, computed 2026-10-23 from the jar whose SHA-1 matched Maven Central's `d3490295a2b95677c1227d25bca8564d40f993a7`), and builds as Jena's Dockerfile does, on `eclipse-temurin:21-alpine` and `alpine:3.21.2`, both pinned by digest. Fuseki 6.2.0 refused a `urn:x-` graph name as relative. |

**How to check for updates:** `curl -s https://repo1.maven.org/maven2/org/apache/jena/jena-fuseki-docker/maven-metadata.xml | grep release`.
