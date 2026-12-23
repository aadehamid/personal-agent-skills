#!/usr/bin/env python3
"""The lifecycle specialist's entry: check a request before handling an incident directly, with the same checks
the coordinator runs.

    uv run --no-project --python=">=3.11" python check_request.py REQUEST.toml --authority AUTHORITY.toml --tools TOOLS.toml [--json]

It runs request.py, a byte-identical copy of ontology-engineering's, as the specialist ontology-lifecycle: an
incident gets the same route, allowed actions and stops as the coordinator's route.py gives it, and any other
kind of request stops and is sent back to the coordinator. The formats, rules and exit codes are in request.py.
"""
import sys

sys.dont_write_bytecode = True
import request  # noqa: E402

if __name__ == "__main__":
    sys.exit(request.main(serving="ontology-lifecycle"))
