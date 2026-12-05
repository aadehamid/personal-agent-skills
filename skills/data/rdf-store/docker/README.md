# Disposable local Fuseki

Use this recipe in a maintained skill checkout when you need a fresh test dataset. From this directory, run `docker compose -p <project> up -d --build`. This builds Fuseki 6.2.0 from the checked package and server jar in the recipe. It sets up an in-memory dataset at `/ds`. Set `RDF_FUSEKI_PORT` to change the default port of 13031.

After the rehearsal, run `docker compose -p <project> down -v` with the same project name. The tests compare this recipe's build steps with the copy used by ontology-to-lpg. Update both if you change a pin.

The [October 24 and 25, 2026 round-trip tests](../README.md) used Fuseki 6.2.0 under Docker 29.8.2.

The recipe uses Apache Jena's `jena-fuseki-docker` package and `jena-fuseki-server` JAR from Maven Central. See the source register for the upstream Dockerfile, JAR verification, base image digests and update check. [Apache Jena Docker tools](https://jena.apache.org/documentation/fuseki2/fuseki-docker.html) · [Triple-store recipe sources](../../ontology-to-lpg/SOURCES.md#8-triple-stores)
