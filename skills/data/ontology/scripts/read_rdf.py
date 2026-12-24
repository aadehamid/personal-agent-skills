"""Read an RDF file for a check, from the file alone.

rdflib asks a server in two cases that look like reading a file: a JSON-LD file whose @context is an address, and an
address given in place of a file name. A check over saved files must give the same result tomorrow and without a
network, so both are refused before rdflib reads anything.
"""
import json
import os

from rdflib.util import guess_format


def outside_context(node):
    """The first context that this JSON-LD names but does not hold, or None. rdflib would read it from elsewhere."""
    if isinstance(node, dict):
        contexts = node.get("@context")
        named = [c for c in (contexts if isinstance(contexts, list) else [contexts]) if isinstance(c, str)]
        if named or "@import" in node:
            return named[0] if named else str(node["@import"])
        node = list(node.values())
    if isinstance(node, list):
        return next((found for found in map(outside_context, node) if found is not None), None)
    return None


def load(graph, path):
    """graph.parse(path) for a file on this computer that needs nothing else. Raises ValueError when it does."""
    if not os.path.exists(path):
        raise FileNotFoundError(f"{path}: there is no such file")
    if guess_format(os.fspath(path)) == "json-ld":
        with open(path, "rb") as f:
            name = outside_context(json.loads(f.read()))
        if name is not None:
            raise ValueError(f"{path}: names a context outside the file ({name}). To check it without asking a server, "
                             "copy that context into the file.")
    graph.parse(path)
