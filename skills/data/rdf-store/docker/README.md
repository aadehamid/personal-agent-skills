# Disposable local Fuseki

Use this recipe in a maintained skill checkout when you need a fresh test dataset. From this directory, run `docker compose -p <project> up -d --build`. This builds Fuseki 6.2.0 from the checked package and server jar in the recipe. It sets up an in-memory dataset at `/ds`. Set `RDF_FUSEKI_PORT` to change the default port of 13031.

After the rehearsal, run `docker compose -p <project> down -v` with the same project name. The tests compare this recipe's build steps with the copy used by ontology-to-lpg. Update both recipes if you change a pin. Check the companion projection documentation and run the full repository check after a pin change.

The [October 24 and 25, 2026 round-trip tests](../README.md) used Fuseki 6.2.0 under Docker 29.8.2.

## Source pins

The [recipe](fuseki/Dockerfile) holds the four SHA-256 pins. When updating them, download the exact release artifacts from Maven Central and hash them. Read the upstream build instructions in the tools archive before changing the build steps. [Fuseki tools archive](https://repo.maven.apache.org/maven2/org/apache/jena/jena-fuseki-docker/) · [Fuseki server archive](https://repo.maven.apache.org/maven2/org/apache/jena/jena-fuseki-server/) · [Apache Jena Docker tools](https://jena.apache.org/documentation/fuseki2/fuseki-docker.html)

Use `docker buildx imagetools inspect` to resolve the current image tags and to inspect each pinned digest. A rolling tag may move independently of the pin. Check `eclipse-temurin:21-alpine` and `alpine:3.21.2`. Run `uv run --no-project python -m unittest discover -s . -p test_fuseki_image.py` from this directory to confirm that both recipes use the same build steps and pins. [Eclipse Temurin images](https://hub.docker.com/_/eclipse-temurin) · [Alpine images](https://hub.docker.com/_/alpine)
