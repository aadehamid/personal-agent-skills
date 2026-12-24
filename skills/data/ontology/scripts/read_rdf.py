"""Read an RDF file for a check, from the file alone.

rdflib asks a server in two cases that look like reading a file: a JSON-LD file whose @context is an address, and an
address given in place of a file name. A check over saved files must give the same result tomorrow and without a
network, so both are refused before rdflib reads anything.
"""
import json
from pathlib import Path

from rdflib.util import guess_format


def outside_context(node):
    """The first context that this JSON-LD names but does not hold, or None. rdflib would read it from elsewhere."""
    if isinstance(node, dict):
        contexts = [node.get("@context")]
        while contexts:   # a list, in which rdflib also follows a list
            context = contexts.pop(0)
            if isinstance(context, str):
                return context
            contexts[:0] = context if isinstance(context, list) else []
        if "@import" in node:
            return str(node["@import"])
        node = list(node.values())
    if isinstance(node, list):
        return next((found for found in map(outside_context, node) if found is not None), None)
    return None


def load(graph, path):
    """graph.parse(path) for a file on this computer that needs nothing else. Raises ValueError when it does."""
    if not Path(path).exists():
        raise FileNotFoundError(f"{path}: there is no such file")
    data, kind = Path(path).read_bytes(), guess_format(str(path)) or "turtle"
    if kind == "json-ld":
        name = outside_context(json.loads(data))
        if name is not None:
            raise ValueError(f"{path}: names a context outside the file ({name}). To check it without asking a server, "
                             "copy that context into the file.")
    graph.parse(data=data, format=kind, publicID=Path(path).absolute().as_uri())   # what was looked at, and nothing else
