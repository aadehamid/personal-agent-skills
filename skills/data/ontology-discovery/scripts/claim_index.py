#!/usr/bin/env python3
"""Write a project's index of claims from the report of a trace, so that no sentence about the claims is kept by hand.
Nothing here approves anything.

    uv run --no-project --python=">=3.11" python claim_index.py --packets PACKETS.json
    uv run --no-project --python=">=3.11" python claim_index.py --packets PACKETS.json --write INDEX.md
    uv run --no-project --python=">=3.11" python claim_index.py --packets PACKETS.json --check INDEX.md

PACKETS is the report that trace_claim.py writes with --claims (ontology-traces/1). Trace every claim of the project
first, to a new report each time: the index is as current as that report, and as complete as the claims it was given.

The index is Markdown. It gives:
  - the number of claims with each disposition, and which they are;
  - each claim with its disposition, who marked it, the sources it cites, whether it has an exception, and the number of
    contrary passages and of passages that are not verified, with how many of these are withheld;
  - each source with all the claims that cite it, and those among them that cite it as contrary evidence. For a PDF and a
    PowerPoint file it gives the pages or slides that hold a cited passage. The file's chapters are not in the report.
A compiled copy also names its original. A withheld passage names no source, here as in the packet. A mark that is not
for what the packet shows is given as out of date, and one for another disposition gives that disposition.

This tool reads no source, so it cannot screen the index for restricted text as the trace screens its report. When the
sources record holds restricted material, a person with access looks at the index before it is shared.

It trusts that report. It refuses a file that is not one, but it does not look for every change that somebody could make
to a report by hand, so run the trace and this tool one after the other.

Without an option the index is printed. --write writes it to a new file, or over an earlier index. An index
starts with a line of its own and ends with the sha256 of the lines above it, so another file and an edited index are
kept. Somebody who computes that digest for a text of their own is not stopped.
--check compares a file with the index and writes nothing; line ends do not count.

Exit codes: 0 done, or the file is the current index; 1 the file is not the current index; 2 invalid input, a file that
cannot be read or written, or a file to replace that is not an unedited index: nothing is replaced.
"""
import hashlib
import json
import os
import re
import stat
import sys
import tempfile
from pathlib import Path

if str(Path(__file__).parent) not in sys.path:     # also when this file is run or loaded by its path
    sys.path.insert(0, str(Path(__file__).parent))
import trace_claim as tc  # noqa: E402

FIRST = "<!-- Written by claim_index.py from the report of a trace. Do not edit it: write it again. -->"
LIMIT = 256 << 20
NONE = "-"      # no id: an id starts with a letter or a digit
PAGE = re.compile(r"\b(page|slide)s? (\d+(?:, \d+)*)\b")     # "comment 1 on page 3", "slides 1, 2"


def plain(text):
    """A text as one line of Markdown that shows its characters, and a control or format character as its code. Two texts
    never give the same line."""
    return tc.visible(re.sub(r"([\\`*_\[\]<>|&#~])", r"\\\1", text))


def ident(value):
    """An id as Markdown: an underscore that is not between two letters or digits could start or end emphasis."""
    if not tc.ID.fullmatch(value):
        raise ValueError
    return re.sub(r"(?<![A-Za-z0-9])_|_(?![A-Za-z0-9])", r"\\_", value)


def marked(claim):
    mark = claim.get("mark")
    if not mark:
        return NONE
    notes = ([] if mark["current"] else ["out of date"]) + (
        [f"as {mark['disposition']}"] if mark["disposition"] != claim["disposition"] else [])
    return plain(f"{mark['by']}, {mark['date']}" + (f" ({', '.join(notes)})" if notes else ""))


def listed(ids):
    return ", ".join(map(ident, ids)) or NONE


def spans(numbers):
    """1, 2, 3, 7 as "1-3, 7"."""
    out = []
    for n in sorted(numbers):
        if out and n == out[-1][1] + 1:
            out[-1][1] = n
        else:
            out.append([n, n])
    return ", ".join(str(a) if a == b else f"{a}-{b}" for a, b in out)


def table(head, rows):
    return ["| " + " | ".join(head) + " |", "|" + " --- |" * len(head), *("| " + " | ".join(r) + " |" for r in rows)]


def index(packets):
    """The lines of the index."""
    by, rows, sources = {d: [] for d in tc.DISPOSITIONS}, [], {}
    for packet in packets:
        claim, passages = packet["claim"], tc.passages(packet)
        cid = claim["id"]
        by[claim["disposition"]].append(cid)
        cited = {}
        for where, item in passages:
            if item["status"] == "withheld":
                continue
            loc, against = item["locator"], where.startswith("contrary")
            source = sources.setdefault(loc["source"], {"for": {}, "against": {}, "places": {}})
            source |= {"title": loc["title"], "version": loc["version"], "from": item.get("compiled_from", {}).get("source")}
            source["for"][cid] = cited[loc["source"]] = True
            if against:
                source["against"][cid] = True
            for place in loc.get("places", ()):
                for kind, numbers in PAGE.findall(place):
                    source["places"].setdefault(kind, set()).update(map(int, numbers.split(", ")))
        withheld = sum(item["status"] == "withheld" for _, item in passages)
        if not packet["basis"] or packet["withheld"] != withheld or [s["id"] for s in packet["sources"]] != sorted(cited):
            raise ValueError        # not what a trace writes
        rows.append([ident(cid), claim["disposition"], marked(claim), listed(cited), "yes" if packet["exception"] else "no",
                     str(len(packet["contrary"])), str(len(tc.unverified(packet))),
                     str(withheld)])
    if len({row[0] for row in rows}) != len(rows) or not rows:
        raise ValueError
    out = [FIRST, "# Claims", "", f"{len(packets)} claim{'s' * (len(packets) != 1)}. This index approves none of them.", "",
           "## By disposition", "", *table(["Disposition", "Claims", "Which"], [[d, str(len(ids)), listed(ids)] for d, ids in by.items()]),
           "", "## Each claim", "",
           *table(["Claim", "Disposition", "Marked by", "Sources", "Exception", "Contrary passages",
                   "Passages not verified", "Of these, withheld"], rows), "", "## By source", ""]
    if not sources:
        return [*out, "No passage of a source is shown."]
    return out + table(["Source", "Title", "Version", "Cited by", "Cited as contrary evidence by", "Pages or slides cited"], [
        [ident(sid) + (f" (a copy of {ident(s['from'])})" if s["from"] else ""), plain(s["title"]), plain(s["version"]), listed(s["for"]),
         listed(s["against"]), "; ".join(f"{kind}s {spans(n)}" for kind, n in s["places"].items()) or NONE]
        for sid, s in sorted(sources.items())])


def sealed(lines):
    """The lines with the line that proves them."""
    digest = hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()
    return [*lines, "", f"<!-- sha256 of the lines above: {digest} -->"]


def read(path, what):
    try:
        return tc.read_regular(path, LIMIT).decode("utf-8")
    except (OSError, ValueError):
        raise tc.Invalid(f"the {what} cannot be read") from None


def read_packets(path):
    try:
        report = json.loads(read(path, "report of the trace"))
        if report["report"] != tc.PACKETS_VERSION:
            raise ValueError
        return sealed(index(report["claims"]))
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
        raise tc.Invalid("the report is not one that trace_claim.py writes with --claims") from None


def write(path, text):
    """Replace an unedited index of this tool, or make a new file. A failed write leaves the earlier index as it was. It
    expects that nothing else writes the file meanwhile."""
    if len(text.encode("utf-8")) > LIMIT:
        raise tc.Invalid("the index is larger than this tool reads; nothing is replaced")
    for _ in range(40):     # the link stays, and the file it leads to is the index
        if not os.path.islink(path):
            break
        # Not realpath: it would drop "missing/.." from a link that leads nowhere, and so reach another file.
        path = os.path.join(os.path.dirname(path), os.readlink(path))
    new = not os.path.lexists(path)
    if not new:
        old = tc.split_lines(read(path, "index"))
        if old[:1] != [FIRST] or old != sealed(old[:-2]):
            raise tc.Invalid("the file to write exists and is not an index as this tool wrote it: it is another file, or "
                             "somebody edited it; move what you want to keep, delete the file and run this again; "
                             "nothing is replaced")
        if not os.access(path, os.W_OK):
            raise tc.Invalid("the index is read-only; nothing is replaced")
    made, begun = None, False
    try:
        if new:
            with open(path, "xb"):      # refuses a file that appeared meanwhile
                begun = True
        # The file is there by now, so its folder is too. abspath would drop "link/.." before it follows the link.
        folder = os.path.realpath(os.path.dirname(path) or ".", strict=True)
        with tempfile.NamedTemporaryFile("wb", dir=folder, delete=False) as f:
            made = f.name
            f.write(text.encode("utf-8"))
        os.chmod(made, stat.S_IMODE(os.stat(path).st_mode))      # the earlier file's, or what a new file gets here
        os.replace(made, path)
    except OSError:
        if made and os.path.exists(made):
            os.unlink(made)
        if begun:
            os.unlink(path)         # the empty file of this run
        raise tc.Invalid("the index cannot be written; nothing is replaced") from None


class Arguments(tc.Arguments):
    needs = "--packets with one path, and at most one of --write and --check with one path"


def main(argv=None):
    parser = Arguments(description=__doc__.splitlines()[0])
    parser.add_argument("--packets", required=True)
    which = parser.add_mutually_exclusive_group()
    which.add_argument("--write")
    which.add_argument("--check")
    for stream in (sys.stdout, sys.stderr):   # the same text on every host
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    args = parser.parse_args(argv)
    try:
        lines = read_packets(args.packets)
        text = "".join(line + "\n" for line in lines)
        if args.write is not None:
            write(args.write, text)
            print("the index is written")
        elif args.check is not None:
            if tc.split_lines(read(args.check, "index")) != lines:
                print("OUT OF DATE: the file is not the index of these claims; write it again with --write")
                return 1
            print("the index is current")
        else:
            sys.stdout.write(text)
    except tc.Invalid as exc:
        print(f"ERROR {tc.visible(str(exc))}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
