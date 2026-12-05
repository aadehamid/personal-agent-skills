# Disposable local Fuseki

Use this recipe in a maintained skill checkout when you need a fresh test dataset. From this directory, run `docker compose -p <project> up -d --build`. This builds Fuseki 6.2.0 from the checked package and server jar in the recipe. It sets up an in-memory dataset at `/ds`. Set `RDF_FUSEKI_PORT` to change the default port of 13031.

After the rehearsal, run `docker compose -p <project> down -v` with the same project name. The tests compare this recipe's build steps with the copy used by ontology-to-lpg. Update both if you change a pin.

The [October 24 and 25, 2026 round-trip tests](../README.md) used Fuseki 6.2.0 under Docker 29.8.2.

## Source pins

The [recipe](fuseki/Dockerfile) checks the SHA-256 of both Apache Jena 6.2.0 downloads. The digests below were verified against Maven Central on 2026-12-05. Compare the published versions in [Maven metadata](https://repo.maven.apache.org/maven2/org/apache/jena/jena-fuseki-docker/maven-metadata.xml) and read the release's Dockerfile before updating the pins. [Apache Jena Docker tools](https://jena.apache.org/documentation/fuseki2/fuseki-docker.html)

| Artifact | SHA-256 |
| --- | --- |
| [Fuseki Docker tools ZIP](https://repo.maven.apache.org/maven2/org/apache/jena/jena-fuseki-docker/6.2.0/jena-fuseki-docker-6.2.0.zip) | `7a2dbc918a02adaba2a398c7cebf64c85a42d9a6717ade814acc14ca27d71c66` |
| [Fuseki server JAR](https://repo.maven.apache.org/maven2/org/apache/jena/jena-fuseki-server/6.2.0/jena-fuseki-server-6.2.0.jar) | `2c92c598e65ab69d99820052e05f4277ed1d77980a8845f87545ad35b71a76ee` |

The image digests returned by Docker Hub on 2026-12-05 match the recipe. Use `docker buildx imagetools inspect` to check tags and pinned digests before an update.

| Image | Manifest digest |
| --- | --- |
| [Eclipse Temurin 21 Alpine](https://hub.docker.com/_/eclipse-temurin) | `sha256:fd52084c35bbac78890d95d57707d31ffc9d7a3324199e89c06be2a9dc71bfa0` |
| [Alpine 3.21.2](https://hub.docker.com/_/alpine) | `sha256:56fa17d2a7e7f168a043a2712e63aed1f8543aeafdcee47c58dcffe38ed51099` |
