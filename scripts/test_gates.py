#!/usr/bin/env python3
"""scripts/gates.yaml says which gates this repository has. These tests compare it with the hook and the workflows.

`problems` returns what differs. The first test expects nothing for this repository. Every other test weakens a copy
in one way and expects that to be reported, so the comparison is known to see it."""
from pathlib import Path
import re
import shutil
import tempfile
import unittest

import yaml

ROOT = Path(__file__).resolve().parent.parent
WORKFLOWS = ".github/workflows"
CLASSES = {"local", "ci", "release", "conditional", "scheduled", "qualification", "integration", "advisory"}
NEEDED = {"id", "class", "protects", "command", "stops"}
ALLOWED = NEEDED | {"hook", "workflow", "result", "runs_on", "applies", "differs_in_ci", "may_skip"}


def read(path):
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def triggers(workflow):
    """The events that start a workflow, in the form of `runs_on`: always, paths, or the branches of a push."""
    on = workflow.get("on", workflow.get(True))  # YAML 1.1 reads a bare `on` as true
    if isinstance(on, str):
        on = [on]
    if isinstance(on, list):
        on = {event: None for event in on}
    found = {}
    for event, how in on.items():
        how = how or {}
        if event == "push":
            found[event] = how.get("branches", "every branch")
        elif set(how) & {"paths", "paths-ignore"}:
            found[event] = "paths"
        else:
            found[event] = "always" if not how else sorted(how)
    return found


def lines_that_run(text):
    lines = (line.strip() for line in str(text).splitlines())  # YAML reads `run: true` as a boolean
    return [line for line in lines if line and not line.startswith("#")]


def names(command, text):
    """Whether a line of a script starts the command, and nothing on that line can hide its result."""
    start = r"(cd \S+ && )?(exec )?(python3 (-\w+ )*)?(\./)?"
    return any(re.fullmatch(rf"{start}{re.escape(command)}( [^|;&]*)?", line) for line in lines_that_run(text))


def workflow_problems(gate, workflow):
    where, jobs = gate["workflow"], workflow["jobs"]
    if triggers(workflow) != gate.get("runs_on"):
        yield f"{where} starts on {triggers(workflow)}, and gates.yaml says {gate.get('runs_on')}"
    result = jobs.get(gate.get("result"))
    if result is None:
        yield f"{where} has no job {gate.get('result')}, which gates.yaml names as the result"
        return
    running = {name: job for name, job in jobs.items()
               if any(names(gate["command"], step.get("run", "")) for step in job.get("steps", []))}
    if not running:
        yield f"{where} does not run {gate['command']}"
    for name, job in jobs.items():
        if "continue-on-error" in job:
            yield f"{where}: job {name} can fail without failing the run"
        if name in running and "if" in job:
            yield f"{where}: job {name} runs {gate['command']} only under a condition"
        for step in job.get("steps", []):
            if "continue-on-error" in step:
                yield f"{where}: a step of job {name} can fail without failing the job"
            if "if" in step and names(gate["command"], step.get("run", "")):
                yield f"{where}: job {name} runs {gate['command']} only under a condition"
    for name in running:
        if name == gate["result"]:
            continue
        needs = result.get("needs", [])
        asked = f'test "${{{{ needs.{name}.result }}}}" = success'
        if name not in ([needs] if isinstance(needs, str) else needs) or result.get("if") != "always()" \
                or not any(asked in lines_that_run(step.get("run", "")) for step in result.get("steps", [])):
            yield f"{where}: job {gate['result']} does not fail when job {name} did not succeed"
    if "ci" in gate["class"]:
        declared = set(gate.get("differs_in_ci", {}))
        used = {key for part in [workflow, *jobs.values(), *(s for j in jobs.values() for s in j.get("steps", []))]
                for key in part.get("env", {})}
        if used != declared:
            yield f"{where} sets {sorted(used)}, and gates.yaml explains {sorted(declared)}"


def problems(root):
    gates = read(root / "scripts" / "gates.yaml")["gates"]
    ids = [gate.get("id") for gate in gates]
    found = [f"gate {name} is listed twice" for name in {i for i in ids if ids.count(i) > 1}]
    for gate in gates:
        name = gate.get("id")
        if NEEDED - set(gate) or set(gate) - ALLOWED:
            found.append(f"gate {name}: missing {sorted(NEEDED - set(gate))}, unknown {sorted(set(gate) - ALLOWED)}")
            continue
        if not gate["class"] or set(gate["class"]) - CLASSES:
            found.append(f"gate {name}: the class is {gate['class']}")
        if "conditional" in gate["class"] and not gate.get("applies"):
            found.append(f"gate {name} is conditional and does not say when it applies")
        if not (root / gate["command"]).is_file():
            found.append(f"gate {name}: {gate['command']} does not exist")
        if "local" in gate["class"]:
            hook = root / gate.get("hook", "no hook named")
            last = lines_that_run(hook.read_text(encoding="utf-8"))[-1:] if hook.is_file() else []
            if last != [f'exec "$(git rev-parse --show-toplevel)/{gate["command"]}"']:
                found.append(f"gate {name}: the hook does not end by running {gate['command']}")
        if "workflow" in gate:
            path = root / WORKFLOWS / gate["workflow"]
            found += workflow_problems(gate, read(path)) if path.is_file() else [f"{gate['workflow']} does not exist"]
        elif {"ci", "release"} & set(gate["class"]):
            found.append(f"gate {name} names no workflow")
    listed = {gate.get("workflow") for gate in gates}
    here = {path.name for pattern in ("*.yml", "*.yaml") for path in (root / WORKFLOWS).glob(pattern)}
    return found + [f"{name} is in no gate of gates.yaml" for name in sorted(here - listed)]


class Gates(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "copy"
        shutil.copytree(ROOT / WORKFLOWS, self.root / WORKFLOWS)
        for name in ("gates.yaml", "check.sh", "check_windows.sh", "rehearse_install.py", "hooks/pre-push.pre-entire"):
            (self.root / "scripts" / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / "scripts" / name, self.root / "scripts" / name)

    def change(self, name, old, new):
        path = self.root / name
        text = path.read_text(encoding="utf-8")
        self.assertIn(old, text)
        path.write_text(text.replace(old, new, 1), encoding="utf-8")

    def test_the_list_matches_the_hook_and_the_workflows(self):
        self.assertEqual(problems(ROOT), [])
        self.assertEqual(problems(self.root), [], "the copy that the other tests weaken")

    def test_every_way_to_weaken_a_gate_is_reported(self):
        ci, windows, hook = f"{WORKFLOWS}/ci.yml", f"{WORKFLOWS}/windows.yml", "scripts/hooks/pre-push.pre-entire"
        run = '        run: ./scripts/check.sh --shard "${{ matrix.shard }}/${{ strategy.job-total }}"'
        cases = {
            "the hook runs nothing": (hook, 'exec "$(git rev-parse', '# exec "$(git rev-parse', "the hook does not end"),
            "the hook forgives a failure": (hook, 'scripts/check.sh"\n', 'scripts/check.sh" || true\n', "the hook does not end"),
            "CI runs something else": (ci, "./scripts/check.sh --shard", "echo ./scripts/other.sh --shard", "does not run scripts/check.sh"),
            "CI only prints the command": (ci, "run: ./scripts/check.sh", "run: echo ./scripts/check.sh", "does not run scripts/check.sh"),
            "CI forgives a failure": (ci, run, run + " || true", "does not run scripts/check.sh"),
            "CI names the check in a comment": (ci, run, "        run: |\n          # ./scripts/check.sh\n          true", "does not run scripts/check.sh"),
            "CI skips some pull requests": (ci, "  pull_request:\n", '  pull_request:\n    paths: ["skills/**"]\n', "ci.yml starts on"),
            "CI leaves main out": (ci, "  push:\n    branches: [main]\n", "", "ci.yml starts on"),
            "a job may fail": (ci, "    timeout-minutes: 30\n", "    timeout-minutes: 30\n    continue-on-error: true\n", "can fail without failing the run"),
            "a step may fail": (ci, run, run + "\n        continue-on-error: true", "can fail without failing the job"),
            "a step has a condition": (ci, run, run + "\n        if: github.actor != 'x'", "only under a condition"),
            "a job has a condition": (windows, "    runs-on: windows-latest\n", "    runs-on: windows-latest\n    if: false\n", "only under a condition"),
            "the result ignores the shards": (ci, 'run: test "${{ needs.shard.result }}" = success', "run: true", "does not fail when job shard"),
            "the result is skipped after a failure": (ci, "    if: always()\n", "", "does not fail when job shard"),
            "CI no longer needs the jar": (ci, '    env:\n', '    env:\n      CHECK_JOBS: "1"\n', "gates.yaml explains"),
            "a gate loses its reason": ("scripts/gates.yaml", "    protects: Every rule", "    note: Every rule", "missing ['protects']"),
            "a condition is not stated": ("scripts/gates.yaml", "    applies: When a change", "    # applies: When a change", "does not say when it applies"),
        }
        kept = {name: (self.root / name).read_text(encoding="utf-8") for name in (ci, windows, hook, "scripts/gates.yaml")}
        for label, (name, old, new, expected) in cases.items():
            with self.subTest(label):
                self.change(name, old, new)
                found = "\n".join(problems(self.root))
                (self.root / name).write_text(kept[name], encoding="utf-8")
                self.assertIn(expected, found)

    def test_a_missing_and_an_unlisted_workflow_are_reported(self):
        folder = self.root / WORKFLOWS
        (folder / "windows.yml").rename(folder / "nightly.yml")
        self.assertEqual(problems(self.root), ["windows.yml does not exist", "nightly.yml is in no gate of gates.yaml"])


if __name__ == "__main__":
    unittest.main()
