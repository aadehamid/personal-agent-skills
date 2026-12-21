"""Check that the coordinator and each specialist check a request with the same code and the same result.

ontology-engineering's request.py is the master. Each specialist that can start directly ships a byte-identical
copy, so it accepts and refuses the same requests for the same reasons. After editing the master, copy it:

    cp skills/data/ontology-engineering/scripts/request.py skills/data/ontology-validation/scripts/request.py

Run from the repository root: python3 -m unittest discover -s scripts -p test_shared_request.py
"""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
MASTER = REPO / "skills" / "data" / "ontology-engineering" / "scripts" / "request.py"
COORDINATOR = MASTER.parent / "route.py"
SPECIALISTS = {"ontology-validation": REPO / "skills" / "data" / "ontology-validation" / "scripts"}

ROSTER = """authority = 'ontology-authority/1'

[[holder]]
who = 'steward'
may_grant = ['read', 'test', 'draft', 'approve', 'release']
"""
TOOLS = """tools = 'ontology-tools/1'

[[skill]]
name = 'ontology-validation'
version = 'v1'
"""
BASE = """request = 'ontology-request/1'
id = 'REQ-1'
kind = 'review'
caller = 'reviewer'
owner = 'steward'
purpose = 'Check the release answers CQ1 exactly'
scope = ['release/loans.ttl']
{extra}
[[target]]
path = 'release/loans.ttl'
sha256 = '{sha}'

[[grant]]
action = 'read'
granted_by = 'steward'

[[grant]]
action = 'test'
granted_by = '{giver}'
"""
REQUESTS = {
    "a ready review": BASE.format(extra="", sha="a" * 64, giver="steward"),
    "unknown authority": BASE.format(extra="", sha="a" * 64, giver="mallory"),
    "a review asking to release": BASE.format(extra="actions = ['read', 'test', 'release']", sha="a" * 64,
                                              giver="steward"),
    "an invalid packet": BASE.format(extra="", sha="not-a-digest", giver="steward"),
    "an unknown field": BASE.format(extra="colour = 'blue'", sha="a" * 64, giver="steward"),
    "not TOML": "request = \n",
}


class SharedRequest(unittest.TestCase):
    def test_every_specialist_copy_is_byte_identical_to_the_master(self):
        for name, folder in SPECIALISTS.items():
            with self.subTest(name):
                self.assertEqual((folder / "request.py").read_bytes(), MASTER.read_bytes(),
                                 f"copy {MASTER.relative_to(REPO)} to {name}'s scripts folder")

    def test_the_coordinator_and_each_specialist_give_the_same_answer_to_the_same_request(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "authority.toml").write_text(ROSTER)
            (folder / "tools.toml").write_text(TOOLS)
            for label, text in REQUESTS.items():
                (folder / "request.toml").write_text(text)
                argv = ["request.toml", "--authority", "authority.toml", "--tools", "tools.toml"]
                results = {}
                for name, script in [("coordinator", COORDINATOR)] + [
                        (n, f / "check_request.py") for n, f in SPECIALISTS.items()]:
                    run = subprocess.run([sys.executable, str(script), *argv], cwd=folder, capture_output=True,
                                         text=True, env={"PATH": "/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1"})
                    results[name] = (run.returncode, run.stdout, run.stderr)
                with self.subTest(label):
                    expected = {"a ready review": 0, "unknown authority": 1, "a review asking to release": 1}
                    self.assertEqual(results["coordinator"][0], expected.get(label, 2), results["coordinator"])
                    for name in SPECIALISTS:
                        self.assertEqual(results[name], results["coordinator"], name)


if __name__ == "__main__":
    unittest.main()
