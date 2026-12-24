#!/usr/bin/env python3
"""Run the manual loader with cleanup instructions for a maintained recipe."""

import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from load_verify import main, q  # noqa: E402

DEFAULT_CONTAINER = "lpg-projection"


def container_name(opts):
    """The container the printed next steps name: --container, else $LPG_CONTAINER, else lpg-projection."""
    return opts.get("--container") or os.environ.get("LPG_CONTAINER") or DEFAULT_CONTAINER


def remove_command(opts):
    """The clean-up line: `docker compose -p <project> ... down -v` when --compose-project names the
    project the services were started under (docker/compose.yaml), else `docker rm -f -v`."""
    if opts.get("--compose-project"):
        return f"docker compose -p {q(opts['--compose-project'])} --profile neo4j --profile fuseki down -v"
    return f"docker rm -f -v {q(container_name(opts))}"


def print_cleanup(opts):
    print(f"Clean up the local service with: {remove_command(opts)}")


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):   # the same bytes on every computer
        stream.reconfigure(encoding="utf-8", errors=stream.errors)
    sys.exit(main(sys.argv[1:], cleanup=print_cleanup))
