"""One rehearsal of the whole life of a module, in two domains that share nothing: a bakery and a clinic.

Each goes through a change that nobody reported, its repair, stale output after the case was closed, a false alarm, an
exception that ran out, and a retirement that a quiet log could not have allowed and that a returning user contradicts.
Run: uv run --no-project --python=">=3.11" --with rdflib --with pyshacl python -m unittest test_rehearsal
"""
import contextlib
import hashlib
import io
import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(HERE))
import retire  # noqa: E402
import watch  # noqa: E402

DAY = timedelta(days=1)
BAKERY = dict(base="https://id.example.org/bakery/", module="bread", cls="Loaf", old="price", new="listPrice",
              source="A label names the price.\n", changed="A label names the price and the allergens.\n",
              output="LABEL price\n", repaired="LABEL price allergens\n", use="labels", owner="shop lead",
              steward="bread steward", approver="bakery owner")
CLINIC = dict(base="https://id.example.net/clinic/", module="dosing", cls="Order", old="doseText", new="doseAmount",
              source="Check the kidney value once a year.\n", changed="Check the kidney value every six months.\n",
              output="remind after 365 days\n", repaired="remind after 182 days\n", use="reminder-list",
              owner="ward pharmacist", steward="dosing steward", approver="head of pharmacy")


def toml(value):
    if isinstance(value, dict):
        return "{ " + ", ".join(f"{json.dumps(k)} = {toml(v)}" for k, v in value.items()) + " }"
    return "[" + ", ".join(map(toml, value)) + "]" if isinstance(value, list) else (
        json.dumps(value) if isinstance(value, (str, int)) else str(value))


class Rehearsal:
    def __init__(self, test, home, domain):
        self.test, self.home, self.d = test, Path(home), domain
        self.clock = datetime(2026, 9, 1, 8, tzinfo=timezone.utc)
        d = domain
        for name in ("decision.md", "moving.md", "notice.md", "read.md"):
            self.write(name, "Said and agreed.\n")
        self.write("questions.toml", 'catalogue = "question-catalogue/1"\nquestion = []\n')
        self.write("source.md", d["source"])
        self.write("output.txt", d["output"])
        terms = "".join(f'<{d["base"]}{t}> a owl:DatatypeProperty ; rdfs:label "{t}"@en ; '
                        f'skos:definition "It says {t}."@en ; rdfs:domain <{d["base"]}{d["cls"]}> .\n'
                        for t in ("code", d["old"]))
        self.package("1.0.0", terms)
        self.package("2.0.0", terms + f'<{d["base"]}{d["old"]}> owl:deprecated true ; dcterms:isReplacedBy '
                     f'<{d["base"]}{d["new"]}> .\n<{d["base"]}{d["new"]}> a owl:DatatypeProperty ; rdfs:label "n"@en ; '
                     'skos:definition "An amount with its unit."@en .\n')
        self.write("register/register.toml", 'register = "consumer-register/1"\nattest_days = 400\n[[coverage]]\n'
                   f'module = "{d["module"]}"\nstated_by = "{d["approver"]}"\non = 2026-09-01\nwords = "All."\n')
        self.attest(d["old"], "1.0.0", self.clock.date())
        self.items = {
            "source": self.item("source", path="source.md", sha256=self.sha("source.md"), version="1"),
            "output": self.item("source", path="output.txt", sha256=self.sha("output.txt"), version="1")}

    def write(self, name, text):
        path = self.home / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")

    def sha(self, name):
        return hashlib.sha256((self.home / name).read_bytes()).hexdigest()

    def package(self, version, body):
        d, folder = self.d, f"releases/{self.d['module']}/{version}/"
        head = "".join(f"@prefix {p}: <{i}> .\n" for p, i in (
            ("owl", "http://www.w3.org/2002/07/owl#"), ("rdfs", "http://www.w3.org/2000/01/rdf-schema#"),
            ("skos", "http://www.w3.org/2004/02/skos/core#"), ("dcterms", "http://purl.org/dc/terms/")))
        self.write(f"{folder}{d['module']}.ttl", f'{head}<{d["base"]}{d["module"]}> a owl:Ontology ; owl:versionIRI '
                   f'<{d["base"]}{d["module"]}/{version}> ; owl:versionInfo "{version}" .\n{body}')
        self.write(f"{folder}shapes.ttl", head)
        files = {n: self.sha(folder + n) for n in (f"{d['module']}.ttl", "shapes.ttl")}
        self.write(f"{folder}manifest.json", json.dumps({"files": files, "depends_on": {}}))

    def attest(self, term, version, on):
        d = self.d
        self.write("register/user.toml", f'''consumer = "ontology-consumer/1"
id = "{d["use"]}"
owner_role = "{d["owner"]}"
contact = "desk"
scope = "all"
environment = "production"
criticality = "high"
status = "active"
attested_by = "{d["owner"]}"
attested_on = {on}
terms = ["{d["base"]}{term}"]
assumptions = []
questions = []
records = {{}}
properties = []
[uses]
{d["module"]} = {{ deployed = "{version}", supported = ["{version}"] }}
''')

    def item(self, kind, **look):
        return {"kind": kind, "what": kind, "owner": self.d["steward"], "deputy": "", "escalation": self.d["approver"],
                "expected": "yearly", "every_days": 30, "respond_days": 3, "uses": [self.d["use"]], "look": look}

    def watch(self, command, *args):
        d, day = self.d, self.clock.date()
        entries = [("coverage", dict(stated_by=d["steward"], on=day, review_by=day + 90 * DAY, words="All.",
                                     not_watched=[])),
                   *(("[person]", dict(role=r, contact=r)) for r in (d["steward"], d["owner"], d["approver"])),
                   ("[use]", dict(id=d["use"], what="It", owner=d["owner"], served_by=["output"], observe_days=2,
                                  restriction=dict(level="suspended", means="Stop.", approved_by=d["owner"],
                                                   on=datetime(2026, 9, 1).date()))),
                   *(("[item]", dict(id=name, **fields)) for name, fields in self.items.items())]
        self.write("watch.toml", 'watch = "ontology-watch/1"\n' + "".join(
            f"[{name}]\n" + "".join(f"{k} = {toml(v)}\n" for k, v in fields.items()) for name, fields in entries))
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out), \
                mock.patch.object(watch, "now", lambda: self.clock):
            code = watch.main([command, str(self.home / "watch.toml"), *map(str, args)])
        self.clock += timedelta(minutes=1)
        return code, out.getvalue()

    def cases(self):
        (self.home / "status.json").unlink(missing_ok=True)
        self.watch("status", "--report", self.home / "status.json")
        report = json.loads((self.home / "status.json").read_text(encoding="utf-8"))
        return {c["id"]: c for c in report["open_cases"]}, report["uses"][0]["state"]

    def act(self, command, case, by, *more):
        review = self.cases()[0][case]["review"]
        return self.watch(command, "--case", case, "--review", review, "--by", by, "--words", "Read and agreed.",
                          "--evidence", self.home / "read.md", *more)

    def finds(self, *open_cases, code=1):
        """A scan on the next day that nobody asked for."""
        self.clock += DAY
        found = self.watch("scan")[0]
        self.test.assertEqual((list(self.cases()[0]), found), (list(open_cases), code if open_cases else 0))

    def repaired(self, case, *more):
        self.test.assertEqual(self.watch("scan")[0], 1)
        code, out = self.act("accept", case, self.d["owner"], "--use", self.d["use"], *more)
        self.test.assertEqual(code, 0, out)
        self.test.assertEqual(self.act("close", case, self.d["steward"])[0], 2)   # not observed yet
        self.clock += 2 * DAY
        code, out = self.act("close", case, self.d["steward"])
        self.test.assertEqual(code, 0, out)
        self.test.assertEqual(self.cases(), ({}, "supported"))

    def retirement(self, ground, stage="retired"):
        """The plan and its approvals, and what retire.py says about them on the day of the clock."""
        d, old, new = self.d, self.d["base"] + self.d["old"], self.d["base"] + self.d["new"]
        pin = {v: self.sha(f"releases/{d['module']}/{v}/manifest.json") for v in ("1.0.0", "2.0.0")}
        self.write("past.rq", 'SELECT ?t WHERE { ?t <http://www.w3.org/2000/01/rdf-schema#domain> '
                              f'<{d["base"]}{d["cls"]}> }}')
        self.write("past.toml", f"""contract = 'answer-set/1'
question = 'PAST'
query = 'past.rq'
variables = ['t']
expected = [['<{d["base"]}code>'], ['<{old}>']]
multiplicity = 'multiset'
order = 'any'
comparison = 'rdf-term'
graph_scope = 'default'
inference = 'none'
basis = 'Release 1.0.0.'
""")
        plan = dict(retirement=retire.PLAN, id="old-term", asked_by=d["steward"], approver=d["approver"],
                    releases="releases", register="register", questions="questions.toml", module=d["module"],
                    before=dict(version="1.0.0", manifest=pin["1.0.0"]),
                    now=dict(version="2.0.0", manifest=pin["2.0.0"]),
                    terms=[old], notice_days=30, end_support=datetime(2026, 11, 1).date(),
                    retire_on=datetime(2026, 11, 15).date(),
                    retention=dict(words="Ten years.", allowed_by="records officer", on=datetime(2026, 9, 1).date()),
                    replacement=dict(guidance="moving.md", terms={old: new}),
                    ground=[dict(kind=ground, words="See the file.", evidence="decision.md")],
                    notice=[dict(consumer=d["use"], told_on=datetime(2026, 9, 25).date(), by=d["steward"],
                                 evidence="notice.md")],
                    history=[dict(question="PAST", contract="past.toml")])
        self.write("retirement.toml", "".join(f"{k} = {toml(v)}\n" for k, v in plan.items()))
        self.write("approvals.toml", f'approvals = "{retire.APPROVALS}"\n' + "".join(
            f'[[approval]]\nstage = "{s}"\ndigest = "{self.digest(s)}"\nby = "{d["approver"]}"\n'
            'on = 2026-09-20\nwords = "Yes."\n' for s in retire.STAGES))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = retire.main(self.question(stage))
        return code, out.getvalue()

    def digest(self, stage):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.test.assertEqual(retire.main(["digest", str(self.home / "retirement.toml"), "--stage", stage]), 0)
        return out.getvalue().strip()

    def question(self, stage):
        return ["check", str(self.home / "retirement.toml"), "--stage", stage, "--approvals",
                str(self.home / "approvals.toml"), "--as-of", str(self.clock.date())]


class TwoDomains(unittest.TestCase):
    def test_the_whole_life_of_a_module_in_two_domains(self):
        for domain in (BAKERY, CLINIC):
            with self.subTest(domain["module"]), tempfile.TemporaryDirectory() as home:
                self.rehearse(Rehearsal(self, Path(home).resolve(), domain))

    def rehearse(self, r):
        d = r.d
        self.assertEqual(r.watch("scan")[0], 0)
        # 1. a change that nobody reported, and a consumer that the repair forgot
        r.write("source.md", d["changed"])
        r.finds("C1")
        self.assertEqual(r.cases()[1], "suspended")
        r.items["source"]["look"]["sha256"] = r.sha("source.md")
        r.watch("scan")
        self.assertEqual(r.act("accept", "C1", d["owner"], "--use", d["use"])[0], 2)
        r.write("output.txt", d["repaired"])
        r.items["output"]["look"]["sha256"] = r.sha("output.txt")
        r.repaired("C1")
        # 2. stale output opens the same case again
        r.write("output.txt", d["output"])
        r.finds("C1", "C2")
        self.assertEqual(r.cases()[0]["C1"]["reopened"][0]["why"], "output differs")
        r.write("output.txt", d["repaired"])
        r.watch("scan")
        for case, more in (("C1", ()), ("C2", ("--unchanged", "output"))):   # C2 is about the output going back
            code, out = r.act("accept", case, d["owner"], "--use", d["use"], *more)
            self.assertEqual(code, 0, out)
        r.clock += 2 * DAY
        self.assertEqual([r.act("close", c, d["steward"])[0] for c in ("C1", "C2")], [0, 0])
        # 3. a false alarm: another layout, dismissed by the steward and by nobody else
        r.write("source.md", d["changed"].replace(" ", "  ", 1))
        r.finds("C3")
        self.assertEqual(r.act("dismiss", "C3", d["owner"])[0], 2)
        self.assertEqual(r.act("dismiss", "C3", d["steward"])[0], 0)
        r.finds()
        # 4. an exception that ran out cannot be dismissed; it is renewed, and its case is closed like a repair
        r.items["waiver"] = r.item("exception", until=r.clock.date(), approved_by=d["approver"])
        r.finds("C4")
        self.assertEqual(r.act("dismiss", "C4", d["steward"])[0], 2)
        r.items["waiver"]["look"]["until"] = r.clock.date() + 300 * DAY
        r.repaired("C4", "--unchanged", "output")
        # 5. retirement: not on a quiet log, not while the user is there, and then with its history
        r.clock = datetime(2026, 11, 20, 8, tzinfo=timezone.utc)
        code, out = r.retirement("inactive")
        self.assertEqual(code, 1)
        self.assertIn("a quiet log does not show", out)
        code, out = r.retirement("replaced")
        self.assertEqual((code, out.count("NO ")), (1, 1), out)
        self.assertIn(f"{d['use']} still relies on it", out)
        r.attest(d["new"], "2.0.0", datetime(2026, 11, 10).date())
        code, out = r.retirement("replaced")
        self.assertEqual(code, 0, out)
        # 6. the scan goes on asking, and the user that comes back opens a case
        ask = [sys.executable, str(HERE / "retire.py"), *r.question("retired")]
        r.items["retired"] = r.item("checker", program=ask, says="may be retired", seconds=60)
        r.watch("scan")
        r.finds()
        r.attest(d["old"], "1.0.0", datetime(2026, 11, 19).date())
        r.finds("C5", code=3)   # nothing shows now that the retirement holds, so nobody may go on
        self.assertEqual(r.cases()[0]["C5"]["item"], "retired")
        # everything that ended is still on record
        ended = json.loads((r.home / "status.json").read_text(encoding="utf-8"))["ended"]
        self.assertEqual({e["id"]: e["ended"]["how"] for e in ended},
                         {"C1": "closed", "C2": "closed", "C3": "dismissed", "C4": "closed"})


if __name__ == "__main__":
    unittest.main()
