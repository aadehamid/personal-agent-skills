#!/usr/bin/env python3
"""scripts/gates.yaml lists the gates of this repository. These tests keep the list and the files that start the
gates together.

The list holds a fingerprint of each hook and workflow, so every change to one is reported, also a harmless one: a
script cannot tell a weaker gate from an equal one, and a person reading the entry can. The tests do not see a change
inside the script that a gate runs, a gate that never ran, or a review that is taken off the list."""
import hashlib
import os
from pathlib import Path
import shutil
import tempfile
import unittest

import yaml

ROOT = Path(__file__).resolve().parent.parent
CLASSES = {"local", "ci", "release", "conditional", "scheduled", "qualification", "integration", "advisory"}
NEEDED = {"id", "class", "protects", "run", "applies", "evidence", "stops"}
ALLOWED = NEEDED | {"files", "needs", "differs", "not_started_when"}
STARTED_BY_A_FILE = {"local", "ci", "release", "conditional", "scheduled"}


def starters(root):
    """Every file here that can start a gate: the workflows, and the pre-push hook with its gate."""
    found = [*root.glob(".github/workflows/*.yml"), *root.glob(".github/workflows/*.yaml"), *root.glob("scripts/hooks/pre-push*")]
    return {path.relative_to(root).as_posix() for path in found}


def problems(root):
    gates = yaml.safe_load((root / "scripts" / "gates.yaml").read_text(encoding="utf-8"))["gates"]
    ids = [gate.get("id") for gate in gates]
    found = [f"gate {name} is listed twice" for name in sorted({str(i) for i in ids if ids.count(i) > 1})]
    listed = set()
    for gate in gates:
        name, classes, files = gate.get("id"), set(gate.get("class") or []), gate.get("files") or {}
        empty = sorted(key for key in NEEDED if not gate.get(key))
        if empty or set(gate) - ALLOWED:
            found.append(f"gate {name}: empty or missing {empty}, unknown {sorted(set(gate) - ALLOWED)}")
        if classes - CLASSES:
            found.append(f"gate {name}: unknown class {sorted(classes - CLASSES)}")
        if classes & STARTED_BY_A_FILE and not files:
            found.append(f"gate {name} names no file that starts it")
        if not (root / str(gate.get("run"))).is_file():
            found.append(f"gate {name}: {gate.get('run')} does not exist")
        for file, recorded in files.items():
            listed.add(file)
            if not (root / file).is_file():
                found.append(f"gate {name}: {file} does not exist")
                continue
            if file.startswith("scripts/hooks/") and not os.access(root / file, os.X_OK):
                found.append(f"gate {name}: {file} is not executable, so it is left out without a word")
            now = hashlib.sha256((root / file).read_bytes()).hexdigest()
            if now != recorded:
                found.append(f"{file} changed. Read gate {name} in scripts/gates.yaml again, correct it, then record {now}")
    return found + [f"{file} is in no gate of scripts/gates.yaml" for file in sorted(starters(root) - listed)]


class Gates(unittest.TestCase):
    maxDiff = None

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "copy"
        gates = yaml.safe_load((ROOT / "scripts" / "gates.yaml").read_text(encoding="utf-8"))["gates"]
        for name in {"scripts/gates.yaml", *starters(ROOT), *(gate["run"] for gate in gates)}:
            (self.root / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / name, self.root / name)

    def after(self, name, old, new):
        """What is reported when one text in one file of the copy is replaced. The file is put back."""
        path = self.root / name
        text = path.read_text(encoding="utf-8")
        self.assertIn(old, text)
        path.write_text(text.replace(old, new, 1), encoding="utf-8", newline="\n")
        found = "\n".join(problems(self.root))
        path.write_text(text, encoding="utf-8", newline="\n")
        return found

    def test_the_list_matches_the_repository(self):
        self.assertEqual(problems(ROOT), [])
        self.assertEqual(problems(self.root), [], "the copy that the other tests change")

    def test_a_weaker_hook_or_workflow_is_reported(self):
        ci, windows, install = (f".github/workflows/{name}.yml" for name in ("ci", "windows", "install"))
        gate, hook = "scripts/hooks/pre-push.pre-entire", "scripts/hooks/pre-push"
        for label, name, old, new in (
            ("the gate stops before the check", gate, "refs=0\n", "exit 0\nrefs=0\n"),
            ("the gate forgives a failure", gate, 'scripts/check.sh"\n', 'scripts/check.sh" || true\n'),
            ("the hook starts no gate", hook, "pre-push.pre-entire", "pre-push.none"),
            ("CI only lists the steps", ci, '--shard "${{ matrix.shard }}', '--list --shard "${{ matrix.shard }}'),
            ("CI runs one shard twice", ci, "[1, 2, 3, 4, 5, 6]", "[1, 2, 3, 4, 5, 5]"),
            ("CI accepts a missing jar", ci, 'REQUIRE_TLC: "1"', 'REQUIRE_TLC: "0"'),
            ("the result can be skipped", ci, "- name: Every shard passed\n", "- name: Every shard passed\n        if: success()\n"),
            ("CI skips some pull requests", ci, "  pull_request:\n", '  pull_request:\n    paths: ["skills/**"]\n'),
            ("Windows loses its exit code", windows, "exit $run.ExitCode", "exit 0"),
            ("Windows starts for fewer changes", windows, '"skills/data/**"', '"skills/data/ontology/**"'),
            ("the installation leaves macOS out", install, "[macos-latest, ubuntu-latest]", "[ubuntu-latest]"),
        ):
            with self.subTest(label):
                self.assertIn(f"{name} changed. Read gate ", self.after(name, old, new))

    def test_a_hook_that_cannot_run_is_reported(self):
        for name in ("pre-push", "pre-push.pre-entire"):
            with self.subTest(name):
                path = self.root / "scripts/hooks" / name
                path.chmod(0o644)
                self.assertEqual(problems(self.root), [f"gate check: scripts/hooks/{name} is not executable, so it is left out without a word"])
                path.chmod(0o755)

    def test_a_weaker_list_is_reported(self):
        for label, old, new, expected in (
            ("no reason", "protects: Every rule of this repository that a script can check.", "protects:", "empty or missing ['protects']"),
            ("no condition", "    applies: Every pull request.\n", "", "empty or missing ['applies']"),
            ("an unknown class", "class: [local, ci]", "class: [local, cloud]", "unknown class ['cloud']"),
            ("the same gate twice", "- id: windows", "- id: check", "gate check is listed twice"),
            ("a script that is gone", "run: scripts/check_windows.sh", "run: scripts/check_win.sh", "scripts/check_win.sh does not exist"),
            ("a hook that is left out", "      scripts/hooks/pre-push: ", "      REVIEW_STANDARDS.md: ", "scripts/hooks/pre-push is in no gate"),
        ):
            with self.subTest(label):
                self.assertIn(expected, self.after("scripts/gates.yaml", old, new))

    def test_a_missing_and_an_unlisted_workflow_are_reported(self):
        folder = self.root / ".github/workflows"
        (folder / "windows.yml").rename(folder / "nightly.yml")
        self.assertEqual(problems(self.root), ["gate windows: .github/workflows/windows.yml does not exist",
                                               ".github/workflows/nightly.yml is in no gate of scripts/gates.yaml"])


if __name__ == "__main__":
    unittest.main()
