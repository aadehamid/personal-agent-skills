#!/usr/bin/env python3
"""Stage a release candidate of the ontology skills, or of one optional profile, and check a copy of it.

A profile is declared in distribution/<profile>.toml and read from the commit that is staged, never from the
working tree. The files come from Git objects at exact commits. Nothing here downloads or installs anything.

  lock PROFILE --commit SHA --private-terms FILE --out candidate.json [--mode NAME] [--upstream NAME=CLONE]
      Select the files, run every check below and write the lock: each file with its digest, each source with its
      commit and licence, each package, tool and capability. It prints the lock's digest. A person reads the lock.
  stage --lock candidate.json --reviewed DIGEST --private-terms FILE [--out FOLDER] [--zip FILE] [--upstream ...]
      Build it all again and go on only when the result is the reviewed lock. The folder and the unpacked ZIP hold
      the same bytes.
  check TARGET --reviewed DIGEST [--installed SKILLS]
      TARGET is a folder or a ZIP. Compare every file with the lock, and the lock with the reviewed digest. With
      --installed, compare the skill folders in SKILLS too; other folders there are not looked at.
  compare A B
      Name what differs between two candidates (a folder, a ZIP or a lock): version, commits, licences, skills,
      packages, tools, capabilities and files.
  tools TARGET [--python PYTHON] [--wheels FOLDER]
      Before you install: name each program and package that is missing or has another version, and what that
      blocks. The packages are looked for in the environment of --python, or else of VIRTUAL_ENV; without either,
      none counts as installed. With --wheels, also say whether that folder alone could provide the pinned ones.

`lock` and `stage` refuse a candidate for:
  rights     a source or package without a licence that this script knows by its SPDX name, a licence file that
             changed, or bytes in the candidate that the licence does not let us pass on. The owner's
             own work without a licence may go to own-hosts only.
  drift      a commit, a skill folder's digest, a licence text or a command's package version that is not as declared
  private    a file type that is not allowed, a key, token, password, address or home folder in a file, or a term
             from the private list (named by its number, never printed). Names of files count too. A finding a person
             looked at is `accepted` in the declaration, for that text in that file; for the name of a file, the text
             is that name.
  undeclared an import, a program, a package in a command, a fetch or a skill that the declaration does not name
  references a link, or a path to a script, template or reference, that the candidate does not hold

Limits. A project's facts in ordinary words look like any other text: list the names in the private terms, and read
the files that `compare` calls new. Programs are found in Python where a call of subprocess, shutil.which or os.system
spells the name out, there or in a variable of the same file; in shell scripts; and in documents in shell blocks and
in `code` with an option. A program that is named in a sentence is not seen. A fetch is found by the usual commands,
also in documents, by the import of a client library that this script knows, and by an address that is spelled out in
a call that reads. A library that is handed an address at run time, such as Graph().parse(source), is not seen.
Compressed text inside an image is not read. In a skill's README.md and SOURCES.md, which people read in the
repository, the checks for undeclared things and references look at links and packages only; the checks for private
things look at everything. A path to a script counts as held when the same paragraph names the skill that holds it,
whatever the paragraph says. Of a file's mode only the executable bit counts, as in Git: the other bits come from the
settings of whoever unpacks it.

Exit codes: 0 done or the same; 1 refused or different; 2 wrong arguments; 3 a required tool or package is missing.
Staging is not certification: installing on clean computers, upgrade and rollback are separate checks.
"""

import argparse
import ast
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory
import tomllib
import unicodedata
from urllib.parse import unquote
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import stage_ontology_skills as staging  # noqa: E402

DECLARATION, CANDIDATE = "ontology-distribution/1", "ontology-candidate/1"
LOCK = "candidate.json"
SELF = "personal-agent-skills"
SHA256 = re.compile(r"[a-f0-9]{64}")
COMMIT = re.compile(r"[a-f0-9]{40}")
NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")

# Licences that let us pass the work on inside a candidate, with their notice.
MAY_BUNDLE = {"MIT", "ISC", "0BSD", "BSD-2-Clause", "BSD-3-Clause", "Apache-2.0"}
# Other licences by their SPDX names. Work under these may be used; whether to pass it on is a question for a person.
LICENCES = MAY_BUNDLE | {
    "AGPL-3.0-only", "AGPL-3.0-or-later", "BSL-1.0", "CC-BY-4.0", "CC-BY-SA-4.0", "CC0-1.0", "EPL-2.0", "GPL-2.0-only",
    "GPL-2.0-or-later", "GPL-3.0-only", "GPL-3.0-or-later", "LGPL-2.1-only", "LGPL-2.1-or-later", "LGPL-3.0-only",
    "LGPL-3.0-or-later", "MIT-0", "MPL-2.0", "PSF-2.0", "Python-2.0", "Unlicense", "W3C-20150513", "Zlib"}

SUFFIXES = {".md", ".py", ".toml", ".cfg", ".tla", ".ttl", ".nt", ".json", ".yaml", ".csv", ".tsv", ".rq", ".cypher",
            ".sh", ".html", ".txt", ".png", ".eraser", ".excalidraw", ".ts", ".mjs", ".java", ".lean", ".mmd", ".dot",
            ".out", ".exit"}
NAMELESS = {"LICENSE", "NOTICE", "statechart", "lean-toolchain"}
PRIVATE_NAME = re.compile(r"(?i)(^|[/._-])"
                          r"(calibration|transcripts?|conversations?|sessions?|memory|credentials?|secrets?)"
                          r"(?:(?=[._-])(?!.*\.(?:py|sh|ts)$)[^/]*$|(?:[._-][^/]*)?/)"
                          r"|\.local\.|(^|/)\.|(^|/)id_(rsa|ed25519|ecdsa)")
PRIVATE_TEXT = (
    ("a home folder", re.compile(r"(?:/Users/|/home/|[A-Za-z]:\\+Users\\+)(?!Shared\b)[A-Za-z0-9][\w.-]*")),
    ("an email address", re.compile(r"(?<![\w.+-])(?!git@)[\w.+-]+@(?!(?:[\w-]+\.)*example(?:\.\w+)?\b)"
                                    r"(?:[A-Za-z0-9-]+\.)+(?!(?:invalid|test|local)\b)[A-Za-z]{2,}\b")),
    ("a private key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY")),
    ("a token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_\w{20,}|glpat-[\w-]{20,}|sk-[\w-]{20,}"
                           r"|(?:AKIA|ASIA)[0-9A-Z]{16}|xox[abeprs]-[\w-]{10,}|AIza[\w-]{30,}|dapi[a-f0-9]{32}"
                           r"|hf_[A-Za-z0-9]{30,}|npm_[A-Za-z0-9]{30,}|pypi-[\w-]{40,}"
                           r"|eyJ[\w-]{10,}\.eyJ[\w-]{10,}\.[\w-]+)")),
    ("a password in an address", re.compile(r"://[^\s/:@\"'<>${}]+:[^\s/:@\"'<>${}]+@")),
    ("a password", re.compile(r"(?i)\b(?:\w+_)?(?:password|passwd|secret|api_?key|access_?key|auth_?token)[\"']?\s*[:=]"
                              r"\s*[\"'][^\"'\s$<{}]{6,}[\"']")),
)
# In a file of settings a value needs no quotes.
SETTING = re.compile(r"(?im)^\s*(?:-\s+)?(?:export\s+)?[\w.-]*"
                     r"(?:password|passwd|secret|api[_-]?key|access[_-]?key|auth[_-]?token)"
                     r"\s*[:=]\s*(?![\"'$<{\[|>])[^\s#$<{}()]{6,}\s*(?:#.*)?$")
SETTINGS = {".yaml", ".toml", ".cfg", ".sh", ".txt", ".json"}
CODE = {".py", ".ts", ".mjs", ".sh", ".java"}
# Where a paragraph, a list item or a table row ends.
BLOCK = re.compile(r"\n(?=\s*(?:\n|[-*|] |\||\d+\. ))")
# Words of the shell itself, which start no program.
KEYWORDS = {"break", "command", "continue", "do", "done", "elif", "else", "esac", "eval", "exec", "exit", "false", "fi",
            "if", "in", "local", "read", "return", "shift", "source", "then", "trap", "true", "unset", "until", "wait",
            "while", "!", "{", "("}
FETCH = re.compile(r"\bcurl\s|\bwget\s|\burlopen\(|\burlretrieve\(|\bHTTPS?Connection\(|\bbuild_opener\("
                   r"|\brequests\.(?:get|post|put|request|Session)\("
                   r"|(?<![\w.])fetch\(|[\"']mise[\"']|\bmise install\b|\bnpx\s|\b(?:npm|pip|brew|cargo) install\b"
                   r"|\buv tool install\b|\bgit clone\b|/releases/download/")
PATH = re.compile(r"(?<![\w./-])((?:\.\./)*(?:[a-z][a-z0-9-]*/)?(?:scripts|templates|references|formal|assets|evals)/"
                  r"[\w./-]*\w\.[a-z0-9]+)\b")
CLIENTS = {"aiohttp", "databricks", "ftplib", "http.client", "httpx", "neo4j", "paramiko", "requests", "smtplib",
           "socket", "SPARQLWrapper", "urllib.request", "urllib3", "websockets"}
READS = {"get", "load", "open", "parse", "post", "query", "read", "read_csv", "read_json", "read_parquet", "update"}
# What a shell has by itself, or any Unix computer does.
SHELL = {"awk", "basename", "cat", "cd", "chmod", "cp", "cut", "date", "diff", "dirname", "echo", "env", "export",
         "find", "grep", "head", "kill", "ln", "ls", "mkdir", "mktemp", "mv", "printf", "pwd", "readlink", "rm", "sed",
         "set", "shasum", "sleep", "sort", "tail", "tee", "test", "touch", "tr", "uname", "uniq", "unzip", "wc",
         "xargs"}
PACKAGE = r"[\"']?([A-Za-z0-9][\w.-]*)(?:\[[\w,]+\])?(?:([=<>~!]=?)([\w.*]+))?"
WITH = re.compile(r"(?:--with[ =]|\buvx )" + PACKAGE)
# Options of an install command whose next word is a file, a folder or an address.
WITH_VALUE = {"-c", "--constraint", "-e", "--editable", "--extra-index-url", "-f", "--find-links", "-i", "--index-url",
              "-p", "--prefix", "--python", "-r", "--requirement", "--requirements", "-t", "--target"}
INSTALL = re.compile(r"\b(?:pip3? install|uv add) ([^\n`|&;]+)")
PIN = re.compile(r"([A-Za-z0-9][\w.-]*)==([\w.!+]+)(?:\s*;\s*([^\\#]+?))?\s*\\?")
# What a rules-only language profile may not bring in: trained pipelines, models and remote services.
MODEL = re.compile(r"[a-z]{2,3}-(?:core|dep|ent|sent|lookups)-[\w-]+"
                   r"|spacy-(?:transformers|llm|models|lookups-data)|gliner|torch|transformers|tokenizers"
                   r"|sentence-transformers|openai|anthropic|cohere|onnxruntime")
TOKENIZER = {"ja": "sudachipy", "ko": "natto-py", "ru": "pymorphy3", "th": "pythainlp", "uk": "pymorphy3",
             "vi": "pyvi", "zh": "spacy-pkuseg"}
# How to ask each program for its version. A declaration may name only these, so it cannot run anything else.
PROBE = {"bash": ["--version"], "bun": ["--version"], "deno": ["--version"], "git": ["--version"], "icacls": None,
         "java": ["-version"], "lean": ["--version"],
         "mise": ["--version"], "node": ["--version"], "plannotator": ["--version"], "python3": ["--version"],
         "relate": ["--version"], "uv": ["--version"]}


class Refused(ValueError):
    """The candidate, or something that was given with it, is refused. Each argument is one reason."""


def digest(data):
    return hashlib.sha256(data).hexdigest()


def norm(package):
    return re.sub(r"[-_.]+", "-", package).lower()


def rights(licence, own, others, bundled):
    """Why this work may not be in the candidate, or "" when it may."""
    if licence == "none" and own:
        return "it has no licence, so it may go to the owner's own hosts only" if others else ""
    if not set(re.split(r" (?:AND|OR) ", licence)) <= LICENCES:
        return "it has no known licence"
    if bundled and licence not in MAY_BUNDLE:
        return f"{licence} is not on the list of licences that let us pass the work on; set bundle = false"
    return ""


def differences(locked, found):
    """What differs between two {path: (mode, digest)} lists, one line per path."""
    lines = []
    for path in sorted(locked.keys() | found.keys()):
        if path not in found:
            lines.append(f"missing: {path}")
        elif path not in locked:
            lines.append(f"not in the lock: {path}")
        elif locked[path][1] != found[path][1]:
            lines.append(f"changed: {path}")
        elif locked[path][0] != found[path][0]:
            lines.append(f"executable bit changed: {path}")
    return lines


def blocked(needs):
    """Whether a profile is blocked, from (required, present) for each of its needs."""
    return any(required and not present for required, present in needs)


# The declaration

def fields(table, where, required, optional=()):
    if not isinstance(table, dict):
        raise Refused(f"{where} must be a table")
    wrong = sorted(set(table) - set(required) - set(optional))
    missing = sorted(set(required) - set(table))
    if wrong or missing:
        raise Refused(f"{where}: missing {', '.join(missing) or 'nothing'}; not known {', '.join(wrong) or 'nothing'}")
    return table


def declaration(raw, profile):
    try:
        data = tomllib.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, tomllib.TOMLDecodeError) as error:
        raise Refused(f"distribution/{profile}.toml cannot be read: {error}") from None
    lists = ("source", "mode", "optional_package", "tool", "companion", "accepted", "fetch", "capability")
    fields(data, "the declaration", ("format", "profile", "version", "audience", "source"),
           (*lists, "requirements", "licences", "imports", "carry", "languages", "rules_only"))
    if data["format"] != DECLARATION or data["profile"] != profile:
        raise Refused(f"expected format {DECLARATION} and profile {profile}")
    if data["audience"] not in ("own-hosts", "others"):
        raise Refused("audience must be own-hosts or others")
    for key in lists:
        if not isinstance(data.setdefault(key, []), list):
            raise Refused(f"{key} must be a list of tables")
    for key in ("licences", "imports", "carry"):
        if not isinstance(data.setdefault(key, {}), dict):
            raise Refused(f"{key} must be a table")
    for s in data["source"]:
        fields(s, "a source", ("name", "repository", "licence", "holder"),
               ("commit", "licence_file", "licence_sha256", "bundle", "skill", "how"))
        s.setdefault("bundle", True)
        for k in s.setdefault("skill", []):
            fields(k, "a skill", ("name", "path"), ("sha256", "omit"))
            if "omit" in k and s["name"] != SELF:
                raise Refused(f"{k['name']}: a skill from upstream is taken whole, so it cannot omit anything")
            if not NAME.fullmatch(k["name"]):
                raise Refused(f"not a skill name: {k['name']}")
    for t, need, more in (("mode", ("name", "skills", "invoke"), ("left_out",)),
                          ("optional_package", ("name", "version", "licence", "needed_for"), ("imports", "modes")),
                          ("tool", ("name", "required", "needed_for"),
                           ("at_least", "exactly", "env", "sha256", "modes")),
                          ("companion", ("name", "needed_for"), ("paths", "programs", "modes")),
                          ("accepted", ("path", "text", "reason"), ("modes",)), ("fetch", ("path", "what"), ("modes",)),
                          ("capability", ("name", "tested", "limits"), ("modes",))):
        for row in data[t]:
            fields(row, f"a [[{t}]]", need, more)
            if not set(row.get("modes", [])) <= {m["name"] for m in data["mode"]}:
                raise Refused(f"a [[{t}]] names a mode that is not there: {', '.join(row['modes'])}")
    for t in data["tool"]:
        if ("env" in t) != ("sha256" in t) or ("env" not in t and t["name"] not in PROBE):
            raise Refused(f"tool {t['name']}: give env and sha256 for a file, or one of {', '.join(PROBE)}")
        if "env" not in t and PROBE[t["name"]] is None and {"at_least", "exactly"} & set(t):
            raise Refused(f"tool {t['name']}: it does not say its version, so none can be asked for")
    names = [s["name"] for s in data["source"]]
    if len(set(names)) != len(names):
        raise Refused("two sources have the same name")
    return data


def of_modes(data, modes):
    """The declaration with only the rows that hold for the chosen modes. A row without modes always holds."""
    return {key: [row for row in value if "modes" not in row or set(row["modes"]) & set(modes)]
            if isinstance(value, list) and all(isinstance(row, dict) for row in value) else value
            for key, value in data.items()}


def requirements(raw):
    """{package: [{version, only_if, hashes}, ...]} of a hashed requirements file. Any other way to name a package is
    refused."""
    pins, current = {}, None
    for line in raw.decode("utf-8").splitlines():
        text = line.strip()
        if not text or text.startswith("#"):
            continue
        if text.startswith("--hash=sha256:"):
            value = text[14:].rstrip("\\ ")
            if current and SHA256.fullmatch(value):
                pins[norm(current)][-1]["hashes"].append(value)
            continue
        match = PIN.fullmatch(text)
        if not match:
            raise Refused(f"requirements: expected name==version, found {text[:60]!r}")
        current = match[1]
        pins.setdefault(norm(match[1]), []).append(
            {"version": match[2], **({"only_if": match[3].strip()} if match[3] else {}), "hashes": []})
    for name in pins:
        if not all(pin["hashes"] for pin in pins[name]):
            raise Refused(f"requirements: {name} has no sha256")
    return pins


# The selection

def folder_digest(files, name):
    """One digest for a skill folder: the mode, digest and path of each file, sorted by path."""
    prefix = name + "/"
    lines = [f"{mode} {digest(data)} {path[len(prefix):]}\n" for path, (mode, data) in sorted(files.items())
             if path.startswith(prefix)]
    return digest("".join(lines).encode())


def blob(source, commit, path):
    try:
        return staging.git(source, "cat-file", "blob", f"{commit}:{path}")
    except subprocess.CalledProcessError:
        raise Refused(f"{path} is not in the commit") from None


def upstream_skills(source, commit):
    out = staging.git(source, "ls-tree", "-rz", "--name-only", commit).decode().split("\0")
    return {PurePosixPath(p).parent.name for p in out if p.endswith("/SKILL.md")}


def gather(data, source, commit, upstreams, modes):
    """The problems, the candidate's files, the files a source keeps outside it, the pinned sources, the skills that
    the chosen modes leave out, and the files of the chosen skills that stay in the repository."""
    problems, files, external, sources, left_out, stay, seen = [], {}, {}, [], {}, [], {}
    known = [m["name"] for m in data["mode"]]
    if sorted(set(modes)) != sorted(modes) or not set(modes) <= set(known) or bool(modes) != bool(known):
        raise Refused(f"choose among the modes {', '.join(known)}" if known else "this profile has no modes")
    enabled = {name for m in data["mode"] if m["name"] in modes for name in m["skills"]}
    for m in data["mode"]:
        if m["name"] in modes:
            left_out |= m.get("left_out", {})
    declared = {k["name"] for s in data["source"] for k in s["skill"]}
    if enabled - declared:
        problems.append(f"undeclared: a mode names {', '.join(sorted(enabled - declared))}, which no source provides")
    for s in data["source"]:
        own = s["name"] == SELF
        repo, at = (source, commit) if own else (upstreams.get(s["name"]), s.get("commit", ""))
        if not own and not COMMIT.fullmatch(at):
            raise Refused(f"{s['name']}: give the full commit SHA")
        if own and "commit" in s:
            raise Refused(f"{SELF} is staged at --commit; do not declare another one")
        if repo is None:
            raise Refused(f"{s['name']} is needed: clone {s['repository']} yourself and pass "
                          f"--upstream {s['name']}=FOLDER")
        try:
            staging.pinned(repo, at)
        except ValueError:
            raise Refused(f"drift: {s['name']} does not hold commit {at}") from None
        reason = rights(s["licence"], own, data["audience"] == "others", s["bundle"])
        if reason:
            problems.append(f"rights: {s['name']}: {reason}")
        if s["licence"] != "none":
            text = blob(repo, at, s.get("licence_file", "LICENSE"))
            if digest(text) != s.get("licence_sha256"):
                problems.append(f"rights: {s['name']}: its licence text is not the one that was read "
                                f"(sha256 {digest(text)})")
            files[f"notices/{s['name']}/LICENSE"] = ("100644", text)
        there = upstream_skills(repo, at)
        for k in s["skill"]:
            if modes and k["name"] not in enabled:
                continue
            chosen = staging.skill_files(repo, at, k["name"], k["path"], seen)
            for omit in k.get("omit", []):
                gone = [p for p in chosen if p == f"{k['name']}/{omit}" or p.startswith(f"{k['name']}/{omit}/")]
                if not gone:
                    problems.append(f"drift: {k['name']}: nothing to omit at {omit}")
                for p in gone:
                    del chosen[p]
            if not own and folder_digest(chosen, k["name"]) != k.get("sha256"):
                problems.append(f"drift: {k['name']} is not the folder that was pinned "
                                f"(sha256 {folder_digest(chosen, k['name'])})")
            tracked = staging.git(repo, "ls-tree", "-rz", "--name-only", at, "--", k["path"]).decode().split("\0")
            here = {f"{k['name']}/{PurePosixPath(p).relative_to(k['path'])}" for p in tracked if p}
            if not own and here - chosen.keys():
                problems.append(f"drift: {k['name']} is not taken whole: {', '.join(sorted(here - chosen.keys()))}")
            stay += sorted(here - chosen.keys())
            (files if s["bundle"] else external).update({f"skills/{p}": v for p, v in chosen.items()})
            beside = {word for c in data["companion"] for word in re.findall(r"[a-z][a-z0-9-]+", c["name"])}
            problems += mentioned(k["name"], chosen, there, enabled or declared, beside | set(left_out))
        sources.append({"name": s["name"], "repository": s["repository"], "commit": at, "licence": s["licence"],
                        "holder": s["holder"], "in_the_candidate": s["bundle"],
                        **({"how": s["how"]} if "how" in s else {})})
    chosen = {PurePosixPath(p).parts[1] for p in (*files, *external) if p.startswith("skills/")}
    needed = set(staging.with_requirements(sorted(chosen & set(staging.SKILL_PATHS)))) - chosen
    if needed:
        problems.append(f"undeclared: the skills need {', '.join(sorted(needed))} beside them")
    for origin, path in data["carry"].items():
        staging.check_source_path(PurePosixPath(path), seen)
        if path in (LOCK, "requirements.txt") or path in files or path.startswith(("skills/", "notices/")):
            raise Refused(f"carry: {path} is a place that the candidate needs for something else")
        files[path] = ("100644", blob(source, commit, origin))
    return problems, files, external, sources, left_out, stay


def mentioned(name, files, there, chosen, left_out):
    """Skills of the same source that this one calls and the candidate does not hold."""
    called = set()
    for path, (_, data) in files.items():
        if path.endswith(".md") and "/test/" not in path:
            text = data.decode("utf-8", "replace")
            called |= set(re.findall(r"(?:(?<=[\s`(])/|\.\./)([a-z][a-z0-9-]+)(?![\w/-]*\.\w)\b", text))
            called |= set(re.findall(r"\.\./([a-z][a-z0-9-]+)/", text))
            for line in text.splitlines():
                if "Skill tool" in line:
                    called |= set(re.findall(r"\"([a-z][a-z0-9-]+)\"", line))
                called |= set(re.findall(r"[`\"*]([a-z][a-z0-9-]+)[`\"*]+ skill\b", line))
                called |= set(re.findall(r"\bskill [`\"*]+([a-z][a-z0-9-]+)[`\"*]", line))
                called |= set(re.findall(r"\b(?:[Uu]se|[Rr]un|[Ll]oad|[Ff]ollow|[Ii]nvoke|[Cc]all) the "
                                         r"([a-z][a-z0-9-]+) skill\b", line))
    return [f"undeclared: {name} calls the skill {other}, which is not in this mode"
            for other in sorted(called & there - chosen - set(left_out))]


# The checks on the selected files

def plain(text):
    """Text as a reader sees it: one form for each letter, and no invisible marks inside a word."""
    return re.sub(r"[\u00ad\u200b-\u200d\u2060\ufeff]", "", unicodedata.normalize("NFKC", text)).casefold()


def spelled(terms):
    """A pattern for each term. A file name writes the spaces of a term as hyphens, dots or underscores."""
    return [re.compile(r"[\s._/-]+".join(map(re.escape, re.split(r"[\s._/-]+", plain(term).strip(" ._/-")))), re.I)
            for term in terms]


def hushed(line, terms):
    """A message without the private words that a path, link or name in it may hold."""
    for number, pattern in enumerate(spelled(terms), 1):
        if pattern.search(plain(line)):
            line = pattern.sub(f"[private term {number}]", line if pattern.search(line) else plain(line))
    for kind, pattern in PRIVATE_TEXT:
        line = pattern.sub(f"[{kind}]", line)
    return line


def private(files, accepted, terms):
    problems, used = [], set()
    flexible = spelled(terms)
    allowed = {(a["path"], a["text"]) for a in accepted}
    for path, (_, data) in sorted(files.items()):
        name = PurePosixPath(path)
        if PRIVATE_NAME.search(path) or (name.suffix not in SUFFIXES and name.name not in NAMELESS):
            if (path, name.name) in allowed:
                used.add((path, name.name))
            else:
                problems.append(f"private: {path}: this kind of file does not go into a candidate")
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            text = data.decode("latin-1")
        if name.suffix != ".png" and ("\0" in text or text.encode("utf-8") != data):
            problems.append(f"private: {path}: not UTF-8 text, so it cannot be read")
        settings = (("a password", SETTING),) if name.suffix in SETTINGS else ()
        for kind, pattern in (*PRIVATE_TEXT, *settings):
            if pattern.search(path):
                problems.append(f"private: {path}: {kind} in its name")
            for match in pattern.finditer(text):
                if (path, match[0]) in allowed:
                    used.add((path, match[0]))
                else:
                    line = text.count("\n", 0, match.start()) + 1
                    problems.append(f"private: {path}:{line}: {kind}")
        for where, body in (("its name", plain(path)), ("its text", plain(text))) if flexible else ():
            for number, pattern in enumerate(flexible, 1):
                if pattern.search(body):
                    problems.append(f"private: {path}: private term {number} in {where}")
    return problems + [f"drift: {path}: an accepted finding is no longer there" for path, _ in sorted(allowed - used)]


def undeclared(files, data, pins):
    """Imports, programs, package versions and fetches that the declaration does not cover."""
    problems, unpinned = [], set()
    optional = {norm(p["name"]): p for p in data["optional_package"]}
    imports = {name: norm(package) for name, package in data["imports"].items()}
    imports |= {name: norm(p["name"]) for p in data["optional_package"] for name in p.get("imports", [])}
    for name, package in imports.items():
        if package not in pins and package not in optional:
            problems.append(f"undeclared: the import {name} stands for {package}, which has no version")
    tools = {t["name"] for t in data["tool"]} | {name for c in data["companion"] for name in c.get("programs", [])}
    words = {}  # the commands of each skill's own scripts, which documents show without the script's name
    for p, (_, raw) in files.items():
        if PurePosixPath(p).suffix in CODE and "/test_" not in p \
                and re.search(rb"add_parser\(|\bcommand (?:==|in) ", raw):
            words.setdefault(PurePosixPath(p).parts[:2], set()).update(
                re.findall(r"[\"']([a-z][\w-]*)[\"']", raw.decode("utf-8", "replace")))
    scripts = {PurePosixPath(p).name for p in files}
    fetches, used = {f["path"] for f in data["fetch"]}, set()
    ours = {}  # each module of the candidate, with the folders that hold it
    for p in files:
        if p.endswith(".py"):
            ours.setdefault(PurePosixPath(p).stem, set()).add(PurePosixPath(p).parent)
        if p.endswith("/__init__.py"):
            ours.setdefault(PurePosixPath(p).parent.name, set()).add(PurePosixPath(p).parent.parent)
    for path, (_, raw) in sorted(files.items()):
        suffix = PurePosixPath(path).suffix
        text = raw.decode("utf-8", "replace")
        if suffix == ".py":
            skill = PurePosixPath(path).parts[1]
            beside = staging.with_requirements([skill]) if path.startswith("skills/") else ()
            near = {PurePosixPath(path).parent} | {PurePosixPath("skills", name, "scripts") for name in beside}
            for kind, name in python_needs(path, text, problems):
                if kind == "import" and name not in sys.stdlib_module_names and name not in imports \
                        and not ours.get(name, set()) & near:
                    problems.append(f"undeclared: {path} imports {name}")
                if kind == "program" and name not in tools:
                    problems.append(f"undeclared: {path} runs {name}")
                if kind == "client" and "/test_" not in path:
                    used.add(path)
                    if path not in fetches:
                        problems.append(f"undeclared: {path} can reach another computer: {name}")
        if suffix in CODE and "/test/" not in path and not PurePosixPath(path).name.startswith("test_") \
                and FETCH.search(text):
            used.add(path)
            if path not in fetches:
                problems.append(f"undeclared: {path} can reach another computer or fetch something")
        shell = suffix == ".sh" or text.startswith(("#!/bin/sh", "#!/usr/bin/env bash", "#!/bin/bash"))
        if shell or suffix == ".md" and "/test/" not in path and not path.endswith(("/README.md", "/SOURCES.md")):
            commands = shell_commands(text, shell)
            # Installing a package is not a fetch of its own: the package has to be declared.
            if suffix == ".md" and any(FETCH.search(INSTALL.sub("", command)) for command in commands):
                used.add(path)
                if path not in fetches:
                    problems.append(f"undeclared: {path} tells its reader to fetch something")
            for name in sorted(programs_of(commands) - set(re.findall(r"^\s*(\w+)\(\)", text, flags=re.M))):
                if name not in tools | SHELL | scripts | words.get(PurePosixPath(path).parts[:2], set()):
                    problems.append(f"undeclared: {path} runs {name}")
        if suffix in {".md", ".py", ".sh", ".toml", ".yaml", ".html"}:
            for name, operator, version in asked_for(text):
                package = norm(name)
                known = [pin["version"] for pin in pins.get(package, [])]
                known = known or ([optional[package]["version"]] if package in optional else None)
                if known is None:
                    problems.append(f"undeclared: {path} asks for the package {name}")
                elif not operator:
                    unpinned.add(package)
                elif operator != "==" or version not in known:
                    problems.append(f"drift: {path} asks for {name}{operator}{version}, declared is {', '.join(known)}")
    problems += [f"drift: {path}: a declared fetch is no longer there" for path in sorted(fetches - used)]
    return problems, sorted(unpinned)


def asked_for(text):
    """(name, operator, version) of each package that a command in the text asks for."""
    found = WITH.findall(text)
    for words in INSTALL.findall(text):
        before = ""
        for word in words.split():
            match = re.fullmatch(PACKAGE + r"[\"']?", word)
            if match and before not in WITH_VALUE:
                found.append(match.groups(default=""))
            before = word
    return found


def shell_commands(text, script):
    """The commands of a shell script, or of a document: its shell blocks, and `code` that gives an option."""
    commands = [] if script else re.findall(r"(?<!`)`([a-z][\w-]*\s[^`\n]*?(?<!\S)-{1,2}[A-Za-z][^`\n]*)`(?!`)", text)
    bodies = [text] if script else re.findall(r"^ *```(?:sh|bash|shell|console|zsh)\b[^\n]*\n(.*?)^ *```", text,
                                              flags=re.M | re.S)
    for body in bodies:
        # The lines of a here-document are data, and a quoted text may run over several lines.
        body = re.sub(r"<<-?\s*[\"']?(\w+)[\"']?([^\n]*)\n.*?^\s*\1$", r"\2", body, flags=re.M | re.S)
        body = re.sub(r"'[^']*\n[^']*'", "''", body)
        # What is between quotes starts nothing, except in $( ).
        body = re.sub(r"\"[^\"\n]*\"", lambda quoted: '"' + " ".join(re.findall(r"\$\([^)]*", quoted[0])) + '"', body)
        for line in re.sub(r"\\\n", " ", body).splitlines():
            if not line.strip().startswith("#"):
                commands += re.split(r"(?:\s&&|\s\|\|?|;)\s+|\$\(", line.strip().removeprefix("$ "))
    return commands


def programs_of(commands):
    found = set()
    for command in commands:
        words = re.sub(r"^(?:\w+=(?:\"[^\"]*\"|'[^']*'|\S*)\s+)+", "", command.strip()).split()
        while words and words[0] in KEYWORDS:
            words = words[1:]
        first = words[0] if words and words[0] not in ("for", "case", "function") else ""
        if re.fullmatch(r"[A-Za-z][\w.+-]*", first):
            found.add(first)
    return found


def python_needs(path, text, problems):
    """Each import, each program that a call spells out, and each way to reach another computer."""
    try:
        tree = ast.parse(text)
    except SyntaxError as error:
        problems.append(f"undeclared: {path} is not Python this version can read: {error.msg}")
        return
    called_as, lists = {}, {}  # the full name behind each local name, and the start of each list or text in a variable
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            called_as |= {alias.asname: alias.name for alias in node.names if alias.asname}
        elif isinstance(node, ast.ImportFrom) and not node.level:
            called_as |= {alias.asname or alias.name: f"{node.module}.{alias.name}" for alias in node.names}
        elif isinstance(node, ast.Assign):
            whole = isinstance(node.value, (ast.List, ast.Tuple)) and node.value.elts
            for target in node.targets if whole or isinstance(node.value, ast.Constant) else ():
                lists.setdefault(ast.unparse(target), []).append(node.value.elts[0] if whole else node.value)
    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)) and not getattr(node, "level", 0):
            names = [alias.name for alias in node.names]
            if isinstance(node, ast.ImportFrom):
                yield "import", node.module.split(".")[0]
                names = [node.module, *(f"{node.module}.{name}" for name in names)]
            else:
                yield from (("import", name.split(".")[0]) for name in names)
            yield from (("client", name) for name in names if name in CLIENTS)
        elif isinstance(node, ast.Call):
            called = ast.unparse(node.func)
            given = [*node.args, *(keyword.value for keyword in node.keywords)]
            if called.split(".")[-1] in READS and any(isinstance(a, ast.Constant) and isinstance(a.value, str)
                                                      and re.match(r"(?:https?|ftp)://", a.value) for a in given):
                yield "client", f"{called.split('.')[-1]} of an address"
            head, dot, rest = called.partition(".")
            called = called_as.get(head, head) + dot + rest
            if not called.startswith("subprocess.") and called not in ("shutil.which", "os.system", "os.popen"):
                continue
            starts = given[:1] if node.args else [k.value for k in node.keywords if k.arg == "args"]
            for first in starts:
                if isinstance(first, (ast.List, ast.Tuple)) and first.elts:
                    first = first.elts[0]
                for word in lists.get(ast.unparse(first), [first]):
                    if isinstance(word, ast.Constant) and isinstance(word.value, str) and word.value.split():
                        yield "program", word.value.split()[0]


def references(files, companions):
    """Links and paths in the documents that the candidate does not hold."""
    problems = []
    outside = {path for c in companions for path in c.get("paths", [])}
    skills = {p[len("skills/"):]: p for p in files if p.startswith("skills/")}
    folders = {parent.as_posix() for p in skills for parent in PurePosixPath(p).parents}
    named = {PurePosixPath(p).parts[0] for p in skills}
    for local, path in sorted(skills.items()):
        if not local.endswith(".md") or "/test/" in local:
            continue
        text = re.sub(r"^(```|~~~).*?^\1", "", files[path][1].decode("utf-8", "replace"), flags=re.M | re.S)
        here = PurePosixPath(local).parent
        links = re.findall(r"(?<!`)\]\((?:<([^>\n]+)>|([^)\s>]+))(?:\s+[\"'(][^\n]*?[\"')])?\s*\)", text)
        links += re.findall(r"^ {0,3}\[[^\]^\n]+\]:\s*(?:<([^>\n]+)>|(\S+))", text, flags=re.M)
        for link in (unquote(one or other) for one, other in links):
            if re.match(r"[a-z][a-z0-9+.-]*:|#", link, re.I):
                continue
            target = os.path.normpath(here / link.split("#")[0])
            if target not in skills and target not in folders:
                problems.append(f"references: {path} links to {link}, which is not in the candidate")
        # People read the README and SOURCES of a skill in the repository; an agent follows the others.
        if local.endswith(("/README.md", "/SOURCES.md")):
            continue
        whole = files[path][1].decode("utf-8", "replace")
        skill = PurePosixPath(local).parts[0]
        for match in PATH.finditer(whole):
            mention = match[1]
            # A path is looked for in this skill, in those that come with it, and in those that the same paragraph,
            # list item or table row names.
            block = BLOCK.split(whole[:match.start()])[-1] + BLOCK.split(whole[match.start():])[0]
            reach = {skill, *staging.with_requirements([skill])} | {n for n in named if n in block}
            tail = re.sub(r"^(?:\.\./)+", "", mention)
            if not any((s == tail or s.endswith("/" + tail)) and PurePosixPath(s).parts[0] in reach for s in skills) \
                    and tail not in outside:
                problems.append(f"references: {path} names {mention}, which is not in the candidate")
    return sorted(set(problems))


def packages(data, pins):
    problems = []
    if data.get("rules_only"):
        problems += [f"undeclared: {row['path']} may reach another computer, and this profile is rules only"
                     for row in data["fetch"]]
        problems += [f"undeclared: {row['name']} is a model or a remote service, and this profile is rules only"
                     for row in data["optional_package"] if MODEL.fullmatch(norm(row["name"]))]
    for package in sorted(pins):
        licence = {norm(k): v for k, v in data["licences"].items()}.get(package, "")
        if rights(licence, False, True, False):
            problems.append(f"rights: the package {package}: {rights(licence, False, True, False)}")
        if data.get("rules_only") and MODEL.fullmatch(package):
            problems.append(f"undeclared: {package} is a model or a remote service, and this profile is rules only")
    for package in data["optional_package"]:
        if rights(package["licence"], False, True, False):
            problems.append(f"rights: the package {package['name']}: it has no known licence")
        if norm(package["name"]) in pins:
            problems.append(f"drift: {package['name']} is both pinned and optional")
    for name in sorted(set(map(norm, data["licences"])) - set(pins)):
        problems.append(f"drift: a licence is recorded for {name}, which is not pinned")
    for language in data.get("languages", []):
        if TOKENIZER.get(language, "") and TOKENIZER[language] not in pins:
            problems.append(f"undeclared: the language {language} needs {TOKENIZER[language]}")
    return problems


def private_terms(path):
    if path is None:
        return None
    lines = Path(path).read_text(encoding="utf-8").splitlines()
    terms = [line.partition("#")[0].strip() for line in lines]
    terms = [term for term in terms if term]
    if not terms:
        raise Refused("the private terms file names no term")
    return terms


def build(profile, source, commit, upstreams, modes, terms):
    """The lock and the files of a candidate, or Refused with every reason and none of the private words."""
    try:
        return built(profile, source, commit, upstreams, modes, terms)
    except subprocess.CalledProcessError as error:
        said = (error.stderr or b"").decode("utf-8", "replace").strip() or f"exit code {error.returncode}"
        raise Refused(hushed(f"Git failed: {said}", terms or [])) from None
    except ValueError as refusal:
        raise Refused(*(hushed(str(reason), terms or []) for reason in refusal.args)) from None


def built(profile, source, commit, upstreams, modes, terms):
    if not NAME.fullmatch(profile):
        raise Refused(f"not a profile name: {profile}")
    staging.pinned(source, commit)
    raw = blob(source, commit, f"distribution/{profile}.toml")
    data = declaration(raw, profile)
    problems, files, external, sources, left_out, stay = gather(data, source, commit, upstreams, modes)
    data = of_modes(data, modes)
    pins = {}
    if "requirements" in data:
        files["requirements.txt"] = ("100644", blob(source, commit, f"distribution/{data['requirements']}"))
        pins = requirements(files["requirements.txt"][1])
    everything = {**files, **external}
    problems += packages(data, pins)
    problems += private(everything, data["accepted"], terms or [])
    more, unpinned = undeclared(everything, data, pins)
    problems += more + references(everything, data["companion"])
    if problems:
        raise Refused(*dict.fromkeys(problems))

    def listed(chosen):
        return {path: {"mode": mode, "sha256": digest(body), "bytes": len(body)}
                for path, (mode, body) in sorted(chosen.items())}

    licences = {norm(name): licence for name, licence in data["licences"].items()}
    offered = [c for c in data["capability"] if c["tested"]]
    lock = {
        "format": CANDIDATE, "profile": profile, "version": data["version"], "audience": data["audience"],
        "certified": False, "commit": commit, "declaration_sha256": digest(raw),
        "made_with_sha256": digest(Path(__file__).read_bytes() + Path(staging.__file__).read_bytes()),
        "modes": [m for m in data["mode"] if m["name"] in modes], "sources": sources,
        "skills": sorted({PurePosixPath(p).parts[1] for p in everything if p.startswith("skills/")}),
        "packages": [{"name": name, "licence": licences[name], "pins": [
            {**pin, "hashes": digest(" ".join(sorted(pin["hashes"])).encode())} for pin in pins[name]]}
            for name in sorted(pins)],
        "optional_packages": data["optional_package"], "packages_commands_leave_unpinned": unpinned,
        "tools": data["tool"], "companions_not_included": data["companion"], "skills_left_out": left_out,
        "fetches": data["fetch"], "languages": data.get("languages", []),
        "capabilities": offered, "capabilities_not_offered": [c for c in data["capability"] if not c["tested"]],
        "accepted_findings": data["accepted"],
        "files_that_stay_in_the_repository": stay,
        "private_terms_checked": len(terms) if terms is not None else "not checked",
        "files": listed(files), "external_files": listed(external),
    }
    text = (json.dumps(lock, indent=1, ensure_ascii=False) + "\n").encode("utf-8")
    # The lock repeats each accepted text once, where it says that it was accepted. Anywhere else it counts.
    bare = {**lock, "accepted_findings": [{**a, "text": ""} for a in data["accepted"]]}
    bare = json.dumps(bare, indent=1, ensure_ascii=False).encode("utf-8")
    hidden = private({LOCK: ("100644", bare)}, [], terms or [])
    hidden = [h for h in hidden if h.startswith("private:")]
    if hidden:
        raise Refused(*hidden)
    return text, {**files, LOCK: ("100644", text)}


# A staged copy

def zipped(files):
    """The same bytes for the same files on every computer: sorted, stored, one date, plain modes."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as archive:
        for path, (mode, data) in sorted(files.items()):
            info = zipfile.ZipInfo(path, (1980, 1, 1, 0, 0, 0))
            info.create_system, info.external_attr = 3, int(mode, 8) << 16
            archive.writestr(info, data)
    return out.getvalue()


def unzipped(path):
    raw = Path(path).read_bytes()
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            entries = archive.infolist()
            if sum(entry.file_size for entry in entries) > len(raw):
                raise Refused("the ZIP holds compressed files, and stage writes none")
            files = {e.filename: (f"{e.external_attr >> 16:o}", archive.read(e)) for e in entries}
    except (zipfile.BadZipFile, RuntimeError, NotImplementedError, zipfile.zlib.error) as error:
        raise Refused(f"the ZIP cannot be read: {error}") from None
    # A second entry of one name, a link, a comment or bytes around the archive would all make another file.
    if zipped(files) != raw:
        raise Refused("the ZIP is not one that stage wrote")
    return files


def walked(folder):
    """The regular files under a folder. Links and other entries are refused, not followed."""
    files, pending = {}, [folder]
    while pending:
        for item in sorted(pending.pop().iterdir()):
            mode = staging.local_mode(item)
            name = item.relative_to(folder).as_posix()
            if stat.S_ISDIR(mode):
                pending.append(item)
                if not any(item.iterdir()):
                    raise Refused(f"not in the lock: the empty folder {name}")
            elif stat.S_ISREG(mode):
                files[name] = ("100755" if mode & stat.S_IXUSR else "100644", item.read_bytes())
            else:
                raise Refused(f"not a regular file: {name}")
    return files


def target_files(target):
    target = Path(target)
    if stat.S_ISDIR(staging.local_mode(target)):
        return walked(target)
    return unzipped(target)


def read_lock(raw):
    try:
        lock = json.loads(raw)
        if lock["format"] != CANDIDATE:
            raise KeyError
        lock["files"], lock["external_files"], lock["skills"], lock["sources"]
    except (ValueError, KeyError, TypeError):
        raise Refused(f"{LOCK} is not a lock of the format {CANDIDATE}") from None
    return lock


def sizes(listed):
    return {path: (entry["mode"], entry["sha256"]) for path, entry in listed.items()}


def summary(files):
    return {path: (mode, digest(data)) for path, (mode, data) in files.items()}


def check(target, reviewed, installed=None):
    files = target_files(target)
    if LOCK not in files:
        raise Refused(f"there is no {LOCK}")
    mode, raw = files.pop(LOCK)
    if mode != "100644":
        raise Refused(f"executable bit changed: {LOCK}")
    if digest(raw) != reviewed:
        raise Refused(f"the lock is not the reviewed one: its sha256 is {digest(raw)}")
    lock = read_lock(raw)
    wrong = differences(sizes(lock["files"]), summary(files))
    if installed is not None:
        everything = sizes({**lock["files"], **lock["external_files"]})
        for name in lock["skills"]:
            prefix, folder = f"skills/{name}/", Path(installed) / name
            expected = {p[len(prefix):]: v for p, v in everything.items() if p.startswith(prefix)}
            # The folder itself may be a link, which is how the agents' skill folders are filled.
            found = summary(walked(folder.resolve())) if folder.is_dir() else {}
            wrong += [f"installed {name}: {line}" for line in differences(expected, found)]
    if wrong:
        raise Refused(*wrong)
    return lock


def any_lock(target):
    target = Path(target)
    if not target.is_dir() and target.suffix == ".json":
        return read_lock(target.read_bytes())
    files = target_files(target)
    if LOCK not in files:
        raise Refused(f"there is no {LOCK} in {target}")
    lock = read_lock(files.pop(LOCK)[1])
    wrong = differences(sizes(lock["files"]), summary(files))
    if wrong:
        raise Refused(f"{target} is not what its own lock says", *wrong)
    return lock


def compared(a, b):
    lines = []
    for key in sorted((a.keys() | b.keys()) - {"files", "external_files"}):
        one, two = a.get(key), b.get(key)
        if one == two:
            continue
        rows = isinstance(one, list) and isinstance(two, list) and all(isinstance(r, dict) for r in (*one, *two))
        if not rows:
            lines.append(f"{key}: {json.dumps(one, ensure_ascii=False)} -> {json.dumps(two, ensure_ascii=False)}")
            continue
        def named(row):
            return row.get("name") or row.get("path")
        for name in sorted({named(r) for r in (*one, *two)}):
            before, after = ([r for r in side if named(r) == name] for side in (one, two))
            if before != after:
                lines.append(f"{key}: {name}: " + ("new" if not before else "gone" if not after else "changed"))
    for key in ("files", "external_files"):
        words = {"missing": "gone", "not in the lock": "new"}
        for line in differences(sizes(a[key]), sizes(b[key])):
            word, _, path = line.partition(": ")
            lines.append(f"{key}: {words.get(word, word)}: {path}")
    return lines


# What a host has

def version_of(text):
    match = re.search(r"\d+(?:\.\d+)+", text)
    return match[0] if match else ""


def number(version):
    return tuple(int(part) for part in re.findall(r"\d+", version))


def tool_state(tool):
    """(present, words) for one declared tool."""
    if "env" in tool:
        place = os.environ.get(tool["env"], "")
        if not place or not Path(place).is_file():
            return False, f"not found: set {tool['env']} to the file"
        try:
            same = digest(Path(place).read_bytes()) == tool["sha256"]
        except OSError:
            return False, f"the file that {tool['env']} names cannot be read"
        return same, "the pinned file" if same else f"{tool['env']} names another file than the pinned one"
    program = shutil.which(tool["name"]) if tool["name"] in PROBE else None
    if program is None:
        return False, "not found"
    if PROBE[tool["name"]] is None:
        return True, "found; it has no version of its own"
    try:
        done = subprocess.run([program, *PROBE[tool["name"]]], capture_output=True, text=True, errors="replace",
                              timeout=30, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        return False, "did not answer"
    version = version_of(done.stdout + done.stderr)
    if done.returncode or not version:
        return False, "did not give its version"
    if "exactly" in tool and version != tool["exactly"]:
        return False, f"{version} found, {tool['exactly']} is the tested version"
    if "at_least" in tool and number(version) < number(tool["at_least"]):
        return False, f"{version} found, at least {tool['at_least']} is needed"
    return True, version


ASK = """import importlib.metadata as m, json, os, platform as p, sys
print(json.dumps([[[d.name, d.version] for d in m.distributions()], {
    "implementation_name": sys.implementation.name, "os_name": os.name, "platform_machine": p.machine(),
    "platform_python_implementation": p.python_implementation(), "platform_system": p.system(),
    "python_full_version": p.python_version(), "python_version": ".".join(p.python_version_tuple()[:2]),
    "sys_platform": sys.platform}]))"""


def applies(condition, facts):
    """Whether a pin's condition holds for a computer: True, False, or None when this cannot work it out."""
    compare = {ast.Eq: lambda a, b: a == b, ast.NotEq: lambda a, b: a != b, ast.Lt: lambda a, b: a < b,
               ast.LtE: lambda a, b: a <= b, ast.Gt: lambda a, b: a > b, ast.GtE: lambda a, b: a >= b,
               ast.In: lambda a, b: a in b, ast.NotIn: lambda a, b: a not in b}

    def value(node):
        if isinstance(node, ast.BoolOp):
            parts = [value(part) for part in node.values]
            return all(parts) if isinstance(node.op, ast.And) else any(parts)
        if isinstance(node, ast.Compare) and len(node.ops) == 1:
            sides = [facts[side.id] if isinstance(side, ast.Name) else side.value
                     for side in (node.left, node.comparators[0])]
            if "version" in ast.unparse(node) and not isinstance(node.ops[0], (ast.In, ast.NotIn)):
                sides = [(*number(side), 0, 0, 0)[:3] for side in sides]
            return compare[type(node.ops[0])](*sides)
        raise KeyError
    try:
        return value(ast.parse(condition, mode="eval").body)
    except (SyntaxError, KeyError, AttributeError, TypeError):
        return None


def installed_in(python):
    """({package: version}, what it is) of an environment, or None when that Python does not answer."""
    try:
        done = subprocess.run([python, "-I", "-c", ASK], capture_output=True, text=True, errors="replace", timeout=60,
                              stdin=subprocess.DEVNULL)
        found, facts = json.loads(done.stdout)
        return {norm(name): version for name, version in found if name}, facts
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None


def uv_finds(requirements_file, python, *more):
    """Whether uv, without a network and without anybody's settings, says that the pinned packages are there."""
    uv = shutil.which("uv")
    if uv is None:
        return None, ""
    clean = {key: value for key, value in os.environ.items() if not key.startswith(("UV_", "PIP_"))}
    command = [uv, "pip", "install", "--dry-run", "--offline", "--no-config", "--require-hashes", "--no-build",
               "--python", python, *more, "-r", str(requirements_file)]
    done = subprocess.run(command, capture_output=True, text=True, errors="replace", stdin=subprocess.DEVNULL,
                          env={**clean, "UV_PYTHON_DOWNLOADS": "never"})
    return done.returncode == 0, done.stderr


def not_installed(packages, there, facts):
    """The pinned packages that this environment lacks. Without facts about it, each pin counts."""
    lines = []
    for package in packages:
        held = [(pin["version"], applies(pin["only_if"], facts) if "only_if" in pin else True)
                for pin in package["pins"]]
        wanted = [(version, sure) for version, sure in held if sure is not False]
        if wanted and there.get(package["name"]) not in [version for version, _ in wanted]:
            lines.append(f"{package['name']} {' or '.join(version for version, _ in wanted)}"
                         + ("" if any(sure for _, sure in wanted) else " (only for some computers)"))
    return lines


def damaged(requirements_file, wheels):
    """The files in a folder that carry the name of a pinned package and are not the pinned file."""
    pins, wrong = requirements(requirements_file.read_bytes()), []
    for path in sorted(Path(wheels).iterdir()):
        match = re.fullmatch(r"([\w.]+(?:-[A-Za-z][\w.]*)*)-(\d[\w.!+]*?)(?:-.*\.whl|\.tar\.gz|\.zip)", path.name)
        for pin in pins.get(norm(match[1]), []) if match else ():
            if pin["version"] == match[2] and digest(path.read_bytes()) not in pin["hashes"]:
                wrong.append(path.name)
    return wrong


def package_rows(lock, requirements_file, python, wheels):
    """(present, required, name, words, needed_for) for the pinned packages, the wheels and each optional package."""
    answer = installed_in(python) if python else ({}, {})
    there, facts = answer or ({}, {})
    if lock["packages"]:
        absent = not_installed(lock["packages"], there, facts)
        if not python:
            present, words = False, "no environment was given with --python or VIRTUAL_ENV. Not installed: "
        elif answer is None:
            present, words = False, f"{python} did not answer. Not installed: "
        else:
            found, said = uv_finds(requirements_file, python)
            present = bool(found) and "Would make no changes" in said
            words = "every pinned package is installed" if present else "not installed: "
            if found is None:
                words = "uv is not there to confirm it. Not installed: "
        yield present, True, "packages", words + ("" if present else ", ".join(absent) or "none that was found"), \
            "the scripts that use a package"
        if wheels:
            # As if nothing were installed: what this environment has says nothing about the next computer.
            found, _ = uv_finds(requirements_file, python or sys.executable, "--reinstall", "--no-cache", "--no-index",
                                "--find-links", str(Path(wheels).resolve()))
            wrong = damaged(requirements_file, wheels)  # uv looks at the digests only when it installs
            yield bool(found) and not wrong, True, "wheels", (
                f"not the pinned file: {', '.join(wrong)}" if wrong else "uv is not there to look at them"
                if found is None else "the folder holds every pinned package" if found
                else "the folder does not hold every pinned package for this Python"), "installing without a network"
    for package in lock["optional_packages"]:
        version = there.get(norm(package["name"]))
        words = f"{version} found, {package['version']} is the tested version" if version else "not installed"
        same = version == package["version"]
        yield (same, False, f"{package['name']} {package['version']}", "installed" if same else words,
               package["needed_for"])


def tools(target, python, wheels):
    lock = any_lock(target)
    if wheels and not Path(wheels).is_dir():
        raise Refused("--wheels names no folder on this computer")
    if not python and os.environ.get("VIRTUAL_ENV"):
        place = Path(os.environ["VIRTUAL_ENV"])
        python = str(place / ("Scripts/python.exe" if os.name == "nt" else "bin/python"))
    rows, needs = [], []
    current = sys.version_info >= (3, 11)
    rows.append((current, True, "python", sys.version.split()[0], "every script"))
    for tool in lock["tools"]:
        present, words = tool_state(tool)
        rows.append((present, tool["required"], tool["name"], words, tool["needed_for"]))
    with TemporaryDirectory() as folder:
        # uv reads a file, and a ZIP has none.
        pinned = Path(folder) / "requirements.txt"
        pinned.write_bytes(target_files(target).get("requirements.txt", ("", b""))[1])
        rows += package_rows(lock, pinned, python, wheels)
    for present, required, name, words, needed_for in rows:
        needs.append((required, present))
        state = "OK" if present else "MISSING" if required else "MISSING, optional"
        print(f"{state}: {name}: {words}" + ("" if present else f". Needed for {needed_for}"))
    for capability in lock["capabilities_not_offered"]:
        print(f"NOT OFFERED: {capability['name']}: {capability['limits']}")
    if blocked(needs):
        print("BLOCKED: install what is missing yourself; nothing was fetched or installed.")
        return 3
    print(f"READY for {lock['profile']}; nothing was fetched or installed.")
    return 0


def write_new(path, data):
    try:
        with open(path, "xb") as file:
            file.write(data)
    except FileExistsError:
        raise Refused(f"{path} already exists") from None


def pairs(values):
    found = {}
    for value in values:
        name, equals, folder = value.partition("=")
        if not equals or not folder or name in found:
            raise Refused(f"--upstream {value}: write NAME=FOLDER, once for each name")
        found[name] = Path(folder)
    return found


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("lock", "stage"):
        sub = commands.add_parser(name)
        sub.add_argument("--source", type=Path, default=Path(__file__).resolve().parents[1])
        sub.add_argument("--upstream", action="append", default=[], metavar="NAME=CLONE")
        terms = sub.add_mutually_exclusive_group(required=True)
        terms.add_argument("--private-terms", metavar="FILE", help="one name per line that must not leave")
        terms.add_argument("--no-private-terms", action="store_true", help="the lock then says: not checked")
        if name == "lock":
            sub.add_argument("profile")
            sub.add_argument("--commit", required=True)
            sub.add_argument("--mode", action="append", default=[])
            sub.add_argument("--out", required=True)
        else:
            sub.add_argument("--lock", required=True)
            sub.add_argument("--reviewed", required=True, metavar="DIGEST")
            sub.add_argument("--out", type=Path)
            sub.add_argument("--zip")
    sub = commands.add_parser("check")
    sub.add_argument("target")
    sub.add_argument("--reviewed", required=True, metavar="DIGEST")
    sub.add_argument("--installed", metavar="SKILLS")
    sub = commands.add_parser("compare")
    sub.add_argument("a")
    sub.add_argument("b")
    sub = commands.add_parser("tools")
    sub.add_argument("target")
    sub.add_argument("--python")
    sub.add_argument("--wheels")
    args = parser.parse_args()
    try:
        if args.command == "lock":
            text, files = build(args.profile, args.source, args.commit, pairs(args.upstream), args.mode,
                                private_terms(args.private_terms))
            write_new(args.out, text)
            lock = json.loads(text)
            print(f"LOCKED {args.profile} {lock['version']}: {len(files) - 1} files, for {lock['audience']}, "
                  "not certified. Read the lock, then stage it with")
            print(f"  --reviewed {digest(text)}")
        elif args.command == "stage":
            if not (args.out or args.zip):
                raise Refused("give --out, --zip or both")
            raw = Path(args.lock).read_bytes()
            if digest(raw) != args.reviewed:
                raise Refused(f"the lock is not the reviewed one: its sha256 is {digest(raw)}")
            lock = read_lock(raw)
            text, files = build(lock["profile"], args.source, lock["commit"], pairs(args.upstream),
                                [m["name"] for m in lock["modes"]], private_terms(args.private_terms))
            if text != raw:
                raise Refused("building it again gives another candidate:", *compared(lock, json.loads(text)))
            if args.out:
                staging.require_absent(args.out)
            if args.zip:
                write_new(args.zip, zipped(files))
                print(f"WROTE {args.zip}: sha256 {digest(zipped(files))}")
            if args.out:
                staging.copy(files, args.out)
                print(f"WROTE {args.out}")
            print("STAGED, not certified: clean hosts, upgrade and rollback are separate checks.")
        elif args.command == "check":
            lock = check(args.target, args.reviewed, args.installed)
            print(f"SAME as the reviewed {lock['profile']} {lock['version']}: {len(lock['files'])} files"
                  + (f", and the installed copy of {', '.join(lock['skills'])}" if args.installed else "") + ".")
        elif args.command == "compare":
            lines = compared(any_lock(args.a), any_lock(args.b))
            print("\n".join(lines) or "SAME: the two locks hold the same.")
            return 1 if lines else 0
        else:
            return tools(args.target, args.python, args.wheels)
    except Refused as refusal:
        print("REFUSED\n" + "\n".join(f"  {reason}" for reason in refusal.args), file=sys.stderr)
        return 1
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        print(f"REFUSED\n  {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
