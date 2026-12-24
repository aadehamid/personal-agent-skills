"""Read an RDF file for a check, from the file alone.

rdflib leaves the file in two cases that look like reading it: a JSON-LD file whose @context lies on a server or in
another file, and an address given in place of a file name. A check over saved files must give the same result tomorrow
and without a network, so both are refused before rdflib reads anything outside the file.
"""
from contextlib import contextmanager
from pathlib import Path

from rdflib.plugins.shared.jsonld import context
from rdflib.util import guess_format


class Elsewhere(ValueError):
    """A context that the JSON-LD names but does not hold."""


@contextmanager
def nothing_from_elsewhere():
    """While this holds, rdflib loads no JSON-LD context from outside the document. rdflib has no setting for it, so
    this takes the place of the one function through which it loads a context. test_validation.py shows that it does."""
    read = context.source_to_json

    def held(source, *rest, **more):
        if not str(source).startswith("data:"):   # a data: address holds the context itself
            raise Elsewhere(str(source))
        return read(source, *rest, **more)
    context.source_to_json = held
    try:
        yield
    finally:
        context.source_to_json = read


def load(graph, path):
    """graph.parse(path) for a file on this computer that needs nothing else. Raises ValueError when it does."""
    if not Path(path).exists():
        raise FileNotFoundError(f"{path}: there is no such file")
    full = Path(path).absolute()
    try:
        with nothing_from_elsewhere():
            graph.parse(data=full.read_bytes(), format=guess_format(str(full)) or "turtle", publicID=full.as_uri())
    except Elsewhere as exc:
        raise ValueError(f"{path}: names a context outside the file ({exc}). To check it from the file alone, "
                         "copy that context into the file.") from None
