r"""Tests for claim_view.py. The bakery, its rules, its people and every secret are made up.

Run: uv run --no-project --python=">=3.11" --with rdflib --with owlrl python -m unittest test_claim_view
A stand-in answers for Plannotator. test_the_real_plannotator runs when REAL_PLANNOTATOR names the program; without it
that test is skipped, which is not a pass.
"""
import base64
import contextlib
import hashlib
import html.parser
import http.client
import io
import json
import os
from pathlib import Path
import socket
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock
import urllib.parse

import claim_view
from claim_view import reader

B = "https://id.example.org/bakery/"
NUT, DAY, RYE = B + "nut-label", B + "day-old", B + "rye"
TOLD = "A loaf that is sliced at the counter needs no label when the buyer is told."
GONE = "A loaf that is sliced at the counter needs no label."
SECRETS = {name: f"secret-of-{name}" for name in ("reader", "steward", "customer")}
CLAIMS = f"""PREFIX b: <{B}> PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
SELECT ?claim ?name ?text ?exception ?exceptionName ?exceptionText ?passage ?source ?first ?last WHERE {{
  ?claim a b:Rule ; rdfs:label ?name ; b:says ?text .
  OPTIONAL {{ ?claim b:exception ?exception . ?exception rdfs:label ?exceptionName ; b:says ?exceptionText }}
  OPTIONAL {{ ?claim b:evidence ?passage . ?passage b:source ?source ; b:first ?first ; b:last ?last }} }}"""
# Stands in for Plannotator: does what the plan beside it says, and notes what it was given.
STAND_IN = """#!{python}
import json, os, pathlib, subprocess, sys
here = pathlib.Path(__file__).parent
plan = json.loads((here / "plan.json").read_text(encoding="utf-8"))
if sys.argv[1:] == ["--version"]:
    print("plannotator", plan.get("version", "0.29.19"))
    sys.exit()
page = pathlib.Path(sys.argv[2])
(here / "seen.json").write_text(json.dumps({{"page": page.read_text(encoding="utf-8"), "path": str(page), "args": sys.argv[1:],
    "env": {{k: v for k, v in os.environ.items() if k.startswith("PLANNOTATOR") or k == "NO_ANON_PING"}}}}))
if plan.get("touch"):
    page.write_text("another page", encoding="utf-8")
if plan.get("meanwhile"):
    subprocess.run(plan["meanwhile"], check=True)
if "answer" in plan:
    pathlib.Path(sys.argv[sys.argv.index("--result-file") + 1]).write_text(plan["answer"], encoding="utf-8")
sys.exit(plan.get("exit", 0))
"""


def sha(data):
    return hashlib.sha256(data.encode() if isinstance(data, str) else data).hexdigest()


def rules(counter=TOLD, more=""):
    return f"""@prefix b: <{B}> . @prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
b:nut-label a b:Rule ; rdfs:label "Nut label" ; b:says "Every loaf that contains nuts carries a nut label." ;
  b:exception b:counter-sale ; b:evidence [ b:source "notes" ; b:first "2" ; b:last "3" ] .
b:counter-sale rdfs:label "Counter sale" ; b:says "{counter}" .
b:day-old a b:Rule ; rdfs:label "Day-old bread" ; b:says "Bread from the day before is sold at half price." .
{more}"""


class Outline(html.parser.HTMLParser):
    """What a page offers to somebody who does not see it."""

    def __init__(self, page):
        super().__init__()
        self.tags, self.headings, self.words, self.inside = [], [], "", []
        self.links, self.ids = {}, set()
        self.feed(page)

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))
        self.ids.add(dict(attrs).get("id"))
        if tag not in ("meta", "input", "br"):
            self.inside.append((tag, dict(attrs)))

    def handle_endtag(self, tag):
        assert self.inside.pop()[0] == tag

    def handle_data(self, data):
        for tag, attrs in self.inside:
            if tag in ("h1", "h2", "h3"):
                self.headings.append((int(tag[1]), data))
            if tag == "a":
                self.links[data] = attrs["href"]
        if not any(tag == "style" for tag, _ in self.inside):
            self.words += data + " "


class Case(unittest.TestCase):
    """Two revisions of the bakery's rules: the first released, the second a candidate that lost a condition."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name).resolve()
        self.state = self.dir / "state"
        (self.dir / "intake").mkdir()
        self.write("rules1.ttl", rules())
        self.write("rules2.ttl", rules(GONE, 'b:rye a b:Rule ; rdfs:label "Rye days" ; b:says "Rye is for Mondays." .'))
        self.write("notes.txt", "Baking notes\nLoaves with nuts carry a nut label.\nAt the counter, tell the buyer.\n")
        self.write("sources.toml", "sources = 'ontology-sources/1'\n[[source]]\nid = 'notes'\npath = 'notes.txt'\n"
                   f"sha256 = '{self.sha('notes.txt')}'\nversion = 'v1'\ntitle = 'Baking notes'\nkind = 'original'\n"
                   "access = 'permitted'\n")
        self.graphs = {B + "rules/1": ("rules1.ttl", []), B + "rules/2": ("rules2.ttl", [])}
        self.roles = {"reviewer": ("review", ["query", "excerpt", "suggest"], list(self.graphs), ["notes"]),
                      "public": ("read", ["query"], [B + "rules/1"], [])}
        self.callers = {"reader": ["reviewer"], "steward": ["reviewer"], "customer": ["public"]}
        self.revision = 0
        self.apply()
        for name, secret in SECRETS.items():
            self.write(name, secret + "\n")
        self.view("preview.toml")
        self.view("first.toml", now=1, before=False)
        self.view("released.toml", now=1, before=False, status="released", purpose="read")
        self.program = self.dir / "plannotator"
        self.program.write_text(STAND_IN.format(python=sys.executable), encoding="utf-8", newline="\n")
        self.program.chmod(0o700)
        if sys.platform == "win32":   # which starts no script by its first line
            class Popen(claim_view.subprocess.Popen):
                def __init__(popen, args, *rest, **kwargs):
                    super().__init__([sys.executable, *args] if args[0] == str(self.program) else args, *rest, **kwargs)
            self.enterContext(mock.patch.object(claim_view.subprocess, "Popen", Popen))

    def write(self, name, content):
        (self.dir / name).write_text(content, encoding="utf-8", newline="\n")

    def sha(self, name):
        return sha((self.dir / name).read_bytes())

    def view(self, name, now=2, before=True, status="candidate", purpose="review", claims=CLAIMS, more=""):
        self.write(name, f'view = "ontology-claims-view/1"\ntitle = "Bakery rules"\npurpose = "{purpose}"\n'
                   f'status = "{status}"\nclaims = """{claims}"""\n'
                   f'revision = {{name = "Revision {now}", graphs = ["{B}rules/{now}"]}}\n' +
                   (f'before = {{name = "Revision 1", graphs = ["{B}rules/1"]}}\n' if before else "") + more)
        return self.dir / name

    def access(self):
        out = [f'access = "ontology-access/1"\nrevision = {self.revision}\nintake = "intake"\n[sources]\n'
               f'file = "sources.toml"\nsha256 = "{self.sha("sources.toml")}"\n']
        for iri, (file, premises) in self.graphs.items():
            out.append(f'[[graph]]\niri = "{iri}"\nfile = "{file}"\nsha256 = "{self.sha(file)}"\n'
                       f'derived_from = {json.dumps(premises)}\n')
        for name, (purpose, interfaces, graphs, sources) in self.roles.items():
            out.append(f'[[role]]\nname = "{name}"\npurposes = ["{purpose}"]\ninterfaces = {json.dumps(interfaces)}\n'
                       f'graphs = {json.dumps(graphs)}\nsources = {json.dumps(sources)}\n')
        for name, roles in self.callers.items():
            out.append(f'[[caller]]\nid = "{name}"\ntoken_sha256 = "{sha(SECRETS[name])}"\n'
                       f'roles = {json.dumps(roles)}\n')
        return "".join(out)

    def apply(self):
        self.revision += 1
        self.write("access.toml", self.access())
        reader.apply(self.dir / "access.toml", self.state)

    def revoke(self, name="reader"):
        self.callers[name] = []
        self.apply()

    def viewer(self, view="preview.toml", who="reader"):
        return claim_view.Viewer(self.state, claim_view.View(self.dir / view), SECRETS[who])

    def serve(self, view="preview.toml", who="reader"):
        server = claim_view.Server(self.viewer(view, who), 0)
        server.daemon_threads = False   # server_close then waits until the last answer has let go of its lock files
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02})
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        return server

    @staticmethod
    def get(server, name="", key=None, method="GET", **fields):
        connection = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=20)
        with contextlib.closing(connection):
            connection.request(method, f"/{key or server.key}/{name}?{urllib.parse.urlencode(fields)}")
            reply = connection.getresponse()
            return reply.status, reply.read().decode("utf-8")

    def run_tool(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = claim_view.main([str(a) for a in args])
        return code, out.getvalue(), err.getvalue()

    def challenge(self, answer, view="preview.toml", who="reader", claim=NUT, **plan):
        said = answer if isinstance(answer, str) else json.dumps(answer)
        self.write("plan.json", json.dumps({"answer": said, **plan}))
        return self.run_tool("challenge", self.dir / view, "--state", self.state, "--secret", self.dir / who, "--claim",
                             claim, "--plannotator", self.program)

    def comments(self):
        return sorted((self.dir / "intake").glob("*.json"))

    def standing(self, view="preview.toml", who="steward"):
        code, out, err = self.run_tool("standing", self.dir / view, "--state", self.state, "--secret", self.dir / who)
        self.assertEqual(err, "")
        return code, json.loads(out)

    def respond(self, comment, /, **fields):
        said = {"answer": "ontology-claim-answer/1", "comment": comment.stem, "steward": "Head baker",
                "authority": "owner of the label rules", "reading": "Put the condition back.", "decision": "accepted",
                "reason": "The notes require it.", "change": "Change request 12", **fields}
        self.write("answer.toml", ("" if "on" in fields else "on = 2027-01-31\n") + "".join(
            f"{k} = {json.dumps(v)}\n" for k, v in said.items() if v is not None))
        name = f"answer-{comment.stem}.ttl"
        code, out, err = self.run_tool("respond", self.dir / "answer.toml", "--comment", comment, "--out",
                                       self.dir / name)
        if code == 0:
            table = claim_view.tomllib.loads(out)["graph"][0]
            self.assertEqual(table["sha256"], self.sha(name))
            self.graphs[table["iri"]] = name, table["derived_from"]
            self.roles["reviewer"][2].append(table["iri"])
            self.apply()
        return code, err


class Revocation(Case):
    def test_neither_view_shows_anything_after_a_revocation(self):
        for view, who in (("preview.toml", "reader"), ("released.toml", "customer")):
            with self.subTest(view):
                server, pages = self.serve(view, who), [("", {}), ("", {"find": "counter"}), ("claim", {"id": NUT})]
                if view == "preview.toml":
                    pages.append(("changes", {}))
                for name, fields in pages:
                    status, page = self.get(server, name, **fields)
                    self.assertEqual(status, 200)
                    self.assertIn("Nut label", page)
                self.revoke(who)
                nothing = self.get(server, "no-such-page")
                self.assertEqual(nothing[0], 403)
                for word in ("Nut", "Bakery", "Revision", "rules/", "notes"):
                    self.assertNotIn(word, nothing[1])
                for name, fields in pages:
                    self.assertEqual(self.get(server, name, **fields), nothing)

    def test_another_reader_keeps_the_view(self):
        first, second = self.serve(), self.serve(who="steward")
        self.get(first), self.get(second)
        self.revoke()
        self.assertEqual((self.get(first)[0], self.get(second)[0]), (403, 200))

    def test_who_loses_one_graph_of_the_revision_sees_no_part_of_it(self):
        self.roles["reviewer"][2].remove(B + "rules/2")
        self.apply()
        self.assertEqual(self.get(self.serve())[0], 403)
        self.assertEqual(self.get(self.serve("first.toml"))[0], 200)

    def test_a_revision_of_two_graphs_is_shown_whole_or_not_at_all(self):
        both = self.dir / "both.toml"
        both.write_text(self.view("both.toml", before=False).read_text(encoding="utf-8").replace(
            f'graphs = ["{B}rules/2"]', f'graphs = ["{B}rules/2", "{B}more"]'), encoding="utf-8", newline="\n")
        self.write("more.ttl", f'<{B}oven> a <{B}Rule> .')
        self.graphs[B + "more"] = "more.ttl", []
        self.roles["reviewer"][2].append(B + "more")
        self.apply()
        server = self.serve("both.toml")
        self.assertEqual(self.get(server)[0], 200)
        self.roles["reviewer"][2].remove(B + "more")
        self.apply()
        self.assertEqual(self.get(server)[0], 403)

    def test_who_loses_the_source_sees_that_a_passage_is_closed_and_no_more(self):
        server = self.serve()
        self.assertIn("tell the buyer.", self.get(server, "claim", id=NUT)[1])
        self.roles["reviewer"][3].clear()
        self.apply()
        status, page = self.get(server, "claim", id=NUT)
        self.assertEqual(status, 200)
        self.assertIn("cannot be shown to you", page)
        for word in ("notes", "lines", "buyer"):
            self.assertNotIn(word, page)

    def separate_roles(self):
        """The reader queries, quotes and comments by three roles, so that each can go alone."""
        graphs = [B + "rules/1", B + "rules/2"]
        for interface in ("query", "excerpt", "suggest"):
            self.roles[interface] = ("review", [interface], graphs, ["notes"])
        self.callers["reader"] = ["query", "excerpt", "suggest"]
        self.apply()

    def test_a_revocation_while_the_page_is_made(self):
        for lost in ("query", "excerpt"):
            with self.subTest(lost):
                self.separate_roles()
                viewer, done = self.viewer(), []
                make = viewer.claim(NUT)

                def slow(policy, views):
                    page = make(policy, views)
                    if not done:
                        done.append(page)
                        self.callers["reader"].remove(lost)
                        self.apply()
                    return page
                if lost == "query":
                    with self.assertRaises(reader.Refused):
                        viewer.whole(slow)
                else:
                    self.assertNotIn(b"tell the buyer.", viewer.whole(slow))
                self.assertIn(b"tell the buyer.", done[0])   # the page that did not leave

    def test_a_revocation_waits_for_a_page_on_its_way_out(self):
        viewer, on_its_way, order = self.viewer(), threading.Event(), []

        def hand_over(built):
            on_its_way.set()
            time.sleep(0.3)
            order.append("page")
        thread = threading.Thread(target=viewer.whole, args=(viewer.index(), hand_over))
        thread.start()
        on_its_way.wait(10)
        self.revoke()
        order.append("revoked")
        thread.join()
        self.assertEqual(order, ["page", "revoked"])

    def test_a_revocation_waits_while_plannotator_starts_and_while_a_comment_is_sent(self):
        popen, suggest = claim_view.subprocess.Popen, claim_view.Viewer.suggest

        def slowly(do, name):
            def step(*args, **kwargs):
                if name == "start" and "annotate" not in args[0]:
                    return do(*args, **kwargs)
                thread = threading.Thread(target=lambda: (self.revoke(), order.append("revoked")))
                thread.start()
                threads.append(thread)
                time.sleep(0.3)
                order.append(name)
                return do(*args, **kwargs)
            return step
        for name, where, what, code, kept in (
                ("send", claim_view.Viewer, {"suggest": slowly(suggest, "send")}, 0, 1),
                ("start", claim_view.subprocess, {"Popen": slowly(popen, "start")}, 2, 1)):
            with self.subTest(name):
                self.callers["reader"] = ["reviewer"]
                self.apply()
                order, threads = [], []
                with mock.patch.multiple(where, **what):
                    self.assertEqual(self.challenge({"decision": "annotated", "feedback": "Why?"})[0], code)
                for thread in threads:
                    thread.join()
                self.assertEqual(order, [name, "revoked"])
                self.assertEqual(len(self.comments()), kept)

    def test_a_comment_on_a_passage_that_was_closed_meanwhile_is_not_sent(self):
        self.separate_roles()
        self.callers["reader"].remove("excerpt")
        self.revision += 1
        self.write("later.toml", self.access())
        command = [sys.executable, str(Path(reader.__file__)), "apply", str(self.dir / "later.toml"),
                   "--state", str(self.state)]
        code, out, err = self.challenge({"decision": "annotated", "feedback": "Why?"}, meanwhile=command)
        self.assertEqual((code, err, self.comments()), (1, "", []))
        self.assertIn("NOTHING SENT", out)
        self.assertIn("Why?", out)

    def test_a_revocation_during_plannotator_leaves_nothing(self):
        for lost in ("query", "suggest"):
            with self.subTest(lost):
                self.separate_roles()
                self.callers["reader"].remove(lost)
                self.revision += 1
                self.write("later.toml", self.access())
                command = [sys.executable, str(Path(reader.__file__)), "apply", str(self.dir / "later.toml"),
                           "--state", str(self.state)]
                code, out, err = self.challenge({"decision": "annotated", "feedback": "Why?"}, meanwhile=command)
                self.assertEqual((code, out), (2, "NOTHING SENT. You wrote:\nWhy?\n"))
                self.assertIn("refused", err)
                self.assertTrue((self.dir / "seen.json").exists())
                self.assertEqual(self.comments(), [])

    def once_while(self, method, change):
        """Do something once while a page is made: after the first look at the permissions, before the last."""
        original, done = getattr(claim_view.Viewer, method), []

        def step(viewer, *args):
            found = original(viewer, *args)
            if not done:
                done.append(1)
                change()
            return found
        return mock.patch.object(claim_view.Viewer, method, step)

    def test_plannotator_does_not_start_when_only_the_right_to_comment_went(self):
        self.separate_roles()

        def withdraw():
            self.callers["reader"].remove("suggest")
            self.apply()
        with self.once_while("shown", withdraw):
            self.assertEqual(self.challenge({"decision": "approved"})[0], 2)
        self.assertFalse((self.dir / "seen.json").exists())

    def test_standing_reads_the_intake_folder_that_is_in_force(self):
        for claim in (NUT, DAY, RYE):
            self.challenge({"decision": "approved"}, claim=claim)
        self.assertEqual(self.standing()[0], 0)
        (self.dir / "fresh").mkdir()
        access = self.access

        def move():
            self.access = lambda: access().replace('intake = "intake"', 'intake = "fresh"')
            self.apply()
        with self.once_while("answers", move):
            code, found = self.standing()
        self.assertEqual((code, [len(c["approved_by"]) for c in found["claims"].values()]), (1, [0, 0, 0]))

    def test_a_link_does_not_name_a_closed_revision(self):
        server = self.serve()
        self.assertEqual(self.get(server, "changes")[0], 200)
        self.roles["reviewer"][2].remove(B + "rules/1")
        self.apply()
        self.assertEqual(self.get(server, "changes")[0], 403)
        for name, fields in (("", {}), ("claim", {"id": NUT})):
            status, page = self.get(server, name, **fields)
            self.assertEqual(status, 200)
            self.assertNotIn("Revision 1", page)

    def test_plannotator_does_not_start_for_who_may_not_comment(self):
        self.roles["reviewer"][1].remove("suggest")
        self.apply()
        self.assertEqual(self.challenge({"decision": "approved"})[0], 2)
        self.assertFalse((self.dir / "seen.json").exists())


class Comments(Case):
    def test_a_comment_keeps_its_words_and_what_it_is_about(self):
        words = "\n  On \"needs no label\":\n    who tells the buyer? é <b>\n"
        code, out, _ = self.challenge({"decision": "annotated", "feedback": words})
        self.assertEqual(code, 0)
        note = json.loads(self.comments()[0].read_text(encoding="utf-8"))
        about = json.loads(note["about"])
        self.assertEqual((note["from"], note["change"]), ("reader", words))
        self.assertEqual(about["claim"], NUT)
        self.assertEqual(about["revision"], "Revision 2")
        self.assertEqual(about["graphs"], [[B + "rules/2", self.sha("rules2.ttl")]])
        self.assertEqual(about["evidence"], [["notes", "2", "3", self.sha("notes.txt")]])
        self.assertIn(note["id"], out)

    def test_plannotator_gets_one_rule_and_keeps_nothing(self):
        given = {"PLANNOTATOR_SHARE_URL": "https://example.org", "PLANNOTATOR_PORT": "19999"}
        with mock.patch.dict(os.environ, given):
            self.challenge({"decision": "approved"})
        seen = json.loads((self.dir / "seen.json").read_text(encoding="utf-8"))
        for words in (GONE, "At the counter, tell the buyer.", "candidate Revision 2"):
            self.assertIn(words, seen["page"])
        self.assertNotIn("half price", seen["page"])
        self.assertFalse(Path(seen["path"]).parent.exists())
        self.assertEqual({k: v for k, v in seen["env"].items() if k != "PLANNOTATOR_DATA_DIR"}, {
            "PLANNOTATOR_SHARE": "disabled", "PLANNOTATOR_UPDATE_CHECK": "0", "PLANNOTATOR_AUTO_UPDATE": "0",
            "NO_ANON_PING": "1", "PLANNOTATOR_ANNOTATE_HISTORY": "0", "PLANNOTATOR_FEEDBACK_HISTORY": "0",
            "PLANNOTATOR_JINA": "0", "PLANNOTATOR_PORT": "19999"})
        self.assertTrue(seen["env"]["PLANNOTATOR_DATA_DIR"].startswith(str(Path(seen["path"]).parent)))

    @unittest.skipIf(os.name == "nt", "see the next test")
    def test_the_name_of_a_program_does_not_matter_elsewhere(self):
        named = self.dir / "plannotator.cmd"
        named.symlink_to(self.program)
        self.program = named
        self.assertEqual(self.challenge({"decision": "approved"})[0], 0)

    @unittest.skipUnless(os.name == "nt", "only Windows has batch files")
    def test_a_batch_file_is_not_started(self):
        """Windows gives a batch file's arguments to its command interpreter, and a title comes from the ontology."""
        for name in ("plannotator.cmd", "Plannotator.BAT"):
            code, _, err = self.run_tool("challenge", self.dir / "preview.toml", "--state", self.state, "--secret", self.dir / "reader",
                                        "--claim", NUT, "--plannotator", name)
            self.assertEqual(code, 2)
            self.assertIn("must be the program itself", err)

    def test_answers_that_are_not_clear_are_not_used(self):
        for answer, plan in (("not JSON", {}), ("[]", {}), ({"decision": "maybe"}, {}), ({"decision": "annotated"}, {}),
                             ({"decision": "annotated", "feedback": " "}, {}),
                             ({"decision": "approved", "feedback": 1}, {}),
                             ({"decision": "approved"}, {"version": "0.30.0"}), ({"decision": "approved"}, {"exit": 3}),
                             ("[" * 100000, {}),
                             ({"decision": "approved"}, {"touch": True})):
            with self.subTest(answer=answer, plan=plan):
                code, out, err = self.challenge(answer, **plan)
                self.assertEqual((code, out), (2, ""))
                self.assertTrue(err.startswith("ERROR"))
        self.assertEqual(self.challenge({"decision": "dismissed"})[0], 1)
        self.assertEqual(self.challenge({"decision": "approved"}, claim=B + "none")[0], 2)
        self.assertEqual(self.comments(), [])

    def test_a_comment_is_tied_to_the_passages_on_the_page(self):
        build = claim_view.Viewer.build
        for fails, code in ((0, 0), (1, 1), (2, 1)):
            with self.subTest(fails):
                calls = []

                def sometimes(viewer, policy, view, interface, request):
                    if interface == "excerpt":
                        calls.append(1)
                        if len(calls) == fails:
                            raise reader.Unavailable
                    return build(viewer, policy, view, interface, request)
                before = len(self.comments())
                with mock.patch.object(claim_view.Viewer, "build", sometimes):
                    self.assertEqual(self.challenge({"decision": "approved"})[0], code)
                self.assertEqual("tell the buyer." in json.loads((self.dir / "seen.json").read_text(encoding="utf-8"))["page"],
                                 fails != 1)
                self.assertEqual(len(calls), 2)   # once for the page, once more before the comment leaves
                self.assertEqual(len(self.comments()) - before, 1 - code)

    def test_a_file_that_is_not_a_whole_comment_is_not_answered(self):
        self.challenge({"decision": "annotated", "feedback": "Why?"})
        comment = self.comments()[0]
        raw = json.loads(comment.read_text(encoding="utf-8"))
        about = json.loads(raw["about"])
        for wrong in ({"evidence": 42}, {"evidence": [["notes", "2"]]}, {"evidence": [42]}, {"decision": "nonsense"},
                      {"decision": ["annotated"]}, {"graphs": []}, {"graphs": [[B + "rules/2", "x"]]}, {"graphs": None},
                      {"claim_sha256": "x"}, {"claim": 1}, {"revision": ""}, {"comment": "x"}, {"more": 1},
                      {"graphs": about["graphs"] * 2}):
            with self.subTest(wrong):
                comment.write_text(json.dumps({**raw, "about": json.dumps({**about, **wrong})}), encoding="utf-8", newline="\n")
                self.assertEqual(self.respond(comment)[0], 2)
                self.assertEqual(list(self.dir.glob("answer-*")), [])
        for name in raw:
            for wrong in ({k: v for k, v in raw.items() if k != name}, {**raw, name: " "}, {**raw, name: 1}):
                with self.subTest(name=name, wrong=wrong.get(name)):
                    comment.write_text(json.dumps(wrong), encoding="utf-8", newline="\n")
                    self.assertEqual(self.respond(self.dir / "intake" / comment.name, comment=raw["id"])[0], 2)
        for wrong in ({"more": "x"}, {"received_at": "today"}, {"received_at": "2027-01-31"}, {"purpose": "a b"},
                      {"id": "x"}):
            with self.subTest(wrong):
                comment.write_text(json.dumps({**raw, **wrong}), encoding="utf-8", newline="\n")
                self.assertEqual(self.respond(comment)[0], 2)
        self.assertEqual(list(self.dir.glob("answer-*")), [])
        comment.write_text(json.dumps(raw), encoding="utf-8", newline="\n")
        self.assertEqual(self.respond(comment)[0], 0)

    def test_a_claim_that_no_comment_can_name_is_not_shown(self):
        self.write("rules2.ttl", rules(GONE, '<mailto:> a b:Rule ; rdfs:label "Odd" ; b:says "Odd." .'))
        self.apply()
        self.assertEqual(self.challenge({"decision": "annotated", "feedback": "Why?"}, claim="mailto:")[0], 2)
        self.assertEqual(self.comments(), [])
        viewer = self.viewer()
        self.assertIsInstance(viewer.whole(viewer.index()), claim_view.Invalid)

    def test_an_approval_without_words_is_not_answered(self):
        self.challenge({"decision": "approved"})
        code, err = self.respond(self.comments()[0])
        self.assertEqual(code, 2)
        self.assertIn("nothing to answer", err)

    def test_the_page_shows_a_comment_as_it_was_written(self):
        words = "\n    Keep  two spaces\tand <tabs>.\n\n"
        self.challenge({"decision": "annotated", "feedback": words})
        self.respond(self.comments()[0])
        page = self.get(self.serve(), "claim", id=NUT)[1]
        self.assertIn(f'<blockquote class="kept">{claim_view.esc(words)}</blockquote>', page)
        self.assertIn(".kept{white-space:pre-wrap}", page)

    def test_words_in_an_answer_that_is_not_used_are_given_back(self):
        said = {"decision": "annotated", "feedback": "Please tell the buyer."}
        twice = json.dumps(said)[:-1] + ', "decision": "approved"}'
        for answer, plan in ((said, {"touch": True}), (said, {"exit": 3}), ({**said, "decision": "maybe"}, {}),
                             (twice, {})):
            with self.subTest(answer=answer, plan=plan):
                code, out, err = self.challenge(answer, **plan)
                self.assertEqual((code, out), (2, "NOTHING SENT. You wrote:\nPlease tell the buyer.\n"))
                self.assertTrue(err.startswith("ERROR"))
        self.assertEqual(self.comments(), [])

    def test_a_comment_is_sent_only_under_the_name_of_who_read_the_rule(self):
        command = [sys.executable, str(Path(reader.__file__)), "apply", str(self.dir / "later.toml"),
                   "--state", str(self.state)]
        for answer in ({"decision": "approved"}, {"decision": "annotated", "feedback": "Why?"}):
            self.apply()
            self.write("later.toml", self.access().replace('id = "reader"', 'id = "new-reader"').replace(
                f"revision = {self.revision}\n", f"revision = {self.revision + 1}\n"))
            self.revision += 1
            code, out, _ = self.challenge(answer, meanwhile=command)
            self.assertEqual((code, self.comments()), (1, []))
            self.assertIn("your name in the access file", out)
            self.assertEqual("Why?" in out, "feedback" in answer)

    def test_the_answer_is_read_on_the_revision_that_it_is_about(self):
        self.challenge({"decision": "annotated", "feedback": "Who <tells> the buyer?"})
        self.assertEqual(self.respond(self.comments()[0]), (0, ""))
        server = self.serve()
        self.assertIn("No answered comment", self.get(server, "claim", id=DAY)[1])
        page = Outline(self.get(server, "claim", id=NUT)[1]).words
        for words in ("Accepted: comment by reader", "This is about Revision 2.", "Who <tells> the buyer?",
                      "reader has not confirmed this reading", "Head baker answered on 2027-01-31",
                      "as owner of the label rules", "The notes require it.", "Change request 12"):
            self.assertIn(words, page)
        self.view("third.toml", now=3)
        self.write("rules3.ttl", rules() + "# the first words again\n")
        self.graphs[B + "rules/3"] = "rules3.ttl", []
        self.roles["reviewer"][2].append(B + "rules/3")
        self.apply()
        page = Outline(self.get(self.serve("third.toml"), "claim", id=NUT)[1]).words
        self.assertIn("This is about Revision 2, where this rule was different. It says nothing of the rule as it is "
                      "now", page)

    def test_an_answer_says_when_what_it_is_about_has_changed(self):
        self.challenge({"decision": "annotated", "feedback": "Who tells the buyer?"})
        self.respond(self.comments()[0])
        server = self.serve()

        def said():
            return Outline(self.get(server, "claim", id=NUT)[1]).words
        self.assertIn("This is about Revision 2. ", said())
        notes, listed = (self.dir / "notes.txt").read_text(encoding="utf-8"), (self.dir / "sources.toml").read_text(encoding="utf-8")
        old = self.sha("notes.txt")
        self.write("notes.txt", notes.replace("tell the buyer", "ask the buyer"))
        self.write("sources.toml", listed.replace(old, self.sha("notes.txt")))
        self.apply()
        self.assertIn("when the sources that this rule rests on were different. Read the evidence again", said())
        self.roles["reviewer"][3].clear()
        self.apply()
        self.assertIn("You could not be shown every passage that this rule rests on, so this view cannot tell", said())
        self.write("notes.txt", notes)
        self.write("sources.toml", listed)
        self.roles["reviewer"][3].append("notes")
        self.write("more.ttl", f"<{B}x> <{B}y> 1 .")
        self.graphs[B + "more"] = "more.ttl", []
        self.roles["reviewer"][2].append(B + "more")
        self.apply()
        path = self.dir / "preview.toml"
        path.write_text(path.read_text(encoding="utf-8").replace(f'"{B}rules/2"]', f'"{B}rules/2", "{B}more"]'), encoding="utf-8", newline="\n")
        server = self.serve()
        self.assertIn("This is about Revision 2 as it was before. It has changed since, but the words of this rule are "
                      "the same.", said())

    def test_an_answer_is_not_shown_when_its_graph_has_other_content(self):
        self.challenge({"decision": "annotated", "feedback": "Who tells the buyer?"})
        self.respond(self.comments()[0])
        server = self.serve()
        self.assertIn("Who tells the buyer?", self.get(server, "claim", id=NUT)[1])
        self.write("rules2.ttl", (self.dir / "rules2.ttl").read_text(encoding="utf-8") + "# other content\n")
        self.apply()
        page = self.get(server, "claim", id=NUT)[1]
        self.assertNotIn("Who tells the buyer?", page)
        self.assertIn("No answered comment that you may read", page)

    def test_evidence_that_the_reader_could_not_see_is_not_called_different(self):
        self.roles["reviewer"][3].clear()
        self.apply()
        self.challenge({"decision": "annotated", "feedback": "Who tells the buyer?"})
        self.roles["reviewer"][3].append("notes")
        self.apply()
        self.respond(self.comments()[0])
        page = Outline(self.get(self.serve(), "claim", id=NUT)[1]).words
        self.assertIn("Whoever wrote the comment could not be shown every passage", page)
        self.assertNotIn("were different", page)

    def test_an_answer_keeps_everything_that_the_comment_was_tied_to(self):
        self.challenge({"decision": "annotated", "feedback": "Who tells the buyer?"})
        sent = json.loads(json.loads(self.comments()[0].read_text(encoding="utf-8"))["about"])
        self.respond(self.comments()[0])
        graph = claim_view.Graph().parse(next(self.dir.glob("answer-*.ttl")))
        kept = json.loads(str(next(graph.objects(None, claim_view.RV.about))))
        self.assertEqual({**kept, "decision": "annotated"}, sent)

    def test_an_answer_is_closed_with_the_revision_that_it_is_about(self):
        self.challenge({"decision": "annotated", "feedback": "Who tells the buyer?"})
        self.respond(self.comments()[0], reading_confirmed="by mail, 2027-01-30")
        server = self.serve("first.toml")
        page = self.get(server, "claim", id=NUT)[1]
        self.assertIn("Who tells the buyer?", page)
        self.assertIn("confirmed this reading (by mail, 2027-01-30)", page)
        self.roles["reviewer"][2].remove(B + "rules/2")   # the answer's own graph is still in the role
        self.apply()
        status, page = self.get(server, "claim", id=NUT)
        self.assertEqual(status, 200)
        self.assertNotIn("Who tells the buyer?", page)
        self.assertNotIn("Revision 2", page)
        viewer = self.viewer("first.toml")   # reader.py closes the answer's own graph too, for every other client
        self.assertEqual([iri for iri, _, _ in viewer.views(viewer.current())["query"].graphs], [B + "rules/1"])

    def test_answers_that_are_not_complete_are_not_written(self):
        self.challenge({"decision": "annotated", "feedback": "Why?"})
        comment = self.comments()[0]
        for fields in ({"change": None}, {"decision": "closed"}, {"decision": ["accepted"]}, {"authority": " "},
                       {"reading": None},
                       {"comment": "another"}, {"answer": "x"}, {"more": "x"}, {"on": "today"}):
            with self.subTest(fields):
                self.assertEqual(self.respond(comment, **fields)[0], 2)
        self.assertEqual(list(self.dir.glob("answer-*")), [])
        self.assertEqual(self.respond(comment, decision="rejected", change=None)[0], 0)
        self.write("other.json", '{"suggestion": "ontology-suggestion/1", "about": "a rule"}')
        self.assertEqual(self.respond(self.dir / "other.json")[0], 2)


class Standing(Case):
    def approve(self, view, *claims, who="reader"):
        for claim in claims:
            self.assertEqual(self.challenge({"decision": "approved"}, view, who, claim)[0], 0)

    def test_only_an_approval_without_words_of_exactly_this_counts(self):
        this = {"claim": NUT, "claim_sha256": "1", "revision": "Two", "graphs": [["g", "2"]], "evidence": []}
        self.assertTrue(claim_view.counts("approved", "", dict(this), this))
        self.assertFalse(claim_view.counts("annotated", "", dict(this), this))
        self.assertFalse(claim_view.counts("approved", "But", dict(this), this))
        for key in this:
            self.assertFalse(claim_view.counts("approved", "", {**this, key: "other"}, this), key)

    def test_an_approval_of_the_earlier_revision_approves_nothing_now(self):
        self.approve("first.toml", NUT, DAY)
        code, found = self.standing("first.toml")
        self.assertEqual(code, 0)
        self.assertEqual([len(c["approved_by"]) for c in found["claims"].values()], [1, 1])
        code, found = self.standing()
        self.assertEqual(code, 1)
        for claim, entry in found["claims"].items():   # also for the rule whose words are the same
            self.assertEqual(entry["approved_by"], [], claim)
            self.assertEqual(len(entry["earlier"]), 0 if claim == RYE else 1)
        self.approve("preview.toml", NUT, DAY, RYE)
        self.assertEqual(self.standing()[0], 0)

    def test_the_same_name_does_not_carry_an_approval_to_other_content(self):
        self.approve("preview.toml", NUT, DAY, RYE)
        self.write("rules2.ttl", (self.dir / "rules2.ttl").read_text(encoding="utf-8") + "\n# one more line\n")
        self.apply()
        code, found = self.standing()
        self.assertEqual(code, 1)
        self.assertEqual([c["approved_by"] for c in found["claims"].values()], [[], [], []])

    def test_other_evidence_ends_an_approval(self):
        self.approve("preview.toml", NUT, DAY, RYE)
        self.write("notes.txt", (self.dir / "notes.txt").read_text(encoding="utf-8") + "One more line.\n")
        self.write("sources.toml", (self.dir / "sources.toml").read_text(encoding="utf-8").replace(
            "sha256 = '" + (self.dir / "sources.toml").read_text(encoding="utf-8").split("sha256 = '")[1][:64], "sha256 = '" +
            self.sha("notes.txt")))
        self.apply()
        found = self.standing()[1]["claims"]
        self.assertEqual([len(found[c]["approved_by"]) for c in (NUT, DAY, RYE)], [0, 1, 1])

    def test_an_approval_with_words_waits_for_the_steward(self):
        self.approve("preview.toml", DAY, RYE)
        for n, words in enumerate(("Fine, but tell the buyer.", claim_view.AGREED, " x "), 1):
            self.challenge({"decision": "approved", "feedback": words})
            code, found = self.standing()
            entry = found["claims"][NUT]
            self.assertEqual((code, entry["approved_by"], len(entry["waiting"])), (1, [], n))
            self.assertEqual({e["decision"] for e in entry["waiting"]}, {"approved with words"})

    def test_words_in_a_note_that_says_approved_still_wait(self):
        self.approve("preview.toml", NUT)
        note = self.comments()[0]
        note.write_text(note.read_text(encoding="utf-8").replace("No objection.", "Put the condition back."), encoding="utf-8", newline="\n")
        self.assertEqual(len(self.standing()[1]["claims"][NUT]["waiting"]), 1)

    def test_a_comment_waits_until_it_is_answered_and_then_approves_nothing(self):
        self.approve("preview.toml", NUT, DAY, RYE)
        self.challenge({"decision": "annotated", "feedback": "Who tells the buyer?"}, view="first.toml")
        code, found = self.standing()
        self.assertEqual((code, len(found["claims"][NUT]["waiting"])), (1, 1))
        waiting = found["claims"][NUT]["waiting"][0]["id"]
        self.respond(self.dir / "intake" / f"{waiting}.json")
        code, found = self.standing()
        entry = found["claims"][NUT]
        self.assertEqual((code, len(entry["approved_by"]), entry["waiting"]), (0, 1, []))
        self.assertEqual([e["id"] for e in entry["earlier"]], [waiting])

    def test_an_answer_answers_only_the_words_that_it_quotes(self):
        self.approve("preview.toml", NUT, DAY, RYE)
        self.challenge({"decision": "annotated", "feedback": "Line one\r\n\t\"two\" \\ three\r\n"})
        waiting = self.standing()[1]["claims"][NUT]["waiting"][0]["id"]
        comment = self.dir / "intake" / f"{waiting}.json"
        self.respond(comment)
        self.assertEqual(self.standing()[0], 0)
        raw = json.loads(comment.read_text(encoding="utf-8"))
        about = json.loads(raw["about"])
        for wrong in ({"change": "Another question"}, {"from": "steward"},
                      {"about": json.dumps({**about, "claim": DAY, "evidence": []})}):
            with self.subTest(wrong):
                comment.write_text(json.dumps({**raw, **wrong}), encoding="utf-8", newline="\n")
                self.assertEqual(self.standing()[0], 1)

    def test_what_the_steward_may_not_read_leaves_no_trace(self):
        self.roles["reviewer"][2].remove(B + "rules/2")
        self.apply()
        before = self.standing("first.toml")
        self.roles["reviewer"][2].append(B + "rules/2")
        self.apply()
        self.challenge({"decision": "annotated", "feedback": "Secret words"})
        self.write("intake/other.json", "{}")
        self.roles["reviewer"][2].remove(B + "rules/2")
        self.apply()
        self.assertEqual(len(self.comments()), 1 + 1)
        self.assertEqual(self.standing("first.toml"), before)

    def test_a_note_of_an_approval_with_words_in_an_older_file_waits(self):
        self.approve("preview.toml", NUT)
        note = self.comments()[0]
        self.assertEqual(len(self.standing()[1]["claims"][NUT]["approved_by"]), 1)
        note.write_text(note.read_text(encoding="utf-8").replace(claim_view.NO_WORDS, claim_view.WORDS), encoding="utf-8", newline="\n")
        entry = self.standing()[1]["claims"][NUT]
        self.assertEqual((entry["approved_by"], len(entry["waiting"])), ([], 1))

    def test_a_comment_on_a_rule_that_is_gone_still_waits(self):
        self.challenge({"decision": "annotated", "feedback": "Why Mondays?"}, claim=RYE)
        self.approve("first.toml", NUT, DAY)
        code, found = self.standing("first.toml")
        self.assertEqual((code, len(found["claims_not_here"][RYE]["waiting"])), (1, 1))


class Pages(Case):
    def test_a_reader_finds_the_exception_and_its_evidence_by_links_and_a_form(self):
        server = self.serve()
        status, page = self.get(server, find="counter")
        found = Outline(page)
        self.assertEqual(status, 200)
        self.assertIn("1 of 3 rules hold “counter”.", found.words)
        self.assertNotIn("Rye days", found.words)
        name, _, query = found.links["Nut label"].partition("?")
        words = Outline(self.get(server, name, **dict(urllib.parse.parse_qsl(query)))[1]).words
        for said in ("Counter sale", GONE, "Source notes, lines 2 to 3:", "At the counter, tell the buyer."):
            self.assertIn(said, words)
        self.assertIn("records no exception. That does not show that there is none",
                      Outline(self.get(server, "claim", id=DAY)[1]).words)

    def test_each_page_works_without_sight_or_mouse(self):
        self.challenge({"decision": "annotated", "feedback": "Why?"})
        self.respond(self.comments()[0])
        server, titles = self.serve(), set()
        for name, fields in (("", {}), ("claim", {"id": NUT}), ("changes", {}), ("none", {})):
            with self.subTest(name):
                page = self.get(server, name, **fields)[1]
                found = Outline(page)
                tags = [tag for tag, _ in found.tags]
                self.assertEqual(found.inside, [])
                self.assertEqual(found.tags[0], ("html", {"lang": "en"}))
                self.assertEqual((tags.count("main"), tags.count("h1"), tags.count("script")), (1, 1, 1))
                levels = [level for level, _ in found.headings]
                self.assertEqual(levels[0], 1)
                self.assertTrue(all(b - a <= 1 for a, b in zip(levels, levels[1:])), levels)
                self.assertEqual(next(a["href"] for t, a in found.tags if t == "a"), "#main")
                self.assertIn("main", found.ids)
                labels = {a["for"] for t, a in found.tags if t == "label"}
                self.assertEqual({a["id"] for t, a in found.tags if t == "input"}, labels)
                self.assertFalse([a for _, a in found.tags if a.get("tabindex", "0") not in ("0", "-1")
                                  or any(k.startswith("on") for k in a)])
                titles.add(page.split("<title>")[1].split("</title>")[0])
        self.assertEqual(len(titles), 4)

    def test_every_page_says_which_kind_of_view_it_is(self):
        server = self.serve()
        for name, fields in (("", {}), ("claim", {"id": NUT}), ("changes", {})):
            page = Outline(self.get(server, name, **fields)[1])
            self.assertIn("Private preview.  This is Revision 2, a candidate. It is not released.", page.words)
        page = Outline(self.get(self.serve("released.toml", "customer"))[1])
        self.assertIn("Released view of Revision 1.", page.words)
        self.assertNotIn("preview", page.words)

    def test_two_revisions_side_by_side(self):
        self.view("asked.toml", more="".join(
            f'[[question]]\ntext = "{words}"\nask = "PREFIX b: <{B}> {ask}"\n' for words, ask in (
                ("Exceptions?", "SELECT ?r WHERE { ?r b:exception ?e }"), ("Is there rye?", "ASK { b:rye a b:Rule }"),
                ("Broken?", "SELECT ?x WHERE {"),
                ("Outside?", "SELECT * WHERE { SERVICE <http://x.example/> { ?s ?p ?o } }"))))
        words = Outline(self.get(self.serve("asked.toml"), "changes")[1]).words
        for said in ("2 changed, 1 the same.", f"The exception “Counter sale” is different. Revision 1 said: “{TOLD}” "
                     f"Revision 2 says: “{GONE}”", "This rule is new in Revision 2. It says: “Rye is for Mondays.”",
                     f"The answer is the same: {NUT}.", "The answer changed. Revision 1: False. Revision 2: True."):
            self.assertIn(said, words)
        self.assertEqual(words.count("This could not be tested."), 2)

    def test_answers_that_only_look_the_same(self):
        for one, two, said in (("b:q b:v 7 .", 'b:q b:v "7" .', "XMLSchema#integer"),
                               ('b:q b:v "x"@en .', 'b:q b:v "x"@fr .', "fr"),
                               ('b:q b:left "x" .', 'b:q b:right "x" .', "?right = “x”")):
            with self.subTest(two):
                for name, more in (("rules1.ttl", one), ("rules2.ttl", two)):
                    self.write(name, rules(more=more))
                self.apply()
                self.view("asked.toml", more=f'[[question]]\ntext = "Q"\nask = """PREFIX b: <{B}> SELECT * WHERE {{ '
                          '{ b:q b:v ?v } UNION { b:q b:left ?left } UNION { b:q b:right ?right } }"""\n')
                words = Outline(self.get(self.serve("asked.toml"), "changes")[1]).words
                self.assertIn("The answer changed.", words)
                self.assertIn(said, words)
        old, new = (mock.Mock(rows=lambda query, found=found: found) for found in ([{}], []))
        said = claim_view.Viewer.asked(old, new, "")
        self.assertIn("a row without a value", said)
        self.assertIn("nothing found", said)
        self.write("rules1.ttl", rules(more="b:q b:v [] ."))
        self.write("rules2.ttl", rules(more="b:q b:v [] . # again"))
        self.apply()
        self.assertIn("nodes without a name", self.get(self.serve("asked.toml"), "changes")[1])

    def test_the_order_of_an_answer_is_no_change(self):
        rows = [{"v": {"type": "literal", "value": value}} for value in "ab"]
        old, new = (mock.Mock(rows=lambda query, found=found: found) for found in (rows, rows[::-1]))
        self.assertIn("The answer is the same: a; b.", claim_view.Viewer.asked(old, new, ""))

    def test_the_differences_in_words(self):
        rule = {"name": "N", "text": "T", "exceptions": {"e": {"name": "E", "text": "X"}},
                "evidence": [("s", "1", "2")]}

        def said(old, new):
            return claim_view.differences(old, new, "One", "Two")
        self.assertEqual(said(rule, rule), [])
        self.assertIn("no longer has this rule", said(rule, None)[0])
        self.assertIn("is new in Two", said(None, rule)[0])
        self.assertIn("has other words. One said: “T” Two says: “U”", said(rule, {**rule, "text": "U"})[0])
        self.assertEqual(said(rule, {**rule, "name": "M"}), ["Its name changed from “N” to “M”."])
        self.assertEqual(said(rule, {**rule, "exceptions": {}}),
                         ["Two no longer records the exception “E”. One said: “X”"])
        self.assertIn("a new exception, “E”", said({**rule, "exceptions": {}}, rule)[0])
        self.assertIn("under the name “E”", said(rule, {**rule, "exceptions": {"e": {"name": "F", "text": "X"}}})[0])
        self.assertIn("other passages", said(rule, {**rule, "evidence": []})[0])

    def test_words_from_the_graph_are_never_markup(self):
        self.write("rules2.ttl", rules("<script>x</script>").replace('"Nut label"', '"<b>Nut</b> & label"').replace(
            "Every loaf", "Every <b>loaf</b>"))
        self.apply()
        server = self.serve()
        for name, fields in (("", {"find": "\"><script>"}), ("", {}), ("claim", {"id": NUT}), ("changes", {})):
            page = self.get(server, name, **fields)[1]
            self.assertEqual(page.count("<script"), 1)   # the page's own
            self.assertNotIn("<b>", page)

    def test_a_page_runs_its_own_script_and_no_other(self):
        """The script empties a page that the reader leaves, so that Back shows nothing kept."""
        page = self.get(self.serve())[1]
        script = page.split("<script>")[1].split("</script>")[0]
        for part in ("'pagehide',()=>document.body.replaceChildren()", "if(e.persisted)location.reload()"):
            self.assertIn(part, script)
        allowed = base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()
        self.assertIn(f"script-src 'sha256-{allowed}';", page)
        self.assertIn("default-src 'none'", page)

    def test_only_the_address_that_was_printed_works(self):
        server = self.serve()
        nothing = self.get(server, "none")
        self.assertEqual(self.get(server, "", key="another"), nothing)
        self.assertEqual(self.get(server, "", method="POST"), nothing)
        self.assertEqual(self.get(server, "claim", id=B + "no-such-rule"), nothing)
        self.assertEqual(self.get(self.serve("first.toml"), "changes"), nothing)

    def test_view_files_that_are_not_valid(self):
        good = (self.dir / "preview.toml").read_text(encoding="utf-8")
        for old, new in (("ontology-claims-view/1", "x"), ('"candidate"', '"draft"'), ('"review"', '"a b"'),
                         ("Revision 1", "Revision 2"), ("rules/1", "rules/2"), ("title =", "titel ="),
                         (f'["{B}rules/2"]', "[]")):
            with self.subTest(new):
                self.assertIn(old, good)
                self.write("bad.toml", good.replace(old, new))
                with self.assertRaises(claim_view.Invalid):
                    claim_view.View(self.dir / "bad.toml")

    def test_the_query_of_the_template_hides_no_part_that_is_missing(self):
        template = Path(claim_view.__file__).parent.parent / "assets" / "claims-view.toml"
        claims = claim_view.tomllib.loads(template.read_text(encoding="utf-8"))["claims"]
        claims = claims.replace(claims.split("PREFIX b: <")[1].split(">")[0], B)
        self.view("template.toml", claims=claims)
        viewer = self.viewer("template.toml")
        self.assertIn(b"tell the buyer.", viewer.whole(viewer.claim(NUT)))
        whole = (self.dir / "rules2.ttl").read_text(encoding="utf-8")
        for part in (f' ; b:says "{GONE}"', ' ; b:says "Rye is for Mondays."', ' ; rdfs:label "Rye days"'):
            with self.subTest(part):
                self.assertIn(part, whole)
                self.write("rules2.ttl", whole.replace(part, ""))
                self.apply()
                self.assertIsInstance(viewer.whole(viewer.index()), claim_view.Invalid)

    def test_the_lines_of_two_passages_are_never_paired(self):
        template = Path(claim_view.__file__).parent.parent / "assets" / "claims-view.toml"
        claims = claim_view.tomllib.loads(template.read_text(encoding="utf-8"))["claims"]
        two = ' ; b:evidence [ b:source "notes" ; b:first "1" ; b:last "1" ], [ b:source "notes" ; b:first "3" ; ' \
              'b:last "3" ] .\n'
        whole = (self.dir / "rules2.ttl").read_text(encoding="utf-8")
        one = next(line for line in whole.splitlines() if "b:evidence" in line)
        self.write("rules2.ttl", whole.replace(one, one.split(" ; b:evidence")[0] + two))
        self.apply()
        for query in (CLAIMS, claims):
            viewer = self.viewer(self.view("two.toml", claims=query).name)
            page = Outline(viewer.whole(viewer.claim(NUT)).decode()).words
            self.assertIn("lines 1 to 1:", page)
            self.assertIn("lines 3 to 3:", page)
            self.assertEqual(page.count(", lines "), 2)
        flat = CLAIMS.replace("?claim b:evidence ?passage . ?passage b:source",
                              "?claim a b:Rule . BIND(?claim AS ?passage) ?claim b:evidence/b:source").replace(
            "b:first ?first", "b:evidence/b:first ?first").replace("b:last ?last", "b:evidence/b:last ?last")
        viewer = self.viewer(self.view("flat.toml", claims=flat).name)
        self.assertIn("one passage two sources, or two", str(viewer.whole(viewer.index())))
        self.write("rules2.ttl", whole)
        self.apply()
        self.assertIn(b"lines 2 to 3:", viewer.whole(viewer.claim(NUT)))   # one passage has nothing to be mixed with
        viewer = self.viewer(self.view("none.toml", claims=CLAIMS.replace("Text ?passage", "Text")).name)
        self.assertIn("evidence needs ?passage", str(viewer.whole(viewer.index())))

    def test_claims_queries_that_would_mislead(self):
        double = CLAIMS.replace("rdfs:label ?name ;", "rdfs:label|b:says ?name ;")
        nameless = CLAIMS.replace("?exception rdfs:label ?exceptionName ;", "?exception")
        for claims in (double, nameless, "ASK { ?s ?p ?o }", "CONSTRUCT WHERE { ?s ?p ?o }", "SELECT"):
            with self.subTest(claims):
                viewer = self.viewer(self.view("bad.toml", claims=claims).name)
                self.assertIsInstance(viewer.whole(viewer.index()), Exception)
        code, out, err = self.run_tool("serve", self.dir / "bad.toml", "--state", self.state, "--secret",
                                       self.dir / "reader")
        self.assertEqual((code, out), (2, ""))
        self.assertTrue(err.startswith("ERROR"))


class RealProgram(Case):
    @unittest.skipUnless(os.environ.get("REAL_PLANNOTATOR"), "REAL_PLANNOTATOR does not name the program")
    def test_the_real_plannotator(self):
        """The reader's side is spoken over the program's own local interface, as its page does."""
        comment = {"feedback": "Who tells the buyer?", "annotations": []}
        for path, body, decision in (("/api/feedback", comment, "annotated"), ("/api/approve", {}, "approved")):
            with self.subTest(decision):
                with socket.create_server(("127.0.0.1", 0)) as free:
                    port = free.getsockname()[1]

                def answer():
                    for _ in range(100):
                        time.sleep(0.2)
                        with contextlib.suppress(OSError), contextlib.closing(
                                http.client.HTTPConnection("127.0.0.1", port, timeout=5)) as c:
                            c.request("GET", "/api/plan")
                            if GONE not in c.getresponse().read().decode():
                                continue
                            c.request("POST", path, json.dumps(body), {"Content-Type": "application/json",
                                                                       "Origin": f"http://127.0.0.1:{port}"})
                            c.getresponse().read()
                            return
                thread = threading.Thread(target=answer)
                thread.start()
                used = {"PLANNOTATOR_PORT": str(port), "PLANNOTATOR_BROWSER": "/usr/bin/true"}
                with mock.patch.dict(os.environ, used):
                    code, out, err = self.run_tool(
                        "challenge", self.dir / "preview.toml", "--state", self.state, "--secret", self.dir / "reader",
                        "--claim", NUT, "--plannotator", os.environ["REAL_PLANNOTATOR"])
                thread.join()
                self.assertEqual((code, err), (0, ""))
                self.assertIn(decision, out)
        self.assertEqual(sorted(json.loads(json.loads(c.read_text(encoding="utf-8"))["about"])["decision"] for c in self.comments()),
                         ["annotated", "approved"])


if __name__ == "__main__":
    unittest.main()
