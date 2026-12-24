#!/usr/bin/env python3
"""Tests for find_exceptions.py. A small server and a made-up gliner2 module stand in for the two models, so no test
needs a model, a download or a network.

Run: uv run --no-project --with spacy==3.8.21 python -m unittest test_find_exceptions
Without spaCy the tests that need it are skipped; REQUIRE_SPACY=1 turns that skip into a failure."""
import contextlib
import importlib.util
import io
import json
import os
import sys
import threading
import types
import unittest
import unittest.mock
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import documents  # noqa: E402
import find_exceptions as fe  # noqa: E402
from test_documents import para, word  # noqa: E402
from test_trace_claim import Project  # noqa: E402

HAS_SPACY = importlib.util.find_spec("spacy") is not None
NEEDS_SPACY = unittest.skipUnless(HAS_SPACY or os.environ.get("REQUIRE_SPACY") == "1",
                                  "spaCy is not installed (set REQUIRE_SPACY=1 to fail instead)")
TEXT = """# Lending

A reader may borrow three books. Reference books stay in the reading room.
Teachers may take them home overnight.

The desk closes at six.
"""


class Server:
    """A decision model that marks a sentence when it holds one of the given words."""

    def __init__(self, case, *words, reply=None, status=200):
        seen = self.seen = []

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                seen.append((self.path, body))
                sentence = body["state"]["sentence"]
                value = 0.9 if any(w in sentence for w in words) else 0.01
                data = {"model": "/srv/models/decision.gguf", "answers": {"exception": {"noul": value}}}
                data = reply(sentence, data) if reply else data
                data, missing = data if isinstance(data, tuple) else (data, 0)
                raw = data if isinstance(data, bytes) else json.dumps(data).encode()
                self.send_response(status)
                if status in (301, 307):
                    self.send_header("Location", "/elsewhere")
                self.send_header("Content-Length", str(len(raw) + missing))
                self.end_headers()
                with contextlib.suppress(OSError):    # a client that has read enough hangs up
                    self.wfile.write(raw)

            def log_message(self, *args):
                pass

        server = HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        case.addCleanup(server.server_close)
        case.addCleanup(server.shutdown)
        self.url = f"http://127.0.0.1:{server.server_address[1]}/v1/systemone"


class Base(unittest.TestCase):
    def project(self, data=TEXT, name="rules.md", **extra):
        p = Project(self)
        p.source("S1", name, data, **extra)
        return p

    def search(self, p, *options, report="found.json"):
        """(exit code, report or None, console, errors)."""
        out, err, path = io.StringIO(), io.StringIO(), p.dir / report
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = fe.main(["--sources", str(p.write_sources()), "--source", "S1", "--report", str(path), *map(str, options)])
            except SystemExit as exc:
                code = exc.code
        return code, json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None, out.getvalue(), err.getvalue()

    def gliner(self, p, *words, answer=None, load=None):
        """A model folder, and a gliner2 module whose model marks a sentence that holds one of the words."""
        folder = p.dir / "model"
        folder.mkdir()
        (folder / "config.json").write_text("{}", encoding="utf-8")
        (folder / "model.safetensors").write_bytes(b"weights")

        class GLiNER2:
            @classmethod
            def from_pretrained(cls, path):
                print("loading a model from", path)
                if load:
                    raise load
                return cls()

            def classify_text(self, text, tasks, include_confidence=False):
                assert include_confidence
                if answer:
                    return answer(text)
                return {"kind": {"label": "exception" if any(w in text for w in words) else "rule", "confidence": 0.9}}

        module = types.ModuleType("gliner2")
        module.GLiNER2 = GLiNER2
        for patch in (unittest.mock.patch.dict(sys.modules, {"gliner2": module}), unittest.mock.patch.dict(os.environ),
                      unittest.mock.patch("importlib.metadata.version", return_value="2.2.2")):
            self.enterContext(patch)
        return folder


@NEEDS_SPACY
class Search(Base):
    def test_every_sentence_is_listed_the_marked_ones_first(self):
        p = self.project()
        server = Server(self, "Reference")
        code, report, out, err = self.search(p, "--gliner", self.gliner(p, "Teachers"), "--decider", server.url)
        self.assertEqual((code, err), (1, ""))
        self.assertEqual([(s["text"], s["marked_by"], s["lines"]) for s in report["sentences"]], [
            ("# Lending", [], [1, 1]), ("A reader may borrow three books.", [], [3, 3]),
            ("Reference books stay in the reading room.", ["decider"], [3, 3]),
            ("Teachers may take them home overnight.", ["gliner2"], [4, 4]), ("The desk closes at six.", [], [6, 6])])
        for s in report["sentences"]:
            self.assertEqual(TEXT[s["chars"][0]:s["chars"][1]], s["text"])
        lines = out.splitlines()
        self.assertEqual(lines[0], "Source S1 (S1 title, S1 version 4): 5 sentences, 2 marked, 0 not judged, 3 not marked")
        self.assertEqual([x.split(" lines")[0] for x in lines[1:6]],
                         ["MARKED by decider", "MARKED by gliner2", "NOT MARKED", "NOT MARKED", "NOT MARKED"])
        self.assertEqual(lines[-1], fe.NOTE)
        self.assertNotIn("loading", out)
        self.assertEqual(report["to_review"], [])
        self.assertEqual(report["tools"], [
            {"tool": "gliner2", "version": "2.2.2", "sha256": fe.hashlib.sha256(b"weights").hexdigest()},
            {"tool": "decider", "model": ["decision.gguf"], "limit": 0.3}])   # no path of this computer
        self.assertEqual(report["sentences"][2]["numbers"], {"decider": 0.9})

    def test_what_the_decider_gets(self):
        p, server = self.project(), Server(self)
        self.search(p, "--decider", server.url)
        self.assertEqual([body["state"] for _, body in server.seen], [
            {"sentence": "# Lending"}, {"heading": "Lending", "sentence": "A reader may borrow three books."},
            {"heading": "Lending", "sentence before": "A reader may borrow three books.", "sentence": "Reference books stay in the reading room."},
            {"heading": "Lending", "sentence before": "Reference books stay in the reading room.", "sentence": "Teachers may take them home overnight."},
            {"heading": "Lending", "sentence": "The desk closes at six."}])
        self.assertEqual({path for path, _ in server.seen}, {"/v1/systemone"})
        self.assertEqual(server.seen[0][1]["questions"], fe.QUESTION)

    def test_one_tool_alone_is_named(self):
        p = self.project()
        _, report, out, _ = self.search(p, "--decider", Server(self, "Teachers").url)
        self.assertEqual(report["to_review"], ["only decider was used; it misses more alone than both do together"])
        self.assertIn("TO REVIEW only decider was used", out)

    def test_the_limit(self):
        for value, marked in ((0.3, 1), (0.29999, 0), (1, 1), (0, 0)):
            server = Server(self, reply=lambda s, d, v=value: {"answers": {"exception": {"noul": v}}})
            report = self.search(self.project("One rule holds.\n"), "--decider", server.url)[1]
            self.assertEqual(sum(bool(s["marked_by"]) for s in report["sentences"]), marked, value)

    def test_an_answer_that_is_not_usable_is_not_a_missing_mark(self):
        def odd(value):
            return lambda s, d: {"answers": {"exception": {"noul": value}}} if "Teachers" in s else d
        answers = [odd(v) for v in (None, "0.1", True, -0.1, 1.1)] + [
            lambda s, d: b'{"answers": {"exception": {"noul": NaN}}}' if "Teachers" in s else d,
            lambda s, d: b'{"answers": {"exception": {"noul": 0.9, "noul": 0.1}}}' if "Teachers" in s else d,
            lambda s, d: (json.dumps(d).encode(), 20) if "Teachers" in s else d,      # 20 bytes never come
            odd(10 ** 400),
            lambda s, d: b"no JSON" if "Teachers" in s else d, lambda s, d: [] if "Teachers" in s else d,
            lambda s, d: {"answers": []} if "Teachers" in s else d, lambda s, d: b"[" * 100000 if "Teachers" in s else d,
            lambda s, d: b" " * (fe.ANSWER_LIMIT + 1) + json.dumps(d).encode() if "Teachers" in s else d]
        for n, reply in enumerate(answers):
            with self.subTest(n):
                _, report, out, _ = self.search(self.project(), "--decider", Server(self, reply=reply).url)
                self.assertEqual([s["not_judged_by"] for s in report["sentences"]], [[], [], [], ["decider"], []])
                self.assertIn("decider gave no usable answer for 1 of 5 sentences", report["to_review"])
                self.assertIn('NOT JUDGED lines 4-4: "Teachers', out)
                self.assertIn("0 marked, 1 not judged, 4 not marked", out)

    def test_a_server_that_refuses_or_points_elsewhere(self):
        for status in (500, 307):
            server = Server(self, "Teachers", status=status)
            _, report, _, _ = self.search(self.project(), "--decider", server.url)
            self.assertEqual({tuple(s["not_judged_by"]) for s in report["sentences"]}, {("decider",)})
            self.assertEqual({path for path, _ in server.seen}, {"/v1/systemone"})

    def test_a_sentence_that_one_tool_marks_and_the_other_cannot_judge(self):
        p = self.project()
        def answer(text):
            sure = {"Teachers": 0.6, "Lending": float("nan"), "reader": 1.5, "desk": "0.9"}
            return {"kind": {"label": "exception", "confidence": next(v for k, v in sure.items() if k in text)}}
        folder = self.gliner(p, answer=answer)
        _, report, out, _ = self.search(p, "--gliner", folder, "--decider", Server(self, "Teachers", "reader").url)
        self.assertEqual([(s["marked_by"], s["not_judged_by"]) for s in report["sentences"]],
                         [([], ["gliner2"]), (["decider"], ["gliner2"]), ([], ["gliner2"]), (["gliner2", "decider"], []), ([], ["gliner2"])])
        self.assertIn("2 marked, 3 not judged, 0 not marked", out)

    def test_a_class_that_the_model_does_not_know(self):
        for answer in ({"kind": {"label": "odd", "confidence": 0.9}}, {"kind": {"label": "exception"}}, {"kind": "exception"}, {}):
            p = self.project("Doors close.\n")
            report = self.search(p, "--gliner", self.gliner(p, answer=lambda text, a=answer: a))[1]
            self.assertEqual([(s["marked_by"], s["not_judged_by"]) for s in report["sentences"]], [([], ["gliner2"])])

    def test_a_tool_that_is_not_there(self):
        p = self.project()
        server = Server(self)
        port = server.url
        for options, words in ((("--decider", "http://127.0.0.1:9/x"), "nothing answers"),):
            code, report, _, err = self.search(p, *options)
            self.assertEqual((code, report), (3, None))
            self.assertIn(words, err)
        folder = self.gliner(p, load=OSError("/secret/path"))
        code, report, _, err = self.search(p, "--gliner", folder, "--decider", port)
        self.assertEqual((code, report), (3, None))
        self.assertIn("cannot be loaded (OSError)", err)
        self.assertNotIn("secret", err)
        with unittest.mock.patch.dict(sys.modules, {"gliner2": None}):
            self.assertEqual(self.search(p, "--gliner", folder)[0], 3)
        self.assertEqual(os.environ["HF_HUB_OFFLINE"], "1")
        with unittest.mock.patch.dict(sys.modules, {"spacy": None}):
            code, report, _, err = self.search(p, "--decider", port)
        self.assertEqual((code, report), (3, None))
        self.assertIn("spaCy is not installed", err)

    def test_restricted_words_reach_no_tool(self):
        """A restricted passage, a line that repeats another source's restricted words, and a sentence over two lines
        that does; the last one through the heading too."""
        secret = "The night guard keeps a spare key under the third stone."
        p = self.project(f"# Rules\n\nDoors close at nine.\nOnly the owner may know this.\n\n{secret}\n\nWindows stay shut.\n", restricted_lines=[[4, 4]])
        p.source("S2", "secret.md", secret + "\n", access="restricted")
        server = Server(self, "Doors")
        folder_seen = []
        folder = self.gliner(p, answer=lambda text: folder_seen.append(text) or {"kind": {"label": "rule", "confidence": 1}})
        code, report, out, _ = self.search(p, "--gliner", folder, "--decider", server.url)
        self.assertEqual(code, 1)
        everything = json.dumps([report, server.seen, folder_seen]) + out
        for words in ("Only the owner", "spare key", "secret"):
            self.assertNotIn(words, everything)
        self.assertEqual([s["text"] for s in report["sentences"]], ["# Rules", "Doors close at nine.", "Windows stay shut."])
        self.assertIn("1 restricted passage was withheld before processing", report["skipped"])
        self.assertIn("1 line was withheld", " ".join(report["to_review"]))

    def test_a_sentence_over_two_lines_that_repeats_restricted_words(self):
        """Neither line alone holds six words in a row. As a heading it goes along with no other sentence either."""
        p = self.project("Doors close at nine.\n\nThe night guard keeps a\nspare key under the third\n\nWindows stay shut.\n")
        p.source("S2", "secret.md", "The night guard keeps a spare key under the third stone\n", access="restricted")
        server = Server(self)
        _, report, out, err = self.search(p, "--decider", server.url)
        self.assertNotIn("spare key", json.dumps([report, server.seen]) + out + err)
        self.assertEqual([s["text"] for s in report["sentences"]], ["Doors close at nine.", "Windows stay shut."])
        self.assertIn("2 lines were withheld", " ".join(report["to_review"]))

    def test_context_that_would_repeat_restricted_words_together(self):
        """The parts stand apart in the file, and only the question to the decider would bring them together."""
        secret = "Access limited to senior staff only."
        for text, last in (("# Access limited to\n\nCheck IDs.\n\nSenior staff only.\n", {"sentence": "Senior staff only."}),
                           ("# Access limited\n\nCheck IDs.\n\nTo senior? Staff only.\n", {"sentence before": "To senior?", "sentence": "Staff only."})):
            p = self.project(text)
            p.source("S2", "secret.md", secret + "\n", access="restricted")
            server = Server(self)
            self.search(p, "--decider", server.url)
            self.assertEqual(server.seen[-1][1]["state"], last)

    def test_the_name_that_the_server_gives_its_model(self):
        for name, shown in (("C:\\models\\a.gguf", "a.gguf"), ("Project-Bluebird-Q4.gguf", "a name that is not shown"),
                            ("x\ud800", "a name that is not shown"), ("x\x1b[2J", "a name that is not shown")):
            p = self.project()
            p.source("S2", "plan.md", "Nothing else.\n", access="restricted", title="Project Bluebird")
            _, report, _, err = self.search(p, "--decider", Server(self, reply=lambda s, d, n=name: d | {"model": n}).url)
            self.assertEqual((report["tools"][0]["model"], err), ([shown], ""))

    def test_a_word_file_gives_places(self):
        raw = word(para("Loans") + para("A reader may borrow books. Teachers may keep them.") + para("Kept.", '<w:r><w:rPr><w:vanish/></w:rPr><w:t>gone</w:t></w:r>'))
        p = self.project(raw, "rules.docx", format="docx", reading=documents.read(raw, "docx", ()).digest())
        server = Server(self, "Teachers")
        _, report, out, _ = self.search(p, "--decider", server.url)
        self.assertEqual([s["places"] for s in report["sentences"]], [["paragraph 1"], ["paragraph 2"], ["paragraph 2"], ["paragraph 3"]])
        self.assertEqual(report["source"]["format"], "docx")
        self.assertIn('MARKED by decider lines 3-3 (paragraph 2): "Teachers may keep them."', out)
        self.assertIn("parts of the file were not read (passage of hidden words: 1)", " ".join(report["to_review"]))
        self.assertEqual(server.seen[1][1]["state"]["heading"], "Loans")

    def test_a_block_that_is_too_long(self):
        import spacy
        with unittest.mock.patch.object(spacy.language.Language, "max_length", 40, create=True):
            real = spacy.blank

            def short(language):
                nlp = real(language)
                nlp.max_length = 40
                return nlp
            with unittest.mock.patch.object(spacy, "blank", short):
                _, report, _, _ = self.search(self.project(), "--decider", Server(self).url)
        self.assertIn("lines 3-4 were not read", " ".join(report["to_review"]))
        self.assertEqual([s["lines"] for s in report["sentences"]], [[1, 1], [6, 6]])

    def test_nothing_to_read(self):
        code, report, _, err = self.search(self.project("\n\n"), "--decider", Server(self).url)
        self.assertEqual((code, report), (2, None))
        self.assertIn("no sentence that may be read", err)


class Refusals(Base):
    def test_only_an_address_on_this_computer(self):
        for address in ("https://127.0.0.1/x", "http://example.org/x", "http://localhost:80/x", "http://10.0.0.1/x", "http://127.0.0.1.example.org/x",
                        "http://somebody@127.0.0.1/x", "http://127.0.0.1/x?a=b", "http://127.0.0.1/x#a", "http://127.0.0.1:99999/x", "127.0.0.1", "http:///x", "http://[::1/x"):
            with self.subTest(address), self.assertRaises(fe.Invalid):
                fe.on_this_computer(address)
        self.assertEqual(fe.on_this_computer("http://127.0.0.1:81/a"), ("127.0.0.1", 81, "/a"))
        self.assertEqual(fe.on_this_computer("http://[::1]"), ("::1", 80, "/"))

    def test_what_is_refused_before_anything_is_read(self):
        p = self.project()
        for options, words in (((), "give --gliner, --decider"), (("--decider", "http://example.org/x"), "on this computer")):
            code, report, _, err = self.search(p, *options)
            self.assertEqual((code, report), (2, None))
            self.assertIn(words, err)
        p.file("old.json", "{}")
        self.assertEqual(self.search(p, "--decider", "http://127.0.0.1:9/x", report="old.json")[0], 2)
        self.assertEqual((p.dir / "old.json").read_text(encoding="utf-8"), "{}")
        self.assertEqual(self.search(self.project(access="restricted"), "--decider", "http://127.0.0.1:9/x")[0], 2)
        code, _, _, err = self.search(p, "--unknown", "secret")
        self.assertEqual(code, 2)
        self.assertNotIn("secret", err)

    @NEEDS_SPACY
    def test_a_folder_without_a_model(self):
        p = self.project()
        for name in ("config.json", "model.safetensors"):
            folder = p.dir / name.split(".")[0]
            folder.mkdir()
            (folder / name).write_text("{}", encoding="utf-8")
            code, _, _, err = self.search(p, "--gliner", folder)
            self.assertEqual(code, 2)
            self.assertIn("config.json and model.safetensors", err)

    def test_headings(self):
        for text, want in (("Loans", True), ("Loans.", False), ("Who may borrow?", False), ("x" * 120, True), ("x" * 121, False)):
            self.assertEqual(fe.is_heading(text), want, text[:5])


if __name__ == "__main__":
    unittest.main()
