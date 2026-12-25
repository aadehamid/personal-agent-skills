"""Check that the coordinator and each specialist check a request with the same code and the same result.

ontology-engineering's request.py is the master. Each specialist that can start directly ships a byte-identical
copy, so it accepts and refuses the same requests for the same reasons. After editing the master, copy it:

    cp skills/data/ontology-engineering/scripts/request.py skills/data/ontology-validation/scripts/request.py
    cp skills/data/ontology-engineering/scripts/request.py skills/data/ontology-discovery/scripts/request.py
    cp skills/data/ontology-engineering/scripts/request.py skills/data/ontology-lifecycle/scripts/request.py

portable.py (locks, links and private folders on every system) is shared with ontology-lifecycle in the same way:

    cp skills/data/ontology-engineering/scripts/portable.py skills/data/ontology-lifecycle/scripts/portable.py

A specialist serves some kinds of request. For those it must give the coordinator's answer; for any other kind it
stops and sends the request back to the coordinator.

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
DATA = REPO / "skills" / "data"
SPECIALISTS = {"ontology-validation": (DATA / "ontology-validation" / "scripts", ("review",)),
               "ontology-discovery": (DATA / "ontology-discovery" / "scripts", ("new-work",)),
               "ontology-lifecycle": (DATA / "ontology-lifecycle" / "scripts", ("incident",))}

ROSTER = """authority = 'ontology-authority/1'

[[holder]]
who = 'steward'
may_grant = ['read', 'test', 'extract', 'draft', 'contain', 'approve', 'release']
"""
TOOLS = """tools = 'ontology-tools/1'

[[skill]]
name = 'ontology-validation'
version = 'v1'

[[skill]]
name = 'ontology-discovery'
version = 'v1'

[[skill]]
name = 'ontology-lifecycle'
version = 'v1'
"""
BASE = """request = 'ontology-request/1'
id = 'REQ-1'
kind = '{kind}'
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
action = '{second}'
granted_by = '{giver}'
{more}"""
DRAFT = "\n[[grant]]\naction = 'draft'\ngranted_by = 'steward'\n"
CONTAIN = DRAFT.replace("draft", "contain")


def review(extra="", sha="a" * 64, giver="steward"):
    return BASE.format(kind="review", extra=extra, sha=sha, giver=giver, second="test", more="")


def new_work(extra="", sha="a" * 64, giver="steward"):
    return BASE.format(kind="new-work", extra=extra, sha=sha, giver=giver, second="extract", more=DRAFT)


def incident(extra="", sha="a" * 64, giver="steward"):
    return BASE.format(kind="incident", extra=extra, sha=sha, giver=giver, second="test", more=CONTAIN)


# Each request with its kind and the coordinator's expected exit code.
REQUESTS = {
    "a ready review": ("review", review(), 0),
    "unknown authority": ("review", review(giver="mallory"), 1),
    "a review asking to release": ("review", review(extra="actions = ['read', 'test', 'release']"), 1),
    "an invalid packet": ("review", review(sha="not-a-digest"), 2),
    "an unknown field": ("review", review(extra="colour = 'blue'"), 2),
    "not TOML": (None, "request = \n", 2),
    "ready new work": ("new-work", new_work(), 0),
    "new work with unknown authority": ("new-work", new_work(giver="mallory"), 1),
    "new work asking to approve": ("new-work", new_work(extra="actions = ['read', 'extract', 'draft', 'approve']"),
                                   1),
    "invalid new work": ("new-work", new_work(sha="not-a-digest"), 2),
    "a ready incident": ("incident", incident(), 0),
    "an incident asking to edit": ("incident", incident(extra="actions = ['read', 'test', 'contain', 'draft']"), 1),
    # No specialist here serves a change: each stops and points to the coordinator.
    "a change": ("change", BASE.format(kind="change", extra="", sha="a" * 64, giver="steward", second="test",
                                       more=""), 1),
    "an incident without the right to contain": ("incident", BASE.format(
        kind="incident", extra="", sha="a" * 64, giver="steward", second="test", more=""), 1),
}


class SharedRequest(unittest.TestCase):
    def test_every_specialist_copy_is_byte_identical_to_the_master(self):
        for name, (folder, _) in SPECIALISTS.items():
            with self.subTest(name):
                self.assertEqual((folder / "request.py").read_bytes(), MASTER.read_bytes(),
                                 f"copy {MASTER.relative_to(REPO)} to {name}'s scripts folder")

    def test_the_copy_of_portable_is_byte_identical_to_the_master(self):
        self.assertEqual((DATA / "ontology-lifecycle/scripts/portable.py").read_bytes(), (MASTER.parent / "portable.py").read_bytes(),
                         "copy ontology-engineering's portable.py to ontology-lifecycle's scripts folder")

    def test_the_coordinator_and_each_specialist_give_the_same_answer_to_the_same_request(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "authority.toml").write_text(ROSTER)
            (folder / "tools.toml").write_text(TOOLS)
            for label, (kind, text, expected) in REQUESTS.items():
                (folder / "request.toml").write_text(text)
                argv = ["request.toml", "--authority", "authority.toml", "--tools", "tools.toml"]
                results = {}
                for name, script in [("coordinator", COORDINATOR)] + [
                        (n, f / "check_request.py") for n, (f, _) in SPECIALISTS.items()]:
                    run = subprocess.run([sys.executable, str(script), *argv], cwd=folder, capture_output=True,
                                         text=True, env={"PATH": "/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1"})
                    results[name] = (run.returncode, run.stdout, run.stderr)
                with self.subTest(label):
                    self.assertEqual(results["coordinator"][0], expected, results["coordinator"])
                    for name, (_, serves) in SPECIALISTS.items():
                        if expected == 2 or kind in serves:
                            self.assertEqual(results[name], results["coordinator"], name)
                        else:
                            code, out, _ = results[name]
                            self.assertEqual(code, 1, (name, out))
                            self.assertIn(f"{name} does not serve", out)
                            self.assertIn("route.py", out)


if __name__ == "__main__":
    unittest.main()
