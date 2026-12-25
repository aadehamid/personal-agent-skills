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


def main():
    count = posts = 0
    for root, manifest in INVENTORIES:
        for target in targets(root, manifest):
            print(f"Checking {target.name} ({len(target.posts)} postconditions)", flush=True)
            check(target)
            count += 1
            posts += len(target.posts)
    print(f"CrossHair confirmed {posts} postconditions on {count} targets.")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, SyntaxError, OSError, subprocess.TimeoutExpired) as error:
        sys.exit(f"CrossHair check failed: {error}")
