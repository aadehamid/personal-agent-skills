#!/usr/bin/env python3
"""The coordinator's entry: route an ontology request to one entry point without widening anyone's authority.

    uv run --no-project --python=">=3.11" python route.py REQUEST.toml --authority AUTHORITY.toml --tools TOOLS.toml [--json]

The formats, rules and exit codes are in request.py, which each specialist's check_request.py shares.
"""
import sys

sys.dont_write_bytecode = True
import request  # noqa: E402

if __name__ == "__main__":
    sys.exit(request.main())
