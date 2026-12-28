#!/usr/bin/env python3
"""Read a Word, PowerPoint, email, PDF or transcript file as numbered lines, each with its place in the original, so that a claim
can quote it. The file is only read. Nothing here approves anything.

    uv run --no-project --python=">=3.11" python documents.py --file FILE --format docx [--include comments,notes]
    uv run --no-project --python=">=3.11" python documents.py --sources SOURCES.toml --source ID --lines NEW.txt
    a PDF also needs: --with pypdf==7.4.2

The first form prints the fields that the sources record (ontology-sources/1, see trace_claim.py) needs for the file,
and counts what the reading leaves out. It prints none of the file's words. The second form writes the reading of a
recorded, permitted source as a new text file: each line's number, its place and its text. The lines that the record
restricts are left out of it.

The record of an original or an interview gets these fields:
  format    docx, pptx, eml, pdf or vtt (a transcript with times, WebVTT)
  reading   the sha256 of the reading: every line, its place, and what was left out. A reader that would give other
            lines gives another digest, and then no line of the record or of a claim is trusted
  include   optional, a list of the parts that a reader of the file does not see at once and that this audience may
            see: comments; notes (a slide's speaker notes); hidden (hidden words, shapes and slides, and the text of a
            PDF page that holds invisible text); deleted (words that a tracked change removed)
The lines in a claim, and restricted_lines, are lines of the reading.

What is a line: a paragraph, a table cell, a header field or a line of an email, a line of a PDF page or of a
transcript. A blank line stands between the parts of a file, so words from two paragraphs never read as one
sentence. Spacing is normalized.
  docx  the text as it stands when every tracked change is accepted, then footnotes, endnotes, and the page headers and
        footers that a section uses. The file does not say how many pages it has, so the place of a header names the
        pages it is for. A column is counted as it stands on the page, so a wide cell takes several
  pptx  the slides in their order, each shape in the order of the file, which can differ from the order on the screen,
        then the words that the slides take from their layouts and masters
  eml   From, To, Cc, Subject and Date, then the plain text of the message
  pdf   the text layer of each page, in the order that pypdf gives it
  vtt   what is said, with the time at which it starts. A speaker's name is a line of its own, so a name to withhold is
        found as any other word is

Left out and counted, never dropped in silence: the parts above that include does not name; pictures, charts, drawings,
formulas and embedded files; an email's HTML version and its attachments; PDF pages without text, which are
usually scans; what pypdf warns that it did not read; form fields; a transcript's notes, and a cue that ends before it
starts. What is left out of a restricted source is still compared with the packet, one part at a time, as far as it is
text: a comment, a hidden slide, an attached text or email. An attached Word or PDF file is not opened, a picture is not
read, and a part of one word is not compared. The tracer then asks a person with access to look.
When something is missing within the text itself, such as a formula, a compiled copy of the file cannot be
checked. The numbers that Word gives to headings and list items are not in the file's text, so they are not in the
reading. A PDF page counts as one with invisible text when the file switches a layer off, or the page uses text without
ink, without size or without opacity. Words that are covered, masked, off the page or in the colour of the page cannot
be told from others.

A picture of words is not read here. A machine's reading of a scan is a compiled copy in the sources record, and what
it says stays unresolved until a person compares it with the page.

No network is used. The limits on size stop a file that is too large to read; they do not make a hostile file safe.

Exit codes: 0 done; 2 invalid input, a file that cannot be read, or an existing output: nothing is written; 3 the file
is a PDF and pypdf is missing: record its quotes by hand, with the page, and say that they are unresolved.
"""
import argparse
import collections
import email
import email.policy
import hashlib
import html
import io
import json
import logging
import posixpath
import re
import sys
import unicodedata
import urllib.parse
import xml.etree.ElementTree as ET
import zipfile

LOADED = sys._getframe().f_code     # terms.py of ontology-discovery takes the version of this script from it

FORMATS = ("docx", "pptx", "eml", "pdf", "vtt")
PARTS = ("comments", "notes", "hidden", "deleted")
READING_VERSION = "ontology-reading/1"
PYPDF = "7.4.2"
UNPACKED_LIMIT = 64 << 20      # the file's parts once unpacked
DEPTH_LIMIT = 200              # tables in tables, groups in groups
LINE_LIMIT = 200_000
CHAR_LIMIT = 200_000           # in one line, which is one paragraph
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
P = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
M = "{http://schemas.openxmlformats.org/officeDocument/2006/math}"
MC = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"
XML_SPACE = "{http://www.w3.org/XML/1998/namespace}space"


class Unreadable(Exception):
    """The file cannot be read as its format. The message never quotes the file."""


class Missing(Unreadable):
    """The optional library for this format is not installed."""


class Reading:
    """The lines of a file, the place of each, and what was left out. A line is None when the file does not say how to
    read all of it; loose then still holds the words that can be read, for spotting restricted ones. unread holds the
    words of what was left out, as far as they can be read, for the same use only. holes counts what is missing within
    the text itself. within gives for each table of a Word file the place that it stands in, such as a cell of another
    table; it is no part of the digest."""

    def __init__(self, include=()):
        self.include, self.lines, self.places = frozenset(include), [], []
        self.loose = []
        self.left_out = collections.Counter()
        self.unread, self.holes = [], 0
        self.within = {}

    def add(self, text, place, apart=True):
        """One line, unless it holds no text."""
        if len(text) > CHAR_LIMIT:
            raise Unreadable(f"a paragraph or line of it is longer than {CHAR_LIMIT} characters")
        text = " ".join(text.split())
        if not text:
            return
        loose = self.loosened(text)
        if apart and self.lines:
            self.lines.append("")
            self.loose.append("")
            self.places.append(None)
        self.lines.append(text if loose == text else None)
        self.loose.append(loose)
        self.places.append(place)
        if len(self.lines) > LINE_LIMIT:
            raise Unreadable(f"it holds more than {LINE_LIMIT} lines")

    @staticmethod
    def loosened(text):
        """The text with a space for each character that stands for nothing."""
        return "".join(" " if unicodedata.category(ch) in ("Cc", "Co", "Cn", "Cs") or ch == "\ufffd" else ch
                       for ch in text)

    def leave(self, what, *texts, hole=False):
        """Count something that is not read. texts: the passages in it that can be read. hole: it stands within the
        text."""
        self.left_out[what] += 1
        self.holes += hole
        self.unread += [self.loosened(text) for text in texts if text.strip()]

    def part(self, kind, what, text, place):
        """A line of a part that readers do not see at once: read when the record includes it, counted otherwise."""
        if text.strip():
            if kind in self.include:
                self.add(text, place)
            else:
                self.leave(what, text)

    def digest(self):
        content = [READING_VERSION, sorted(self.include), list(zip(self.places, self.lines)),
                   sorted(self.left_out.items())]
        return hashlib.sha256(json.dumps(content, ensure_ascii=True, separators=(",", ":")).encode()).hexdigest()


# The parts of an Office file.

def tree(raw):
    """The XML of one part. A document type declaration, which can define entities, is refused."""
    class Builder(ET.TreeBuilder):
        def doctype(self, name, pubid, system):
            raise Unreadable("a part of it declares a document type, which Office files never do")
    parser = ET.XMLParser(target=Builder())
    try:
        parser.feed(raw)
        return parser.close()
    except (ET.ParseError, ValueError, LookupError):
        raise Unreadable("a part of it is not valid XML") from None


class Package:
    """The parts of a zipped Office file and the relationships between them."""

    def __init__(self, raw):
        try:
            self.zip = zipfile.ZipFile(io.BytesIO(raw))
        except (zipfile.BadZipFile, ValueError, OSError, NotImplementedError):
            raise Unreadable("it is not an Office file, or it is protected by a password") from None
        self.names = self.zip.namelist()
        if len({n.lower() for n in self.names}) != len(self.names):
            raise Unreadable("it holds two parts with one name")
        self.left = UNPACKED_LIMIT

    def read(self, name):
        try:
            with self.zip.open(name) as f:
                raw = f.read(self.left + 1)
        except (KeyError, zipfile.BadZipFile, OSError, EOFError, RuntimeError, NotImplementedError, ValueError):
            raise Unreadable("a part of it is missing or damaged") from None
        except Exception as exc:       # zlib.error has no common base with the others
            raise Unreadable(f"a part of it is damaged ({type(exc).__name__})") from None
        self.left -= len(raw)
        if self.left < 0:
            raise Unreadable(f"it unpacks to more than {UNPACKED_LIMIT} bytes")
        return raw

    def xml(self, name, root):
        found = tree(self.read(name))
        if found.tag != root:
            raise Unreadable("a part of it is not of the expected kind; a file saved as 'Strict Open XML' must be saved "
                             "as an ordinary one")
        return found

    def links(self, name):
        """The relationships of a part: id -> (kind, the part it names), without links to the outside."""
        folder, base = posixpath.split(name)
        rels = posixpath.join(folder, "_rels", base + ".rels")
        if rels not in self.names:
            return {}
        out = {}
        for rel in tree(self.read(rels)):
            if rel.get("TargetMode") != "External":
                target = urllib.parse.unquote(rel.get("Target") or "")
                out[rel.get("Id")] = (posixpath.basename(rel.get("Type") or ""),
                                      posixpath.normpath(posixpath.join("/", folder, target)).lstrip("/"))
        return out

    def main(self):
        found = [part for kind, part in self.links("").values() if kind == "officeDocument"]
        if len(found) != 1:
            raise Unreadable("it does not name one main part")
        return found[0]


def on(element):
    """Whether a switch such as <w:vanish/> is on; None when it is absent."""
    return None if element is None else element.get(W + "val", "true") not in ("0", "false", "off")


# Word.

class Word:
    PASS = {W + t for t in ("ins", "moveTo", "hyperlink", "smartTag", "sdt", "sdtContent", "fldSimple", "customXml",
                            "dir", "bdo", "ruby", "rubyBase")}
    GONE = {W + "del", W + "moveFrom"}
    SPACE = {W + "tab", W + "br", W + "cr", W + "ptab"}
    BLOCKS = {W + "p", W + "tbl"}

    def __init__(self, raw, reading):
        self.package, self.out = Package(raw), reading
        self.main = self.package.main()
        body = self.package.xml(self.main, W + "document").find(W + "body")
        if body is None:
            raise Unreadable("its main part has no body")
        self.links = self.package.links(self.main)
        self.concealed = 0        # how many hidden things around the words being read hide them too
        self.read_styles()
        self.notes = {"footnote": [], "endnote": []}      # the notes in the order that the text refers to them
        self.paragraphs = self.tables = 0
        self.blocks(body, "", False)
        for kind in ("footnote", "endnote"):
            self.read_notes(kind)
        sections = [s for p in body.iter(W + "pPr") for s in p.iterfind(W + "sectPr")] + body.findall(W + "sectPr")
        even = any(on(el) for el in self.linked("settings", W + "settings") if el.tag == W + "evenAndOddHeaders")
        for kind in ("header", "footer"):
            self.read_edges(sections, kind, even)
        for n, comment in enumerate(self.linked("comments", W + "comments"), 1):
            text = self.all_text(comment)
            reading.part("comments", "comment", text, f"comment {n}")

    def linked(self, kind, root):
        """The children of the one part of this kind, or nothing."""
        found = [part for k, part in self.links.values() if k == kind]
        return list(self.package.xml(found[0], root)) if found else []

    def read_styles(self):
        """What each style says about hidden words, with the styles it is based on, and the styles that apply where
        the text names none."""
        own, base, self.default, self.usual = {}, {}, False, {}
        for s in self.linked("styles", W + "styles"):
            if s.tag == W + "docDefaults":
                self.default = on(s.find(f"{W}rPrDefault/{W}rPr/{W}vanish")) or False
            elif s.tag == W + "style":
                if s.get(W + "default") in ("1", "true", "on"):
                    self.usual[s.get(W + "type")] = s.get(W + "styleId")
                if s.get(W + "type") == "table":     # it can hide the words of some rows only: then they all count
                    own[s.get(W + "styleId")] = any(on(v) for v in s.iter(W + "vanish")) or None
                else:
                    own[s.get(W + "styleId")] = on(s.find(f"{W}rPr/{W}vanish"))
                parent = s.find(W + "basedOn")
                base[s.get(W + "styleId")] = None if parent is None else parent.get(W + "val")
        self.styles = {}
        for sid in own:
            at, seen = sid, set()
            while at in own and at not in seen and own[at] is None:
                seen.add(at)
                at = base[at]
            self.styles[sid] = own.get(at) or False

    def style_hides(self, kind, element, path):
        """Whether the style that an element names, or else the usual one of this kind, hides words."""
        named = element.find(path)
        return self.styles.get(self.usual.get(kind) if named is None else named.get(W + "val"), False)

    def hidden(self, run, paragraph):
        """Whether the words of a run are hidden: its own setting, or else its styles'. Two styles that both hide
        cancel each other, as the format says."""
        if self.concealed:
            return True
        own = on(run.find(f"{W}rPr/{W}vanish"))
        if own is not None:
            return own
        by_style = (self.style_hides("character", run, f"{W}rPr/{W}rStyle")
                    + self.style_hides("paragraph", paragraph, f"{W}pPr/{W}pStyle"))
        return by_style == 1 or (self.default and not by_style)

    def conceal(self, hides, read, *args):
        """Read something, whose words are hidden when hides says so."""
        self.concealed += bool(hides)
        read(*args)
        self.concealed -= bool(hides)

    def blocks(self, parent, where, gone, depth=0):
        """The paragraphs and tables of a body, a cell or a text box. where: the place around them. gone: a tracked
        change removed them."""
        if depth > DEPTH_LIMIT:
            raise Unreadable("its parts are nested too deeply")
        for el in parent:
            if el.tag == W + "p":
                self.paragraphs += not where
                self.paragraph(el, where or f"paragraph {self.paragraphs}", gone, depth)
            elif el.tag == W + "tbl":
                self.tables += 1
                self.out.within[f"table {self.tables}"] = where
                self.conceal(self.style_hides("table", el, f"{W}tblPr/{W}tblStyle"), self.table, el,
                             f"table {self.tables}", gone, depth)
            elif el.tag in self.PASS or el.tag in self.GONE:
                self.blocks(el, where, gone or el.tag in self.GONE, depth + 1)
            elif el.tag == MC + "AlternateContent":
                self.blocks(self.choice(el), where, gone, depth + 1)
            elif el.tag == W + "altChunk":
                self.out.leave("embedded document", hole=True)
            else:
                self.unknown(el)

    def table(self, table, place, gone, depth):
        def rows(parent):
            for el in parent:
                if el.tag == W + "tr":
                    yield el
                elif el.tag in self.PASS:
                    yield from rows(el)
                elif el.tag not in (W + "tblPr", W + "tblGrid"):
                    self.unknown(el)

        def cells(parent):
            for el in parent:
                if el.tag == W + "tc":
                    yield el
                elif el.tag in self.PASS:
                    yield from cells(el)
                elif el.tag not in (W + "trPr", W + "tblPrEx"):
                    self.unknown(el)
        for i, row in enumerate(rows(table), 1):
            row_gone = gone or row.find(f"{W}trPr/{W}del") is not None
            row_hidden = on(row.find(f"{W}trPr/{W}hidden"))
            j = 1 + self.count(row.find(f"{W}trPr/{W}gridBefore"), 0)
            for cell in cells(row):
                cell_gone = row_gone or cell.find(f"{W}tcPr/{W}cellDel") is not None
                # A cell that continues a merged one is not shown, whatever it holds.
                merged = [cell.find(f"{W}tcPr/{W}{way}") for way in ("vMerge", "hMerge")]
                covered = any(m is not None and m.get(W + "val", "continue") == "continue" for m in merged)
                self.conceal(row_hidden or covered, self.blocks, cell, f"{place}, row {i}, column {j}", cell_gone, depth + 1)
                j += self.count(cell.find(f"{W}tcPr/{W}gridSpan"), 1)

    @staticmethod
    def count(el, usual):
        """The number that an element gives, or the usual one."""
        value = "" if el is None else el.get(W + "val", "")
        return int(value) if re.fullmatch(r"[0-9]{1,4}", value) else usual

    @staticmethod
    def choice(alternate):
        """The first of the forms in which a file gives the same content, so it is read once."""
        found = alternate.find(MC + "Choice")
        found = alternate.find(MC + "Fallback") if found is None else found
        return () if found is None else found

    def unknown(self, el):
        """An element without a rule here: counted when it holds words."""
        text = self.any_text(el)
        if text.strip():
            self.out.leave("part of an unknown kind", text, hole=True)

    @staticmethod
    def any_text(el):
        return "".join(t.text or "" for t in el.iter() if t.tag in (W + "t", W + "delText", A + "t", M + "t"))

    def paragraph(self, p, place, gone, depth):
        shown, hidden, deleted, boxes = [], [], [], []
        self.runs(p, p, gone, {"shown": shown, "hidden": hidden, "deleted": deleted}, boxes, 0)
        self.out.add("".join(shown), place)
        self.out.part("hidden", "passage of hidden words", "".join(hidden), f"hidden words in {place}")
        self.out.part("deleted", "passage deleted by a tracked change", "".join(deleted), f"deleted words in {place}")
        for box, state in boxes:
            self.conceal(state == "hidden", self.blocks, box, f"text box at {place}", state == "deleted", depth + 1)

    def runs(self, parent, p, gone, into, boxes, depth):
        """Sort the words of a paragraph into shown, hidden and deleted."""
        if depth > DEPTH_LIMIT:
            raise Unreadable("its parts are nested too deeply")
        for el in parent:
            if el.tag == W + "r":
                hidden = self.hidden(el, p)
                self.run(el, "deleted" if gone else "hidden" if hidden else "shown", into, boxes, p, depth)
            elif el.tag in self.PASS:
                self.runs(el, p, gone, into, boxes, depth + 1)
            elif el.tag in self.GONE:
                self.runs(el, p, True, into, boxes, depth + 1)
            elif el.tag == MC + "AlternateContent":
                self.runs(self.choice(el), p, gone, into, boxes, depth + 1)
            elif el.tag in (M + "oMath", M + "oMathPara"):
                self.out.leave("formula", self.any_text(el), hole=True)
            elif el.tag != W + "pPr":
                self.unknown(el)

    def run(self, run, state, into, boxes, p, depth):
        for el in run:
            if el.tag == W + "t":
                text = el.text or ""
                into[state].append(text if el.get(XML_SPACE) == "preserve" else text.strip())
            elif el.tag == W + "delText":
                into["deleted"].append(el.text or "")
            elif el.tag in self.SPACE:
                into[state].append(" ")
            elif el.tag == W + "noBreakHyphen":
                into[state].append("-")
            elif el.tag == W + "sym":
                into[state].append("\ufffd")       # only its symbol font says what it is
            elif el.tag in (W + "footnoteReference", W + "endnoteReference") and state == "shown":
                self.notes[el.tag[len(W):].removesuffix("Reference")].append(el.get(W + "id"))
            elif el.tag in (W + "drawing", W + "pict", W + "object"):
                self.drawing(el, state, boxes)
            elif el.tag == MC + "AlternateContent":
                self.run(self.choice(el), state, into, boxes, p, depth + 1)
            elif el.tag == W + "ruby":
                self.runs(el, p, state == "deleted", into, boxes, depth + 1)
            elif el.tag not in (W + "rPr", W + "instrText", W + "fldChar"):
                self.unknown(el)

    def drawing(self, el, state, boxes):
        found = self.boxes_in(el)
        if state == "shown" and any(c.tag.endswith("}docPr") and c.get("hidden") in ("1", "true") for c in el.iter()):
            state = "hidden"
        boxes += [(box, state) for box in found]
        if not found:
            self.out.leave("picture, chart or drawing", self.any_text(el))

    def boxes_in(self, el):
        """The text boxes of a drawing, not those inside another text box, and one form of each."""
        if el.tag == W + "txbxContent":
            return [el]
        children = self.choice(el) if el.tag == MC + "AlternateContent" else el
        return [box for child in children for box in self.boxes_in(child)]

    def read_notes(self, kind):
        found = {n.get(W + "id"): n for n in self.linked(kind + "s", f"{W}{kind}s")}
        for n, nid in enumerate(self.notes[kind], 1):
            if nid not in found:
                raise Unreadable(f"its text refers to a {kind} that is not there")
            self.blocks(found[nid], f"{kind} {n}", False)

    def read_edges(self, sections, kind, even):
        """The page headers or footers that a section of the document uses, each once. One for the first page or for
        even pages is used only where that is switched on; a section without its own takes the one before. The file
        does not say how many pages it has, so the place names the pages that one is for."""
        seen, used, now = [], {}, {}
        for section in sections:
            for ref in section.iterfind(f"{W}{kind}Reference"):
                part = self.links.get(ref.get(R + "id"), (None, None))[1]
                if part:
                    now[ref.get(W + "type", "default")] = part
                    seen.append(part)
            first = on(section.find(W + "titlePg"))
            pages = {"first": "the first page" if first else None, "even": "even pages" if even else None,
                     "default": " ".join(["odd pages" if even else "pages", *(["after the first"] if first else [])])}
            for which, part in now.items():
                if pages.get(which):
                    used.setdefault(part, set()).add(pages[which])
        links, root = self.links, W + ("hdr" if kind == "header" else "ftr")
        for n, (part, pages) in enumerate(used.items(), 1):
            self.links = self.package.links(part)
            which = "" if "pages" in pages else f" for {' or '.join(sorted(pages))}"
            self.blocks(self.package.xml(part, root), f"page {kind} {n}{which}", False)
        self.links = links
        for part in dict.fromkeys(p for p in seen if p not in used):
            text = self.any_text(self.package.xml(part, root))
            if text.strip():
                self.out.leave(f"page {kind} that is switched off", text)

    @staticmethod
    def all_text(el):
        return " ".join("".join(t.text or "" for t in p.iter() if t.tag in (W + "t", W + "delText"))
                        for p in el.iter(W + "p"))


# PowerPoint.

class Slides:
    def __init__(self, raw, reading):
        self.package, self.out = Package(raw), reading
        main = self.package.main()
        links = self.package.links(main)
        root = self.package.xml(main, P + "presentation")
        behind = {}       # each layout and master, and the slides that show its words: (number, whether it is hidden)
        for n, ref in enumerate(root.iterfind(f"{P}sldIdLst/{P}sldId"), 1):
            part = links.get(ref.get(R + "id"), (None, None))[1]
            if part is None:
                raise Unreadable("it names a slide that is not there")
            self.slide(part, n, behind)
        for (part, what), found in behind.items():
            unseen = all(hidden for _, hidden in found)
            numbers = [str(n) for n, hidden in found if hidden == unseen]
            place = f"{'hidden ' * unseen}{'slide' if len(numbers) == 1 else 'slides'} {', '.join(numbers)}, from the {what}"
            tree_ = self.tree_of(self.package.xml(part, P + ("sldLayout" if what == "layout" else "sldMaster")), own=False)
            self.whole(tree_, place, f"{what} of a hidden slide", unseen)

    @staticmethod
    def tree_of(slide, own=True):
        """The shapes of a slide. Of a layout or a master, a slide shows those that are no placeholders."""
        found = slide.find(f"{P}cSld/{P}spTree")
        return [el for el in (() if found is None else found) if own or el.find(f"*/{P}nvPr/{P}ph") is None]

    def slide(self, part, n, behind):
        slide, place = self.package.xml(part, P + "sld"), f"slide {n}"
        unseen = slide.get("show") in ("0", "false")
        if not self.whole(self.tree_of(slide), f"hidden {place}" if unseen else place, "hidden slide", unseen):
            self.out.leave("hidden slide")
        comments, at, here = 0, part, slide
        for what in ("layout", "master"):
            at = next((target for kind, target in self.package.links(at).values() if kind == f"slide{what.title()}"), None)
            if at is None or here.get("showMasterSp") in ("0", "false"):
                break
            behind.setdefault((at, what), []).append((n, unseen))
            here = self.package.xml(at, P + ("sldLayout" if what == "layout" else "sldMaster"))
        for kind, target in self.package.links(part).values():
            if kind == "notesSlide":
                text = []
                for shape in self.tree_of(self.package.xml(target, P + "notes")):
                    role = shape.find(f"{P}nvSpPr/{P}nvPr/{P}ph")
                    if role is None or role.get("type") not in ("sldNum", "sldImg", "dt"):
                        text += [self.words(p) for p in shape.iter(A + "p")]
                self.out.part("notes", "slide with speaker notes", " ".join(text), f"speaker notes of {place}")
            elif kind == "comments":
                for el in tree(self.package.read(target)).iter():
                    name = el.tag.rpartition("}")[2]
                    if name in ("text", "txBody"):       # the older and the newer form of a comment
                        comments += 1
                        text = el.text or "" if name == "text" else " ".join(self.words(p) for p in el.iter(A + "p"))
                        self.out.part("comments", "comment", text, f"comment {comments} on {place}")

    def whole(self, tree_, place, what, unseen):
        """Read these shapes, or leave them out together when nobody sees them; whether there was something to read."""
        self.tables = 0
        if not unseen or "hidden" in self.out.include:
            self.shapes(tree_, place, unseen)
            return True
        out, self.out = self.out, Reading()
        self.shapes(tree_, place, False)
        aside, self.out = self.out, out
        text = " ".join(aside.loose + aside.unread)
        if text.strip():
            self.out.leave(what, text)
        return bool(text.strip())

    @staticmethod
    def words(p):
        """The words of one paragraph, its runs joined and a line break read as a space."""
        out = []
        for el in p:
            if el.tag in (A + "r", A + "fld"):
                out.append("".join(t.text or "" for t in el.iterfind(A + "t")))
            elif el.tag == A + "br":
                out.append(" ")
        return "".join(out)

    def shapes(self, parent, place, unseen, depth=0):
        if depth > DEPTH_LIMIT:
            raise Unreadable("its parts are nested too deeply")
        for el in parent:
            named = next((c for c in el.iterfind(f"*/{P}cNvPr")), None)
            hidden = unseen or (named is not None and named.get("hidden") in ("1", "true"))
            if el.tag == P + "sp":
                for p in el.iterfind(f"{P}txBody/{A}p"):
                    self.line(p, place, hidden, unseen)
            elif el.tag == P + "grpSp":
                self.shapes(el, place, hidden, depth + 1)
            elif el.tag == P + "graphicFrame":
                table = el.find(f"{A}graphic/{A}graphicData/{A}tbl")
                if table is None:
                    self.out.leave("picture, chart or drawing", Word.any_text(el))
                    continue
                self.tables += 1
                for i, row in enumerate(table.iterfind(A + "tr"), 1):
                    for j, cell in enumerate(row.iterfind(A + "tc"), 1):
                        # A cell that a merged one covers is not shown, whatever it holds.
                        covered = any(cell.get(way) in ("1", "true") for way in ("hMerge", "vMerge"))
                        for p in cell.iter(A + "p"):
                            self.line(p, f"{place}, table {self.tables}, row {i}, column {j}", hidden or covered, unseen)
            elif el.tag == P + "pic":
                self.out.leave("picture, chart or drawing")
            elif el.tag == MC + "AlternateContent":
                self.shapes(Word.choice(el), place, unseen, depth + 1)
            elif el.tag not in (P + "nvGrpSpPr", P + "grpSpPr", P + "cxnSp") and Word.any_text(el).strip():
                self.out.leave("part of an unknown kind", Word.any_text(el), hole=True)

    def line(self, p, place, hidden, unseen):
        if any(el.tag not in (A + "r", A + "fld", A + "br", A + "pPr", A + "endParaRPr") for el in p):
            self.out.leave("formula", Word.any_text(p), hole=True)
        text = self.words(p)
        if hidden:
            self.out.part("hidden", "passage of hidden words", text, place if unseen else f"hidden shape on {place}")
        else:
            self.out.add(text, place)


# Email.

def untagged(text, instead=""):
    """The text without its tags, each from a < to the next >."""
    out, at = [], 0
    while (start := text.find("<", at)) >= 0 and (end := text.find(">", start)) >= 0:
        out += [text[at:start], instead]
        at = end + 1
    return "".join(out) + text[at:]


def text_of(part):
    """The passages of a part of an email that is not read, as far as they can be read: each text, the header fields of
    a message inside it, and the names of files. Another file, such as a Word file, is not opened."""
    out = []
    for p in part.walk():
        if p is not part:     # of the message itself, the header fields are lines of the reading
            out += [str(value) for name in ("Subject", "From", "To", "Cc") for value in p.get_all(name, [])]
        out += [p.get_filename() or ""]
        if p.get_content_maintype() == "text":
            try:
                text = p.get_content(errors="replace")
            except (UnicodeError, LookupError, AttributeError, TypeError, ValueError, IndexError):
                continue
            out.append(html.unescape(untagged(text, " ")) if p.get_content_subtype() == "html" else text)
    return out


def read_email(raw, out):
    try:
        message = email.message_from_bytes(raw, policy=email.policy.default)
        headers = [(name, str(value)) for name in ("From", "To", "Cc", "Subject", "Date")
                   for value in message.get_all(name, [])]
        # A text file has no header fields, and then everything in it would pass for the body.
        if not headers:
            raise Unreadable("it is not an email: it has none of the usual header fields")
        for name, value in headers:
            out.add(value, f"header {name}")
        bodies, defects = [], bool(message.defects)

        def walk(part, alternative):
            nonlocal defects
            defects = defects or bool(part.defects)
            kind = part.get_content_type()
            if part is not message and (part.is_attachment() or part.get_filename()):
                out.leave("attachment", *text_of(part))
            elif part.is_multipart() and kind != "message/rfc822":
                parts = list(part.iter_parts())
                plain = [p for p in parts if p.get_content_type() == "text/plain"]
                shown = parts
                if kind == "multipart/related":        # one part is the message; the others are its pictures and the like
                    start = part.get_param("start")
                    shown = [p for p in parts if start and p.get("Content-ID") == start][:1] or parts[:1]
                elif kind == "multipart/alternative":  # the same message several times, the best form last
                    shown = [p for p in parts if p not in plain[:-1]]
                for p in parts:
                    if any(p is s for s in shown):
                        walk(p, kind == "multipart/alternative" and bool(plain))
                    else:
                        out.leave("other form of the message" if kind == "multipart/alternative" else "attachment", *text_of(p))
            elif kind == "text/plain":
                bodies.append(part)
            elif kind == "text/html":
                if alternative:
                    out.leave("HTML version of the message", *text_of(part))
                else:
                    out.leave("message text in HTML only", *text_of(part), hole=True)
            else:
                out.leave("attachment", *text_of(part))
        walk(message, False)
        for b, part in enumerate(bodies, 1):
            place = "message" if len(bodies) == 1 else f"message, part {b}"
            lines = part.get_content(errors="strict").splitlines()
            fresh = True
            for n, line in enumerate(lines, 1):
                if line.strip():
                    out.add(line, f"{place}, line {n}", apart=fresh)
                fresh = not line.strip()
        if defects:
            out.leave("part that breaks the format of an email", hole=True)
    except (UnicodeError, LookupError, AttributeError, TypeError, ValueError, IndexError, KeyError) as exc:
        raise Unreadable(f"its text cannot be decoded ({type(exc).__name__})") from None


# PDF.

class Counting(logging.Handler):
    """Counts pypdf's warnings, whose words can quote the file and so are not shown."""

    def __init__(self):
        super().__init__(logging.WARNING)
        self.seen = 0

    def emit(self, record):
        self.seen += 1


def read_pdf(raw, out):
    try:
        import pypdf
    except ImportError:
        raise Missing(f"reading a PDF needs pypdf {PYPDF}, which is not installed; with uv, add "
                      f"--with pypdf=={PYPDF} after uv run") from None
    log, warnings = logging.getLogger("pypdf"), Counting()
    before = log.propagate, log.level
    log.propagate = False
    log.setLevel(logging.WARNING)
    log.addHandler(warnings)
    try:
        pdf = pypdf.PdfReader(io.BytesIO(raw))
        if pdf.is_encrypted:
            raise Unreadable("it is protected by a password")
        root = pdf.trailer["/Root"].get_object()
        off = layer_off(root)
        names = root.get("/Names")
        if names and "/EmbeddedFiles" in names.get_object():
            for name, files in list(pdf.attachments.items()) or [("", [])]:
                out.leave("attachment", name, *(as_text(f) for f in files))
        for n, page in enumerate(pdf.pages, 1):
            pdf_page(page, n, off, out)
        if warnings.seen:
            out.leave("part that pypdf warns about", hole=True)
    except Unreadable:
        raise
    except Exception as exc:        # pypdf raises many kinds for a damaged file, and their messages can quote it
        raise Unreadable(f"pypdf cannot read it ({type(exc).__name__})") from None
    finally:
        log.removeHandler(warnings)
        log.propagate = before[0]
        log.setLevel(before[1])


def as_text(raw):
    """The words of an attached file when it is a plain text; another kind is not opened."""
    try:
        return "" if b"\0" in raw or len(raw) > UNPACKED_LIMIT >> 4 else raw.decode("utf-8")
    except UnicodeDecodeError:
        return ""


def got(value, *keys):
    """What stands under these keys, each step followed to the object it names; None when one is missing."""
    for key in keys:
        value = value.get_object() if value is not None else None
        value = value.get(key) if hasattr(value, "get") else None
    return value.get_object() if value is not None else None


def layer_off(root):
    """Whether the file switches a layer off when it is opened or printed. Which words stand on it is not told."""
    usual = got(root, "/OCProperties", "/D")
    if usual is None:
        return False
    if got(usual, "/OFF") or got(usual, "/BaseState") == "/OFF":
        return True
    groups = [g for use in got(usual, "/AS") or () for g in got(use, "/OCGs") or ()]
    return any(got(g, "/Usage", *path) == "/OFF" for g in groups for path in (("/View", "/ViewState"), ("/Print", "/PrintState")))


def shown_when_off(layer):
    """Whether this is a set of layers that can show its words only while a layer is off."""
    return got(layer, "/VE") is not None or got(layer, "/P") in ("/AllOff", "/AnyOff")


class Ink:
    """Follows the drawing commands of a page, and notes a text that they draw without ink, opacity or size."""
    SHOWS = (b"Tj", b"TJ", b"'", b'"')

    def __init__(self, page):
        self.unseen, self.pictures = False, 0
        self.states = []            # every resource called a state, by its name: a form can use a name for its own
        self.now, self.kept, self.outer = {"fill": 1, "stroke": 1, "mode": 0, "size": 1}, [], []
        for resources in resources_of(page):
            self.states += (got(resources, "/ExtGState") or {}).items()
            self.unseen |= any(shown_when_off(layer) for layer in (got(resources, "/Properties") or {}).values())
            self.unseen |= any(shown_when_off(got(form, "/OC")) for form in (got(resources, "/XObject") or {}).values())

    def before(self, operator, operands, *_):
        if operator == b"Do":
            self.outer.append((dict(self.now), len(self.kept)))
        elif operator == b"q":
            self.kept.append(dict(self.now))
        elif operator == b"Q" and self.kept:
            self.now = self.kept.pop()
        elif operator == b"gs" and operands:
            for key, what in (("/ca", "fill"), ("/CA", "stroke")):
                found = [float(v) for name, state in self.states if name == operands[0] and (v := got(state, key)) is not None]
                self.now[what] = min(found, default=self.now[what])
        elif operator == b"Tr" and operands:
            self.now["mode"] = int(operands[0])
        elif operator == b"Tf" and len(operands) > 1:
            self.now["size"] = float(operands[1])
        elif operator == b"INLINE IMAGE":
            self.pictures += 1
        elif operator in self.SHOWS:
            # Modes 0 to 3 fill, stroke, do both, or draw nothing: the text that recognition software lays over a scan.
            # Modes 4 to 7 do the same and also clip.
            mode, faint = self.now["mode"] % 4, {k: self.now[k] < 0.01 for k in ("fill", "stroke")}
            self.unseen |= (mode == 3 or self.now["size"] == 0 or
                            all(faint[k] for k in {0: ["fill"], 1: ["stroke"], 2: ["fill", "stroke"]}.get(mode, [])))

    def after(self, operator, *_):
        if operator == b"Do" and self.outer:
            self.now, depth = self.outer.pop()
            del self.kept[depth:]


def resources_of(page):
    """The resources of a page and of the forms that it draws, each once."""
    todo, seen = [got(page, "/Resources")], set()
    while todo:
        one = todo.pop()
        if one is None or id(one) in seen:
            continue
        seen.add(id(one))
        yield one
        todo += [got(form, "/Resources") for form in (got(one, "/XObject") or {}).values()]


def pdf_page(page, n, off, out):
    ink = Ink(page)
    text = page.extract_text(visitor_operand_before=ink.before, visitor_operand_after=ink.after)
    unseen = ink.unseen
    lines = [line for line in text.splitlines() if line.strip()]
    if not lines:
        out.leave("page without text", hole=True)
    elif (unseen or off) and "hidden" not in out.include:
        out.leave("page with invisible text", " ".join(lines), hole=True)
    else:
        place = f"page {n}, which holds invisible text" if unseen or off else f"page {n}"
        for k, line in enumerate(lines):
            # The usual encoding of a PDF font shows its unused codes as a bullet, and writers use 0x7F for one. Only
            # in front of a line is it surely the mark of a list item.
            out.add(re.sub(r"^\s*\x7f", "\u2022 ", line), place, apart=k == 0)
    for resources in resources_of(page):
        for picture in (got(resources, "/XObject") or {}).values():
            if got(picture, "/Subtype") == "/Image":
                out.leave("picture, chart or drawing")
    for _ in range(ink.pictures):
        out.leave("picture, chart or drawing")
    for k, note in enumerate(got(page, "/Annots") or (), 1):
        note = note.get_object()
        if note.get("/Subtype") == "/Widget":
            out.leave("form field", field_value(note))
        elif note.get("/Subtype") == "/FileAttachment":
            out.leave("attachment", str(note.get("/Contents") or ""))
        elif note.get("/Subtype") != "/Popup" and note.get("/Contents"):
            out.part("comments", "comment", str(note["/Contents"]), f"comment {k} on page {n}")


def field_value(field):
    """What a form field holds. A field that is drawn in several places keeps it one level up, or higher."""
    for _ in range(DEPTH_LIMIT):
        if field is None or got(field, "/V") is not None:
            break
        field = got(field, "/Parent")
    return str(got(field, "/V") or "")


# Transcripts.

CUE = re.compile(r"((?:\d{2,6}:)?[0-5]\d:[0-5]\d\.\d{3})[ \t]+-->[ \t]+((?:\d{2,6}:)?[0-5]\d:[0-5]\d\.\d{3})(?:[ \t].*)?")
VOICE = re.compile(r"<v(?:\.[^\s>]*)?[ \t]([^>]*)>")


def seconds(time):
    """A time of a transcript as whole thousandths of a second."""
    *hours, minutes, rest = time.split(":")
    return ((int(hours[0]) if hours else 0) * 60 + int(minutes)) * 60_000 + int(rest.replace(".", ""))


def read_transcript(raw, out):
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise Unreadable("it is not UTF-8 text") from None
    first, *blocks = re.split(r"\n(?:[ \t]*\n)+", re.sub(r"\r\n?", "\n", text))
    if not re.match(r"WEBVTT(?:[ \t\n]|$)", first):
        raise Unreadable("it does not start with the word WEBVTT")
    for block in blocks:
        lines = block.strip("\n").split("\n")
        at = next((i for i, line in enumerate(lines[:2]) if CUE.fullmatch(line.strip())), None)
        if at is None:
            kind = re.match(r"(STYLE|REGION)[ \t]*$|NOTE(?:[ \t]|$)", lines[0])
            if any(line.strip() for line in lines):
                out.leave("part without a time" if kind is None else "style" if kind[1] else "note", block, hole=kind is None)
            continue
        start, end = CUE.fullmatch(lines[at].strip()).groups()
        if seconds(end) <= seconds(start):
            out.leave("cue that ends before it starts", " ".join(lines[at + 1:]))
            continue
        place, fresh = f"at {start}", True
        for line in lines[at + 1:]:
            for piece in re.split(r"(?=<v[ \t.])", line):
                voice = VOICE.match(piece)
                if voice:
                    out.add(html.unescape(voice[1]), f"speaker {place}")
                    piece, fresh = piece[voice.end():], True
                said = html.unescape(untagged(piece))
                if said.strip():
                    out.add(said, place, apart=fresh)
                    fresh = False


READERS = {"docx": Word, "pptx": Slides, "eml": read_email, "pdf": read_pdf, "vtt": read_transcript}


def read(raw, form, include=()):
    """The reading of a file's bytes; Unreadable when it cannot be read as this format."""
    out = Reading(include)
    try:
        READERS[form](raw, out)
    except RecursionError:
        raise Unreadable("its parts are nested too deeply") from None
    out.left_out = collections.Counter({k: n for k, n in out.left_out.items() if n})
    return out


def leftovers(reading):
    """What the reading leaves out, one phrase for each kind, or an empty list."""
    return [f"{what}: {n}" for what, n in sorted(reading.left_out.items())]


# The command line.

def entry(path, form, include):
    """The fields of the sources record for a file, and what its reading leaves out. No word of the file."""
    import trace_claim as tc
    try:
        raw = tc.read_regular(path, tc.SOURCE_LIMIT)
    except (OSError, ValueError):
        raise tc.Invalid(f"the file cannot be read, or it is larger than {tc.SOURCE_LIMIT} bytes") from None
    reading = read(raw, form, include)
    lines = [f"sha256 = '{hashlib.sha256(raw).hexdigest()}'", f"format = '{form}'", f"reading = '{reading.digest()}'"]
    if include:
        lines.append(f"include = {sorted(include)}")
    lines.append(f"# {len(reading.lines)} lines")
    return lines + [f"# LEFT OUT {what}" for what in leftovers(reading)]


def listing(sources_path, chosen, path):
    """Write the lines of a recorded, permitted source, each with its number and place."""
    import extract
    import trace_claim as tc
    sources = tc.read_sources(sources_path)
    source = sources.get(chosen)
    if source is None or "format" not in source:
        raise tc.Invalid("the chosen source is not in the sources record, or its entry has no format")
    if tc.withheld_whole(source, sources):
        raise tc.Invalid("the chosen source is restricted: nothing was read or written")
    doc = tc.Document(source)
    if doc.missing:
        raise Missing(doc.error)
    if not doc.readable() or not doc.current:
        raise tc.Invalid("the chosen source cannot be read as recorded: " + (doc.error or doc.stale()))
    names, runs = tc.restricted_material(sources, tc.restricted_docs(sources, sources))
    out, withheld = [], 0
    for n, (line, place) in enumerate(zip(doc.lines, doc.places), 1):
        if tc.overlaps((n, n), source["ranges"]) or (line and tc.repeated(line, names, runs)):
            withheld += 1
        elif line != "":
            out.append(f"{n}\t{place}\t{'(not readable as text)' if line is None else line}")
    extract.write_new(path, ("\n".join(out) + "\n").encode("utf-8"), "list of lines")
    return [f"wrote {len(out)} lines; withheld as restricted: {withheld}"] + \
        [f"LEFT OUT {what}" for what in leftovers(doc.reading)]


def main(argv=None):
    import trace_claim as tc

    class Arguments(tc.Arguments):
        needs = "--file and --format, or --sources, --source and --lines"
    parser = Arguments(description=__doc__.splitlines()[0], formatter_class=argparse.RawDescriptionHelpFormatter)
    for name in ("--file", "--include", "--sources", "--source", "--lines"):
        parser.add_argument(name)
    parser.add_argument("--format", choices=FORMATS)
    for stream in (sys.stdout, sys.stderr):      # the same bytes on every host
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    args = parser.parse_args(argv)
    include = args.include.split(",") if args.include else []
    try:
        if args.file and args.format and not (args.sources or args.source or args.lines):
            if set(include) - set(PARTS) or len(set(include)) != len(include):
                raise tc.Invalid(f"--include takes a list of {', '.join(PARTS)}, each once")
            lines = entry(args.file, args.format, include)
        elif args.sources and args.source and args.lines and not (args.file or args.format or args.include):
            lines = listing(args.sources, args.source, args.lines)
        else:
            parser.error("")
    except Missing as exc:
        print(f"SKIPPED {tc.visible(str(exc))}: record the quotes by hand, each with its page; they stay unresolved",
              file=sys.stderr)
        return 3
    except (tc.Invalid, Unreadable) as exc:
        what = f"the file cannot be read as {args.format}: {exc}" if isinstance(exc, Unreadable) else str(exc)
        print(f"ERROR {tc.visible(what)}", file=sys.stderr)
        return 2
    sys.stdout.write("".join(tc.visible(line) + "\n" for line in lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
