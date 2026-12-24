"""Read an RDF file for a check, from the file alone.

rdflib leaves the file in two cases that look like reading it: a JSON-LD file that names its @context by address, on a
server or in another file, and an address given in place of a file name. A check over saved files must give the same
result tomorrow and without a network, so both are refused before rdflib reads anything else.
"""
from contextlib import contextmanager
from pathlib import Path

from rdflib.plugins.shared.jsonld import context


class Elsewhere(ValueError):
    """The address of a context that the JSON-LD names but does not hold."""


@contextmanager
def nothing_from_elsewhere():
    """While this holds, rdflib loads no JSON-LD context by its address. rdflib has no setting for it, so this takes
    the place of the one function through which it loads a context. test_validation.py shows that it does."""
    read = context.source_to_json

    def refuse(source, *_, **__):
        raise Elsewhere(str(source))
    context.source_to_json = refuse
    try:
        yield
    finally:
        context.source_to_json = read


def load(graph, path):
    """graph.parse(path) for a file on this computer that needs nothing else. Raises ValueError when it does."""
    if not Path(path).exists():
        raise FileNotFoundError(f"{path}: there is no such file")
    try:
        with nothing_from_elsewhere():
            graph.parse(path)
    except Elsewhere as exc:
        raise ValueError(f"{path}: names a context by its address ({exc}). To check the file on its own, copy that "
                         "context into the file.") from None
