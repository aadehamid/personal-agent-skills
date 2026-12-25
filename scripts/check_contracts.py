"""Run the reviewed Home repository contracts with their existing dependencies."""
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
# The readiness harness must also work in a standalone copy of its two skills.
# Reuse its standard-library report checker without importing any ontology code.
VALIDATION = ROOT / "skills/data/ontology-validation/scripts"
sys.path.insert(0, str(VALIDATION))
from contract_report import CHECK_ARGS, classify, run_command, targets

INVENTORIES = (
    (ROOT, ROOT / "scripts/crosshair.toml"),
    (VALIDATION, VALIDATION / "readiness-contracts.toml"),
)
DEPENDENCIES = {
    "skills/data/ontology-change/scripts/test_impact.py": ("rdflib", "pyshacl"),
    "skills/data/ontology-change/scripts/test_rollout.py": ("rdflib", "pyshacl", "pyoxigraph"),
    "skills/data/ontology-engineering/scripts/test_reader.py": ("rdflib", "owlrl"),
    "skills/data/ontology-lifecycle/scripts/test_retire.py": ("rdflib", "pyshacl"),
    "skills/data/ontology-to-lpg/scripts/test_measure.py": ("rdflib", "pyshacl", "mcp-neo4j-data-modeling==0.8.2"),
    "skills/data/ontology-to-lpg/scripts/test_replay.py": ("rdflib", "pyshacl", "mcp-neo4j-data-modeling==0.8.2"),
    "skills/data/ontology-validation/scripts/test_check_answer.py": ("rdflib",),
    "skills/data/ontology-validation/scripts/test_answer_set.py": ("rdflib",),
    "skills/data/ontology-validation/scripts/test_demo.py": ("rdflib",),
    "skills/data/ontology-visualization/scripts/test_guide.py": ("markdown-it-py==4.4.0",),
    "skills/data/ontology-validation/scripts/test_readiness.py": ("rdflib",),
    "skills/data/ontology/scripts/test_release_gate.py": ("rdflib", "pyyaml", "pyshacl"),
    "skills/data/ontology/scripts/test_yaml_inputs.py": ("rdflib", "pyyaml", "pyshacl"),
    "skills/data/rdf-store/scripts/test_deliver.py": ("pyoxigraph", "rdflib"),
}


def check(target):
    args = ["uv", "run", "--quiet", "--no-project", "--python", sys.executable,
            "--with", "crosshair-tool==0.0.118",
            "--with", "z3-solver==5.5.0.0"]
    relative = target.source.relative_to(ROOT).as_posix()
    for package in DEPENDENCIES.get(relative, ()):
        args.extend(["--with", package])
    args.extend(["python", *CHECK_ARGS, target.name])
    code, stdout, stderr = run_command(args, target.source.parent)
    print(stdout, end="", flush=True)
    state, detail = classify(target, code, stdout, stderr)
    if state != "holds":
        raise ValueError(f"{target.name} exited {code} ({state}): {stderr or detail}")


def part(listed, which, count):
    """Part `which` of `count`: target `which` and every `count`-th one after it, in inventory order.

    Every entry of the list is in one part, so the `count` parts together check each entry once. A
    function that two inventories list is two entries.
    """
    if not 1 <= which <= count:
        raise ValueError(f"part {which} of {count} does not exist")
    mine = listed[which - 1::count]
    if not mine:
        raise ValueError(f"part {which} of {count} has no target: there are {len(listed)} targets")
    return mine


def chosen(args):
    """(which, count) from the arguments: nothing for every target, or --part K/N."""
    if not args:
        return 1, 1
    numbers = args[1].split("/") if len(args) == 2 and args[0] == "--part" else []
    if len(numbers) != 2 or not all(n.isascii() and n.isdigit() for n in numbers):
        raise ValueError("usage: check_contracts.py [--part K/N]")
    return int(numbers[0]), int(numbers[1])


def main(args):
    which, count = chosen(args)
    # Every part reads both inventories whole, so a contract that changed stops each of them.
    listed = [target for root, manifest in INVENTORIES for target in targets(root, manifest)]
    mine = part(listed, which, count)
    for target in mine:
        print(f"Checking {target.name} ({len(target.posts)} postconditions)", flush=True)
        check(target)
    posts = sum(len(target.posts) for target in mine)
    of = "" if count == 1 else f", part {which} of {count} of {len(listed)} targets"
    print(f"CrossHair confirmed {posts} postconditions on {len(mine)} targets{of}.")


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except (ValueError, SyntaxError, OSError, subprocess.TimeoutExpired) as error:
        sys.exit(f"CrossHair check failed: {error}")
