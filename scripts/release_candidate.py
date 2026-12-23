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
      Before you install: name each program that is missing or has another version, and what that blocks. With
      --python, ask uv whether that environment has the pinned packages; with --wheels, whether that folder alone
      could provide them.

`lock` and `stage` refuse a candidate for:
  rights     a source or package without a known licence, a licence file that changed, or bytes in the candidate that
             the licence does not let us pass on. The owner's own work without a licence may go to own-hosts only.
  drift      a commit, a skill folder's digest, a licence text or a command's package version that is not as declared
  private    a file type that is not allowed, a key, token, password, address or home folder in a file, or a term
             from the private list (named by its number, never printed). A finding a person looked at is `accepted`
             in the declaration, for that text in that file.
  undeclared an import, a program, a fetch or a skill that the declaration does not name
  references a link, or a path to a script, template or reference, that the candidate does not hold

Limits. A project's facts in ordinary words look like any other text: list the names in the private terms, and read
the files that `compare` calls new. Programs are found in Python where the call spells them out, and fetches by the
usual commands; other ways of starting a program are not seen. Compressed text inside an image is not read. In a skill's
README.md and SOURCES.md, which people read in the repository, only the links are checked.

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
import tomllib
import unicodedata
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
NOT_A_LICENCE = {"", "unknown", "none", "proprietary"}

SUFFIXES = {".md", ".py", ".toml", ".cfg", ".tla", ".ttl", ".nt", ".json", ".yaml", ".csv", ".tsv", ".rq", ".cypher",
            ".sh", ".html", ".txt", ".png", ".eraser", ".excalidraw", ".ts", ".mjs", ".java", ".lean", ".mmd", ".dot",
            ".out", ".exit"}
NAMELESS = {"LICENSE", "NOTICE", "statechart", "lean-toolchain"}
PRIVATE_NAME = re.compile(r"(?i)(^|[/._-])(calibration|transcripts?|sessions?|memory|credentials?|secrets?)"
                          r"\.(?!py$|sh$|ts$)[a-z]+$"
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
CODE = {".py", ".ts", ".mjs", ".sh", ".java"}
FETCH = re.compile(r"\bcurl\s|\bwget\s|\burlopen\(|\burlretrieve\(|\bHTTPS?Connection\(|\bbuild_opener\("
                   r"|\brequests\.(?:get|post|put|request|Session)\("
                   r"|(?<![\w.])fetch\(|[\"']mise[\"']|\bmise install\b|\bnpx\s|\b(?:npm|pip|brew|cargo) install\b"
                   r"|\buv tool install\b|\bgit clone\b|/releases/download/")
PATH = re.compile(r"(?<![\w./-])((?:\.\./)*(?:[a-z][a-z0-9-]*/)?(?:scripts|templates|references|formal|assets|evals)/"
                  r"[\w./-]*\w\.[a-z0-9]+)\b")
WITH = re.compile(r"--with[ =]\"?([A-Za-z0-9][\w.-]*)(?:\[[\w,]+\])?(?:([=<>~!]=?)([\w.*]+))?")
PIN = re.compile(r"([A-Za-z0-9][\w.-]*)==([\w.!+]+)(?:\s*;\s*([^\\#]+?))?\s*\\?")
# What a rules-only language profile may not bring in: trained pipelines, models and remote services.
MODEL = re.compile(r"[a-z]{2,3}-(?:core|dep|ent|sent|lookups)-[\w-]+"
                   r"|spacy-(?:transformers|llm|models|lookups-data)|gliner|torch|transformers|tokenizers|sentence-transformers|openai|anthropic|cohere|onnxruntime")
TOKENIZER = {"ja": "sudachipy", "ko": "natto-py", "ru": "pymorphy3", "th": "pythainlp", "uk": "pymorphy3",
             "vi": "pyvi", "zh": "spacy-pkuseg"}
# How to ask each program for its version. A declaration may name only these, so it cannot run anything else.
PROBE = {"bash": ["--version"], "bun": ["--version"], "deno": ["--version"], "git": ["--version"],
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
    if licence in NOT_A_LICENCE:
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
            if not NAME.fullmatch(k["name"]):
                raise Refused(f"not a skill name: {k['name']}")
    for t, need, more in (("mode", ("name", "skills", "invoke"), ("left_out",)),
                          ("optional_package", ("name", "version", "licence", "needed_for"), ("imports",)),
                          ("tool", ("name", "required", "needed_for"), ("at_least", "exactly", "env", "sha256")),
                          ("companion", ("name", "needed_for"), ("paths",)),
                          ("accepted", ("path", "text", "reason"), ()), ("fetch", ("path", "what"), ()),
                          ("capability", ("name", "tested", "limits"), ())):
        for row in data[t]:
            fields(row, f"a [[{t}]]", need, more)
    for t in data["tool"]:
        if ("env" in t) != ("sha256" in t) or ("env" not in t and t["name"] not in PROBE):
            raise Refused(f"tool {t['name']}: give env and sha256 for a file, or one of {', '.join(PROBE)}")
    names = [s["name"] for s in data["source"]]
    if len(set(names)) != len(names):
        raise Refused("two sources have the same name")
    return data


def requirements(raw):
    """{package: [version, ...]} of a hashed requirements file. Any other way to name a package is refused."""
    pins, current, hashed = {}, None, True
    for line in raw.decode("utf-8").splitlines() + ["end==0"]:
        text = line.strip()
        if not text or text.startswith("#"):
            continue
        if text.startswith("--hash=sha256:"):
            hashed = hashed or bool(SHA256.fullmatch(text[14:].rstrip("\\ ")))
            continue
        if not hashed:
            raise Refused(f"requirements: {current} has no sha256")
        match = PIN.fullmatch(text)
        if not match:
            raise Refused(f"requirements: expected name==version, found {text[:60]!r}")
        current, hashed = match[1], False
        pins.setdefault(norm(match[1]), []).append(match[2])
    del pins["end"]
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
            stay += sorted(here - chosen.keys())
            (files if s["bundle"] else external).update({f"skills/{p}": v for p, v in chosen.items()})
            if not own:
                problems += mentioned(k["name"], chosen, there, enabled or declared, left_out)
        sources.append({"name": s["name"], "repository": s["repository"], "commit": at, "licence": s["licence"],
                        "holder": s["holder"], "in_the_candidate": s["bundle"],
                        **({"how": s["how"]} if "how" in s else {})})
    chosen = {PurePosixPath(p).parts[1] for p in (*files, *external) if p.startswith("skills/")}
    needed = set(staging.with_requirements(sorted(chosen & set(staging.SKILL_PATHS)))) - chosen
    if needed:
        problems.append(f"undeclared: the skills need {', '.join(sorted(needed))} beside them")
    for origin, path in data["carry"].items():
        staging.check_source_path(PurePosixPath(path), seen)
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
    return [f"undeclared: {name} calls the skill {other}, which is not in this mode"
            for other in sorted(called & there - chosen - set(left_out))]


# The checks on the selected files

def plain(text):
    """Text as a reader sees it: one form for each letter, and no invisible marks inside a word."""
    return re.sub(r"[\u00ad\u200b-\u200d\u2060\ufeff]", "", unicodedata.normalize("NFKC", text)).casefold()


def private(files, accepted, terms):
    problems, used = [], set()
    flexible = [re.compile(r"\s+".join(map(re.escape, plain(term).split()))) for term in terms]
    allowed = {(a["path"], a["text"]) for a in accepted}
    for path, (_, data) in sorted(files.items()):
        name = PurePosixPath(path)
        if PRIVATE_NAME.search(path) or (name.suffix not in SUFFIXES and name.name not in NAMELESS):
            problems.append(f"private: {path}: this kind of file does not go into a candidate")
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            text = data.decode("latin-1")
        if name.suffix != ".png" and ("\0" in text or text.encode("utf-8") != data):
            problems.append(f"private: {path}: not UTF-8 text, so it cannot be read")
        for kind, pattern in PRIVATE_TEXT:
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
    tools = {t["name"] for t in data["tool"]}
    fetches, used = {f["path"] for f in data["fetch"]}, set()
    ours = {}  # each module of the candidate, with the folders that hold it
    for p in files:
        if p.endswith(".py"):
            ours.setdefault(PurePosixPath(p).stem, set()).add(PurePosixPath(p).parent)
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
        if suffix in CODE and "/test/" not in path and not PurePosixPath(path).name.startswith("test_") \
                and FETCH.search(text):
            used.add(path)
            if path not in fetches:
                problems.append(f"undeclared: {path} can reach another computer or fetch something")
        if suffix in {".md", ".py", ".sh", ".toml", ".yaml", ".html"}:
            for name, operator, version in WITH.findall(text):
                package = norm(name)
                known = pins.get(package) or ([optional[package]["version"]] if package in optional else None)
                if known is None:
                    problems.append(f"undeclared: {path} asks for the package {name}")
                elif not operator:
                    unpinned.add(package)
                elif operator != "==" or version not in known:
                    problems.append(f"drift: {path} asks for {name}{operator}{version}, declared is {', '.join(known)}")
    problems += [f"drift: {path}: a declared fetch is no longer there" for path in sorted(fetches - used)]
    return problems, sorted(unpinned)


def python_needs(path, text, problems):
    """Each import, and each program that a call to subprocess or shutil.which spells out."""
    try:
        tree = ast.parse(text)
    except SyntaxError as error:
        problems.append(f"undeclared: {path} is not Python this version can read: {error.msg}")
        return
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield "import", alias.name.split(".")[0]
        elif isinstance(node, ast.ImportFrom) and not node.level:
            yield "import", node.module.split(".")[0]
        elif isinstance(node, ast.Call) and node.args:
            called, first = ast.unparse(node.func), node.args[0]
            if called.startswith("subprocess.") and isinstance(first, (ast.List, ast.Tuple)) and first.elts:
                first = first.elts[0]
            elif not called.startswith("subprocess.") and called != "shutil.which":
                continue
            if isinstance(first, ast.Constant) and isinstance(first.value, str):
                yield "program", first.value.split()[0] if first.value.split() else first.value


def references(files, companions):
    """Links and paths in the documents that the candidate does not hold."""
    problems = []
    outside = {path for c in companions for path in c.get("paths", [])}
    skills = {p[len("skills/"):]: p for p in files if p.startswith("skills/")}
    folders = {parent.as_posix() for p in skills for parent in PurePosixPath(p).parents}
    for local, path in sorted(skills.items()):
        if not local.endswith(".md") or "/test/" in local:
            continue
        text = re.sub(r"^(```|~~~).*?^\1", "", files[path][1].decode("utf-8", "replace"), flags=re.M | re.S)
        here = PurePosixPath(local).parent
        for link in re.findall(r"(?<!`)\]\(<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\)", text):
            if re.match(r"[a-z][a-z0-9+.-]*:|#", link, re.I):
                continue
            target = os.path.normpath(here / link.split("#")[0])
            if target not in skills and target not in folders:
                problems.append(f"references: {path} links to {link}, which is not in the candidate")
        # People read the README and SOURCES of a skill in the repository; an agent follows the others.
        if local.endswith(("/README.md", "/SOURCES.md")):
            continue
        for mention in PATH.findall(files[path][1].decode("utf-8", "replace")):
            tail = re.sub(r"^(?:\.\./)+", "", mention)
            if not any(s == tail or s.endswith("/" + tail) for s in skills) and tail not in outside:
                problems.append(f"references: {path} names {mention}, which is not in the candidate")
    return sorted(set(problems))


def packages(data, pins):
    problems = []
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
    """The lock and the files of a candidate, or Refused with every reason."""
    if not NAME.fullmatch(profile):
        raise Refused(f"not a profile name: {profile}")
    staging.pinned(source, commit)
    raw = blob(source, commit, f"distribution/{profile}.toml")
    data = declaration(raw, profile)
    problems, files, external, sources, left_out, stay = gather(data, source, commit, upstreams, modes)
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

    offered = [c for c in data["capability"] if c["tested"]]
    lock = {
        "format": CANDIDATE, "profile": profile, "version": data["version"], "audience": data["audience"],
        "certified": False, "commit": commit, "declaration_sha256": digest(raw),
        "made_with_sha256": digest(Path(__file__).read_bytes() + Path(staging.__file__).read_bytes()),
        "modes": [m for m in data["mode"] if m["name"] in modes], "sources": sources,
        "skills": sorted({PurePosixPath(p).parts[1] for p in everything if p.startswith("skills/")}),
        "packages": [{"name": name, "versions": pins[name],
                      "licence": {norm(k): v for k, v in data["licences"].items()}[name]} for name in sorted(pins)],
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
    hidden = private({LOCK: ("100644", text)}, [{"path": LOCK, "text": a["text"]} for a in data["accepted"]],
                     terms or [])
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
    raw = files.pop(LOCK)[1]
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
        same = digest(Path(place).read_bytes()) == tool["sha256"]
        return same, "the pinned file" if same else f"{tool['env']} names another file than the pinned one"
    program = shutil.which(tool["name"]) if tool["name"] in PROBE else None
    if program is None:
        return False, "not found"
    try:
        done = subprocess.run([program, *PROBE[tool["name"]]], capture_output=True, text=True, timeout=30,
                              stdin=subprocess.DEVNULL)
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


def package_state(requirements_file, python, wheels):
    uv = shutil.which("uv")
    if uv is None:
        return False, "uv is not there to look at the packages"
    command = [uv, "pip", "install", "--dry-run", "--require-hashes", "--no-build", "--python", python,
               "-r", str(requirements_file)]
    command += ["--no-index", "--find-links", wheels, "--no-cache"] if wheels else ["--offline"]
    done = subprocess.run(command, capture_output=True, text=True, stdin=subprocess.DEVNULL)
    if done.returncode == 0 and "Would make no changes" in done.stderr:
        return True, "every pinned package is installed"
    if wheels:
        return done.returncode == 0, ("the folder holds every pinned package" if done.returncode == 0
                                      else "the folder does not hold every pinned package for this Python")
    return False, "not every pinned package is installed in that environment"


def tools(target, python, wheels):
    lock = any_lock(target)
    rows, needs = [], []
    current = sys.version_info >= (3, 11)
    rows.append((current, True, "python", sys.version.split()[0], "every script"))
    for tool in lock["tools"]:
        present, words = tool_state(tool)
        rows.append((present, tool["required"], tool["name"], words, tool["needed_for"]))
    if (python or wheels) and "requirements.txt" in lock["files"]:
        if not Path(target).is_dir():
            raise Refused("unpack the candidate first: uv reads its requirements.txt")
        present, words = package_state(Path(target) / "requirements.txt", python or sys.executable, wheels)
        rows.append((present, True, "packages", words, "the scripts that use a package"))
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
