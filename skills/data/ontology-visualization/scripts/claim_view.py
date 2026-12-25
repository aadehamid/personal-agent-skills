#!/usr/bin/env python3
"""Show a reader each rule with its exceptions, take a comment on exactly what they read, and show the answer.

Run: uv run --no-project --python=">=3.11" --with rdflib --with owlrl python claim_view.py <command> ...

  serve <view.toml> --state <folder> --secret <file> [--port N]
        Show the view on 127.0.0.1 until stopped, for the one caller whose secret this is.
  challenge <view.toml> --state <folder> --secret <file> --claim <IRI> [--plannotator <program>]
        Open one claim in Plannotator, and send what the reader says of it to the intake folder.
  respond <answer.toml> --comment <file in the intake folder> --out <new file.ttl>
        Write a steward's answer as a graph, and print the table that the access file needs for it.
  standing <view.toml> --state <folder> --secret <file>
        Say for each claim which comments and approvals are about what it says now.

It works inside the ontology-engineering skill's reader.py: the state folder, the access file and the secrets are the
same, and each page is built from what that caller may query and quote for the view's purpose. A page leaves only
after one more look at the permission, under the lock that reader.py's apply takes. So once apply returns, no page
that it closed leaves the view. A page that a browser already shows stays until the reader leaves it; going back to it
asks again, unless the browser runs no scripts.

The view file (assets/claims-view.toml, contract ontology-claims-view/1):
  view, title, purpose
  status     "candidate" or "released". Every page of a candidate says that it is a private preview
  claims     a SPARQL SELECT that gives ?claim ?name ?text, and where there is one ?exception ?exceptionName
             ?exceptionText, and ?passage ?source ?first ?last for the lines of a recorded source that it rests
             on. ?passage is the node that holds the other three, so that lines of two passages are never paired
  revision   name and graphs (IRIs): what the view shows
  before     optional, the same: the revision to compare it with
  question   optional tables, text and ask (a SPARQL SELECT or ASK): asked of both revisions
A caller who may not read every graph of the revision gets nothing at all, because a part could mislead.

Revisions are compared by the words of their rules and by the whole answers to the questions, in any order. What
other words mean is for a person to say.

A comment is tied to the claim, a digest of its words, exceptions and evidence, the revision, and the digest of each
graph. An approval counts only while all of that is what the caller sees now, and only when it came without words.
It says that this person agrees with this claim. It releases nothing.

Plannotator shows one claim at a time, so its answer cannot belong to another. It starts, and a comment is sent, under
the same lock as a page: a withdrawal comes before or after, never between. A comment is sent only while the same
reader may still read all that they saw and it still says the same. Plannotator runs with a data folder of its own
that is removed afterwards, and with sharing, history, update checks and its usage message off. Its page has other
features that can send text away, such as asking an AI; those stay the reader's choice.

Exit 0: done (standing: every claim is approved as it is now, and no comment on it waits). Exit 1: standing found
something that waits, or challenge sent nothing because the reader closed Plannotator or the rule changed meanwhile.
Exit 2: refused or not valid; nothing was recorded.
"""
import argparse
import base64
import contextlib
from datetime import date, datetime
import hashlib
import html
import json
import logging
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import tempfile
import tomllib
import urllib.parse

from rdflib import Graph, Literal, Namespace, RDF, URIRef
from rdflib.namespace import DCTERMS, XSD

sys.path.append(str(Path(__file__).resolve().parents[2] / "ontology-engineering" / "scripts"))
import reader  # noqa: E402
from reader import Invalid, Refused, Unavailable, Unusable, table, tables, text, texts  # noqa: E402

VIEW, COMMENT, ANSWER = "ontology-claims-view/1", "ontology-claim-comment/1", "ontology-claim-answer/1"
OA, RV = Namespace("http://www.w3.org/ns/oa#"), Namespace("urn:ontology-review:")
ASKED = "urn:ontology-suggestion:"
TESTED = ("0.29.19",)   # the Plannotator versions whose answers were tried
# How a comment stands in the intake folder: what Plannotator said, and for an approval without words this tool's own.
SENT = ("approved", "approved with words", "annotated")
AGREED, NO_WORDS, WORDS = "No objection.", "Approved without words.", "The text as Plannotator returned it."
DECISIONS = {"accepted": "Accepted", "rejected": "Rejected", "needs-evidence": "Needs more evidence"}
ANSWERS = f"""PREFIX oa: <{OA}> PREFIX dcterms: <{DCTERMS}> PREFIX rv: <{RV}>
SELECT ?comment ?claim ?words ?by ?about ?steward ?authority ?decision ?reason ?reading ?confirmed ?change ?on
WHERE {{ GRAPH ?g {{
  ?comment rv:claim ?claim ; oa:bodyValue ?words ; dcterms:creator ?by ; rv:about ?about .
  ?answer oa:hasTarget ?comment ; oa:motivatedBy oa:replying ; oa:bodyValue ?reason ; dcterms:creator ?steward ;
    rv:authority ?authority ; rv:decision ?decision ; rv:reading ?reading ; dcterms:created ?on .
  OPTIONAL {{ ?answer rv:readingConfirmed ?confirmed }} OPTIONAL {{ ?answer rv:change ?change }} }} }}"""


# ---- the view file -----------------------------------------------------------------------

class View:
    def __init__(self, path):
        try:
            raw = tomllib.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError, RecursionError):
            raise Invalid("the view file cannot be read, or is not TOML") from None
        table(raw, "the view file", ("view", "title", "purpose", "status", "claims", "revision"),
              ("before", "question"))
        if raw["view"] != VIEW:
            raise Invalid(f"view must be {VIEW!r}")
        if raw["status"] not in ("candidate", "released"):
            raise Invalid("status must be 'candidate' or 'released'")
        self.title, self.claims = text(raw["title"], "title"), text(raw["claims"], "claims")
        self.purpose, self.candidate = text(raw["purpose"], "purpose", reader.NAME), raw["status"] == "candidate"
        self.revision = self.one(raw["revision"], "revision")
        self.before = self.one(raw["before"], "before") if "before" in raw else None
        if self.before and (self.before[0] == self.revision[0] or self.before[1] == self.revision[1]):
            raise Invalid("before must be another revision, with another name and other graphs")
        self.questions = []
        for q in tables(raw, "question") if "question" in raw else []:
            table(q, "a question", ("text", "ask"))
            self.questions.append((text(q["text"], "a question's text"), text(q["ask"], "a question's ask")))

    @staticmethod
    def one(raw, where):
        table(raw, where, ("name", "graphs"))
        graphs = tuple(sorted(texts(raw["graphs"], f"{where}'s graphs", reader.IRI)))
        if not graphs:
            raise Invalid(f"{where} names no graph")
        return text(raw["name"], f"{where}'s name"), graphs


# ---- claims ------------------------------------------------------------------------------

def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()


def once(pairs):
    """A JSON object that says nothing twice."""
    if len({name for name, _ in pairs}) != len(pairs):
        raise ValueError("a name stands twice")
    return dict(pairs)


def tied(about):
    """What a comment is tied to, when it has the form that about() gives it."""
    def each(rows, *patterns):
        return isinstance(rows, list) and all(
            isinstance(row, list) and len(row) == len(patterns) and
            all(isinstance(v, str) and re.fullmatch(p, v) for v, p in zip(row, patterns)) for row in rows)
    some, number, sha = "(?s).+", "[1-9][0-9]{0,8}", reader.SHA256
    if not (isinstance(about, dict) and
            about.keys() == {"comment", "claim", "claim_sha256", "revision", "graphs", "evidence"} and
            about["comment"] == COMMENT and each([[about["claim"], about["claim_sha256"], about["revision"]]],
                                                 reader.IRI, sha, some) and
            about["graphs"] and each(about["graphs"], reader.IRI, sha) and
            len({iri for iri, _ in about["graphs"]}) == len(about["graphs"]) and isinstance(about["evidence"], list) and
            each([e for e in about["evidence"] if e is not None], some, number, number, sha)):
        raise ValueError("not what a comment is tied to")
    return about


def gather(rows):
    """The rows of the claims query as {claim: name, text, exceptions, evidence}."""
    claims = {}
    for row in rows:
        def said(name):
            return row[name]["value"] if name in row else None
        if row.get("claim", {}).get("type") != "uri" or not reader.IRI.fullmatch(said("claim")) or \
                not said("name") or not said("text"):
            raise Invalid("the claims query must give ?claim as an IRI, ?name and ?text in every row")
        claim = claims.setdefault(said("claim"), {"name": said("name"), "text": said("text"), "exceptions": {},
                                                  "evidence": {}})
        if (claim["name"], claim["text"]) != (said("name"), said("text")):
            raise Invalid("the claims query gives one claim two names or two texts")
        if "exception" in row:
            found = {"name": said("exceptionName"), "text": said("exceptionText")}
            if row["exception"]["type"] != "uri" or not all(found.values()):
                raise Invalid("an exception needs ?exception as an IRI, ?exceptionName and ?exceptionText")
            if claim["exceptions"].setdefault(said("exception"), found) != found:
                raise Invalid("the claims query gives one exception two names or two texts")
        elif said("exceptionName") or said("exceptionText"):
            raise Invalid("the claims query gives an exception without its IRI")
        if any(name in row for name in ("passage", "source", "first", "last")):
            place = said("source"), said("first"), said("last")
            if not said("passage") or not all(place):
                raise Invalid("evidence needs ?passage, ?source, ?first and ?last")
            if claim["evidence"].setdefault(said("passage"), place) != place:   # or lines would be paired by chance
                raise Invalid("the claims query gives one passage two sources, or two first or last lines")
    for claim in claims.values():
        claim["evidence"] = sorted(set(claim["evidence"].values()))
    return dict(sorted(claims.items(), key=lambda item: (item[1]["name"].casefold(), item[0])))


def counts(decision, words, about, now):
    """Whether a comment approves the claim as it is now: an approval without words, of exactly this."""
    return decision == "approved" and not words and about == now


def since(about, now):
    """What a comment is about, and how that differs from what the reader sees now."""
    said = f"This is about {about['revision']}"
    if about["claim_sha256"] != now["claim_sha256"]:
        return (f"{said}, where this rule was different. It says nothing of the rule as it is now: comment again if "
                "you still disagree.")
    if None in about["evidence"] or None in now["evidence"]:
        who = "You" if None in now["evidence"] else "Whoever wrote the comment"
        said += (f". {who} could not be shown every passage that this rule rests on, so this view cannot tell whether "
                 "the evidence is still the same")
    elif about["evidence"] != now["evidence"]:
        return (f"{said}, when the sources that this rule rests on were different. Read the evidence again: it may not "
                "say what the comment and the answer refer to.")
    if about["graphs"] == now["graphs"]:
        return f"{said}."
    if about["revision"] == now["revision"]:
        return f"{said} as it was before. It has changed since, but the words of this rule are the same."
    return f"{said}. The words of this rule are the same in {now['revision']}."


def differences(old, new, before, after):
    """What changed in one claim between two revisions, as sentences. An empty list: nothing did."""
    if old is None:
        return [f"This rule is new in {after}. It says: “{new['text']}”"]
    if new is None:
        return [f"{after} no longer has this rule. {before} said: “{old['text']}”"]
    out = []
    if old["text"] != new["text"]:
        out.append(f"The rule has other words. {before} said: “{old['text']}” {after} says: “{new['text']}”")
    if old["name"] != new["name"]:
        out.append(f"Its name changed from “{old['name']}” to “{new['name']}”.")
    for iri in sorted(old["exceptions"].keys() | new["exceptions"].keys()):
        was, now = old["exceptions"].get(iri), new["exceptions"].get(iri)
        if was is None:
            out.append(f"There is a new exception, “{now['name']}”: “{now['text']}”")
        elif now is None:
            out.append(f"{after} no longer records the exception “{was['name']}”. {before} said: “{was['text']}”")
        elif was != now:
            named = "" if was["name"] == now["name"] else f", under the name “{was['name']}”"
            out.append(f"The exception “{now['name']}” is different. {before} said{named}: “{was['text']}” "
                       f"{after} says: “{now['text']}”")
    if old["evidence"] != new["evidence"]:
        out.append("It names other passages as its evidence.")
    return out


class Revision:
    """One revision as this caller may read it now."""

    def __init__(self, viewer, policy, views, name, graphs):
        self.viewer, self.policy, self.views, self.name, self.iris = viewer, policy, views, name, graphs
        self.graphs = [[iri, sha] for iri, sha, _ in views["query"].graphs if iri in graphs]
        if len(self.graphs) != len(graphs):
            raise Refused
        self.claims, self.read = gather(self.rows(viewer.view.claims)), {}

    def rows(self, query):
        found = self.viewer.ask(self.policy, self.views, query, self.iris)
        return found["results"]["bindings"] if "results" in found else [{"answer": {"value": str(found["boolean"])}}]

    def passages(self, iri):
        """The evidence of a claim, read once, so that a page and what a comment on it is tied to are the same. None
        stands for a passage that this caller cannot be shown."""
        if iri not in self.read:
            self.read[iri] = [self.passage(*evidence) for evidence in self.claims[iri]["evidence"]]
        return self.read[iri]

    def passage(self, source, first, last):
        try:
            if not self.views["excerpt"]:
                raise Refused
            built = self.viewer.build(self.policy, self.views["excerpt"], "excerpt",
                                      {"source": source, "first": first, "last": last})
            return source, first, last, json.loads(built[1])
        except (Refused, Unusable, Unavailable):
            return None

    def about(self, iri):
        """What a comment on this claim is tied to."""
        about = {"comment": COMMENT, "claim": iri, "claim_sha256": digest(self.claims[iri]), "revision": self.name,
                 "graphs": self.graphs, "evidence": [p and [*p[:3], p[3]["sha256"]] for p in self.passages(iri)]}
        try:
            return tied(about)   # the same check that reads a comment, so none is sent that nobody can read
        except ValueError:
            raise Invalid("the view gives a claim that a comment cannot be tied to") from None


# ---- the pages ---------------------------------------------------------------------------

STYLE = """body{font:1.05rem/1.6 system-ui,sans-serif;max-width:46rem;margin:0 auto;padding:1rem;color:#1c1c1e;
background:#fff}a{color:#0b4f9e}a:focus-visible,input:focus-visible,button:focus-visible,main:focus-visible{outline:3px
solid #0b4f9e;outline-offset:2px}.skip{position:absolute;left:-99rem}.skip:focus{position:static}.note{border:2px solid
#7a4b00;padding:.5rem .8rem}blockquote{margin:.5rem 0;padding-left:1rem;border-left:4px solid #6b6b70}code{
overflow-wrap:anywhere}li{margin:.4rem 0}input,button{font:inherit;padding:.4rem .6rem}nav a{margin-right:1rem}
.kept{white-space:pre-wrap}"""
# A browser can keep a page for its Back button although the page says no-store. So a page empties itself when the
# reader leaves it, and asks for itself again when the browser brings it back.
SCRIPT = ("addEventListener('pagehide',()=>document.body.replaceChildren());"
          "addEventListener('pageshow',e=>{if(e.persisted)location.reload()})")
esc = html.escape


def pinned(content):
    return "'sha256-" + base64.b64encode(hashlib.sha256(content.encode()).digest()).decode() + "'"


POLICY = (f"default-src 'none'; style-src {pinned(STYLE)}; script-src {pinned(SCRIPT)}; form-action 'self'; "
          "base-uri 'none'")


def quote(lines):
    return "<blockquote>" + "<br>".join(esc(line) for line in lines) + "</blockquote>"


def page(view, title, body, links=(), closed=False):
    """A whole page: landmarks, one h1, headings in order, links and a form. It works without its one script."""
    said = "" if closed else f"{'Candidate' if view.candidate else 'Released'} {view.revision[0]}"
    note = ("<p class=\"note\"><strong>Private preview.</strong> "
            f"This is {esc(view.revision[0])}, a candidate. It is not released.</p>" if view.candidate else
            f"<p>Released view of {esc(view.revision[0])}.</p>") if not closed else ""
    nav = "".join(f'<a href="{esc(href)}">{esc(words)}</a>' for href, words in links)
    return ("<!DOCTYPE html>\n<html lang=\"en\"><head><meta charset=\"utf-8\">"
            f"<meta http-equiv=\"Content-Security-Policy\" content=\"{POLICY}\">"
            "<meta name=\"referrer\" content=\"no-referrer\"><meta name=\"viewport\" content=\"width=device-width\">"
            f"<title>{esc(' - '.join(p for p in (title, said) if p))}</title>"
            f"<style>{STYLE}</style><script>{SCRIPT}</script></head><body>"
            "<a class=\"skip\" href=\"#main\">Skip to the content</a>"
            f"<header>{note}{f'<nav aria-label={chr(34)}Views{chr(34)}>{nav}</nav>' if nav else ''}</header>"
            f"<main id=\"main\" tabindex=\"-1\"><h1>{esc(title)}</h1>{body}</main></body></html>\n").encode("utf-8")


def claim_body(claim, passages, level=2):
    """The rule, its exceptions and its evidence, the same for the view and for Plannotator."""
    h = f"h{level}"
    parts = [f"<p>{esc(claim['text'])}</p><{h}>Exceptions</{h}>"]
    if claim["exceptions"]:
        parts.append("<ul>" + "".join(f"<li><strong>{esc(x['name'])}</strong>: {esc(x['text'])}</li>"
                                      for _, x in sorted(claim["exceptions"].items())) + "</ul>")
    else:
        parts.append("<p>This revision records no exception. That does not show that there is none.</p>")
    parts.append(f"<{h}>Evidence</{h}>")
    for p in passages:
        parts.append(f"<p>Source {esc(p[0])}, lines {esc(p[1])} to {esc(p[2])}:</p>{quote(p[3]['text'])}" if p else
                     "<p>A passage that this rule rests on cannot be shown to you.</p>")
    if not passages:
        parts.append("<p>This revision names no passage for this rule.</p>")
    return "".join(parts)


class Viewer(reader.Reader):
    """reader.py's service for one caller and one view, with pages made of several of its answers."""

    def __init__(self, state, view, secret):
        super().__init__(state)
        self.view, self.secret = view, secret

    def views(self, policy):
        """All that an answer can rest on: what the caller may query, quote and send now, and where comments are.
        Without the first there is no page."""
        out = {"query": policy.view(self.secret, self.view.purpose, "query"), "excerpt": None, "suggest": None,
               "intake": policy.intake and policy.folder / policy.intake}
        for interface in ("excerpt", "suggest"):
            with contextlib.suppress(Refused):
                out[interface] = policy.view(self.secret, self.view.purpose, interface)
        return out

    def whole(self, make, hand_over=lambda built: built):
        """Make something of several answers, look at every permission again, and hand it over while nothing can
        change. It is made again when a permission changed meanwhile."""
        while True:
            policy = self.current()
            views = self.views(policy)
            try:
                built = make(policy, views)
            except (Refused, Unusable, Unavailable, Invalid) as exc:
                built = exc
            with reader.handing_over(self.state):
                if self.views(self.current()) == views:
                    if isinstance(built, Refused):
                        raise built
                    return hand_over(built)

    def ask(self, policy, views, query, graphs=()):
        request = {"query": query, "accept": "", **({"default-graph-uri": tuple(graphs)} if graphs else {})}
        media, body, _ = self.build(policy, views["query"], "query", request)
        if "json" not in media:
            raise Invalid("the view file's queries must be SELECT or ASK")
        return json.loads(body)

    def shown(self, policy, views):
        return Revision(self, policy, views, *self.view.revision)

    def answers(self, policy, views):
        found = self.ask(policy, views, ANSWERS)["results"]["bindings"]
        readable, rows = {(iri, sha) for iri, sha, _ in views["query"].graphs}, []
        for row in found:
            row = {k: v["value"] for k, v in row.items()}
            try:
                row["about"] = tied(json.loads(row["about"], object_pairs_hook=once))
            except (ValueError, RecursionError):
                raise Invalid("a graph holds an answer that this tool did not write") from None
            if readable.issuperset(map(tuple, row["about"]["graphs"])):   # an IRI can stand for other content now
                rows.append(row)
        return sorted(rows, key=lambda row: (row["on"], row["comment"], row["reason"]))

    # Each page is made from the policy and views that whole() looks at again.

    def index(self, find=""):
        def make(policy, views):
            revision, wanted = self.shown(policy, views), find.casefold().strip()
            found = {iri: c for iri, c in revision.claims.items() if wanted in " ".join(
                [c["name"], c["text"], *(v for x in c["exceptions"].values() for v in x.values())]).casefold()}
            total = len(revision.claims)
            items = "".join(
                f"<li><a href=\"claim?{esc(urllib.parse.urlencode({'id': iri}))}\">{esc(c['name'])}</a>: "
                f"{esc(c['text'])} "
                f"({len(c['exceptions']) or 'no'} exception{'' if len(c['exceptions']) == 1 else 's'})</li>"
                for iri, c in found.items())
            said = f"{len(found)} of {total} rules hold “{esc(find)}”." if wanted else f"{total} rules."
            return page(self.view, self.view.title,
                        "<form method=\"get\" action=\"./\"><label for=\"find\">Find a rule or an exception</label> "
                        f"<input id=\"find\" name=\"find\" type=\"search\" value=\"{esc(find)}\"> <button>Find</button>"
                        "</form>"
                        f"<h2>Rules</h2><p>{said}</p>{f'<ul>{items}</ul>' if items else ''}", self.links())
        return make

    def claim(self, iri):
        def make(policy, views):
            revision = self.shown(policy, views)
            if iri not in revision.claims:
                raise Refused
            claim, about = revision.claims[iri], revision.about(iri)
            answers = [self.answer_body(row, about) for row in self.answers(policy, views) if row["claim"] == iri]
            graphs = "".join(f"<li><code>{esc(g)}</code>, SHA-256 <code>{sha}</code></li>"
                             for g, sha in about["graphs"])
            return page(self.view, claim["name"], claim_body(claim, revision.passages(iri)) +
                        "<h2>Comments and answers</h2>" +
                        ("".join(answers) or "<p>No answered comment that you may read is about this rule.</p>") +
                        "<h2>What you are reading</h2>"
                        f"<p>{esc(revision.name)} of <code>{esc(iri)}</code>. Digest of this rule: "
                        f"<code>{about['claim_sha256']}</code></p><ul>{graphs}</ul>"
                        "<p>To comment on this rule or to agree with it, run <code>claim_view.py challenge</code> with "
                        "the identifier above.</p>", self.links())
        return make

    @staticmethod
    def answer_body(row, about):
        when = esc(since(row["about"], about))
        confirmed = (f"{esc(row['by'])} confirmed this reading ({esc(row['confirmed'])})." if "confirmed" in row else
                     f"{esc(row['by'])} has not confirmed this reading.")
        change = f"<p>What follows: {esc(row['change'])}</p>" if "change" in row else ""
        return (f"<h3>{esc(DECISIONS.get(row['decision'], row['decision']))}: comment by {esc(row['by'])}</h3>"
                f"<p>{when}</p>"
                f"<p>{esc(row['by'])} said, as Plannotator passed it on:</p>"
                f"<blockquote class=\"kept\">{esc(row['words'])}</blockquote>"
                f"<p>The steward understood: {esc(row['reading'])} {confirmed}</p>"
                f"<p>{esc(row['steward'])} answered on {esc(row['on'])}, as {esc(row['authority'])}: "
                f"{esc(row['reason'])}</p>{change}")

    def changes(self):
        def make(policy, views):
            if not self.view.before:
                raise Refused
            new, old = self.shown(policy, views), Revision(self, policy, views, *self.view.before)
            same, parts = 0, []
            for iri in sorted(new.claims.keys() | old.claims.keys()):
                found = differences(old.claims.get(iri), new.claims.get(iri), old.name, new.name)
                same += not found
                if found:
                    name = (new.claims.get(iri) or old.claims[iri])["name"]
                    parts.append(f"<h3>{esc(name)}</h3><ul>{''.join(f'<li>{esc(s)}</li>' for s in found)}</ul>")
            asked = "".join(f"<h3>{esc(words)}</h3>{self.asked(old, new, query)}"
                            for words, query in self.view.questions)
            return page(self.view, f"What changed from {old.name} to {new.name}",
                        f"<h2>Rules</h2><p>{len(parts)} changed, {same} the same. This compares words. Whether other "
                        f"words mean something else is for a person to say.</p>{''.join(parts)}"
                        f"<h2>Questions asked of both</h2>{asked or '<p>The view names no question.</p>'}",
                        self.links())
        return make

    @staticmethod
    def asked(old, new, query):
        got = []
        for revision in (old, new):
            try:
                got.append(sorted(sorted((name, *(v.get(k, "") for k in ("value", "type", "datatype", "xml:lang")))
                                         for name, v in row.items()) for row in revision.rows(query)))
            except (Unusable, Unavailable, Invalid):
                return "<p>This could not be tested.</p>"
        if any(cell[2] == "bnode" for rows in got for row in rows for cell in row):   # their names mean nothing
            return "<p>This could not be tested, because the answer holds nodes without a name.</p>"

        def said(rows, whole=False):
            cells = [[f"?{name} = “{value}” ({' '.join(filter(None, more))})" if whole else value
                      for name, value, *more in row] for row in rows]
            return "; ".join(", ".join(row) or "a row without a value" for row in cells) or "nothing found"
        if got[0] == got[1]:
            return f"<p>The answer is the same: {esc(said(got[1]))}.</p>"
        whole = said(got[0]) == said(got[1])   # they differ in what a short answer leaves out
        return (f"<p>The answer changed. {esc(old.name)}: {esc(said(got[0], whole))}. "
                f"{esc(new.name)}: {esc(said(got[1], whole))}.</p>")

    def links(self):
        changes = [("changes", "What changed since the revision before")] if self.view.before else []
        return [("./", "All rules"), *changes]


# ---- the transport -----------------------------------------------------------------------

CLOSED = "<p>There is nothing here that you may read. The page may not exist, or it may be closed to you.</p>"


class Handler(reader.Handler):
    server_version = "claims"

    def respond(self):
        self.close_connection = True
        viewer, url = self.server.reader, urllib.parse.urlsplit(self.path)
        try:
            try:
                _, key, name = url.path.split("/") if url.path.count("/") == 2 else ("", "", "")
                if self.command != "GET" or not secrets.compare_digest(key.encode(), self.server.key.encode()):
                    raise Refused
                given = dict(urllib.parse.parse_qsl(url.query))
                if name == "":
                    make = viewer.index(given.get("find", ""))
                elif name == "claim":
                    make = viewer.claim(given.get("id", ""))
                elif name == "changes":
                    make = viewer.changes()
                else:
                    raise Refused
                viewer.whole(make, self.show)
            except Refused:
                self.reply(403, "text/html; charset=utf-8", page(viewer.view, "Nothing to show", CLOSED, closed=True))
        except OSError:   # the browser went away
            pass

    def show(self, built):
        if isinstance(built, Exception):
            self.reply(503, "text/html; charset=utf-8", page(self.server.reader.view, "Not available", "<p>This page "
                       "cannot be made now. Ask whoever runs the view.</p>", closed=True))
        else:
            self.reply(200, "text/html; charset=utf-8", built)

    do_GET = do_POST = respond


class Server(reader.Server):
    def __init__(self, viewer, port):
        super().__init__(viewer, port)
        self.RequestHandlerClass, self.key = Handler, secrets.token_urlsafe(32)


# ---- Plannotator -------------------------------------------------------------------------

def surroundings(folder):
    """The environment for one run of Plannotator that keeps and sends nothing of its own accord."""
    env = {k: v for k, v in os.environ.items()
           if not k.startswith("PLANNOTATOR_") or k in ("PLANNOTATOR_BROWSER", "PLANNOTATOR_PORT")}
    return env | {"PLANNOTATOR_DATA_DIR": str(folder / "data"), "PLANNOTATOR_SHARE": "disabled",
                  "PLANNOTATOR_UPDATE_CHECK": "0", "PLANNOTATOR_AUTO_UPDATE": "0", "NO_ANON_PING": "1",
                  "PLANNOTATOR_ANNOTATE_HISTORY": "0", "PLANNOTATOR_FEEDBACK_HISTORY": "0", "PLANNOTATOR_JINA": "0"}


def understood(result):
    """What the reader said, from the file that Plannotator wrote: (decision, words)."""
    found = json.loads(result, object_pairs_hook=once)
    decision, words = (found.get("decision"), found.get("feedback", "")) if isinstance(found, dict) else (None, "")
    if decision not in ("approved", "annotated", "dismissed") or not isinstance(words, str) or \
            decision == "annotated" and not words.strip():
        raise Invalid("Plannotator gave an answer that this tool does not know")
    if not words.strip():
        return decision, ""
    return "approved with words" if decision == "approved" else decision, words


def give_back(words, why=""):
    """Say that nothing was sent, and let the reader keep what they wrote."""
    print(f"NOTHING SENT{why}." + (f" You wrote:\n{words}" if words else ""))


def words_in(result):
    """The reader's words in an answer that is not used, as far as they can be read."""
    with contextlib.suppress(OSError, ValueError, AttributeError, RecursionError):
        words = json.loads(result.read_bytes()).get("feedback")
        return words if isinstance(words, str) and words.strip() else ""
    return ""


def annotate(program, folder, open_page):
    """Run Plannotator on one page. open_page(start) calls start(title, content) when the page may leave."""
    if os.name == "nt" and program.lower().endswith((".bat", ".cmd")):
        raise Invalid("Plannotator must be the program itself: Windows would read a rule's name as part of a batch file's command")
    env, shown, result = surroundings(folder), folder / "claim.html", folder / "answer.json"
    said = subprocess.run([program, "--version"], capture_output=True, encoding="utf-8", errors="replace", env=env, timeout=30).stdout
    version = said.split()[-1] if said.split() else "none"
    if version not in TESTED:
        raise Invalid(f"this Plannotator says version {version[:40]!r}; tested: {', '.join(TESTED)}")

    def start(title, content):
        shown.write_bytes(content)
        return content, subprocess.Popen([program, "annotate", str(shown), "--gate", "--json", "--title", title,
                                          "--result-file", str(result)], stdout=subprocess.DEVNULL, env=env)
    content, process = open_page(start)
    try:
        if process.wait() != 0:
            raise ValueError
        if shown.read_bytes() != content:
            raise Invalid("the page changed while Plannotator showed it, so its answer is not used")
        return understood(result.read_bytes())
    except (OSError, ValueError, RecursionError):
        if words := words_in(result):
            give_back(words)
        raise
    finally:
        process.kill()   # nothing when it has ended
        process.wait()


def challenge(viewer, iri, program):
    def make(policy, views):
        if not views["suggest"]:   # before the reader writes anything
            raise Refused
        revision = viewer.shown(policy, views)
        if iri not in revision.claims:
            raise Refused
        claim = revision.claims[iri]
        title = f"{claim['name']} ({'candidate ' if viewer.view.candidate else ''}{revision.name})"
        return (revision.about(iri), views["suggest"].who), title, (
            f"<!DOCTYPE html>\n<html lang=\"en\"><head><meta charset=\"utf-8\"><title>{esc(title)}</title></head><body>"
            f"<main><h1>{esc(title)}</h1>{claim_body(claim, revision.passages(iri))}</main></body></html>\n").encode()
    read = []

    def open_page(start):
        def hand_over(made):   # Plannotator starts while no withdrawal can come between
            if isinstance(made, Exception):
                raise made
            read.append(made[0])
            return start(*made[1:])
        return viewer.whole(make, hand_over)

    try:
        with tempfile.TemporaryDirectory(prefix="claim-") as folder:
            decision, words = annotate(program, Path(folder), open_page)
    except (OSError, subprocess.SubprocessError, ValueError, RecursionError) as exc:
        if isinstance(exc, Invalid):
            raise
        raise Invalid("Plannotator did not run to its end or gave no answer that can be read") from None
    if decision == "dismissed":
        print("NOTHING SENT: closed without an answer")
        return 1
    about, _ = read[0]
    note = {"about": json.dumps({**about, "decision": decision}, ensure_ascii=False), "change": words or AGREED,
            "reason": WORDS if words else NO_WORDS}

    def send(made):   # only for the same reader, who may still read all that they saw, while it still says the same
        if isinstance(made, Exception):
            raise made
        if made[0] != read[0]:
            return None
        policy = viewer.current()
        return viewer.suggest(policy, policy.view(viewer.secret, viewer.view.purpose, "suggest"), viewer.view.purpose,
                              {"body": json.dumps(note)})
    try:
        sent = viewer.whole(make, send)
    except (Refused, Unusable, Unavailable, Invalid):
        give_back(words)
        raise
    if sent is None:
        give_back(words, ": what you read, or your name in the access file, has changed. Read the rule again")
        return 1
    print(f"SENT {json.loads(sent[1])['received']}: {decision}, about {about['revision']}")
    return 0


# ---- the steward -------------------------------------------------------------------------

def read_comment(path):
    """A comment from the intake folder: (suggestion, what it is about, decision, words), or None for another one."""
    try:
        raw = json.loads(Path(path).read_bytes(), object_pairs_hook=once)
        about = json.loads(raw["about"], object_pairs_hook=once)
        decision = about.pop("decision")
        if raw.keys() != {"suggestion", "id", "from", "purpose", "received_at", "about", "change", "reason"} or \
                not all(isinstance(value, str) and value.strip() for value in raw.values()) or \
                raw["suggestion"] != reader.SUGGESTION or decision not in SENT or not tied(about) or \
                not re.fullmatch("[0-9a-f]{32}", raw["id"]) or not reader.NAME.fullmatch(raw["purpose"]) or \
                not datetime.fromisoformat(raw["received_at"]).tzinfo:
            return None
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError):
        return None
    without = (decision, raw["change"], raw["reason"]) == ("approved", AGREED, NO_WORDS)
    return raw, about, decision, "" if without else raw["change"]


def respond(answer, comment, out):
    found = read_comment(comment)
    if not found:
        raise Invalid("the comment file is not a comment that challenge sent")
    raw, about, _, words = found
    if not words:
        raise Invalid("the comment is an approval without words, so there is nothing to answer")
    try:
        said = tomllib.loads(Path(answer).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError, RecursionError):
        raise Invalid("the answer file cannot be read, or is not TOML") from None
    needed = ("answer", "comment", "steward", "authority", "reading", "decision", "reason", "on")
    table(said, "the answer file", needed, ("reading_confirmed", "change"))
    if said["answer"] != ANSWER or said["comment"] != raw["id"]:
        raise Invalid(f"answer must be {ANSWER!r}, and comment the id of this comment")
    if type(said["on"]) is not date:
        raise Invalid("on must be a date, such as 2027-01-31")
    written = {name: text(value, name) for name, value in said.items() if name != "on"}
    if written["decision"] not in DECISIONS:
        raise Invalid(f"decision must be among {', '.join(DECISIONS)}")
    if said["decision"] == "accepted" and "change" not in said:
        raise Invalid("an accepted comment needs change: the change request that follows from it")
    graph, this = Graph(), URIRef(ASKED + raw["id"])
    reply = URIRef(f"urn:ontology-answer:{raw['id']}")
    graph.bind("oa", OA)
    graph.bind("rv", RV)
    for p, o in ((RDF.type, OA.Annotation), (RV.claim, URIRef(about["claim"])), (OA.hasTarget, URIRef(about["claim"])),
                 (OA.bodyValue, Literal(raw["change"])), (DCTERMS.creator, Literal(raw["from"])),
                 (RV.about, Literal(json.dumps(about, ensure_ascii=False, sort_keys=True)))):
        graph.add((this, p, o))
    for p, o in ((RDF.type, OA.Annotation), (OA.hasTarget, this), (OA.motivatedBy, OA.replying),
                 (DCTERMS.created, Literal(said["on"].isoformat(), datatype=XSD.date))):
        graph.add((reply, p, o))
    for name, p in (("reason", OA.bodyValue), ("steward", DCTERMS.creator), ("authority", RV.authority),
                    ("decision", RV.decision), ("reading", RV.reading), ("reading_confirmed", RV.readingConfirmed),
                    ("change", RV.change)):
        if name in written:
            graph.add((reply, p, Literal(written[name])))
    data = graph.serialize(format="turtle", encoding="utf-8")
    reader.write_new(out, data)
    print(f"[[graph]]\niri = \"{reply}\"\nfile = {json.dumps(Path(out).name)}\n"
          f"sha256 = \"{hashlib.sha256(data).hexdigest()}\"\n"
          f"derived_from = {json.dumps([iri for iri, _ in about['graphs']])}\n"
          "# Take this table out when one of those graphs gets other content: reader.py knows them by IRI alone.")
    return 0


def standing(viewer):
    def make(policy, views):
        revision = viewer.shown(policy, views)
        now = {iri: revision.about(iri) for iri in revision.claims}
        answered = [(row["comment"], row["by"], row["words"], row["about"]) for row in viewer.answers(policy, views)]
        readable = {(iri, sha) for iri, sha, _ in views["query"].graphs}
        if not views["intake"]:
            raise Invalid("the access file has no intake folder")
        found, others = {iri: {"approved_by": [], "waiting": [], "earlier": []} for iri in now}, {}
        for path in sorted(views["intake"].glob("*.json")):
            comment = read_comment(path)
            if not comment or not readable.issuperset(map(tuple, comment[1]["graphs"])):
                continue
            raw, about, decision, words = comment
            iri = about["claim"]
            entries = found[iri] if iri in found else others.setdefault(iri, {"waiting": [], "earlier": []})
            entry = {"id": raw["id"], "from": raw["from"], "revision": about["revision"], "decision": decision}
            if counts(decision, words, about, now.get(iri)):
                entries["approved_by"].append(entry)
            elif not words or (ASKED + raw["id"], raw["from"], words, about) in answered:
                entries["earlier"].append(entry)
            else:   # words that nobody answered wait, whatever the revision
                entries["waiting"].append(entry)
        return {"revision": revision.name, "graphs": revision.graphs, "claims": found, "claims_not_here": others,
                "note": "An approval is one person's agreement with one claim of this exact revision. It releases "
                        "nothing. earlier: approvals of something else, and answered comments. This says nothing of "
                        "comments on graphs that this caller may not read, and passes over a file in the intake "
                        "folder that is not a whole comment."}

    def hand_over(made):
        if isinstance(made, Exception):
            raise made
        print(json.dumps(made, ensure_ascii=False, indent=1), flush=True)
        waits = any(c["waiting"] for c in (*made["claims"].values(), *made["claims_not_here"].values()))
        return 0 if made["claims"] and all(c["approved_by"] for c in made["claims"].values()) and not waits else 1
    return viewer.whole(make, hand_over)


# ---- the command line --------------------------------------------------------------------

def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("serve", "challenge", "standing"):
        command = commands.add_parser(name)
        command.add_argument("view")
        command.add_argument("--state", required=True)
        command.add_argument("--secret", required=True)
        if name == "serve":
            command.add_argument("--port", type=int, default=13041)
        if name == "challenge":
            command.add_argument("--claim", required=True)
            command.add_argument("--plannotator", default="plannotator")
    command = commands.add_parser("respond")
    command.add_argument("answer")
    command.add_argument("--comment", required=True)
    command.add_argument("--out", required=True)
    args = parser.parse_args(argv)
    logging.getLogger("rdflib").setLevel(logging.CRITICAL)   # its messages can hold values
    try:
        if args.command == "respond":
            return respond(args.answer, args.comment, args.out)
        viewer = Viewer(args.state, View(args.view), Path(args.secret).read_text(encoding="utf-8").strip())
        if args.command == "challenge":
            return challenge(viewer, args.claim, args.plannotator)
        if args.command == "standing":
            return standing(viewer)
        first = viewer.whole(viewer.index())   # a view file that cannot work says so here, not in the browser
        if isinstance(first, Exception):
            raise first
        with Server(viewer, args.port) as server:
            print(f"OPEN http://127.0.0.1:{server.server_address[1]}/{server.key}/", flush=True)
            server.serve_forever()
    except KeyboardInterrupt:
        return 0
    except Refused:
        print("ERROR refused: this caller may not do this here, or there is no such claim", file=sys.stderr)
    except (Unusable, Unavailable):
        print("ERROR a query of the view cannot be answered, or a file is not the one that the access file names",
              file=sys.stderr)
    except Invalid as exc:
        print(f"ERROR {exc}", file=sys.stderr)
    except (OSError, OverflowError, UnicodeDecodeError) as exc:
        print(f"ERROR {getattr(exc, 'strerror', None) or 'the system refused'}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):   # the same bytes on every computer
        stream.reconfigure(encoding="utf-8", errors=stream.errors)
    sys.exit(main())
