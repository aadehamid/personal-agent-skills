"""Tests for documents.py: quotes from Word, PowerPoint, email, PDF and transcript files, each traced to its place in the file.

Run: uv run --no-project --python=">=3.11" --with pypdf==7.4.2 python -m unittest test_documents
Without pypdf the PDF tests are skipped, unless REQUIRE_PYPDF is set.
"""
import contextlib
import importlib.util
import io
import json
import logging
import os
import re
import socket
import subprocess
import sys
import time
import unittest
import unittest.mock
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(HERE))
import documents  # noqa: E402
import extract  # noqa: E402
import trace_claim as tc  # noqa: E402
from test_trace_claim import Project, sha  # noqa: E402

PIN = f"--with pypdf=={documents.PYPDF}"
HAS_PYPDF = importlib.util.find_spec("pypdf") is not None
HAS_SPACY = importlib.util.find_spec("spacy") is not None
if os.environ.get("REQUIRE_PYPDF") and not HAS_PYPDF:
    raise SystemExit("REQUIRE_PYPDF is set and pypdf is not installed")
RULE = "Every purchase above 500 euros needs two signatures."
EXCEPTION = "A repair that stops a leak needs one signature."
OFFICE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
SPACES = " ".join(f'xmlns:{k}="{v[1:-1]}"' for k, v in
                  {"w": documents.W, "a": documents.A, "p": documents.P, "r": documents.R, "m": documents.M,
                   "mc": documents.MC}.items())


# Files made here by hand, so the tests need no library that writes them.

def package(parts, links):
    """A zipped Office file. parts: name -> XML. links: name of a part, or '' -> [(id, kind, target)]."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, xml in parts.items():
            z.writestr(name, xml)
        for name, rels in links.items():
            folder, _, base = name.rpartition("/")
            z.writestr(f"{folder + '/' if folder else ''}_rels/{base}.rels",
                       '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                       + "".join(f'<Relationship Id="{i}" Type="{OFFICE}/{kind}" Target="{target}"/>'
                                 for i, kind, target in rels) + "</Relationships>")
    return out.getvalue()


def run(text, props="", tag="t"):
    return f'<w:r><w:rPr>{props}</w:rPr><w:{tag} xml:space="preserve">{text}</w:{tag}></w:r>'


def para(*runs, style=""):
    style = f'<w:pPr><w:pStyle w:val="{style}"/></w:pPr>' if style else ""
    return f"<w:p>{style}{''.join(r if r.startswith('<') else run(r) for r in runs)}</w:p>"


def table(rows, props=""):
    return "<w:tbl>" + "".join(f"<w:tr>{props}" + "".join(f"<w:tc>{para(c)}</w:tc>" for c in r) + "</w:tr>"
                               for r in rows) + "</w:tbl>"


def word(body, **parts):
    """A Word file. parts: footnotes, comments, styles, header1 and so on -> the XML inside the part's root."""
    roots = {f"{long}{n}": short for long, short in (("header", "hdr"), ("footer", "ftr")) for n in "123"}
    files, rels = {"word/document.xml": f"<w:document {SPACES}><w:body>{body}</w:body></w:document>"}, []
    for name, xml in parts.items():
        root = roots.get(name, name)
        files[f"word/{name}.xml"] = f"<w:{root} {SPACES}>{xml}</w:{root}>"
        rels.append((f"r_{name}", name.rstrip("123"), f"{name}.xml"))
    return package(files, {"": [("r1", "officeDocument", "word/document.xml")], "word/document.xml": rels})


def shape(*paragraphs, props="", kind="sp", holder=""):
    text = "".join(f"<a:p><a:r><a:t>{t}</a:t></a:r></a:p>" for t in paragraphs)
    return (f'<p:{kind}><p:nvSpPr><p:cNvPr id="2" name="x" {props}/><p:cNvSpPr/><p:nvPr>{holder}</p:nvPr></p:nvSpPr>'
            f"<p:txBody>{text}</p:txBody></p:{kind}>")


def slides(*pages):
    """A PowerPoint file. Each page: (shapes, {'show': '0', 'notes': text, 'comments': [text]})."""
    files, main, links = {}, [], {"": [("r1", "officeDocument", "ppt/presentation.xml")]}
    for n, (shapes, more) in enumerate(pages, 1):
        show = f'show="{more["show"]}"' if "show" in more else ""
        files[f"ppt/slides/s{n}.xml"] = f"<p:sld {SPACES} {show}><p:cSld><p:spTree>{shapes}</p:spTree></p:cSld></p:sld>"
        main.append((f"s{n}", "slide", f"slides/s{n}.xml"))
        rels = []
        if "notes" in more:
            files[f"ppt/notes/n{n}.xml"] = (f"<p:notes {SPACES}><p:cSld><p:spTree>" + shape(str(n), holder='<p:ph type="sldNum"/>') + shape(
                more["notes"], holder='<p:ph type="body"/>') + "</p:spTree></p:cSld></p:notes>")
            rels.append(("n", "notesSlide", f"../notes/n{n}.xml"))
        if "comments" in more:
            files[f"ppt/comments/c{n}.xml"] = f"<p:cmLst {SPACES}>" + "".join(
                f"<p:cm><p:text>{c}</p:text></p:cm>" for c in more["comments"]) + "</p:cmLst>"
            rels.append(("c", "comments", f"../comments/c{n}.xml"))
        links[f"ppt/slides/s{n}.xml"] = rels
    ids = "".join(f'<p:sldId id="{255 + n}" r:id="s{n}"/>' for n in range(1, len(pages) + 1))
    files["ppt/presentation.xml"] = f"<p:presentation {SPACES}><p:sldIdLst>{ids}</p:sldIdLst></p:presentation>"
    return package(files, {**links, "ppt/presentation.xml": main})


def pdf(*pages, extra="", root="", pictures=(), resources="", before="", more=(), drawn=""):
    """A PDF file whose pages draw these lines. A page is a list of (text, text mode), or None for an empty page. before:
    what every page draws first. more: further objects, numbered from 4 + 2 * the number of pages + the pictures."""
    objects = [f"<< /Type /Catalog /Pages 2 0 R {root} >>",
               f"<< /Type /Pages /Count {len(pages)} /Kids [{' '.join(f'{4 + 2 * i} 0 R' for i in range(len(pages)))}] >>",
               "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"]
    shown = " ".join(f"/X{k} {4 + 2 * len(pages) + k} 0 R" for k in range(len(pictures))) + drawn
    for i, page in enumerate(pages):
        draw = before + "".join(f"BT /F1 12 Tf {mode} Tr 72 {720 - 20 * k} Td ({text}) Tj ET\n"
                       for k, (text, mode) in enumerate(page or ()))
        objects.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents {5 + 2 * i} 0 R "
                       f"/Resources << /Font << /F1 3 0 R >> /XObject << {shown} >> {resources} >> {extra} >>")
        objects.append(f"<< /Length {len(draw)} >>\nstream\n{draw}\nendstream")
    objects += [f"<< /Type /XObject /Subtype /{p} /Width 1 /Height 1 /BitsPerComponent 8 /ColorSpace /DeviceGray "
                "/BBox [0 0 1 1] /Length 1 >>\nstream\n0\nendstream" for p in pictures] + list(more)
    out, at = b"%PDF-1.4\n", []
    for n, body in enumerate(objects, 1):
        at.append(len(out))
        out += f"{n} 0 obj\n{body}\nendobj\n".encode("latin-1")
    start = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{offset:010} 00000 n \n".encode() for offset in at)
    return out + f"trailer << /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{start}\n%%EOF\n".encode()


MAIL = ("From: rules@example.org\r\nTo: staff@example.org\r\nSubject: Purchases\r\nDate: Mon, 02 Mar 2026 09:00:00 +0000\r\n"
        "MIME-Version: 1.0\r\nContent-Type: {}\r\n\r\n{}")


def read(raw, form, include=()):
    """The text lines of a reading with their places, and what was left out."""
    reading = documents.read(raw, form, include)
    return [(line, place) for line, place in zip(reading.lines, reading.places) if line != ""], dict(reading.left_out)


class Word(unittest.TestCase):
    def test_each_line_has_its_place(self):
        raw = word(para("Purch", "ases") + para(RULE) + table([["Area", "Limit"], ["Roads", "200"]]) + para(EXCEPTION))
        self.assertEqual(read(raw, "docx"), ([
            ("Purchases", "paragraph 1"), (RULE, "paragraph 2"), ("Area", "table 1, row 1, column 1"),
            ("Limit", "table 1, row 1, column 2"), ("Roads", "table 1, row 2, column 1"),
            ("200", "table 1, row 2, column 2"), (EXCEPTION, "paragraph 3")], {}))

    def test_words_are_joined_as_word_shows_them(self):
        body = para("one", "<w:r><w:tab/><w:t>two </w:t><w:br/><w:t>three</w:t><w:noBreakHyphen/><w:t>four</w:t></w:r>")
        self.assertEqual(read(word(body), "docx")[0], [("one two three-four", "paragraph 1")])

    def test_tracked_changes_are_read_as_accepted(self):
        change = f"<w:del>{run('two', tag='delText')}</w:del><w:ins>{run('three')}</w:ins>"
        raw = word(para("It needs ", change, " signatures."))
        self.assertEqual(read(raw, "docx"), ([("It needs three signatures.", "paragraph 1")],
                                             {"passage deleted by a tracked change": 1}))
        self.assertIn(("two", "deleted words in paragraph 1"), read(raw, "docx", ["deleted"])[0])

    def test_a_deleted_table_row_and_moved_words_are_not_shown(self):
        raw = word(table([["Old row"]], "<w:trPr><w:del/></w:trPr>")
                   + para(f"<w:moveFrom>{run('moved')}</w:moveFrom>", "stays")
                   + para(f"<w:moveTo>{run('moved')}</w:moveTo>"))
        self.assertEqual(read(raw, "docx"), ([("stays", "paragraph 1"), ("moved", "paragraph 2")],
                                             {"passage deleted by a tracked change": 2}))

    def test_hidden_words_by_their_own_setting_and_by_style(self):
        styles = ('<w:style w:styleId="Base"><w:rPr><w:vanish/></w:rPr></w:style>'
                  '<w:style w:styleId="Child"><w:basedOn w:val="Base"/></w:style>')
        body = para("Shown. ", run("Secret one.", "<w:vanish/>")) + para("Secret two.", style="Child") + \
            para(run("Shown again.", '<w:vanish w:val="0"/>'), style="Child") + \
            para(run("Both cancel.", '<w:rStyle w:val="Base"/>'), style="Child")
        raw = word(body, styles=styles)
        self.assertEqual(read(raw, "docx"), ([("Shown.", "paragraph 1"), ("Shown again.", "paragraph 3"),
                                              ("Both cancel.", "paragraph 4")], {"passage of hidden words": 2}))
        self.assertIn(("Secret two.", "hidden words in paragraph 2"), read(raw, "docx", ["hidden"])[0])

    def test_words_hidden_by_a_style_that_the_text_does_not_name(self):
        hide = '<w:style w:type="{}" w:styleId="s"{}><w:rPr><w:vanish/></w:rPr>{}</w:style>'
        for kind in ("paragraph", "character"):
            for default, want in ((' w:default="1"', []), ("", [(RULE, "paragraph 1")])):
                with self.subTest(kind, default=default):
                    self.assertEqual(read(word(para(RULE), styles=hide.format(kind, default, "")), "docx")[0], want)
        # a table style, for all its rows or for some of them only
        body = f'<w:tbl><w:tblPr><w:tblStyle w:val="s"/></w:tblPr><w:tr><w:tc>{para(RULE)}</w:tc></w:tr></w:tbl>{para("after")}'
        part = '<w:style w:type="table" w:styleId="s"><w:tblStylePr w:type="firstRow"><w:rPr><w:vanish/></w:rPr></w:tblStylePr></w:style>'
        for styles in (hide.format("table", "", ""), part):
            self.assertEqual(read(word(body, styles=styles), "docx"), ([("after", "paragraph 1")], {"passage of hidden words": 1}))
        self.assertEqual(read(word(body, styles='<w:style w:type="table" w:styleId="s"/>'), "docx")[1], {})

    def test_cells_that_are_merged_and_a_hidden_row(self):
        def cell(text, props=""):
            return f"<w:tc><w:tcPr>{props}</w:tcPr>{para(text)}</w:tc>"
        rows = (f'<w:tr>{cell("wide", """<w:gridSpan w:val="2"/>""")}{cell("third")}</w:tr>'
                f'<w:tr><w:trPr><w:gridBefore w:val="1"/></w:trPr>{cell("top", """<w:vMerge w:val="restart"/>""")}{cell("x")}</w:tr>'
                f'<w:tr><w:trPr><w:gridBefore w:val="1"/></w:trPr>{cell("covered", "<w:vMerge/>")}{cell("y")}</w:tr>'
                f'<w:tr><w:trPr><w:hidden/></w:trPr>{cell("secret row")}</w:tr>')
        self.assertEqual(read(word(f"<w:tbl>{rows}</w:tbl>"), "docx"), ([
            ("wide", "table 1, row 1, column 1"), ("third", "table 1, row 1, column 3"), ("top", "table 1, row 2, column 2"),
            ("x", "table 1, row 2, column 3"), ("y", "table 1, row 3, column 3")], {"passage of hidden words": 2}))

    def test_page_headers_that_are_switched_off(self):
        def section(refs, more=""):
            return "<w:sectPr>" + "".join(f'<w:headerReference w:type="{t}" r:id="r_header{n}"/>' for t, n in refs) + more + "</w:sectPr>"
        heads = {"header1": para("every page"), "header2": para("first page"), "header3": para("even pages")}
        refs = (("default", 1), ("first", 2), ("even", 3))
        for more, settings, want, off in (("", "", ["every page"], 2), ("<w:titlePg/>", "", ["every page", "first page"], 1),
                                          ('<w:titlePg w:val="0"/>', "<w:evenAndOddHeaders/>", ["every page", "even pages"], 1)):
            text, left = read(word(para(RULE) + section(refs, more), settings=settings, **heads), "docx")
            self.assertEqual(([line for line, _ in text[1:]], left), (want, {"page header that is switched off": off}))
        # whether there is a second page nobody can tell from the file, so the place says which pages a header is for
        for more, settings, want in (("<w:titlePg/>", "", ["1 for pages after the first", "2 for the first page"]),
                                     ("", "<w:evenAndOddHeaders/>", ["1 for odd pages", "2 for even pages"]),
                                     ("<w:titlePg/>", "<w:evenAndOddHeaders/>",
                                      ["1 for odd pages after the first", "2 for the first page", "3 for even pages"])):
            text, _ = read(word(section(refs, more), settings=settings, **heads), "docx")
            self.assertEqual([place for _, place in text], [f"page header {x}" for x in want])
        # the second section takes the first page's header from the one before, and switches it on
        two = f"<w:p><w:pPr>{section(refs[:2])}</w:pPr></w:p>{section((), '<w:titlePg/>')}"
        self.assertEqual(read(word(two, header1=heads["header1"], header2=heads["header2"]), "docx")[0],
                         [("every page", "page header 1"), ("first page", "page header 2 for the first page")])
        old = f"<w:p><w:pPr><w:sectPr><w:sectPrChange>{section(refs[1:2], '<w:titlePg/>')}</w:sectPrChange></w:sectPr></w:pPr></w:p>"
        self.assertEqual(read(word(old, header2=heads["header2"]), "docx")[0], [])

    def test_a_text_box_on_hidden_words_or_hidden_itself(self):
        def box(mark="", props=""):
            return (f'<w:r><w:rPr>{props}</w:rPr><w:drawing><wp:docPr xmlns:wp="urn:wp" {mark}/><w:txbxContent>{para("in the box")}'
                    "</w:txbxContent></w:drawing></w:r>")
        self.assertEqual(read(word(para(box())), "docx")[0], [("in the box", "text box at paragraph 1")])
        for one in (box('hidden="1"'), box("", "<w:vanish/>")):
            self.assertEqual(read(word(para(one)), "docx"), ([], {"passage of hidden words": 1}))

    def test_words_hidden_by_default(self):
        styles = "<w:docDefaults><w:rPrDefault><w:rPr><w:vanish/></w:rPr></w:rPrDefault></w:docDefaults>"
        self.assertEqual(read(word(para("Secret."), styles=styles), "docx"), ([], {"passage of hidden words": 1}))

    def test_comments_are_counted_and_read_only_when_included(self):
        raw = word(para(RULE), comments=f'<w:comment w:id="0">{para("Ask the board.")}</w:comment>')
        self.assertEqual(read(raw, "docx"), ([(RULE, "paragraph 1")], {"comment": 1}))
        self.assertEqual(read(raw, "docx", ["comments"]), ([(RULE, "paragraph 1"), ("Ask the board.", "comment 1")], {}))

    def test_footnotes_in_the_order_of_the_text_and_page_edges(self):
        notes = "".join(f'<w:footnote w:id="{i}">{para(t)}</w:footnote>' for i, t in
                        ((0, "separator"), (5, "Second."), (7, "First.")))
        body = para(RULE, '<w:r><w:footnoteReference w:id="7"/></w:r>', '<w:r><w:footnoteReference w:id="5"/></w:r>') + \
            '<w:sectPr><w:headerReference r:id="r_header1"/></w:sectPr>'
        self.assertEqual(read(word(body, footnotes=notes, header1=para("Draft")), "docx")[0],
                         [(RULE, "paragraph 1"), ("First.", "footnote 1"), ("Second.", "footnote 2"),
                          ("Draft", "page header 1")])

    def test_a_text_box_is_read_once(self):
        box = f"<w:txbxContent>{para(EXCEPTION)}</w:txbxContent>"
        alternate = (f'<w:r><mc:AlternateContent><mc:Choice Requires="wps"><w:drawing>{box}</w:drawing></mc:Choice>'
                     f"<mc:Fallback><w:pict>{box}</w:pict></mc:Fallback></mc:AlternateContent></w:r>")
        self.assertEqual(read(word(para("See the box.", alternate)), "docx"),
                         ([("See the box.", "paragraph 1"), (EXCEPTION, "text box at paragraph 1")], {}))

    def test_what_is_not_text_is_counted(self):
        body = para("a", "<w:r><w:drawing/></w:r>", "<m:oMath><m:r><m:t>x</m:t></m:r></m:oMath>") + \
            '<w:altChunk r:id="z"/><w:future><w:t>words</w:t></w:future>'
        self.assertEqual(read(word(body), "docx")[1], {"picture, chart or drawing": 1, "formula": 1,
                                                       "embedded document": 1, "part of an unknown kind": 1})

    def test_words_inside_wrappers(self):
        wrap = "<w:sdt><w:sdtContent>{}</w:sdtContent></w:sdt>"
        cell, row = f"<w:tc>{para('cell')}</w:tc>", "<w:tr>{}</w:tr>"
        ruby = f"<w:r><w:ruby><w:rubyBase>{run('base')}</w:rubyBase></w:ruby></w:r>"
        choice = "<mc:AlternateContent><mc:Fallback>{}</mc:Fallback></mc:AlternateContent>"
        body = wrap.format(para("one")) + f"<w:tbl><w:tblPr/><w:tblGrid/>{wrap.format(row.format(wrap.format(cell)))}</w:tbl>" \
            + choice.format(para("two")) + f"<w:del>{para('gone')}</w:del>" \
            + para(wrap.format(run("three ")), ruby, choice.format(run(" four")), f"<w:r>{choice.format('<w:t>!</w:t>')}</w:r>")
        self.assertEqual(read(word(body), "docx"), ([
            ("one", "paragraph 1"), ("cell", "table 1, row 1, column 1"), ("two", "paragraph 2"),
            ("three base four!", "paragraph 4")], {"passage deleted by a tracked change": 1}))

    def test_words_of_an_unknown_kind_are_counted_wherever_they_stand(self):
        odd, empty = "<w:odd><w:t>words</w:t></w:odd>", "<w:odd><w:t> </w:t><w:b/></w:odd>"
        for x, count in ((odd, 5), (empty, 0)):
            row = f"<w:tr><w:trPr/>{x}<w:tc>{para('a')}</w:tc></w:tr>"
            body = f"{x}<w:tbl><w:tblPr/>{x}{row}</w:tbl>" + para(x, f"<w:r>{x}<w:instrText>PAGE</w:instrText></w:r>", "b")
            self.assertEqual(read(word(body), "docx"), (
                [("a", "table 1, row 1, column 1"), ("b", "paragraph 1")], {"part of an unknown kind": count} if count else {}))

    def test_a_deleted_cell_and_what_hangs_on_deleted_or_hidden_words(self):
        gone = f"<w:tbl><w:tr><w:tc><w:tcPr><w:cellDel/></w:tcPr>{para('old')}</w:tc></w:tr></w:tbl>"
        note = '<w:r>{}<w:footnoteReference w:id="1"/></w:r>'
        body = gone + para("a", note.format("<w:rPr><w:vanish/></w:rPr>"), f"<w:del>{note.format('')}</w:del>",
                           '<w:r><w:rPr><w:vanish/></w:rPr><w:t>b</w:t><w:sym w:char="F0B3"/></w:r>')
        self.assertEqual(read(word(body, footnotes=f'<w:footnote w:id="1">{para("Unseen.")}</w:footnote>'), "docx"),
                         ([("a", "paragraph 1")], {"passage deleted by a tracked change": 1, "passage of hidden words": 1}))

    def test_everything_inside_a_deleted_part_is_deleted(self):
        body = f"<w:del>{table([['old']])}<w:sdt><w:sdtContent>{para('older')}</w:sdtContent></w:sdt></w:del>"
        self.assertEqual(read(word(body), "docx"), ([], {"passage deleted by a tracked change": 2}))

    def test_empty_elements(self):
        body = para("a", "<w:r><w:t/></w:r>", "<w:del><w:r><w:delText/></w:r></w:del>") + "<w:odd><w:t/></w:odd>"
        raw = word(body, comments=f'<w:comment w:id="0">{para("<w:r><w:t/></w:r>")}</w:comment>')
        self.assertEqual(read(raw, "docx"), ([("a", "paragraph 1")], {}))
        self.assertEqual(read(slides(("<p:sp><p:txBody><a:p><a:r><a:t/></a:r></a:p></p:txBody></p:sp><p:odd><a:t/></p:odd>",
                                      {"comments": [""]})), "pptx"), ([], {}))

    def test_styles_that_name_each_other_or_nothing(self):
        styles = "".join(f'<w:style w:styleId="{a}"><w:basedOn w:val="{b}"/></w:style>' for a, b in ("AB", "BA", "CX"))
        body = "".join(para(s, style=s) for s in ("A", "C", "Z"))
        self.assertEqual(read(word(body, styles=styles), "docx")[0],
                         [("A", "paragraph 1"), ("C", "paragraph 2"), ("Z", "paragraph 3")])
        default = "<w:docDefaults><w:rPrDefault><w:rPr><w:vanish/></w:rPr></w:rPrDefault></w:docDefaults>"
        hides = '<w:style w:styleId="H"><w:rPr><w:vanish/></w:rPr></w:style>'
        both = para(run("x", '<w:rStyle w:val="H"/>'), style="H")
        self.assertEqual(read(word(both, styles=default + hides), "docx")[0], [("x", "paragraph 1")])

    def test_a_page_header_that_two_sections_share(self):
        ref = '<w:sectPr><w:headerReference r:id="{}"/></w:sectPr>'
        body = f"<w:p><w:pPr>{ref.format('r_header1')}</w:pPr></w:p>" + ref.format("r_header1") + ref.format("none")
        self.assertEqual(read(word(body, header1=para("Draft")), "docx")[0], [("Draft", "page header 1")])

    def test_a_missing_note_is_refused(self):
        with self.assertRaises(documents.Unreadable):
            documents.read(word(para("a", '<w:r><w:endnoteReference w:id="1"/></w:r>')), "docx")

    def test_a_character_of_a_symbol_font_makes_the_line_unreadable(self):
        self.assertEqual(read(word(para("It is ", '<w:r><w:sym w:font="Symbol" w:char="F0B3"/></w:r>', " 500")), "docx"),
                         ([(None, "paragraph 1")], {}))


class Slides(unittest.TestCase):
    def test_places_and_a_table(self):
        cells = "".join(f"<a:tr>{''.join(f'<a:tc><a:txBody><a:p><a:r><a:t>{c}</a:t></a:r></a:p></a:txBody></a:tc>' for c in r)}</a:tr>"
                        for r in (("Area", "Limit"), ("Roads", "200")))
        frame = f"<p:graphicFrame><a:graphic><a:graphicData><a:tbl>{cells}</a:tbl></a:graphicData></a:graphic></p:graphicFrame>"
        group = f"<p:grpSp>{shape(EXCEPTION)}</p:grpSp>"
        self.assertEqual(read(slides((shape(RULE), {}), (group + frame, {})), "pptx"), ([
            (RULE, "slide 1"), (EXCEPTION, "slide 2"), ("Area", "slide 2, table 1, row 1, column 1"),
            ("Limit", "slide 2, table 1, row 1, column 2"), ("Roads", "slide 2, table 1, row 2, column 1"),
            ("200", "slide 2, table 1, row 2, column 2")], {}))

    def test_a_title_stands_in_a_placeholder(self):
        """As the title and the text of most slides do. The placeholder of a layout only says where they go."""
        raw = slides((shape(RULE, holder='<p:ph type="title"/>'), {}), (shape("odd", holder="<p:ph/>"), {"show": "0"}))
        self.assertEqual(read(raw, "pptx"), ([(RULE, "slide 1")], {"hidden slide": 1}))
        self.assertEqual(documents.read(raw, "pptx").unread, ["odd"])

    def test_hidden_slides_shapes_notes_and_comments(self):
        raw = slides((shape("Old plan"), {"show": "0"}),
                     (shape("Shown") + shape("Unseen", props='hidden="1"') + "<p:pic/>",
                      {"notes": "Say less.", "comments": ["Why?", "Who?"]}))
        self.assertEqual(read(raw, "pptx"), ([("Shown", "slide 2")], {
            "hidden slide": 1, "passage of hidden words": 1, "slide with speaker notes": 1, "comment": 2,
            "picture, chart or drawing": 1}))
        self.assertEqual(read(raw, "pptx", documents.PARTS)[0], [
            ("Old plan", "hidden slide 1"), ("Shown", "slide 2"), ("Unseen", "hidden shape on slide 2"),
            ("Say less.", "speaker notes of slide 2"), ("Why?", "comment 1 on slide 2"), ("Who?", "comment 2 on slide 2")])

    def test_each_table_of_a_slide_has_its_number(self):
        frame = ("<p:graphicFrame><a:graphic><a:graphicData><a:tbl><a:tr><a:tc><a:txBody><a:p><a:r><a:t>{}</a:t></a:r></a:p>"
                 "</a:txBody></a:tc></a:tr></a:tbl></a:graphicData></a:graphic></p:graphicFrame>")
        raw = slides((frame.format("a") + f"<p:grpSp>{frame.format('b')}</p:grpSp>", {}), (frame.format("c"), {}))
        self.assertEqual(read(raw, "pptx")[0], [("a", "slide 1, table 1, row 1, column 1"), ("b", "slide 1, table 2, row 1, column 1"),
                                                ("c", "slide 2, table 1, row 1, column 1")])

    def test_every_text_of_the_notes_page_counts(self):
        files = {"p.xml": f'<p:presentation {SPACES}><p:sldIdLst><p:sldId r:id="s1"/></p:sldIdLst></p:presentation>',
                 "s1.xml": f"<p:sld {SPACES}><p:cSld><p:spTree>{shape(RULE)}</p:spTree></p:cSld></p:sld>"}
        for inside, want in ((shape("beside"), "beside"), (f"<p:grpSp>{shape('beside')}</p:grpSp>", "beside"),
                             (shape("1", holder='<p:ph type="sldNum"/>') + shape("top", holder='<p:ph type="hdr"/>'), "top"),
                             (shape("1", holder='<p:ph type="dt"/>'), None)):
            files["n.xml"] = f"<p:notes {SPACES}><p:cSld><p:spTree>{inside}</p:spTree></p:cSld></p:notes>"
            raw = package(files, {"": [("r1", "officeDocument", "p.xml")], "p.xml": [("s1", "slide", "s1.xml")],
                                  "s1.xml": [("n", "notesSlide", "n.xml")]})
            self.assertEqual((read(raw, "pptx")[1], documents.read(raw, "pptx").unread),
                             ({"slide with speaker notes": 1}, [want]) if want else ({}, []))

    def test_the_layout_of_a_hidden_slide(self):
        part = f"<p:{{0}} {SPACES} {{1}}><p:cSld><p:spTree>{{2}}</p:spTree></p:cSld></p:{{0}}>"
        raw = package({"p.xml": f'<p:presentation {SPACES}><p:sldIdLst><p:sldId r:id="s1"/></p:sldIdLst></p:presentation>',
                       "s1.xml": part.format("sld", 'show="0"', ""), "l.xml": part.format("sldLayout", "", shape(EXCEPTION)),
                       "m.xml": part.format("sldMaster", "", "")},
                      {"": [("r1", "officeDocument", "p.xml")], "p.xml": [("s1", "slide", "s1.xml")],
                       "s1.xml": [("l", "slideLayout", "l.xml")], "l.xml": [("m", "slideMaster", "m.xml")]})
        reading = documents.read(raw, "pptx")
        self.assertEqual((reading.lines, dict(reading.left_out), reading.unread),
                         ([], {"hidden slide": 1, "layout of a hidden slide": 1}, [EXCEPTION]))
        self.assertEqual(read(raw, "pptx", ["hidden"]), ([(EXCEPTION, "hidden slide 1, from the layout")], {}))

    def test_a_cell_that_a_merged_one_covers(self):
        cells = "".join(f"<a:tc {a}><a:txBody><a:p><a:r><a:t>{t}</a:t></a:r></a:p></a:txBody></a:tc>"
                        for t, a in (("wide", 'gridSpan="2"'), ("covered", 'hMerge="1"'), ("third", "")))
        frame = f"<p:graphicFrame><a:graphic><a:graphicData><a:tbl><a:tr>{cells}</a:tr></a:tbl></a:graphicData></a:graphic></p:graphicFrame>"
        self.assertEqual(read(slides((frame, {})), "pptx"), ([
            ("wide", "slide 1, table 1, row 1, column 1"), ("third", "slide 1, table 1, row 1, column 3")], {"passage of hidden words": 1}))
        self.assertIn(("covered", "hidden shape on slide 1, table 1, row 1, column 2"), read(slides((frame, {})), "pptx", ["hidden"])[0])

    def test_words_that_slides_take_from_their_layout(self):
        def file(first="", layout=""):
            """Three slides on one layout and master, the third one hidden; first and layout: attributes of slide 1 and the layout."""
            prompt = shape("Click to add a title", holder='<p:ph type="title"/>')
            part = "<p:{0} " + SPACES + " {1}><p:cSld><p:spTree>{2}</p:spTree></p:cSld></p:{0}>"
            show = ("", "", 'show="0"')
            files = {"p.xml": f"<p:presentation {SPACES}><p:sldIdLst>" + "".join(f'<p:sldId r:id="s{n}"/>' for n in (1, 2, 3))
                     + "</p:sldIdLst></p:presentation>",
                     "l.xml": part.format("sldLayout", layout, prompt + shape("Draft")),
                     "m.xml": part.format("sldMaster", "", prompt + shape("Company rules"))}
            links = {"": [("r1", "officeDocument", "p.xml")], "p.xml": [(f"s{n}", "slide", f"s{n}.xml") for n in (1, 2, 3)],
                     "l.xml": [("m", "slideMaster", "m.xml")]}
            for n in (1, 2, 3):
                files[f"s{n}.xml"] = part.format("sld", show[n - 1] + (first if n == 1 else ""), shape(f"Slide {n}"))
                links[f"s{n}.xml"] = [("l", "slideLayout", "l.xml")]
            return [x for x in read(package(files, links), "pptx")[0] if not x[0].startswith("Slide")]
        self.assertEqual(file(), [("Draft", "slides 1, 2, from the layout"), ("Company rules", "slides 1, 2, from the master")])
        self.assertEqual(file(first='showMasterSp="0"'), [("Draft", "slide 2, from the layout"), ("Company rules", "slide 2, from the master")])
        self.assertEqual(file(layout='showMasterSp="0"'), [("Draft", "slides 1, 2, from the layout")])

    def test_breaks_wrappers_and_parts_of_other_kinds(self):
        text = "<a:p><a:r><a:t>one</a:t></a:r><a:br/><a:fld><a:t>2</a:t></a:fld>{}</a:p>"
        sp = "<p:sp><p:txBody>{}</p:txBody></p:sp>"
        chart = "<p:graphicFrame><a:graphic><a:graphicData/></a:graphic></p:graphicFrame>"
        hidden = f'<p:grpSp><p:nvGrpSpPr><p:cNvPr hidden="true"/></p:nvGrpSpPr>{sp.format(text.format(""))}</p:grpSp>'
        choice = f"<mc:AlternateContent><mc:Choice>{sp.format(text.format(''))}</mc:Choice></mc:AlternateContent>"
        odd = "<p:odd><a:t>words</a:t></p:odd><p:odd><a:t> </a:t></p:odd><p:cxnSp><a:t>x</a:t></p:cxnSp>"
        raw = slides((choice + sp.format(text.format("<m:oMath/>")) + chart + hidden + odd, {}))
        self.assertEqual(read(raw, "pptx"), ([("one 2", "slide 1"), ("one 2", "slide 1")], {
            "formula": 1, "picture, chart or drawing": 1, "passage of hidden words": 1, "part of an unknown kind": 1}))
        table = "<p:graphicFrame>{}<a:graphic><a:graphicData><a:tbl><a:tr><a:tc><a:txBody>" + text.format("") + \
            "</a:txBody></a:tc></a:tr></a:tbl></a:graphicData></a:graphic></p:graphicFrame>"
        raw = slides((table.format('<p:nvGraphicFramePr><p:cNvPr hidden="1"/></p:nvGraphicFramePr>'), {}))
        self.assertEqual(read(raw, "pptx"), ([], {"passage of hidden words": 1}))


class Email(unittest.TestCase):
    def test_headers_and_lines(self):
        raw = MAIL.format("text/plain; charset=utf-8", f"Hello,\r\n\r\n{RULE}\r\n{EXCEPTION}\r\n").encode()
        self.assertEqual(read(raw, "eml"), ([
            ("rules@example.org", "header From"), ("staff@example.org", "header To"), ("Purchases", "header Subject"),
            ("Mon, 02 Mar 2026 09:00:00 +0000", "header Date"), ("Hello,", "message, line 1"),
            (RULE, "message, line 3"), (EXCEPTION, "message, line 4")], {}))

    def test_versions_and_attachments_are_counted(self):
        part = "--b\r\nContent-Type: {}\r\n{}\r\n{}\r\n"
        both = MAIL.format('multipart/alternative; boundary="b"', part.format("text/plain", "", RULE)
                           + part.format("text/html", "", "<p>Other</p>") + "--b--\r\n").encode()
        self.assertEqual(read(both, "eml")[1], {"HTML version of the message": 1})
        mixed = MAIL.format('multipart/mixed; boundary="b"', part.format("text/html", "", "<p>Only</p>") + part.format(
            "text/plain", 'Content-Disposition: attachment; filename="a.txt"\r\n', "words") + "--b--\r\n").encode()
        self.assertEqual(read(mixed, "eml")[1], {"message text in HTML only": 1, "attachment": 1})

    def test_messages_of_several_parts(self):
        def mail(*parts, kind="mixed"):
            return MAIL.format(f'multipart/{kind}; boundary="b"', "".join(f"--b\r\n{p}\r\n" for p in parts)
                               + "--b--\r\n").encode()
        one, two = "Content-Type: text/plain\r\n\r\nOne", "Content-Type: text/plain\r\n\r\nTwo\r\nThree\r\n\r\nFour"
        body = documents.read(mail(one, two), "eml")
        self.assertEqual(body.lines[-6:], ["One", "", "Two", "Three", "", "Four"])
        self.assertEqual(body.places[-4:], ["message, part 2, line 1", "message, part 2, line 2", None,
                                            "message, part 2, line 4"])
        inner = "Content-Type: message/rfc822\r\n\r\nFrom: a@example.org\r\nSubject: Inner\r\n\r\nInner words"
        self.assertEqual(read(mail(one, inner, "Content-Type: image/png\r\n\r\nx",
                                   "Content-Type: text/plain; name=\"b.txt\"\r\n\r\nwords"), "eml")[1], {"attachment": 3})
        html = "Content-Type: text/html\r\n\r\n<p>Only</p>"
        self.assertEqual(read(mail(html, kind="alternative"), "eml")[1], {"message text in HTML only": 1})
        self.assertEqual(read(mail(one, html), "eml")[1], {"message text in HTML only": 1})

    def test_a_part_that_belongs_to_the_message_is_not_the_message(self):
        def message(kind, *parts):
            return MAIL.format(f'multipart/{kind}; boundary="b"', "".join(f"--b\r\n{p}\r\n" for p in parts) + "--b--\r\n").encode()
        one, two = f"Content-Type: text/plain\r\n\r\n{RULE}", f"Content-Type: text/plain\r\nContent-ID: <x>\r\n\r\n{EXCEPTION}"
        for kind, want, left in (("related", RULE, "attachment"), ('related; start="<x>"', EXCEPTION, "attachment"),
                                 ("alternative", EXCEPTION, "other form of the message")):
            text, counted = read(message(kind, one, two), "eml")
            self.assertEqual((text[4:], counted), ([(want, "message, line 1")], {left: 1}))
        self.assertEqual(len(read(message("mixed", one, two), "eml")[0]), 6)

    def test_a_message_that_breaks_the_format_is_named(self):
        cut = MAIL.format('multipart/mixed; boundary="b"', "--b\r\nContent-Type: text/plain\r\n\r\nOne\r\n").encode()
        self.assertEqual(read(cut, "eml")[1], {"part that breaks the format of an email": 1})
        coded = MAIL.format('multipart/mixed; boundary="b"', "--b\r\nContent-Type: multipart/mixed\r\n\r\nOne\r\n--b--\r\n")
        self.assertEqual(read(coded.encode(), "eml")[1].get("part that breaks the format of an email"), 1)

    def test_text_that_cannot_be_decoded_is_refused(self):
        for raw in (MAIL.format("text/plain; charset=utf-8", "caf\xe9").encode("latin-1"), RULE.encode(),
                    MAIL.format("text/plain; charset=unheard-of", "words").encode()):
            with self.assertRaises(documents.Unreadable):
                documents.read(raw, "eml")


class Transcript(unittest.TestCase):
    def test_what_is_said_at_its_time(self):
        raw = ("WEBVTT\r\n\r\nNOTE made up\r\n\r\nSTYLE\r\n::cue { }\r\n\r\n1\r\n00:00:01.000 --> 00:00:05.000 align:start\r\n"
               f"<v Ada>Two &amp; <i>no</i> more.\r\n{RULE}\r\n\r\n01:00:07.500 --> 01:00:09.000\r\nYes.<v.loud Bo>No.\r\n").encode()
        self.assertEqual(read(raw, "vtt"), ([
            ("Ada", "speaker at 00:00:01.000"), ("Two & no more.", "at 00:00:01.000"), (RULE, "at 00:00:01.000"),
            ("Yes.", "at 01:00:07.500"), ("Bo", "speaker at 01:00:07.500"), ("No.", "at 01:00:07.500")], {"note": 1, "style": 1}))
        self.assertEqual(documents.read(raw, "vtt").lines,
                         ["Ada", "", "Two & no more.", RULE, "", "Yes.", "", "Bo", "", "No."])

    def test_a_cue_that_is_never_shown(self):
        for end, want in (("00:01.000", 0), ("00:04.000", 0), ("00:04.001", 1), ("01:00:00.000", 1)):
            text, left = read(f"WEBVTT\n\n00:04.000 --> {end}\n{RULE}\n".encode(), "vtt")
            self.assertEqual((len(text), left), (want, {} if want else {"cue that ends before it starts": 1}))

    def test_odd_tags_and_times_take_no_time(self):
        """A search that starts again at each < needs minutes for this many."""
        for odd in ("<" * 199_000, "<v" + " " * 199_000, "<v ." * 40_000):
            raw = f"WEBVTT\n\n00:01.000 --> 00:02.000\n{odd}\n".encode()
            start = time.monotonic()
            read(raw, "vtt")
            self.assertLess(time.monotonic() - start, 20)
        self.assertEqual(read(b"WEBVTT\n\n00:01.000 --> 00:02.000\n1 < 2 and <i>so</i> on\n", "vtt")[0], [("1 so on", "at 00:01.000")])
        for hours, want in (("1" * 4301, {"part without a time": 1}), ("123456", {"cue that ends before it starts": 1})):
            self.assertEqual(read(f"WEBVTT\n\n{hours}:00:00.000 --> 00:01.000\nx\n".encode(), "vtt"), ([], want))

    def test_words_without_a_time_are_counted_and_another_file_is_refused(self):
        self.assertEqual(read(b"WEBVTT\n\nLost words\n", "vtt"), ([], {"part without a time": 1}))
        for raw in (RULE.encode(), b"WEBVTTX\n", b"WEBVTT\n\n\xff"):
            with self.assertRaises(documents.Unreadable):
                documents.read(raw, "vtt")

    def test_a_withheld_speaker_stays_withheld(self):
        p = Project(self)
        raw = f"WEBVTT\n\n00:01.000 --> 00:05.000\n<v Ada Quill>{RULE}\n".encode()
        p.source("S1", "talk.vtt", raw, format="vtt", reading=documents.read(raw, "vtt").digest(), kind="interview",
                 speaker="Ada Quill", attribution="withheld", date="2026-12-01", scope="all")
        p.file("glossary.md", "# Terms\n")
        links = {"glossary": "glossary.md", "decision": "glossary.md"}
        p.claim([{"source": "S1", "lines": [3, 3], "quote": RULE}], **links)
        code, out, packet = p.run()
        self.assertEqual((packet["basis"][0]["status"], packet["basis"][0]["locator"]["places"]),
                         ("verified", ["at 00:01.000"]))
        self.assertNotIn("Quill", out + json.dumps(packet))
        p.claim([{"source": "S1", "lines": [1, 1], "quote": "Ada Quill"}], **links)
        code, out, _ = p.run(report="second.json")
        self.assertEqual(code, 2)
        self.assertNotIn("Quill", out)


@unittest.skipUnless(HAS_PYPDF, "needs pypdf")
class Pdf(unittest.TestCase):
    def test_lines_of_each_page(self):
        raw = pdf([(RULE, 0), ("Second line", 0)], [(EXCEPTION, 0)])
        self.assertEqual(read(raw, "pdf"), ([(RULE, "page 1"), ("Second line", "page 1"), (EXCEPTION, "page 2")], {}))
        self.assertEqual(documents.read(raw, "pdf").lines, [RULE, "Second line", "", EXCEPTION])

    def test_a_bullet_in_front_of_a_line_and_an_unknown_character_inside_one(self):
        raw = pdf([(r"\177" + RULE, 0), (r"two\177signatures", 0)])
        self.assertEqual(read(raw, "pdf")[0], [("\u2022 " + RULE, "page 1"), (None, "page 1")])

    def test_a_scan_and_the_text_laid_over_it_are_not_read(self):
        raw = pdf(None, [("Recognized words", 3)], [(RULE, 0)])
        reading = documents.read(raw, "pdf")
        self.assertEqual((read(raw, "pdf"), reading.holes),
                         (([(RULE, "page 3")], {"page without text": 1, "page with invisible text": 1}), 2))
        self.assertIn(("Recognized words", "page 2, which holds invisible text"), read(raw, "pdf", ["hidden"])[0])

    def test_a_layer_that_is_switched_off(self):
        raw = pdf([(RULE, 0)], root="/OCProperties << /OCGs [3 0 R] /D << /OFF [3 0 R] >> >>")
        self.assertEqual(read(raw, "pdf"), ([], {"page with invisible text": 1}))
        self.assertEqual(read(raw, "pdf", ["hidden"])[0], [(RULE, "page 1, which holds invisible text")])

    def test_layers_that_the_file_switches_off_in_other_ways(self):
        first = [(RULE, 0)]
        group = "<< /Type /OCG /Name (x) {} >>"
        def layers(usual, more=""):
            return pdf(first, root=f"/OCProperties << /OCGs [6 0 R] /D << {usual} >> >>", more=[group.format(more)])
        view = "/Usage << /View << /ViewState /OFF >> >>"
        for raw, seen in ((layers("/BaseState /OFF /ON []"), False), (layers("/BaseState /ON"), True), (layers(""), True),
                          (layers("/AS [<< /Event /View /OCGs [6 0 R] /Category [/View] >>]", view), False),
                          (layers("", view), True),
                          (pdf(first, resources="/Properties << /L << /Type /OCMD /OCGs [] /P /AllOff >> >>"), False),
                          (pdf(first, resources="/Properties << /L << /Type /OCMD /OCGs [] /VE [/Not 3 0 R] >> >>"), False),
                          (layers("/AS [<< /Event /Print /OCGs [6 0 R] /Category [/Print] >>]", view.replace("View", "Print")), False),
                          (layers("/AS [<< /Event /View /OCGs [6 0 R] /Category [/View] >>]", view.replace("OFF", "ON")), True),
                          (pdf(first, resources="/Properties << /L << /Type /OCMD /OCGs [] /P /AnyOn >> >>"), True)):
            self.assertEqual(read(raw, "pdf"), ([(RULE, "page 1")], {}) if seen else ([], {"page with invisible text": 1}))

    def test_text_without_opacity_or_size(self):
        states = "/ExtGState << /Clear << /ca 0 >> /Faint << /ca 0.4 >> >>"
        for before, seen in (("/Clear gs\n", False), ("/Faint gs\n", True), ("", True), ("BT /F1 0 Tf (x) Tj ET\n", False),
                             ("BT /F1 0 Tf ET\n", True), ("q /Clear gs Q\n", True), ("q /Clear gs BT /F1 9 Tf (x) Tj ET Q\n", False),
                             ("/Clear gs /Faint gs\n", True)):
            text, left = read(pdf([(RULE, 0)], resources=states, before=before), "pdf")
            self.assertEqual((len(text), left), (1, {}) if seen else (0, {"page with invisible text": 1}), before)
        # the same inside a form that the page draws
        form = ("<< /Type /XObject /Subtype /Form /BBox [0 0 595 842] /Resources << /Font << /F1 3 0 R >> /ExtGState << /C << /ca 0 >> >> >> "
                "/Length 58 >>\nstream\n/C gs BT /F1 12 Tf 72 600 Td (Words in a form) Tj ET          \nendstream")
        raw = pdf([(RULE, 0)], extra="", resources="", before="/X0 Do\n", pictures=("Form",))
        self.assertEqual(read(raw, "pdf")[1], {})
        raw = pdf([(RULE, 0)], before="/X9 Do\n", more=[form], drawn="/X9 6 0 R")
        self.assertEqual(read(raw, "pdf"), ([], {"page with invisible text": 1}))
        # what a form sets ends with the form
        raw = pdf([(RULE, 0)], before="/X9 Do\n", more=[form.replace("(Words in a form) Tj", " " * 20)], drawn="/X9 6 0 R")
        self.assertEqual(read(raw, "pdf"), ([(RULE, "page 1")], {}))

    def test_outlines_have_an_opacity_of_their_own(self):
        states = "/ExtGState << /Fill << /ca 0 /CA 1 >> /Line << /CA 0 >> /Both << /ca 0 /CA 0 >> >>"
        for state, modes in (("Fill", {0: 0, 1: 1, 2: 1, 3: 0, 4: 0, 5: 1, 6: 1, 7: 0}), ("Line", {0: 1, 1: 0, 2: 1, 5: 0}),
                             ("Both", {0: 0, 1: 0, 2: 0})):
            for mode, seen in modes.items():
                with self.subTest(state, mode=mode):
                    self.assertEqual(len(read(pdf([(RULE, mode)], resources=states, before=f"/{state} gs\n"), "pdf")[0]), seen)

    def test_a_form_that_shows_only_while_a_layer_is_off(self):
        form = ("<< /Type /XObject /Subtype /Form /BBox [0 0 595 842] /OC << /Type /OCMD /OCGs [] /P {} >> /Resources << /Font << /F1 3 0 R >> >> "
                "/Length 42 >>\nstream\nBT /F1 12 Tf 72 600 Td (In a form) Tj ET  \nendstream")
        for rule, seen in (("/AllOff", 0), ("/AnyOn", 2)):
            raw = pdf([(RULE, 0)], before="/X9 Do\n", more=[form.format(rule)], drawn="/X9 6 0 R")
            self.assertEqual(len(read(raw, "pdf")[0]), seen)

    def test_what_pypdf_warns_about_is_named(self):
        """It stops at a number of forms on one page, and says so only in its log."""
        from pypdf import _page
        words = "BT /F1 12 Tf 72 600 Td (The last words) Tj ET"
        form = (f"<< /Type /XObject /Subtype /Form /BBox [0 0 595 842] /Resources << /Font << /F1 3 0 R >> >> /Length {len(words)} >>\n"
                f"stream\n{words}\nendstream")
        raw = pdf([(RULE, 0)], before="/X9 Do\n" * 4, more=[form], drawn="/X9 6 0 R")
        self.assertEqual(read(raw, "pdf")[1], {})
        few = _page.get_configuration().with_overwrites(xform_maximum_invocations_per_extraction=2)
        with unittest.mock.patch.object(_page, "get_configuration", return_value=few):
            reading = documents.read(raw, "pdf")
        self.assertEqual((dict(reading.left_out), reading.holes), ({"part that pypdf warns about": 1}, 1))

    def test_the_log_of_pypdf_is_quiet_while_it_reads_and_as_before_afterwards(self):
        log = logging.getLogger("pypdf")
        before = log.propagate, log.level, list(log.handlers)
        self.addCleanup(log.setLevel, before[1])
        self.addCleanup(setattr, log, "propagate", before[0])
        for propagate, level in ((True, logging.ERROR), (False, logging.INFO)):
            log.propagate = propagate
            log.setLevel(level)
            with contextlib.redirect_stderr(io.StringIO()) as said, contextlib.suppress(documents.Unreadable):
                documents.read(pdf([(RULE, 0)]).replace(b"startxref", b"startxxxx"), "pdf")
            self.assertEqual((said.getvalue(), log.propagate, log.level, log.handlers), ("", propagate, level, before[2]))

    def test_a_form_that_draws_itself_is_looked_at_once(self):
        form = ("<< /Type /XObject /Subtype /Form /BBox [0 0 1 1] /Resources << /XObject << /X9 6 0 R >> "
                "/ExtGState << /C << /ca 0.5 >> >> >> /Length 1 >>\nstream\n \nendstream")
        raw = pdf([(RULE, 0)], more=[form], drawn="/X9 6 0 R")
        self.assertEqual(read(raw, "pdf"), ([(RULE, "page 1")], {}))

    def test_a_picture_inside_the_drawing_commands(self):
        raw = pdf([(RULE, 0)], before="BI /W 1 /H 1 /BPC 8 /CS /G ID 0 EI\n")
        self.assertEqual(read(raw, "pdf"), ([(RULE, "page 1")], {"picture, chart or drawing": 1}))

    def test_comments_and_form_fields(self):
        raw = pdf([(RULE, 0)], extra="/Annots [<< /Subtype /Text /Contents (Ask first) >> << /Subtype /Widget /V (7) >>]")
        self.assertEqual(read(raw, "pdf"), ([(RULE, "page 1")], {"comment": 1, "form field": 1}))
        self.assertIn(("Ask first", "comment 1 on page 1"), read(raw, "pdf", ["comments"])[0])
        raw = pdf([(RULE, 0)], extra="/Annots [<< /Subtype /Popup /Contents (Ask) >> << /Subtype /Link >>]")
        self.assertEqual(read(raw, "pdf")[1], {})

    def test_pictures_and_attached_files(self):
        self.assertEqual(read(pdf([(RULE, 0)], pictures=("Image", "Form", "Form")), "pdf")[1], {"picture, chart or drawing": 1})
        raw = pdf([(RULE, 0)], root="/Names << /EmbeddedFiles << /Names [] >> >>")
        self.assertEqual(read(raw, "pdf")[1], {"attachment": 1})
        raw = pdf([(RULE, 0)], root="/Names << /Dests << /Names [] >> >> /OCProperties << /OCGs [] /D << >> >>")
        self.assertEqual(read(raw, "pdf"), ([(RULE, "page 1")], {}))

    def test_other_text_modes(self):
        self.assertEqual(read(pdf([(RULE, 7)]), "pdf"), ([], {"page with invisible text": 1}))
        for mode in (1, 2, 4):
            self.assertEqual(read(pdf([(RULE, mode)]), "pdf"), ([(RULE, "page 1")], {}))

    def test_a_password(self):
        import pypdf
        writer, out = pypdf.PdfWriter(clone_from=io.BytesIO(pdf([(RULE, 0)]))), io.BytesIO()
        writer.encrypt("word", algorithm="RC4-128")
        writer.write(out)
        with self.assertRaisesRegex(documents.Unreadable, "password"):
            documents.read(out.getvalue(), "pdf")

    def test_a_damaged_file(self):
        for raw in (b"%PDF-1.4\nnothing", pdf([(RULE, 0)])[:300], b""):
            with self.assertRaises(documents.Unreadable), self.assertNoLogs("pypdf"):
                documents.read(raw, "pdf")


class Kept(unittest.TestCase):
    """What a reading leaves out: whether the text itself has a gap there, and the words kept to spot restricted ones."""

    def left(self, raw, form):
        reading = documents.read(raw, form)
        self.assertEqual(sum(reading.left_out.values()), 1, reading.left_out)
        return reading.holes, " ".join(" ".join(reading.unread).split())

    def test_a_gap_in_the_text_and_what_stands_beside_it(self):
        math, thing = "<m:oMath><m:r><m:t>a &lt; b</m:t></m:r></m:oMath>", "<w:x><w:t>odd</w:t></w:x>"
        odd, secret = "<p:x><a:t>odd</a:t></p:x>", shape("odd", props='hidden="1"')
        line = f"<p:sp><p:nvSpPr/><p:txBody><a:p><a:r><a:t>We need </a:t></a:r>{math}</a:p></p:txBody></p:sp>"
        for raw, form, want in (
                (word(para("We need ", math)), "docx", (1, "a < b")), (word(para(thing)), "docx", (1, "odd")),
                (word('<w:altChunk r:id="x"/>'), "docx", (1, "")), (word(para(run("odd", "<w:vanish/>"))), "docx", (0, "odd")),
                (word(para("<w:r><w:drawing><a:t>odd</a:t></w:drawing></w:r>")), "docx", (0, "odd")),
                (slides((line, {})), "pptx", (1, "We need a < b")), (slides((odd, {})), "pptx", (1, "odd")),
                (slides((shape("odd"), {"show": "0"})), "pptx", (0, "odd")),
                (slides((f"<p:grpSp>{secret}</p:grpSp>", {})), "pptx", (0, "odd")),
                (b"WEBVTT\n\nodd\n", "vtt", (1, "odd")), (b"WEBVTT\n\nNOTE odd\n", "vtt", (0, "NOTE odd")),
                (b"WEBVTT\n\nSTYLE\nodd\n", "vtt", (0, "STYLE odd")),
                (b"WEBVTT\n\n1\n00:02.000 --> 00:01.000\nodd\n", "vtt", (0, "odd"))):
            with self.subTest(form, want=want):
                self.assertEqual(self.left(raw, form), want)

    def test_the_parts_of_an_email(self):
        def mail(kind, *parts):
            return MAIL.format(f'multipart/{kind}; boundary="b"', "".join(f"--b\r\n{p}\r\n" for p in parts) + "--b--\r\n").encode()
        plain, html = f"Content-Type: text/plain\r\n\r\n{RULE}", "Content-Type: text/html\r\n\r\n<p>a &lt; <b>b</b></p>"
        for raw, want in ((mail("alternative", plain, html), (0, "a < b")), (mail("mixed", html), (1, "a < b")),
                          (MAIL.format("text/html", "<p>a &lt; b</p>").encode(), (1, "a < b")),
                          (mail("mixed", plain, "Content-Type: text/plain; name=\"b.txt\"\r\n\r\na <b> c"), (0, "b.txt a <b> c")),
                          (mail("mixed", plain, "Content-Type: message/rfc822\r\n\r\nSubject: Odd one\r\nFrom: a@example.org\r\n\r\nHi"),
                           (0, "Odd one a@example.org Hi")),
                          (mail("mixed", plain).replace(b"--b--", b""), (1, ""))):
            self.assertEqual(self.left(raw, "eml"), want)
        # the part that is the message comes first where the message names none
        self.assertEqual(self.left(mail("related", plain, html), "eml"), (0, "a < b"))

    @unittest.skipUnless(HAS_PYPDF, "pypdf is not installed")
    def test_the_parts_of_a_pdf(self):
        def attached(name, data):
            import pypdf
            made, out = pypdf.PdfWriter(clone_from=io.BytesIO(pdf([(RULE, 0)]))), io.BytesIO()
            made.add_attachment(name, data)
            made.write(out)
            return out.getvalue()
        for raw, want in ((pdf([("odd", 3)]), (1, "odd")), (pdf(None), (1, "")),
                          (pdf([(RULE, 0)], extra="/Annots [<< /Subtype /Widget /V (odd) >>]"), (0, "odd")),
                          (pdf([(RULE, 0)], extra="/Annots [<< /Subtype /Widget >>]"), (0, "")),
                          (pdf([(RULE, 0)], extra="/Annots [<< /Subtype /Widget /Parent << /Parent << /V (odd) >> >> >>]"), (0, "odd")),
                          (pdf([(RULE, 0)], extra="/Annots [<< /Subtype /Widget /Parent 6 0 R >>]", more=["<< /Parent 6 0 R >>"]), (0, "")),
                          (pdf([(RULE, 0)], extra="/Annots [<< /Subtype /FileAttachment /Contents (odd) >>]"), (0, "odd")),
                          (attached("a.txt", b"odd words"), (0, "a.txt odd words")), (attached("a.bin", b"odd\0"), (0, "a.bin")),
                          (attached("a.txt", b"\xff"), (0, "a.txt")),
                          (pdf([(RULE, 0)], extra="/Annots [<< /Subtype /Text /Contents (odd) >>]"), (0, "odd"))):
            self.assertEqual(self.left(raw, "pdf"), want)


class Refused(unittest.TestCase):
    def test_files_that_are_not_what_they_say(self):
        entity = f'<!DOCTYPE d [<!ENTITY e "words">]><w:document {SPACES}><w:body>{para("&e;")}</w:body></w:document>'
        main = {"": [("r1", "officeDocument", "word/document.xml")]}
        for raw in (b"", b"PK", RULE.encode(), slides((shape("x"), {})), package({"a.xml": "<a/>"}, {}),
                    package({"word/document.xml": entity}, main), package({"word/document.xml": "<w:document"}, main),
                    package({}, main), package({"word/document.xml": "<d/>", "WORD/document.xml": "<d/>"}, main)):
            with self.assertRaises(documents.Unreadable):
                documents.read(raw, "docx")

    def test_too_large_and_too_deep(self):
        raw = word(para("x" * 5000))
        with unittest.mock.patch.object(documents, "UNPACKED_LIMIT", 4000), self.assertRaises(documents.Unreadable):
            documents.read(raw, "docx")
        both = word(para("x" * 3000), comments=f'<w:comment w:id="0">{para("y" * 3000)}</w:comment>')
        with unittest.mock.patch.object(documents, "UNPACKED_LIMIT", 6000), self.assertRaises(documents.Unreadable):
            documents.read(both, "docx")         # each part is small enough, and together they are not
        deep = "<w:ins>" * 3000 + run("x") + "</w:ins>" * 3000
        with self.assertRaises(documents.Unreadable):
            documents.read(word(f"<w:p>{deep}</w:p>"), "docx")

    def test_a_paragraph_that_is_too_long(self):
        for more in (0, 1):
            raw = word(para("w" * (documents.CHAR_LIMIT + more)))
            if more:
                with self.assertRaisesRegex(documents.Unreadable, "longer than"):
                    documents.read(raw, "docx")
            else:
                self.assertEqual(len(documents.read(raw, "docx").lines), 1)

    def test_an_error_never_quotes_the_file(self):
        try:
            documents.read(package({"word/document.xml": "<Secretword"},
                                   {"": [("r1", "officeDocument", "word/document.xml")]}), "docx")
        except documents.Unreadable as exc:
            self.assertNotIn("Secretword", str(exc))


class Traced(unittest.TestCase):
    """Through the sources record: quotes, restrictions and changes of the file."""

    def project(self, raw, form="docx", include=(), **extra):
        p = Project(self)
        reading = documents.read(raw, form, include)
        fields = {"format": form, "reading": reading.digest(), **({"include": list(include)} if include else {})}
        p.source("S1", f"policy.{form}", raw, **{**fields, **extra})
        return p

    def trace(self, p, quote, line=1, **claim):
        p.claim(basis=[{"source": "S1", "lines": [line, line], "quote": quote}], **claim)
        code, out, packet = p.run()
        return code, packet, out

    def test_a_quote_is_verified_at_its_place(self):
        code, packet, out = self.trace(self.project(word(table([["Limit", RULE]]))), RULE, 3)
        self.assertEqual((code, packet["basis"][0]["status"]), (0, "verified"))
        self.assertEqual(packet["basis"][0]["locator"]["places"], ["table 1, row 1, column 2"])
        self.assertIn("S1 lines 3-3, table 1, row 1, column 2 (", out)

    def test_words_that_are_not_there(self):
        code, packet, _ = self.trace(self.project(word(para(RULE))), "needs three signatures")
        self.assertEqual((code, packet["basis"][0]["status"]), (1, "mismatch"))

    def test_what_was_left_out_is_named_for_the_reviewer(self):
        raw = word(para(RULE), comments=f'<w:comment w:id="0">{para("Never enforced.")}</w:comment>')
        code, packet, out = self.trace(self.project(raw), RULE)
        self.assertEqual((code, packet["to_review"]),
                         (1, ["S1: parts of the file were not read (comment: 1); look at them in the file"]))
        self.assertNotIn("Never enforced", out + json.dumps(packet))

    def test_a_restricted_line_and_a_restricted_file(self):
        raw = word(para(RULE) + para(EXCEPTION))
        for extra in ({"restricted_lines": [[3, 3]]}, {"access": "restricted"}):
            code, packet, out = self.trace(self.project(raw, **extra), EXCEPTION, 3)
            self.assertEqual((code, packet["basis"][0]), (1, {"status": "withheld", "reason": "restricted evidence"}))
            self.assertNotIn("leak", out + json.dumps(packet))
        code, _, out = self.trace(self.project(raw, restricted_lines=[[3, 3]]), RULE, statement=EXCEPTION)
        self.assertEqual(code, 2)
        self.assertNotIn("leak", out)

    def test_parts_of_a_restricted_file_that_nobody_compared(self):
        raw = word(para(RULE), comments=f'<w:comment w:id="0">{para("Never enforced.")}</w:comment>')
        _, packet, _ = self.trace(self.project(raw, access="restricted"), RULE)
        self.assertIn(tc.DOCUMENT_NOTE, packet["to_review"])
        two = word(para(RULE) + para(EXCEPTION), comments=f'<w:comment w:id="0">{para("Never enforced.")}</w:comment>')
        _, packet, _ = self.trace(self.project(two, restricted_lines=[[3, 3]]), RULE)
        self.assertIn(tc.DOCUMENT_NOTE, packet["to_review"])
        for p in (self.project(raw), self.project(word(para(RULE)), access="restricted")):
            self.assertNotIn(tc.DOCUMENT_NOTE, self.trace(p, RULE)[1]["to_review"])

    def test_a_claim_cannot_repeat_what_a_restricted_file_leaves_out(self):
        secret = "The night guard keeps a spare key under the third stone."
        comment = {"comments": f'<w:comment w:id="0">{para(secret)}</w:comment>'}
        mail = MAIL.format('multipart/mixed; boundary="b"', f"--b\r\nContent-Type: text/plain\r\n\r\nHello.\r\n--b\r\nContent-Type: "
                           f"text/html\r\nContent-Disposition: attachment\r\n\r\n<p>{secret}</p>\r\n--b--\r\n").encode()
        formula = f"<m:oMath><m:r><m:t>{secret}</m:t></m:r></m:oMath>"
        files = [(word(para("Hello."), **comment), "docx"), (word(para("Hello.", formula)), "docx"), (mail, "eml"),
                 (word(para("Hello.", run(secret, "<w:vanish/>"))), "docx"),
                 (slides((shape("Hello."), {}), (shape(secret), {"show": "0"})), "pptx"),
                 (slides((shape("Hello."), {"notes": secret})), "pptx"),
                 (f"WEBVTT\n\nNOTE {secret}\n\n00:01.000 --> 00:02.000\nHello.\n".encode(), "vtt")]
        if HAS_PYPDF:
            files.append((pdf([(secret, 3)]), "pdf"))
        for n, (raw, form) in enumerate(files):
            for restricted in ({"access": "restricted"}, {"restricted_lines": [[1, 1]]}):
                with self.subTest(n, **restricted):
                    p = Project(self)
                    p.source("S1", "policy.md", RULE + "\n")
                    if form == "pdf" and "access" not in restricted:
                        continue      # its only page is not read, so it has no line to restrict
                    p.source("S2", f"other.{form}", raw, format=form, reading=documents.read(raw, form).digest(), **restricted)
                    code, packet, out = self.trace(p, RULE, statement=secret)
                    self.assertEqual((code, packet), (2, None))
                    self.assertNotIn("spare key", out)

    def test_each_part_that_is_left_out_is_protected_by_itself(self):
        """Two short ones, which are together too long to be found as one. One word alone withholds nothing."""
        raw = word(para("Hello.") + "".join(para(run(t, "<w:vanish/>")) for t in ("Project Ember", "Team Cedar and all of its members", "no")))
        for restricted in ({"access": "restricted"}, {"restricted_lines": [[1, 1]]}):
            for claim, code in (("Project Ember pays.", 2), ("Team Cedar and all of its members pay.", 2), ("There is no rule.", 1)):
                with self.subTest(claim, **restricted):
                    p = Project(self)
                    p.source("S1", "policy.md", RULE + "\n")
                    p.source("S2", "other.docx", raw, format="docx", reading=documents.read(raw, "docx").digest(), **restricted)
                    self.assertEqual(self.trace(p, RULE, statement=claim)[0], code)

    def test_a_comment_that_repeats_the_visible_text_restricts_nothing(self):
        raw = word(para(RULE) + para("Not for everybody, this line is only for the steward."),
                   comments=f'<w:comment w:id="0">{para(RULE)}</w:comment>')
        p = self.project(raw, restricted_lines=[[3, 3]])
        self.assertEqual(self.trace(p, RULE)[1]["basis"][0]["status"], "verified")

    def test_a_copy_of_a_file_with_something_missing_in_its_text(self):
        formula = "<m:oMath><m:r><m:t>x</m:t></m:r></m:oMath>"
        logo = "<w:r><w:drawing/></w:r>"
        for body, want in ((para("All invoices ", formula, " require approval."), "unresolved"),
                           (para("All invoices require approval.", logo), "verified")):
            raw = word(body)
            p = self.project(raw)
            p.source("S2", "copy.md", "All invoices require approval.\n", kind="compiled", compiled_from="S1", method="made up")
            p.claim(basis=[{"source": "S2", "lines": [1, 1], "quote": "All invoices require approval."}])
            code, _, packet = p.run()
            self.assertEqual((code, packet["basis"][0]["status"]), (1, want))
            self.assertIn("S1: parts of the file were not read", " ".join(packet["to_review"]))

    def test_the_tracer_runs_from_any_folder(self):
        p = self.project(word(para(RULE)))
        p.claim(basis=[{"source": "S1", "lines": [1, 1], "quote": RULE}])
        start = "import runpy, sys; sys.argv = sys.argv[1:]; runpy.run_path(sys.argv[0], run_name='__main__')"
        done = subprocess.run([sys.executable, "-c", start, str(HERE / "trace_claim.py"), "--sources", str(p.write_sources()), "--claim",
                               str(p.dir / "claim.toml"), "--report", str(p.dir / "packet.json")], cwd=p.dir, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_lines_that_cannot_be_read_or_are_not_there(self):
        odd = para("It is ", '<w:r><w:sym w:char="F0B3"/></w:r>')
        code, packet, _ = self.trace(self.project(word(para(RULE) + odd)), "needs two", 3)
        self.assertEqual((code, packet["basis"][0]["status"]), (1, "unresolved"))
        self.assertIn("does not say how to read", packet["basis"][0]["reason"])
        self.assertIn("run past the end", self.trace(self.project(word(para(RULE))), RULE, 9)[1]["basis"][0]["reason"])
        # What can be read of a restricted line still protects it.
        odd = para('<w:r><w:sym w:char="F0B3"/></w:r>', " Nobody may ever learn about the hidden bridge.")
        p = self.project(word(para(RULE) + odd), restricted_lines=[[3, 3]])
        code, _, out = self.trace(p, RULE, statement="Nobody may ever learn about the bridge.")
        self.assertEqual(code, 2)
        self.assertNotIn("bridge", out)

    def test_a_quote_over_several_lines_names_each_place(self):
        p = self.project(word(para("Two signatures") + para("are needed.") + para("More.")))
        p.claim([{"source": "S1", "lines": [1, 3], "quote": "signatures are needed"}])
        self.assertEqual(p.run()[2]["basis"][0]["locator"]["places"], ["paragraph 1", "paragraph 2"])

    def test_a_restricted_pdf_without_the_library_is_refused_with_the_reason(self):
        p = self.project(word(para(RULE)))
        p.source("S2", "secret.pdf", b"%PDF-1.4", format="pdf", reading="0" * 64, access="restricted")
        sources = tc.read_sources(p.write_sources())
        with unittest.mock.patch.dict(sys.modules, {"pypdf": None}), self.assertRaisesRegex(tc.Invalid, "pypdf"):
            tc.restricted_material(sources, tc.restricted_docs(sources, sources))

    def test_another_reading_or_another_file_is_unresolved(self):
        p = self.project(word(para(RULE)), reading="0" * 64)
        code, packet, _ = self.trace(p, RULE)
        self.assertEqual((code, packet["basis"][0]["status"]), (1, "unresolved"))
        self.assertIn("another reading", packet["basis"][0]["reason"])
        p = self.project(word(para(RULE)))
        p.file("policy.docx", word(para(RULE) + para("x")))
        code, packet, _ = self.trace(p, RULE)
        self.assertIn("not the version recorded", packet["basis"][0]["reason"])
        self.assertEqual(self.trace(self.project(word(para(RULE)), reading="0" * 64, access="restricted"), RULE)[0], 2)

    def test_the_record_is_checked(self):
        raw = word(para(RULE))
        for extra in ({"format": "odt"}, {"reading": "x"}, {"include": ["comments", "comments"]},
                      {"include": ["pictures"]}, {"include": "notes"}):
            self.assertEqual(self.trace(self.project(raw, **extra), RULE)[0], 2, extra)

    def test_the_same_file_with_other_parts_included_is_refused(self):
        raw = word(para(RULE), comments=f'<w:comment w:id="0">{para("Never enforced.")}</w:comment>')
        p = self.project(raw)
        p.source("S2", "copy.docx", raw, format="docx", include=["comments"],
                 reading=documents.read(raw, "docx", ["comments"]).digest())
        self.assertEqual(self.trace(p, RULE)[0], 2)

    def test_a_missing_library_stops_only_its_own_format(self):
        p = self.project(word(para(RULE)))
        p.source("S2", "scan.pdf", b"%PDF-1.4", format="pdf", reading="0" * 64)
        with unittest.mock.patch.dict(sys.modules, {"pypdf": None}):
            doc = tc.Document(tc.read_sources(p.write_sources())["S2"])
        self.assertTrue(doc.missing)
        self.assertEqual(self.trace(p, RULE)[0], 0)

    @unittest.skipUnless(HAS_PYPDF, "needs pypdf")
    def test_a_machine_reading_of_a_scan_stays_unresolved(self):
        p = self.project(pdf(None), "pdf")
        p.source("S2", "scan.txt", RULE, kind="compiled", compiled_from="S1", method="a recognition program")
        p.claim(basis=[{"source": "S2", "lines": [1, 1], "quote": RULE}])
        code, _, packet = p.run()
        self.assertEqual((code, packet["basis"][0]["status"]), (1, "unresolved"))

    @unittest.skipUnless(HAS_SPACY, "needs spaCy")
    def test_extraction_gives_places_and_replays(self):
        p = self.project(word(para("Purchases") + para(RULE) + table([["Leaks", EXCEPTION]])))
        patterns = p.file("patterns.toml", "patterns = 'ontology-patterns/1'\nlanguage = 'en'\napproved_by = 'A steward'\n"
                          "[[pattern]]\nid = 'e'\nlabel = 'exception'\nphrase = 'one signature'\n")
        report = p.dir / "candidates.json"
        extract.run(str(p.write_sources()), str(patterns), "S1", str(report))
        found = json.loads(report.read_text(encoding="utf-8"))
        self.assertEqual([(i["text"], i["places"]) for i in found["items"]],
                         [("one signature.", ["table 1, row 1, column 2"])])
        self.assertEqual(extract.replay(str(report), str(p.write_sources())), (0, ["OK item 1"]))
        found["items"][0]["places"] = ["paragraph 1"]
        report.write_text(json.dumps(found), encoding="utf-8")
        self.assertEqual(extract.replay(str(report), str(p.write_sources()))[0], 1)


class CommandLine(unittest.TestCase):
    def call(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                unittest.mock.patch.object(socket, "socket", side_effect=AssertionError("network")):
            try:
                code = documents.main([str(a) for a in args])
            except SystemExit as exc:
                code = exc.code
        return code, out.getvalue(), err.getvalue()

    def test_the_fields_for_the_record_hold_no_words_of_the_file(self):
        p = Project(self)
        raw = word(para(RULE), comments=f'<w:comment w:id="0">{para("Never enforced.")}</w:comment>')
        path = p.file("policy.docx", raw)
        code, out, _ = self.call("--file", path, "--format", "docx")
        self.assertEqual((code, out.splitlines()), (0, [
            f"sha256 = '{sha(raw)}'", "format = 'docx'", f"reading = '{documents.read(raw, 'docx').digest()}'",
            "# 1 lines", "# LEFT OUT comment: 1"]))

    def test_the_list_leaves_restricted_lines_out(self):
        p = Project(self)
        raw = word(para(RULE) + para(EXCEPTION))
        p.source("S1", "policy.docx", raw, format="docx", reading=documents.read(raw, "docx").digest(),
                 restricted_lines=[[3, 3]])
        listed = p.dir / "lines.txt"
        args = ("--sources", p.write_sources(), "--source", "S1", "--lines", listed)
        self.assertEqual(self.call(*args)[:2], (0, "wrote 1 lines; withheld as restricted: 1\n"))
        self.assertEqual(listed.read_text(encoding="utf-8"), f"1\tparagraph 1\t{RULE}\n")
        self.assertEqual(self.call(*args)[0], 2)          # nothing is replaced

    def test_a_list_withholds_what_another_source_restricts_and_marks_what_is_unreadable(self):
        p = Project(self)
        raw = word(para(RULE) + para(EXCEPTION) + para('<w:r><w:sym w:char="F0B3"/></w:r>') + "<m:oMath/>" + para(
            "<w:r><w:drawing/></w:r>"))
        p.source("S1", "policy.docx", raw, format="docx", reading=documents.read(raw, "docx").digest())
        p.source("S2", "private.md", EXCEPTION, access="restricted")
        listed = p.dir / "lines.txt"
        self.assertEqual(self.call("--sources", p.write_sources(), "--source", "S1", "--lines", listed)[:2], (
            0, "wrote 2 lines; withheld as restricted: 1\nLEFT OUT picture, chart or drawing: 1\n"))
        self.assertEqual(listed.read_text(encoding="utf-8"),
                         f"1\tparagraph 1\t{RULE}\n5\tparagraph 3\t(not readable as text)\n")

    def test_what_is_not_listed(self):
        p = Project(self)
        raw = word(para(RULE))
        good = {"format": "docx", "reading": documents.read(raw, "docx").digest()}
        p.source("S1", "a.docx", raw, **good, access="restricted")
        p.source("S2", "b.docx", raw + b"\0", **{**good, "reading": "0" * 64})
        p.source("S3", "c.docx", b"words", **good)
        p.source("S4", "d.md", RULE + " And more.")
        p.source("S5", "e.pdf", b"%PDF-1.4", format="pdf", reading="0" * 64)
        listed = p.dir / "lines.txt"
        for sid, why in (("S1", "restricted"), ("S2", "another reading"), ("S3", "cannot be read as docx"),
                         ("S4", "no format"), ("S9", "not in the sources record")):
            code, out, err = self.call("--sources", p.write_sources(), "--source", sid, "--lines", listed)
            self.assertEqual((code, out, listed.exists()), (2, "", False), sid)
            self.assertIn(why, err)
        with unittest.mock.patch.dict(sys.modules, {"pypdf": None}):
            code, out, err = self.call("--sources", p.write_sources(), "--source", "S5", "--lines", listed)
        self.assertEqual((code, out), (3, ""))
        self.assertIn("SKIPPED", err)

    def test_the_parts_to_include(self):
        p = Project(self)
        path = p.file("policy.docx", word(para(RULE), comments=f'<w:comment w:id="0">{para("Why?")}</w:comment>'))
        code, out, _ = self.call("--file", path, "--format", "docx", "--include", "notes,comments")
        self.assertEqual((code, out.splitlines()[3:]), (0, ["include = ['comments', 'notes']", "# 3 lines"]))
        for wrong in ("comments,comments", "comments,all"):
            self.assertEqual(self.call("--file", path, "--format", "docx", "--include", wrong)[0], 2)

    def test_invalid_use(self):
        p = Project(self)
        path = p.file("a.docx", b"words")
        for args in ((), ("--file", path), ("--file", path, "--format", "docx"), ("--file", path, "--format", "odt"),
                     ("--file", path, "--format", "docx", "--include", "all"),
                     ("--file", p.dir / "none.docx", "--format", "docx"), ("--format", "docx"),
                     ("--file", path, "--format", "docx", "--source", "S1"), ("--sources", path, "--source", "S1"),
                     ("--sources", path, "--lines", path), ("--source", "S1", "--lines", path),
                     ("--sources", path, "--source", "S1", "--lines", path, "--include", "notes"),
                     ("--file", path, "--format", "docx", "--lines", path)):
            code, out, err = self.call(*args)
            self.assertEqual((code, out), (2, ""), args)
            known = args == ("--file", path, "--format", "docx") or "all" in args or p.dir / "none.docx" in args
            self.assertEqual(err.startswith("ERROR the command line is not valid"), not known, args)
            self.assertTrue(err.startswith("ERROR"), args)
            self.assertNotIn("a.docx", err)

    def test_a_missing_library(self):
        path = Project(self).file("a.pdf", b"%PDF-1.4")
        with unittest.mock.patch.dict(sys.modules, {"pypdf": None}):
            code, *said = self.call("--file", path, "--format", "pdf")
        self.assertEqual(code, 3)
        self.assertIn(PIN, "".join(said))

    def test_the_skill_names_the_library_beside_each_command_that_can_open_a_pdf(self):
        skill = (HERE.parent / "SKILL.md").read_text(encoding="utf-8")
        commands = [line for line in skill.splitlines() if "--sources sources.toml" in line]
        self.assertGreater(len(commands), 5)
        self.assertEqual([line for line in commands if PIN not in line], [])

    def test_so_do_the_scripts_and_the_templates_that_print_such_a_command(self):
        files = [p for p in sorted((HERE.parent / "templates").glob("*.toml")) + sorted(HERE.glob("*.py"))
                 if not p.name.startswith("test_")]
        printing = {p.name: p.read_text(encoding="utf-8") for p in files}
        printing = {name: text for name, text in printing.items()
                    if "uv run" in text and re.search(r"--sources sources\.toml", text, re.IGNORECASE)}
        self.assertLessEqual({"extract.py", "score.py", "trace_claim.py", "patterns.toml"}, set(printing))
        self.assertEqual([name for name, text in printing.items() if PIN not in text], [])


if __name__ == "__main__":
    unittest.main()
