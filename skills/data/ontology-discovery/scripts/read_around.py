#!/usr/bin/env python3
"""Print the text around each passage that a claim cites, so that a drafter or a reviewer reads the same context. It reads
the files, writes none, and judges nothing.

    uv run --no-project --python=">=3.11" python read_around.py --sources SOURCES.toml --claims PATH [PATH ...]
    a PDF source also needs: --with pypdf==7.4.2

SOURCES and the claims are those of trace_claim.py. For each claim it prints the statement, the inference and the
exception, then each passage with its status and these lines of its source:
  - the ten lines before the passage, the passage (marked >) and the fifteen lines after it;
  - in a text file, the headings above it (lines that start with #) and the first paragraph of its section, or
    of the file when no heading stands above it;
  - in a table, the first row, the whole row, and the paragraph under the table. A table is one in a Word or PowerPoint
    file, or lines of a text file that start with |.
Blank lines are not printed. What it cannot find is left to the reader: the headings and tables of a PDF, the headings of
a Word file, notes under a table after the first paragraph there, and the footnotes and endnotes that belong to the
lines.

A line is not printed when it is restricted, takes part in a repeat of restricted text or of a restricted name, or cannot
be read. Then that
passage prints no line numbers, and a note says that something may be missing but not where. Any such line above the
passage may be a heading, up to the nearest heading with one #, so it counts too. The numbers of other passages can still
narrow down where such a line is.

A withheld passage prints no line and no source. The lines around a passage are not printed either when the file is not
the one recorded, the cited lines run past its end or cannot be read, or a compiled copy differs from its original. A
claim whose own words repeat restricted material is refused, as in trace_claim.py. When a Word, PowerPoint, email, PDF or
WebVTT file has parts that were not read, such as a formula or a picture, the output says so after the claim.

Exit codes: 0 every line around every passage is printed; 1 some are not, or may not be, and the output says for which
passages, or a file has words within its text that were not read, such as a formula; 2 invalid input: only the errors
are printed.
"""
import re
import sys
from pathlib import Path

if str(Path(__file__).parent) not in sys.path:     # also when this file is run or loaded by its path
    sys.path.insert(0, str(Path(__file__).parent))
import documents  # noqa: E402
import extract as ex  # noqa: E402
import trace_claim as tc  # noqa: E402

BEFORE, AFTER = 10, 15
CELL = re.compile(r"(?:hidden |deleted |words in |text box at )*(.*?table \d+), row (\d+), column \d+")
MISSING = ("  Some lines here may be withheld, or cannot be read, so these lines have no numbers. Write in open_points that "
           "not all of the text around the passage was read.")


class Lines:
    """A document as extract.repeating_lines reads it: line n, from 1, with its unreadable bytes as spaces."""

    def __init__(self, doc):
        self.line = lambda n: doc.loose[n - 1]


def hidden_lines(doc, source, names, runs):
    """The lines that may not be printed or cannot be read."""
    hidden = {n for n, line in enumerate(doc.lines, 1) if line is None or tc.overlaps((n, n), source["ranges"])}
    name_runs = {tuple(tc.words(name)) for _, name in names} - {()}
    for first, last in ex.permitted_runs(len(doc.lines), source["ranges"]):
        hidden |= ex.repeating_lines(Lines(doc), first, last, runs | name_runs, names)
    return hidden


def paragraph(lines, n):
    """The lines of the paragraph that starts at the first line with text from n on. An unknown line may end a paragraph
    or not, so the paragraph goes on to a line that is known to end it."""
    while n <= len(lines) and lines[n - 1] is not None and not lines[n - 1].strip():
        n += 1
    out = []
    while n <= len(lines) and (lines[n - 1] is None or lines[n - 1].strip()):
        if out and lines[n - 1] is not None and ex.HEADING.match(lines[n - 1]):
            break
        out.append(n)
        n += 1
    return out


def section(lines, first):
    """The headings above a line, the first paragraph under the nearest one or, without one, of the file, and
    each unknown line that may be a heading."""
    out, level = [], None
    for n in range(first, 0, -1):
        line = lines[n - 1]
        if line is None:
            out.append(n)
        elif ex.HEADING.match(line):
            depth = len(line.strip()) - len(line.strip().lstrip("#"))
            if level is None or depth < level:
                out += [n, *paragraph(lines, n + 1)] if level is None else [n]
                level = depth
        if level == 1:
            break
    return out if level else [*out, *paragraph(lines, 1)]


def sections(lines, first, last):
    """The section of a passage, and the first paragraph under each heading within the passage."""
    out = set(section(lines, first))
    for n in range(first, last + 1):
        if lines[n - 1] is not None and ex.HEADING.match(lines[n - 1]):
            out.update(paragraph(lines, n + 1))
    return out


def number(cell):
    """The number of a cell's table. A table within a cell has a higher one than the table around it."""
    return int(cell[0].rsplit(" ", 1)[1])


def tables(lines, places, first, last):
    """For each table that the passage touches: its first row, the rows of the passage and the paragraph under it. An
    unknown line may be a row, so a table goes on over it. A table within a cell is a part of that cell's row, so a passage in it
    also gives the rows around it."""
    out = set()
    if not places:
        def inside(n):
            return 1 <= n <= len(lines) and (lines[n - 1] is None or lines[n - 1].lstrip().startswith("|"))
        for n in range(first, last + 1):
            if lines[n - 1] is not None and inside(n):
                top = end = n
                while inside(top - 1):
                    top -= 1
                while inside(end + 1):
                    end += 1
                out |= {m for m in range(top, end + 1) if lines[m - 1] is None}
                out |= {next(m for m in range(top, end + 1) if lines[m - 1] is not None), n, *paragraph(lines, end + 1)}
        return out
    cells = {n: found.groups() for n, place in enumerate(places, 1) if place and (found := CELL.match(place))}
    cited, by_table = [n for n in range(first, last + 1) if n in cells], {}
    for n, cell in cells.items():
        by_table.setdefault(cell[0], []).append(n)
    for table, within in by_table.items():
        def inner(n):       # a line between or in the tables within this one; a table right after it cannot be told from these
            return 1 <= n <= len(lines) and (lines[n - 1] == "" or n in cells and number(cells[n]) > number((table,)))
        before, after = within[0] - 1, within[-1] + 1
        while inner(before):
            before -= 1
        while inner(after):
            after += 1
        touched = [n for n in cited if before < n < after]       # its own cells, and those of the tables within it
        if not touched:
            continue
        rows = []           # [row, its first line, its last line]
        for n in within:
            if rows and rows[-1][0] == cells[n][1]:
                rows[-1][2] = n
            else:
                rows.append([cells[n][1], n, n])
        # The places do not say to which of two rows a table between them belongs, so it is printed with either.
        for i in range(len(rows)):
            span = range(rows[i - 1][2] + 1 if i else before + 1, rows[i + 1][1] if i + 1 < len(rows) else after)
            if i == 0 or any(n in span for n in touched):
                out.update(span)
        out.update(paragraph(lines, after))
    return out


def around(lines, places, first, last):
    """The numbers of the lines to print for a passage. An unknown line among them means that something may be missing. It
    is judged by its place alone, never by what it holds."""
    near = range(max(1, first - BEFORE), min(len(lines), last + AFTER) + 1)
    return sorted({*near, *([] if places else sections(lines, first, last)), *tables(lines, places, first, last)})


def passage_text(where, item, doc, known, names, runs):
    """The printed lines of one passage, and whether all of them could be printed. known: the document's lines, with None
    for each one that may not be printed or cannot be read."""
    if item["status"] == "withheld":
        return [f"{where}: withheld; nothing is printed"], False
    sid, (first, last), status = item["locator"]["source"], item["locator"]["lines"], item["status"]
    if status not in ("verified", "mismatch"):
        return [f"{where}: {sid}, {status}", f"  The text around it is not printed: {item['reason']}"], False
    wanted = around(known, doc.places, first, last)
    shown = [n for n in wanted if (known[n - 1] or "").strip()]
    whole = None not in (known[n - 1] for n in wanted)
    head = f"{where}: {sid}, {f'lines {first}-{last}, ' if whole else ''}{status}"
    if tc.repeated(" ".join(known[n - 1] for n in shown), names, runs):    # words that meet once a line is left out
        return [head, "  The text around it is not printed: a person with access must read it."], False
    out, previous = [head], None
    for n in shown:
        place = doc.places[n - 1] if whole and doc.places else None
        if place and place != previous:
            out.append(f"         [{place}]")
        previous = place
        out.append(f"  {'>' if first <= n <= last else ' '} {f'{n:5}  ' if whole else ''}{known[n - 1]}")
    return (out if whole else [*out, MISSING]), whole


def run(sources_path, claim_paths):
    sources = tc.read_sources(sources_path)
    files, errors = tc.claim_files(claim_paths)
    claims, ids = [], {}
    for i, path in enumerate(files, 1):
        try:
            claims.append((i, tc.read_claim(path, sources)))
        except tc.Invalid as exc:
            errors.append(f"claim {i} of {len(files)}: {exc}")
            continue
        if ids.setdefault(claims[-1][1]["id"], i) != i:
            errors.append(f"claim {i} of {len(files)}: it has the same id as claim {ids[claims[-1][1]['id']]}")
    docs = {sid: tc.Document(s) for sid, s in sources.items()}
    names, runs = tc.restricted_material(sources, docs)
    out, complete, known = [], True, {}
    for i, claim in claims:
        try:
            packet = tc.examine(claim, sources, docs, names, runs)
        except tc.Invalid as exc:
            errors.append(f"claim {i} of {len(files)}: {exc}")
            continue
        out.append(f"CLAIM {claim['id']}: {claim['statement']}")
        if claim["inference"]:
            out.append(f"inference: {claim['inference']}")
        if claim["exception"]:
            out.append(f"exception: {claim['exception']['statement']}")
        cited = {}
        for where, item in tc.passages(packet):
            sid = item["locator"]["source"] if "locator" in item else None
            if sid and sid not in known:
                hidden = hidden_lines(docs[sid], sources[sid], names, runs)
                known[sid] = [None if n in hidden else line for n, line in enumerate(docs[sid].lines, 1)]
            lines, whole = passage_text(where, item, docs.get(sid), known.get(sid), names, runs)
            out += ["", *lines]
            complete = complete and whole
            if sid and docs[sid].reading:
                cited[sid] = docs[sid].reading
        for sid, reading in cited.items():
            left_out = documents.leftovers(reading)
            if left_out:
                out += ["", f"{sid}: parts of the file were not read ({'; '.join(left_out)}); look at them in the file"]
            complete = complete and not reading.holes
        out.append("")
    if errors:
        raise tc.Invalid("\n".join([*errors, "claims are counted in the order given, the files of a folder by name"]))
    # The claims' words and each passage's lines are screened above. The rest is this tool's own wording.
    return (0 if complete else 1), "".join(tc.visible(line) + "\n" for line in out)


class Arguments(tc.Arguments):
    needs = "--sources with one path and --claims with one or more"


def main(argv=None):
    parser = Arguments(description=__doc__.splitlines()[0])
    parser.add_argument("--sources", required=True)
    parser.add_argument("--claims", nargs="+", action="extend", required=True)
    for stream in (sys.stdout, sys.stderr):   # the same text on every host
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    args = parser.parse_args(argv)
    try:
        code, text = run(args.sources, args.claims)
    except tc.Invalid as exc:
        for line in str(exc).split("\n"):
            print(f"ERROR {tc.visible(line)}", file=sys.stderr)
        return 2
    sys.stdout.write(text)
    return code


if __name__ == "__main__":
    sys.exit(main())
