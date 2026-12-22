"""Match CrossHair's plain --report_all output to reviewed PEP 316 conditions.

The CLI reports a file and line, not a stable property ID. Compare the actual
declarations with a separate inventory before using those locations. Support
only the simple module-level functions and single-line clauses in that inventory.
"""
import ast
from copy import copy
from dataclasses import dataclass
import os
from pathlib import Path
import re
import subprocess
import tempfile
import tomllib


CHECK_ARGS = ("-m", "crosshair", "check", "--per_condition_timeout=10", "--report_all")
TIME_LIMIT = 600  # seconds per invocation


@dataclass(frozen=True)
class Target:
    source: Path
    function: str
    posts: tuple[int, ...]
    arguments: tuple[str, ...]
    returns: str

    @property
    def name(self):
        return f"{self.source.stem}.{self.function}"


def run_command(args, folder, timeout=TIME_LIMIT):
    """Keep verifier diagnostics separate and retain incomplete line endings."""
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8")
    env.pop("PYTHONPATH", None)
    # Disabling writes alone still lets Python read an old same-size .pyc.
    with tempfile.TemporaryDirectory() as cache:
        env["PYTHONPYCACHEPREFIX"] = cache
        run = subprocess.run(args, cwd=folder, env=env, capture_output=True, timeout=timeout)
    return run.returncode, run.stdout.decode("utf-8").replace("\r\n", "\n"), run.stderr.decode("utf-8")


def _clause(text):
    kind, _, expression = text.partition(":")
    if kind not in ("pre", "post") or text.splitlines() != [text]:
        raise ValueError(f"unsupported contract: {text!r}")
    # Compare the parsed expression, including operators and literal values.
    return kind, ast.dump(ast.parse(expression.strip(), mode="eval"))


def _target(path, source, tree, name, expected):
    definitions = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == name]
    if len(definitions) != 1 or not isinstance(expected, list) or not expected or not all(
        isinstance(item, str) for item in expected
    ):
        raise ValueError(f"expected one function and a reviewed signature and conditions for {name}")
    node = definitions[0]
    signature, *clauses = expected
    reviewed = ast.parse(f"def {name}{signature}: pass").body
    actual = copy(node)
    actual.body = [ast.Pass()]
    if len(reviewed) != 1 or ast.dump(actual) != ast.dump(reviewed[0]):
        raise ValueError(f"signature changed for {name}")

    doc = ast.get_docstring(node, clean=False)
    if not doc or (doc + ".").splitlines() != (doc + ".").split("\n"):
        raise ValueError(f"missing contract or ambiguous line breaks for {name}")
    literal = node.body[0].value
    spelling = ast.get_source_segment(source, literal)
    # A join, escape or computed docstring could shift a clause to another line.
    if spelling[:3] not in ('"""', "'''") or spelling != spelling[:3] + doc + spelling[:3]:
        raise ValueError(f"expected a plain triple-quoted docstring for {name}")

    found, posts = [], []
    for line, raw in enumerate(doc.split("\n"), literal.lineno):
        text = raw.strip()
        if not text:
            continue
        if not found and not re.match(r":?(?:pre|post|raises|inv)\b", text):
            continue
        clause = _clause(text)
        found.append(clause)
        if clause[0] == "post":
            posts.append(line)
    if not posts or found != [_clause(c) for c in clauses] or len(set(found)) != len(found):
        raise ValueError(f"missing, changed or repeated conditions for {name}")
    if node.args.vararg or node.args.kwarg or node.args.kwonlyargs:
        raise ValueError(f"expected positional arguments for {name}")
    params = node.args.posonlyargs + node.args.args
    if not node.returns or any(not arg.annotation for arg in params):
        raise ValueError(f"expected type annotations for {name}")
    arguments = tuple(ast.unparse(arg.annotation) for arg in params)
    return Target(path, name, tuple(posts), arguments, ast.unparse(node.returns))


def targets(root, manifest):
    """Read reviewed paths and expressions independently of any verifier output."""
    with manifest.open("rb") as stream:
        files = tomllib.load(stream)
    if not files:
        raise ValueError(f"empty inventory: {manifest}")
    root = root.resolve()
    for relative, functions in files.items():
        path = root / relative
        if (not functions or not isinstance(functions, dict) or path.suffix != ".py"
                or not path.stem.isidentifier() or not path.is_relative_to(root)
                or path.resolve() != path or path.relative_to(root).as_posix() != relative):
            raise ValueError(f"invalid target file or table: {relative}")
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=str(path))
        for name, expected in functions.items():
            yield _target(path, source, tree, name, expected)


def verdict(exit_code: int, diagnostic: bool, complete: bool, refuted: bool) -> str:
    """Classify a complete report separately from a failed or inconclusive process.

    post: (__return__ == "holds") == (exit_code == 0 and not diagnostic and complete and not refuted)
    post: (__return__ == "counterexample") == (exit_code == 1 and not diagnostic and complete and refuted)
    post: __return__ in ("holds", "counterexample", "unclear")
    """
    if complete and not diagnostic:
        if exit_code == 0 and not refuted:
            return "holds"
        if exit_code == 1 and refuted:
            return "counterexample"
    return "unclear"


def covers(expected: tuple[int, ...], seen: list[int]) -> bool:
    """Require a nonempty one-to-one match in either order."""
    unique = set(expected)
    return bool(expected) and len(unique) == len(expected) == len(seen) and unique == set(seen)


def _refuted(target, result):
    # Only the readiness mutants need a refutation. Accept the pinned CLI's
    # complete message for their typed positional arguments and result.
    values = {"bool": r"(?:True|False)", "int": r"(?:0|-?[1-9][0-9]*)"}
    if target.returns not in values or any(arg not in values for arg in target.arguments):
        return False
    args = ", ".join(values[arg] for arg in target.arguments)
    pattern = (rf"error: false when calling {re.escape(target.function)}\({args}\) "
               rf"\(which returns {values[target.returns]}\)\n")
    return re.fullmatch(pattern, result) is not None


def classify(target, exit_code, stdout, stderr):
    """Accept exactly one result for each expected location from this invocation."""
    prefix = f"{target.source}:"
    seen = []
    failure = None
    for message in stdout.splitlines(keepends=True):
        location, sep, result = message.removeprefix(prefix).partition(": ")
        if (not message.startswith(prefix) or not sep
                or not re.fullmatch(r"[1-9][0-9]*", location) or not message.endswith("\n")):
            return "unclear", f"unexpected or partial line: {message!r}"
        seen.append(int(location))
        if result == "info: Confirmed over all paths.\n":
            continue
        if not _refuted(target, result):
            return "unclear", message
        if failure is None:
            failure = result.removeprefix("error: ").strip()
    complete = covers(target.posts, seen)
    state = verdict(exit_code, bool(stderr), complete, failure is not None)
    if state == "counterexample":
        return state, failure
    if not complete:
        return state, f"expected lines {target.posts}, got {seen}"
    return state, stderr or stdout
