"""Check the maintained data skills and the ontology build playbook for project-specific terms.

The playbook lives under skills/data/ontology/references/. The cases below stay in this
repository's test suite because their terms come from prior projects. The goal is recorded in
docs/decisions/2026-12-14-domain-neutral-ontology-skills.md: the ontology skills serve any domain.

Most kinds are caught by shape, so this file names no private project. A name that can only be caught by
name (a private repository or product) goes in scripts/neutrality-terms.local.txt, one literal per line,
with # for comments, also after a name. That file is untracked (.gitignore lists it). When it is absent,
those names are not checked and the rest of the suite runs unchanged.

A link to a code-host repository fails the scan unless the repository is on PUBLIC_SOURCE_REPOSITORIES. When a
skill starts citing a new public GitHub repository, add its owner/repo there in the same pull request as the
SOURCES.md row that cites it. GitLab and Bitbucket links always fail.

Known limits, left on purpose: the decision-id shape also reads a date phrase such as "mid-dec-2024" as an
id; a link that wraps between the host and its first slash is not read whole; and home folders outside
/Users/ and /home/, such as /var/home/<user>, are not checked.

Run from the repository root: python3 -m unittest discover -s scripts -p test_playbook_guide.py
"""
import os
import shutil
import subprocess
from pathlib import Path
import re
import tempfile
from urllib.parse import unquote
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
DATA_SKILLS = os.path.join(os.path.dirname(HERE), "skills", "data")
REFERENCES = os.path.join(DATA_SKILLS, "ontology", "references")
GUIDE = os.path.join(REFERENCES, "playbook.md")
GUIDE_HTML = os.path.join(REFERENCES, "ontology-build-playbook.html")

# Each pattern names one kind of build-specific text. \s+ inside a pattern also matches a line break,
# so a term wrapped across two lines is still found.
TERMS = [
    ("a project decision record", r"EPM-DEC|\bEPM\b"),
    ("a company or its filer names", r"\bMPC\b|Marathon|\bMPLX\b|Valero|Phillips\s+66|\bPBF\b|HF\s+Sinclair"
                                     r"|\bDelek\b|\bCVR\b|Par\s+Pacific"),
    ("a project's framework or namespace", r"\bAPQC\b|w3id\.org/lsc|\bLSC\b"),
    ("a path into a project repository", r"business_architecture|\bstep4/|\.\./domain(?![\w-])|lpg-projection/|ontology-worklog"
                                         r"|(?<!templates/)competency-questions\.md|downstream_process_map|enterprise-performance-model"),
    ("a row, process or proposal ID of a project", r"\bREL-\d{5}\b|\bCM[ -]\d|\bMPC-P\d"),
    ("a refining or oil and gas term", r"refin(?:ery|eries|ing|er)|petroleum|crack\s+spread|\bbarrels?\b"
                                       r"|\bdownstream\b|oil\s+and\s+gas|\bcrude\b"),
    ("a reference to one project's build", r"this\s+repository|worked\s+example's"),
]


def line_of(text, position):
    """The 1-based line number of a position in text."""
    return text.count("\n", 0, position) + 1


def problems(text, terms=TERMS):
    """(line, kind, matched text) for each build-specific term in text."""
    found = []
    for kind, pattern in terms:
        for m in re.finditer(pattern, text, re.I):
            found.append((line_of(text, m.start()), kind, m.group(0)))
    return sorted(found)


class Guide(unittest.TestCase):
    def test_the_guide_is_neutral(self):
        with open(GUIDE, encoding="utf-8") as f:
            self.assertEqual(playbook_problems(f.read()), [])

    def test_the_html_page_is_neutral_too(self):
        with open(GUIDE_HTML, encoding="utf-8") as f:
            self.assertEqual(playbook_problems(f.read()), [])

    def test_each_kind_of_term_is_caught(self):
        for text, kind in (("see EPM-DEC-001-0001", "a project decision record"),
                           ("as Marathon\nPetroleum files", "a company or its filer names"),
                           ("the APQC frame", "a project's framework or namespace"),
                           ("in business_architecture/x", "a path into a project repository"),
                           ("row REL-00012", "a row, process or proposal ID of a project"),
                           ("a crack\nspread", "a refining or oil and gas term"),
                           ("in this repository", "a reference to one project's build")):
            with self.subTest(kind=kind):
                self.assertIn(kind, {k for _, k, _ in problems(text)})

    def test_a_term_wrapped_across_lines_is_reported_on_its_first_line(self):
        # A term whose pattern allows a line break inside it; a refining term, so the test reads the same wherever
        # the company list differs.
        self.assertEqual(problems("one\ntwo crack\nspread three"), [(2, "a refining or oil and gas term", "crack\nspread")])


# The kinds that name one company, industry or project. The framework kind is left out, since a neutral
# skill may still cite a cross-industry framework such as APQC's; so is "this repository", which in a
# skill means the skills repository. The path kind skips templates/competency-questions.md, a file name the
# ontology skill's templates share with projects.
SCANNED_KINDS = ("a company or its filer names", "a refining or oil and gas term", "a project decision record",
                 "a row, process or proposal ID of a project", "a path into a project repository")
# Repositories the skills cite as public sources. A link to any other repository on a code host fails the scan:
# add a cited source here when its SOURCES.md row lands.
PUBLIC_SOURCE_REPOSITORIES = (
    "apache/jena", "cmader/qSKOS", "databricks/databricks-sql-python", "databrickslabs/ontobricks",
    "DataTreehouse/maplib", "dbpedia/archivo", "dgarijo/Widoco", "ernestojimenezruiz/logmap-matcher",
    "fastino-ai/GLiNER2", "ggml-org/llama.cpp", "jbarrasa/goingmeta", "kvistgaard/horoi", "linked-statistics/xkos", "mattpocock/skills", "monarch-initiative/ontogpt",
    "neo4j/mcp", "neo4j/neo4j", "neo4j-contrib/mcp-neo4j", "neo4j-contrib/neo4j-skills", "neo4j-labs/neosemantics",
    "oeg-upm/fair_ontologies", "oeg-upm/OOPS", "ontodev/robot", "pschanely/CrossHair", "RDFLib/rdflib", "SteveHedden/open-knowledge-graphs",
    "tlaplus/tlaplus",
    # Cited as GitHub Pages sites, <owner>.github.io/<repo>.
    "mapping-commons/sssom", "rd-alliance/metadata-directory", "semiceu/DCAT-AP", "w3c/rdf-canon",
)
PATH_KIND = "a path into a project repository"
# A link on a code host: GitHub (github.com, github.dev and githubusercontent.com with every subdomain, and
# GitHub Pages sites on *.github.io), vscode.dev/github, GitLab or Bitbucket, with its path. Whitespace may sit
# next to a slash inside the path, so a link that wraps before or after a slash is read whole. Any host with a
# "gitlab" label counts as GitLab: gitlab.com, self-hosted gitlab.example.com or gitlab.local, and GitLab Pages
# sites on *.gitlab.io. The path is percent-decoded before it is read, so %2e%2e is "..". A host that ends a longer name, such as notgithub.com,
# does not match.
CODE_HOST_LINK = re.compile(
    r"(?<![\w.-])(?P<host>(?:[\w-]+\.)*github\.com|(?:[\w-]+\.)*github\.dev|(?:[\w-]+\.)*githubusercontent\.com"
    r"|[\w-]+\.github\.io|vscode\.dev/github"
    r"|(?:[\w-]+\.)*gitlab(?:\.[\w-]+)+|(?:www\.)?bitbucket\.org)\.?(?![\w-])"
    r"(?P<path>[/:](?:[\w./%-]|(?<=/)\s+|\s+(?=/))*)?", re.I)
# A repository named to the GitHub CLI, such as "gh repo clone owner/repo", names no host. gh_repository_argument
# finds the repository argument on the rest of the line.
GH_CLI_COMMAND = re.compile(r"\bgh\s+repo\s+(?:clone|view|fork|sync)\b(?P<args>[^\n]*)")
OWNER_REPO_ARGUMENT = re.compile(r"[\w.-]+/[\w.-]+")
# GitHub's own pages, which name no account: github.com/settings/tokens is not a repository.
GITHUB_SERVICE_PAGES = {"about", "collections", "contact", "enterprise", "explore", "features", "join", "login",
                        "logout", "marketplace", "new", "notifications", "pricing", "search", "security",
                        "settings", "signup", "site", "sponsors", "topics", "trending"}


def link_owner_and_repo(host, segments):
    """The (owner, repo) a GitHub link names, with repo "" for an account link, or None for a page that names
    no account. Gists always count, since no skill cites one."""
    if host.endswith(".github.io"):
        # A Pages site: the subdomain is the owner and the first path segment is the repository.
        segments = [host[:-len(".github.io")]] + segments[:1]
    elif host == "api.github.com":
        if segments[:1] == ["repos"]:
            segments = segments[1:]
        elif segments[:1] in (["users"], ["orgs"]):
            segments = segments[1:2]
        else:
            return None
    elif host in ("github.com", "www.github.com", "github.dev") and segments[0] in GITHUB_SERVICE_PAGES:
        return None
    if not segments:
        return None
    if host == "gist.github.com":
        return segments[0], "a gist"
    repo = segments[1] if len(segments) > 1 else ""
    return segments[0], repo[:-4] if repo.endswith(".git") else repo


def code_host_problems(text, allowed=PUBLIC_SOURCE_REPOSITORIES):
    """(line, kind, matched text) for each code-host link that is not a cited public GitHub repository.

    Repeated slashes collapse before the path is read, and an owner followed by any further path is a
    repository link. On GitHub, a repository passes when its owner/repo is on the allowlist, an account link
    passes when some allowed repository belongs to that account, and GitHub's own service pages pass, as do
    docs.github.com and a bare host. A path with ".." always fails, since it can climb out of a cited
    repository. GitLab and Bitbucket links with a path, and every GitLab Pages site, always fail: no skill
    cites a source there. A
    repository named to "gh repo clone" and its siblings is checked against the same allowlist.
    """
    allowed_repos = {r.lower() for r in allowed}
    allowed_owners = {r.split("/")[0] for r in allowed_repos}
    found = []
    for m in CODE_HOST_LINK.finditer(text):
        host = m.group("host").lower()
        path = unquote(re.sub(r"\s+", "", m.group("path") or "")).lower()
        parts = re.split(r"[/:]+", path)
        segments = [part.rstrip(".") for part in parts if part.rstrip(".")]
        if host == "docs.github.com" or (not segments and not host.endswith((".github.io", ".gitlab.io"))):
            continue
        if ".." in parts:
            # A path that climbs out of a cited repository can land in any other one.
            found.append((line_of(text, m.start()), PATH_KIND, m.group(0).strip()))
            continue
        on_gitlab = "gitlab" in host.split(".")
        if on_gitlab and host.endswith(".gitlab.io") and host != "gitlab.io":
            # A GitLab Pages site names its account in the host, so it fails with or without a path.
            found.append((line_of(text, m.start()), PATH_KIND, m.group(0).strip()))
            continue
        if not on_gitlab and not host.endswith("bitbucket.org"):
            named = link_owner_and_repo(host, segments)
            if named is None:
                continue
            owner, repo = named
            if f"{owner}/{repo}" in allowed_repos or (not repo and owner in allowed_owners):
                continue
        found.append((line_of(text, m.start()), PATH_KIND, m.group(0).strip()))
    for m in GH_CLI_COMMAND.finditer(text):
        repository = gh_repository_argument(m.group("args"))
        if repository and repository.lower().removesuffix(".git") not in allowed_repos:
            found.append((line_of(text, m.start()), PATH_KIND, m.group(0).strip()))
    return found


# Marks that can sit around a written argument: backticks, quotes, brackets and sentence punctuation.
ARGUMENT_MARKS = "`'\"\u2018\u2019\u201c\u201d()[]{}<>,;:.!?"


def gh_repository_argument(args):
    """The owner/repo a gh repo command names, or None.

    Every mark in ARGUMENT_MARKS is stripped from both ends of each argument, in any order and number. Reading
    stops at "--", after which the arguments go to git. A flag's value is a candidate when it has the
    owner/repo shape, whether it is written "--repo owner/repo" or "--repo=owner/repo"; any other value, such
    as the 1 in "--depth 1", is skipped. Otherwise the first positional argument is the repository.
    """
    after_flag = False
    for raw in args.split():
        argument = raw.strip(ARGUMENT_MARKS)
        if argument == "--":
            break
        if not argument:
            continue
        if argument.startswith("-"):
            flag, has_value, value = argument.partition("=")
            value = value.strip(ARGUMENT_MARKS)
            if has_value and OWNER_REPO_ARGUMENT.fullmatch(value):
                return value
            after_flag = not has_value
            continue
        is_repository = bool(OWNER_REPO_ARGUMENT.fullmatch(argument))
        if after_flag and not is_repository:
            after_flag = False
            continue
        return argument if is_repository else None
    return None


INDUSTRY_TERMS = [
    ("a company or its filer names", r"\bPearland\b|\b0001510295\b"),
    ("a refining or oil and gas term", r"crack[\s-]+spread|oil[\s-]*(?:and|&)[\s-]*gas|\bmidstream\b"
                                       r"|renewable\s+diesel|renewable\s+fuel\s+standard|\bRINs\b"),
    ("a project's repository or namespace", r"w3id\.org/lsc|business_architecture|downstream_process_map"
                                            r"|enterprise-performance-model|downstream_oil_and_gas"),
    # Any project's decision-record id, such as ABC-DEC-001, by its shape. A bare DEC-001 sample is allowed.
    ("a project decision record", r"\b[A-Z][A-Z0-9]*\s*-\s*DEC\s*-\s*\d+"),
    # A release's own handout, update guide, intake-form folder or form question numbers, named as if every
    # release had them. The ontology skill's own templates/intake/ has no prefix and does not match.
    ("a project's intake form or handout", r"\bHANDOUTS?\.md|\bHOW-TO-UPDATE\.md|\b\w+-intake\b(?!-)"
                                           r"|\b(?:form\s+)?questions?\s+\d+\.\d+"),
    # A path in a home folder. A slash inside a URL or a longer path does not count, nor does /Users/Shared.
    # Code-host links are checked by code_host_problems.
    (PATH_KIND, r"(?<![\w./-])/(?:Users/(?!Shared\b)|home/)\w|\b[A-Z]:(?:\\{1,2}|/)Users\b"),
]
LOCAL_TERMS_FILE = os.path.join(HERE, "neutrality-terms.local.txt")
LOCAL_KIND = "a private project, product or repository name"


def local_terms(path=LOCAL_TERMS_FILE):
    """Terms from the untracked local file, or none when it is absent. Each line is a literal; any run of
    spaces in it also matches a line break."""
    try:
        with open(path, encoding="utf-8") as f:
            lines = [line.strip() for line in f]
    except FileNotFoundError:
        return []
    # A # starts a comment anywhere on the line, so "Widget Depot # our product" still checks "Widget Depot".
    names = [name for name in (line.split("#", 1)[0].strip() for line in lines) if name]
    return [(LOCAL_KIND, r"\s+".join(re.escape(word) for word in name.split())) for name in names]


BINARY_EXTENSIONS = {".png", ".jpg", ".jpeg", ".gif", ".ico", ".pdf", ".zip"}


def playbook_problems(text):
    """Apply the guide's rules and the extra project vocabulary rules."""
    return sorted(set(problems(text, TERMS + INDUSTRY_TERMS)))


def industry_problems(text, extra_terms=()):
    """Apply the terms used for the full data skills tree, plus any extra terms such as the local names."""
    project_terms = [term for term in TERMS if term[0] in SCANNED_KINDS]
    found = problems(text, project_terms + INDUSTRY_TERMS + list(extra_terms)) + code_host_problems(text)
    return sorted(set(found))


def raise_walk_error(error):
    raise error


def data_skill_files(data_skills=DATA_SKILLS):
    """Yield data-skill files outside caches and vendored upstream copies."""
    for root, dirs, files in os.walk(data_skills, onerror=raise_walk_error):
        # Vendored copies sit at skills/<area>/<skill>/upstream/, as .gitignore says.
        at_skill_root = os.path.dirname(root) == data_skills
        dirs[:] = [d for d in dirs if d not in ("__pycache__", ".git")
                   and not (d == "upstream" and at_skill_root)]
        for name in files:
            path = os.path.join(root, name)
            if not name.endswith(".pyc") and name != ".DS_Store":
                yield path


class DataSkillsAreIndustryNeutral(unittest.TestCase):
    def test_no_data_skill_file_names_one_industry_company_or_project(self):
        found = []
        extra = local_terms()
        paths = list(data_skill_files())
        self.assertIn(GUIDE, paths)
        for path in paths:
            if os.path.splitext(path)[1].lower() in BINARY_EXTENSIONS:
                continue
            # A file that cannot be read as UTF-8 fails the test rather than being skipped.
            with open(path, encoding="utf-8") as f:
                text = f.read()
            for line, kind, match in industry_problems(text, extra):
                found.append((os.path.relpath(path, DATA_SKILLS), line, kind, match))
        self.assertEqual(found, [])

    def test_the_walk_skips_vendored_roots_and_scans_nested_folders(self):
        with tempfile.TemporaryDirectory() as tmp:
            tree = Path(tmp)
            keep = {"model/README.md", "model/references/upstream/notes.md"}
            omit = {"model/upstream/cache.md", "model/__pycache__/fixture.md", "model/test.pyc"}
            for name in keep | omit:
                fixture = tree / name
                fixture.parent.mkdir(parents=True, exist_ok=True)
                fixture.write_text("fixture", encoding="utf-8")
            self.assertEqual({Path(path).relative_to(tree).as_posix()
                              for path in data_skill_files(tmp)}, keep)

    def test_the_walk_refuses_a_missing_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(FileNotFoundError):
                list(data_skill_files(os.path.join(tmp, "missing")))

    def test_the_check_catches_industry_terms_companies_and_project_ids(self):
        kinds = {p[1] for p in industry_problems(
            "a crude unit\nas Valero files\na crack-spread series\noil & gas\nEPM-DEC-001-0001"
            "\nin enterprise-performance-model")}
        self.assertEqual(kinds, {"a refining or oil and gas term", "a company or its filer names",
                                 "a project decision record", "a project's repository or namespace",
                                 "a path into a project repository"})
        self.assertEqual(industry_problems("a public library lends a book; APQC is a crosswalk"), [])

    def test_each_added_pattern_catches_its_term(self):
        for text in ("a crack-spread series", "oil & gas", "oil-and-gas", "a midstream unit", "renewable diesel",
                     "the Renewable Fuel Standard", "RINs", "Pearland", "CIK 0001510295", "CM 1.1.4",
                     "w3id.org/lsc", "enterprise-performance-model"):
            self.assertNotEqual(industry_problems(text), [], text)

    def test_each_project_leak_kind_fails_on_a_planted_example(self):
        # Made-up names only: each shows the shape of a leak the 2026-12-14 audit found, not the leak itself.
        for text, kind in (
                ("as ACME-DEC-012 records", "a project decision record"),
                ("as P-DEC-3 records", "a project decision record"),
                ("as ACME-\nDEC-012 records", "a project decision record"),
                ("see HANDOUTS.md", "a project's intake form or handout"),
                ("the widget-intake folder", "a project's intake form or handout"),
                ("https://www.github.com/someone/private-graph", "a path into a project repository"),
                ("https://api.github.com/repos/someone/private-graph", "a path into a project repository"),
                ("https://raw.githubusercontent.com/someone/private-graph/main/README.md",
                 "a path into a project repository"),
                ("https://github.com/acme-corp/\nprivate-graph", "a path into a project repository"),
                ("https://github.com/acme-widget-factory", "a path into a project repository"),
                ("github.com/ontodev/robot.plugins", "a path into a project repository"),
                ("https://github.com/neo4j//private-graph", "a path into a project repository"),
                ("https://github.com//someone/private-graph", "a path into a project repository"),
                ("https://github.com/\nsomeone/private-graph", "a path into a project repository"),
                ("https://codeload.github.com/someone/private-graph/tar.gz/refs/heads/main",
                 "a path into a project repository"),
                ("https://codeload.github.com/ontodev/robot-internal/zip/main", "a path into a project repository"),
                ("https://objects.githubusercontent.com/someone/private-graph", "a path into a project repository"),
                ("https://gist.github.com/someone/0123abcd", "a path into a project repository"),
                ("https://gist.github.com/neo4j", "a path into a project repository"),
                ("https://api.github.com/users/someone", "a path into a project repository"),
                ("https://api.github.com/orgs/acme-corp", "a path into a project repository"),
                ("https://github.com./someone/private-graph", "a path into a project repository"),
                ("https://github.dev/someone/private-graph", "a path into a project repository"),
                ("https://github.com/neo4j\n/private-graph", "a path into a project repository"),
                ("https://vscode.dev/github/someone/private-graph", "a path into a project repository"),
                ("https://someone.github.io/private-graph/", "a path into a project repository"),
                ("https://github.com/neo4j/neo4j/../../someone/private-graph", "a path into a project repository"),
                ("gh repo clone someone/private-graph", "a path into a project repository"),
                ("https://gitlab.example.com/someone/private-graph", "a path into a project repository"),
                ("https://username.gitlab.io/private-project", "a path into a project repository"),
                ("https://username.gitlab.io", "a path into a project repository"),
                ("https://gitlab.local/group/project", "a path into a project repository"),
                ("gh repo clone --depth 1 someone/private-graph", "a path into a project repository"),
                ("gh repo clone someone/private-graph -- --depth 1", "a path into a project repository"),
                ("run `gh repo clone someone/private-graph` first", "a path into a project repository"),
                ("gh repo clone someone/private-graph, then build", "a path into a project repository"),
                ("(gh repo clone someone/private-graph)", "a path into a project repository"),
                ("run `gh repo clone someone/private-graph`.", "a path into a project repository"),
                ('(see "gh repo clone someone/private-graph").', "a path into a project repository"),
                ('gh repo clone "someone/private-graph".', "a path into a project repository"),
                ("gh repo clone someone/private-graph!", "a path into a project repository"),
                ("gh repo view someone/private-graph?", "a path into a project repository"),
                ("gh repo view --repo=someone/private-graph", "a path into a project repository"),
                ("gh repo view -R=someone/private-graph", "a path into a project repository"),
                ('gh repo view --repo="someone/private-graph"', "a path into a project repository"),
                ("https://github.com/ontodev/robot/%2e%2e/someone/private", "a path into a project repository"),
                ("https://github.com/neo4j%2Fprivate-graph", "a path into a project repository"),
                ("git+ssh://git@github.com:someone/private-graph", "a path into a project repository"),
                ("https://user:token@github.com/someone/private-graph", "a path into a project repository"),
                ("[repo](https://github.com/someone/private-graph#readme)", "a path into a project repository"),
                ("https://bitbucket.org/neo4j/neo4j", "a path into a project repository"),
                ("https://gitlab.com/ontodev/robot", "a path into a project repository"),
                ("in /home/someone", "a path into a project repository"),
                ("Q7-DEC-3 says so", "a project decision record"),
                ("read the release's HANDOUT.md first", "a project's intake form or handout"),
                ("follow HOW-TO-UPDATE.md", "a project's intake form or handout"),
                ("fill in widget-intake/settings.toml", "a project's intake form or handout"),
                ("see form question 1.5", "a project's intake form or handout"),
                ("questions 1.1 to 1.3", "a project's intake form or handout"),
                ("from https://github.com/someone/private-graph", "a path into a project repository"),
                ("git@github.com:someone/private-graph.git", "a path into a project repository"),
                ("https://gitlab.com/team/thing", "a path into a project repository"),
                ("in /Users/someone/work/graph", "a path into a project repository"),
                ("in C:\\Users\\someone", "a path into a project repository"),
                ("in ../domain/model.ttl", "a path into a project repository"),
                ("in business_architecture/x", "a path into a project repository"),
                ("the project's competency-questions.md", "a path into a project repository")):
            with self.subTest(text=text):
                self.assertIn(kind, {k for _, k, _ in industry_problems(text)})

    def test_the_new_kinds_allow_neutral_text(self):
        for text in ("a record such as DEC-001", "templates/intake/candidates.yaml",
                     "templates/competency-questions.md", "https://github.com/neo4j-labs/neosemantics.",
                     "https://github.com/ontodev/robot/releases", "https://docs.github.com/en/actions",
                     "rule 1.2 of release.md", "~/lpg-out/library", "../../ontology/references/release.md",
                     "see ../domain-model.md", "https://example.com/home/page", "https://example.com/Users/guide",
                     "in /Users/Shared/data", "https://github.com/settings/tokens", "https://github.com/neo4j-labs",
                     "https://raw.githubusercontent.com/neo4j-contrib/mcp-neo4j/main/pyproject.toml",
                     "https://github.com/ontodev/robot.git", "a record DEC-001", "the intake step",
                     "https://codeload.github.com/ontodev/robot/tar.gz/refs/heads/main",
                     "https://api.github.com/users/neo4j", "https://api.github.com/rate_limit",
                     "https://docs.github.com/en/repositories/creating", "on github.com: see the page",
                     "https://github.com/", "https://notgithub.com/someone/thing",
                     "https://github.dev/ontodev/robot", "https://github.com/neo4j\n/neo4j",
                     "https://monarch-initiative.github.io/ontogpt/", "gh repo clone ontodev/robot",
                     "gh repo clone --depth 1 ontodev/robot", "https://github.com/ontodev/robot%2Freleases",
                     "gh repo clone ontodev/robot -- --branch feature/setup", "run `gh repo clone ontodev/robot`.",
                     '(see "gh repo clone ontodev/robot").', "gh repo view --repo=ontodev/robot",
                     "gh repo clone --depth=1 ontodev/robot",
                     "a gitlab-runner setting",
                     "templates/intake/ and intake-form fields"):
            with self.subTest(text=text):
                self.assertEqual(industry_problems(text), [])

    def test_local_names_are_read_from_the_untracked_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "terms.txt")
            self.assertEqual(local_terms(path), [])
            with open(path, "w", encoding="utf-8") as f:
                f.write("# names kept out of the skills\n\nWidget Depot # the product\nsecret-graph-repo\n")
            terms = local_terms(path)
            self.assertEqual(len(terms), 2)
            found = industry_problems("built for Widget\nDepot 1.2 in secret-graph-repo", terms)
            self.assertEqual([(line, kind) for line, kind, _ in found], [(1, LOCAL_KIND), (2, LOCAL_KIND)])
            self.assertEqual(industry_problems("a public library", terms), [])

    def test_the_local_file_is_ignored_and_not_tracked_by_git(self):
        root = os.path.dirname(HERE)
        if shutil.which("git") is None or subprocess.run(
                ["git", "-C", root, "rev-parse", "--is-inside-work-tree"], capture_output=True,
                stdin=subprocess.DEVNULL).returncode != 0:
            self.skipTest("git or a git work tree is not available")
        name = os.path.relpath(LOCAL_TERMS_FILE, root)
        ignored = subprocess.run(["git", "-C", root, "check-ignore", "--quiet", "--no-index", name],
                                 stdin=subprocess.DEVNULL)
        self.assertEqual(ignored.returncode, 0, ".gitignore does not ignore " + name)
        tracked = subprocess.run(["git", "-C", root, "ls-files", "--error-unmatch", name], capture_output=True,
                                 stdin=subprocess.DEVNULL)
        self.assertNotEqual(tracked.returncode, 0, name + " is tracked; remove it with git rm --cached")


if __name__ == "__main__":
    unittest.main()
