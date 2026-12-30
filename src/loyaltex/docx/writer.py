"""Document model -> .docx (WordprocessingML), standard library only.

Design notes
------------
* XML is produced by string building - several times faster than an element
  tree and with no third-party dependency.  Every piece of user text passes
  through :func:`loyaltex.xmlutil.esc`/``attr``.
* Equations are written as OMML so Word treats them as native equations.
* Numbers that Word can maintain itself are written as *fields* with the value
  LaTeX would print cached inside: ``SEQ`` for equation/figure/table numbers,
  ``REF`` for cross-references and heading numbers come from Word's own
  multilevel list.  Pressing F9 in Word recomputes them after edits.
* Citations are ``w:hyperlink`` elements pointing at a bookmark on the
  reference entry, with the full reference as hover tooltip.
"""

from __future__ import annotations

import hashlib
import io
import os
import re
import tempfile
import zipfile
from collections.abc import Callable
from dataclasses import dataclass, field
from itertools import zip_longest
from pathlib import Path
from typing import BinaryIO

from ..bib.bibtex import Entry
from ..bib.style import CitationEngine
from ..bib.word_sources import item_props, sources_part
from ..latex.reader import BookmarkNamer, bookmark_names, find_file, is_file
from ..math.omml import MathConverter
from ..model import (
    TOC,
    Abstract,
    Anchor,
    Bibliography,
    Block,
    Caption,
    Cite,
    CodeBlock,
    Document,
    Figure,
    Footnote,
    Heading,
    Image,
    Inline,
    LineBreak,
    Link,
    ListBlock,
    Math,
    MathBlock,
    Paragraph,
    Ref,
    Style,
    Table,
    Text,
    Theorem,
    Tikz,
    TitleBlock,
)
from ..xmlutil import attr, esc, t_elem
from . import parts
from .images import RASTER_EXT, VECTOR_EXT, image_size, rasterize, sniff
from .tikz import Rendered, TikzRenderer

EMU_PER_TWIP = 635
_PAPER = {
    "letter": (12240, 15840),
    "a4": (11906, 16838),
    "a5": (8391, 11906),
    "legal": (12240, 20160),
    "b5": (9978, 14173),
}
_SAFE_URL = re.compile(r"^(https?|mailto|ftp|doi):", re.I)
_LENGTH = re.compile(
    r"^\s*([\d.]*)\s*\\?(textwidth|linewidth|columnwidth|hsize|textheight|paperwidth|"
    r"in|cm|mm|pt|bp|pc|em|ex)\s*$"
)
_NUMPR_OFF = '<w:numPr><w:ilvl w:val="0"/><w:numId w:val="0"/></w:numPr>'


@dataclass(slots=True)
class WriterOptions:
    font: str | None = None  # None: Cambria, or Times New Roman for an APA manuscript
    math_font: str = "Cambria Math"
    font_size: float | None = None  # None: 11 pt, or 12 pt for an APA manuscript
    paper: str | None = None  # letter | a4 ... (default: document class option or letter)
    margin_in: float = 1.0
    link_color: str | None = None
    update_fields: bool = False
    embed_sources: bool = True
    tooltips: bool = True
    rasterize: bool = True
    page_numbers: bool = True
    created: str | None = None  # W3CDTF timestamp for docProps, None = omit (privacy)
    tikz: bool = True  # compile TikZ pictures with the local TeX installation
    tikz_engine: str | None = None  # pdflatex (default) | lualatex | xelatex
    tikz_cache: bool = True  # reuse compiled pictures across runs


@dataclass(slots=True)
class _Rels:
    items: list[tuple[str, str, str, bool]] = field(default_factory=list)
    _index: dict[tuple[str, str], str] = field(default_factory=dict)

    def add(self, typ: str, target: str, external: bool = False) -> str:
        key = (typ, target)
        rid = self._index.get(key)
        if rid is None:
            rid = f"rId{len(self.items) + 1}"
            self.items.append((rid, typ, target, external))
            self._index[key] = rid
        return rid


class DocxWriter:
    """Serialise a :class:`~loyaltex.model.Document` to a ``.docx`` package."""

    def __init__(
        self,
        doc: Document,
        engine: CitationEngine | None = None,
        options: WriterOptions | None = None,
        warn: Callable[[str], None] | None = None,
    ) -> None:
        self.doc = doc
        self.engine = engine
        self.opts = options or WriterOptions()
        self.apa = doc.meta.apa
        self.manuscript = self.apa is not None and self.apa.manuscript
        self.font = self.opts.font or ("Times New Roman" if self.manuscript else "Cambria")
        self.font_size = self.opts.font_size or (12.0 if self.manuscript else 11.0)
        self._warn = warn or doc.warnings.append
        custom_font = self.opts.math_font if self.opts.math_font != "Cambria Math" else None
        self.math = MathConverter(font=custom_font, warn=self._warn)
        self.rels = {"document": _Rels(), "footnotes": _Rels()}
        self.part = "document"
        self.media: dict[str, bytes] = {}
        self._media_by_path: dict[str, str] = {}
        self.footnotes: list[str] = []
        self._bm = 0
        self._bm_written: set[str] = set()
        self._docpr = 0
        self.nums: list[tuple[int, int, int, int]] = []
        self.extra_abs: list[str] = []
        self._next_num = 4
        self._next_abs = 4
        self._fnref_pending = False
        self._in_cell = False
        self._bib_names = BookmarkNamer()
        self._bib_written = False
        self._bib_bm: dict[str, str] = {}
        self._rpr_cache: dict[tuple[Style, str | None, bool], str] = {}
        self._after_heading = False  # in the text that a run-in heading starts
        paper = (self.opts.paper or doc.paper or "letter").lower()
        self.page_w, self.page_h = _PAPER.get(paper, _PAPER["letter"])
        self.margin = int(self.opts.margin_in * 1440)
        self.text_w = self.page_w - 2 * self.margin
        if doc.twocolumn:
            self.text_w = (self.text_w - 720) // 2
        self.text_h = self.page_h - 2 * self.margin
        self.stats = {
            "equations": 0,
            "citations": 0,
            "figures": 0,
            "tables": 0,
            "footnotes": 0,
            "tikz": 0,
        }
        self._tikz: dict[str, Rendered | None] = {}
        self._toc_bm: dict[int, str] = {}
        self._headings: list[Heading] = [b for b in doc.blocks if isinstance(b, Heading)]
        for i, h in enumerate(self._headings, start=1):
            if h.level <= 3:
                self._toc_bm[id(h)] = f"_Toc{i:08d}"
        # APA headings carry no numbers (unless the document asks for them with secnumdepth);
        # only an appendix has a letter, and that only when there are several.
        self._appendices = sum(h.appendix and h.level == 1 for h in self._headings)
        self._unnumbered = self.apa is not None and not any(
            h.numbered and not (h.appendix and h.level == 1) for h in self._headings
        )

    # ------------------------------------------------------------------
    # public API
    # ------------------------------------------------------------------
    def build(self) -> dict[str, bytes]:
        """Return the package as ``{part name: bytes}`` (ordered)."""
        self._prepare_tikz()
        n = self._full_width_blocks()
        head = self.blocks(self.doc.blocks[:n])
        body = self.blocks(self.doc.blocks[n:])
        if not body.endswith("</w:p>"):
            body += "<w:p></w:p>"
        body = self._place_lost_labels(body)
        doc_rels = self.rels["document"]
        doc_rels.add("styles", "styles.xml")
        doc_rels.add("settings", "settings.xml")
        doc_rels.add("numbering", "numbering.xml")
        doc_rels.add("fontTable", "fontTable.xml")
        headers = self._headers()
        has_footer = self.opts.page_numbers and not self.manuscript
        if self.footnotes:
            doc_rels.add("footnotes", "footnotes.xml")
        entries = self._source_entries()
        if entries:
            doc_rels.add("customXml", "../customXml/item1.xml")
        refs = "".join(
            f'<w:headerReference w:type="{typ}" r:id="{doc_rels.add("header", name)}"/>'
            for name, (typ, _) in headers.items()
        )
        if has_footer:
            rid = doc_rels.add("footer", "footer1.xml")
            refs += f'<w:footerReference w:type="default" r:id="{rid}"/>'
        cols = 2 if self.doc.twocolumn else 1
        if head:  # a section of its own, which takes the page's footer with it
            head += f"<w:p><w:pPr>{self.sect_pr(refs, 1)}</w:pPr></w:p>"
            sect = self.sect_pr('<w:type w:val="continuous"/>', cols)
        else:
            sect = self.sect_pr(refs, cols, first_page=len(headers) > 1)
        document = (
            parts.XML_DECL + f"<w:document {parts.DOC_NS}><w:body>{head}{body}{sect}"
            "</w:body></w:document>"
        )
        out: dict[str, bytes] = {}
        exts = {name.rsplit(".", 1)[1] for name in self.media}
        out["[Content_Types].xml"] = parts.content_types(
            exts, bool(self.footnotes), bool(entries), has_footer, list(headers)
        ).encode()
        out["_rels/.rels"] = parts.root_rels().encode()
        meta = self.doc.meta
        out["docProps/core.xml"] = parts.core_props(
            meta.plain_title, meta.plain_authors, meta.keywords, self.opts.created
        ).encode()
        out["docProps/app.xml"] = parts.app_props().encode()
        out["word/document.xml"] = document.encode()
        out["word/_rels/document.xml.rels"] = parts.rels_xml(doc_rels.items).encode()
        out["word/styles.xml"] = parts.styles(
            self.font,
            self.font_size,
            link_color=self.opts.link_color,
            line_spacing=2.0 if self.manuscript else self.doc.line_spacing,
            apa=self.apa,
            numbered=not self._unnumbered,
        ).encode()
        out["word/settings.xml"] = parts.settings(
            self.opts.math_font, bool(self.footnotes), self.opts.update_fields
        ).encode()
        out["word/numbering.xml"] = parts.numbering(
            self.extra_abs, self.nums, not self._unnumbered
        ).encode()
        out["word/fontTable.xml"] = parts.font_table(
            [self.font, self.opts.math_font, "Consolas", "Calibri"]
        ).encode()
        for name, (_, text) in headers.items():
            out[f"word/{name}"] = parts.header(text, self.opts.page_numbers, self.text_w).encode()
        if has_footer:
            out["word/footer1.xml"] = parts.footer().encode()
        if self.footnotes:
            out["word/footnotes.xml"] = parts.footnotes(self.footnotes).encode()
            if self.rels["footnotes"].items:
                out["word/_rels/footnotes.xml.rels"] = parts.rels_xml(
                    self.rels["footnotes"].items
                ).encode()
        for name, data in self.media.items():
            out[f"word/media/{name}"] = data
        if entries:
            guid = "{5A6E4B4C-1F0D-4C7E-8B53-6C0FA1E2D3B4}"
            numeric = self.engine.numeric if self.engine else True
            out["customXml/item1.xml"] = sources_part(entries, numeric).encode()
            out["customXml/itemProps1.xml"] = item_props(guid).encode()
            out["customXml/_rels/item1.xml.rels"] = parts.rels_xml(
                [("rId1", "customXmlProps", "itemProps1.xml", False)]
            ).encode()
        return out

    def write(self, target: str | os.PathLike[str] | BinaryIO) -> None:
        pkg = self.build()
        if isinstance(target, (str, os.PathLike)):
            path = Path(target)
            path.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(prefix=".loyaltex-", suffix=".docx", dir=path.parent)
            try:
                with os.fdopen(fd, "wb") as fh:
                    _zip(pkg, fh)
                os.replace(tmp, path)
            except BaseException:
                if os.path.exists(tmp):
                    os.unlink(tmp)
                raise
        else:
            _zip(pkg, target)

    def to_bytes(self) -> bytes:
        buf = io.BytesIO()
        _zip(self.build(), buf)
        return buf.getvalue()

    # ------------------------------------------------------------------
    # helpers
    # ------------------------------------------------------------------
    def warn(self, msg: str) -> None:
        self._warn(msg)

    def _source_entries(self) -> list[Entry]:
        if not self.opts.embed_sources or self.engine is None or not self.engine.entries:
            return []
        return [
            self.engine.entries[r.key]
            for r in self.engine.records()
            if r.key in self.engine.entries
        ]

    def _full_width_blocks(self) -> int:
        """How many blocks an APA journal paper sets above its two columns."""
        if self.apa is None or not self.doc.twocolumn:
            return 0
        n = 0
        for blk in self.doc.blocks:
            keywords = isinstance(blk, Paragraph) and blk.style == "Keywords"
            if not keywords and not isinstance(blk, (TitleBlock, Abstract)):
                break
            n += 1
        return n

    def _headers(self) -> dict[str, tuple[str, str]]:
        """The page headers of an APA manuscript: part name -> (page type, running head)."""
        if self.apa is None or not self.manuscript:
            return {}
        head = self.apa.running_head
        if not head and not self.opts.page_numbers:
            return {}
        headers = {"header1.xml": ("default", head)}
        if head and self.apa.edition < 7:
            headers["header2.xml"] = ("first", "Running head: " + head)
        return headers

    def _place_lost_labels(self, body: str) -> str:
        """Give every label a target, whatever became of the place it was in.

        Word shows "Error! Reference source not found." for a reference to a bookmark that
        does not exist, so a label whose place was not written moves to the end of the text.
        """
        lost = {i.bookmark: k for k, i in self.doc.labels.items()}
        lost = {bm: k for bm, k in lost.items() if bm not in self._bm_written}
        if not lost:
            return body
        for key in lost.values():
            self.warn(f"label '{key}' has no place in the Word document; its links go to the end")
        return body.removesuffix("</w:p>") + "".join(self.bookmarks(list(lost))) + "</w:p>"

    def bookmarks(self, names: list[str]) -> tuple[str, str]:
        if not names:
            return "", ""
        starts, ends = [], []
        for n in names:
            self._bm += 1
            self._bm_written.add(n)
            starts.append(f'<w:bookmarkStart w:id="{self._bm}" w:name="{attr(n)}"/>')
            ends.append(f'<w:bookmarkEnd w:id="{self._bm}"/>')
        return "".join(starts), "".join(reversed(ends))

    def bib_bookmark(self, key: str) -> str:
        bm = self._bib_bm.get(key)
        if bm is None:
            bm = self._bib_names.make("bib_", key)
            self._bib_bm[key] = bm
        return bm

    def p(
        self,
        content: str,
        *,
        style: str | None = None,
        jc: str | None = None,
        numpr: str = "",
        ind: str = "",
        keep_next: bool = False,
        spacing: str = "",
        bookmarks: list[str] | None = None,
        shading: str = "",
        page_break: bool = False,
        runs_on: bool = False,
    ) -> str:
        """A paragraph; with *runs_on* the next one continues on the same line."""
        ppr = []
        if style:
            ppr.append(f'<w:pStyle w:val="{style}"/>')
        if keep_next:
            ppr.append("<w:keepNext/>")
        if page_break:
            ppr.append("<w:pageBreakBefore/>")
        if numpr:
            ppr.append(numpr)
        if shading:
            ppr.append(shading)
        if spacing:
            ppr.append(spacing)
        if ind:
            ppr.append(ind)
        if jc:
            ppr.append(f'<w:jc w:val="{jc}"/>')
        if runs_on:  # what Word calls a style separator
            ppr.append("<w:rPr><w:vanish/><w:specVanish/></w:rPr>")
        if self._fnref_pending:
            self._fnref_pending = False
            content = (
                '<w:r><w:rPr><w:rStyle w:val="FootnoteReference"/></w:rPr><w:footnoteRef/>'
                '</w:r><w:r><w:t xml:space="preserve"> </w:t></w:r>' + content
            )
        bs, be = self.bookmarks(bookmarks or [])
        pp = f"<w:pPr>{''.join(ppr)}</w:pPr>" if ppr else ""
        return f"<w:p>{pp}{bs}{content}{be}</w:p>"

    def rpr(self, style: Style, rstyle: str | None = None) -> str:
        key = (style, rstyle, self._after_heading)
        cached = self._rpr_cache.get(key)
        if cached is not None:
            return cached
        r = []
        if rstyle:
            r.append(f'<w:rStyle w:val="{rstyle}"/>')
        if style.mono:
            r.append('<w:rFonts w:ascii="Consolas" w:hAnsi="Consolas" w:cs="Consolas"/>')
        elif style.sans:
            r.append('<w:rFonts w:ascii="Calibri" w:hAnsi="Calibri" w:cs="Calibri"/>')
        if style.bold:
            r.append("<w:b/><w:bCs/>")
        elif self._after_heading:  # LibreOffice sets such text in the style of the heading
            r.append('<w:b w:val="0"/><w:bCs w:val="0"/>')
        if style.italic:
            r.append("<w:i/><w:iCs/>")
        elif self._after_heading:
            r.append('<w:i w:val="0"/><w:iCs w:val="0"/>')
        if style.smallcaps:
            r.append("<w:smallCaps/>")
        if style.strike:
            r.append("<w:strike/>")
        if style.color:
            r.append(f'<w:color w:val="{style.color}"/>')
        if style.size:
            hp = max(2, int(round(self.font_size * style.size * 2)))
            r.append(f'<w:sz w:val="{hp}"/><w:szCs w:val="{hp}"/>')
        if style.underline:
            r.append('<w:u w:val="single"/>')
        if style.vert:
            r.append(f'<w:vertAlign w:val="{style.vert}"/>')
        out = f"<w:rPr>{''.join(r)}</w:rPr>" if r else ""
        self._rpr_cache[key] = out
        return out

    def run(self, text: str, style: Style = Style(), rstyle: str | None = None) -> str:
        if not text:
            return ""
        rpr = self.rpr(style, rstyle)
        if "\t" in text or "\n" in text:
            pieces = re.split(r"(\t|\n)", text)
            inner = "".join(
                "<w:tab/>" if s == "\t" else "<w:br/>" if s == "\n" else t_elem(s)
                for s in pieces
                if s
            )
            return f"<w:r>{rpr}{inner}</w:r>"
        return f"<w:r>{rpr}{t_elem(text)}</w:r>"

    def field(
        self, instr: str, cached: str, style: Style = Style(), rstyle: str | None = None
    ) -> str:
        rpr = self.rpr(style, rstyle)
        return (
            f'<w:r>{rpr}<w:fldChar w:fldCharType="begin"/></w:r>'
            f'<w:r>{rpr}<w:instrText xml:space="preserve">{esc(instr)}</w:instrText></w:r>'
            f'<w:r>{rpr}<w:fldChar w:fldCharType="separate"/></w:r>'
            f"<w:r>{rpr}{t_elem(cached)}</w:r>"
            f'<w:r>{rpr}<w:fldChar w:fldCharType="end"/></w:r>'
        )

    def number_field(self, number: str, seq: str, within: bool, style: Style = Style()) -> str:
        """A caption/equation number as Word SEQ (+STYLEREF) fields with cached values."""
        lettered = re.fullmatch(r"([A-Z])(\d+)", number) if self.apa else None
        if lettered:  # Table A1, in the appendix of an APA paper: a sequence per appendix
            letter, n = lettered.groups()
            return self.run(letter, style) + self.field(
                f" SEQ {seq}_{letter} \\* ARABIC ", n, style
            )
        if within and "." in number:
            prefix, n = number.rsplit(".", 1)
            return (
                self.field(" STYLEREF 1 \\s ", prefix, style)
                + self.run(".", style)
                + self.field(f" SEQ {seq} \\* ARABIC \\s 1 ", n, style)
            )
        return self.field(f" SEQ {seq} \\* ARABIC ", number, style)

    # ------------------------------------------------------------------
    # inlines
    # ------------------------------------------------------------------
    def inlines(self, inl: list[Inline]) -> str:
        out: list[str] = []
        for node in inl:
            t = type(node)
            if t is Text:
                out.append(self.run(node.text, node.style))  # type: ignore[union-attr]
            elif t is Math:
                self.stats["equations"] += 1
                out.append(self.math.omml(node.latex))  # type: ignore[union-attr]
            elif t is Cite:
                out.append(self.cite(node))  # type: ignore[arg-type]
            elif t is Ref:
                out.append(self.ref(node))  # type: ignore[arg-type]
            elif t is Link:
                out.append(self.link(node))  # type: ignore[arg-type]
            elif t is Footnote:
                out.append(self.footnote(node))  # type: ignore[arg-type]
            elif t is LineBreak:
                out.append("<w:r><w:br/></w:r>")
            elif t is Tikz:
                out.append(self.tikz(node))  # type: ignore[arg-type]
            elif t is Image:
                out.append(self.image(node))  # type: ignore[arg-type]
            elif t is Anchor:
                bs, be = self.bookmarks(node.names)  # type: ignore[union-attr,arg-type]
                out.append(bs + be)
        return "".join(out)

    def cite(self, c: Cite) -> str:
        self.stats["citations"] += len(c.keys)
        if self.engine is None:
            self.warn("citations found but no bibliography was available")
            return self.run("[" + ", ".join(c.keys) + "?]", c.style)
        out = []
        for seg in self.engine.cite(c):
            if seg.key is None:
                out.append(self.run(seg.text, c.style))
                continue
            rec = self.engine.recs.get(seg.key)
            tip = ""
            if rec is not None and self.opts.tooltips and rec.tooltip:
                tip = f' w:tooltip="{attr(rec.tooltip)}"'
            out.append(
                f'<w:hyperlink w:anchor="{self.bib_bookmark(seg.key)}"{tip} w:history="1">'
                f"{self.run(seg.text, c.style, 'CitationLink')}</w:hyperlink>"
            )
        return "".join(out)

    def ref(self, r: Ref) -> str:
        info = self.doc.labels.get(r.label)
        if info is None:
            self.warn(f"reference to undefined label '{r.label}'")
            return self.run("??", r.style.but(bold=True))
        num = info.number or "?"
        kind = r.kind
        if kind == "nameref":
            text = info.title or num
            return (
                f'<w:hyperlink w:anchor="{attr(info.bookmark)}" w:history="1">'
                f"{self.run(text, r.style, 'CrossReference')}</w:hyperlink>"
            )
        # \* MERGEFORMAT keeps our formatting instead of copying the target's (e.g. bold)
        if kind == "pageref":
            return self.field(
                f" PAGEREF {info.bookmark} \\h \\* MERGEFORMAT ", "?", r.style, "CrossReference"
            )
        if not info.number and info.title:  # an unnumbered section: its title says more than "?"
            return self.link(Link("#" + r.label, [Text(info.title, r.style)]))
        if info.kind == "appendix" and self._unnumbered:
            # The letter is a SEQ field, or is not printed at all when there is one appendix
            core = (
                self.field(
                    f" REF {info.bookmark} \\h \\* MERGEFORMAT ", num, r.style, "CrossReference"
                )
                if self._appendices > 1
                else self.link(Link("#" + r.label, [Text(num, r.style)]))
            )
        elif info.kind in ("section", "chapter", "appendix") and info.number:
            core = self.field(
                f" REF {info.bookmark} \\w \\h \\* MERGEFORMAT ", num, r.style, "CrossReference"
            )
        elif info.kind in ("equation", "figure", "table", "theorem", "algorithm") and info.number:
            core = self.field(
                f" REF {info.bookmark} \\h \\* MERGEFORMAT ", num, r.style, "CrossReference"
            )
        else:
            core = (
                f'<w:hyperlink w:anchor="{attr(info.bookmark)}" w:history="1">'
                f"{self.run(num, r.style, 'CrossReference')}</w:hyperlink>"
            )
        if kind == "eqref" or (info.kind == "equation" and kind in ("cref", "Cref", "autoref")):
            core = self.run("(", r.style) + core + self.run(")", r.style)
        if kind in ("autoref", "cref", "Cref"):
            word = info.display or {
                "section": "Section",
                "equation": "Equation",
                "figure": "Figure",
                "table": "Table",
                "chapter": "Chapter",
                "appendix": "Appendix",
                "item": "item",
            }.get(info.kind, "")
            if kind == "cref":
                word = {
                    "Equation": "eq.",
                    "Figure": "fig.",
                    "Section": "section",
                    "Table": "table",
                    "Chapter": "chapter",
                    "Appendix": "appendix",
                }.get(word, word.lower())
            if word:
                core = self.run(word + " ", r.style) + core
        return core

    def link(self, lk: Link) -> str:
        url = lk.url
        rstyle = "CrossReference" if url.startswith("#") else "Hyperlink"
        inner = "".join(
            self.run(t.text, t.style, rstyle) if isinstance(t, Text) else self.inlines([t])
            for t in lk.children
        )
        if url.startswith("#"):
            info = self.doc.labels.get(url[1:])
            if info is None:
                self.warn(f"internal link to unknown label '{url[1:]}'")
                return inner
            return (
                f'<w:hyperlink w:anchor="{attr(info.bookmark)}" w:history="1">{inner}</w:hyperlink>'
            )
        if url.lower().startswith("doi:"):
            url = "https://doi.org/" + url[4:]
        safe = _SAFE_URL.match(url)
        if not safe and not url.startswith("www."):
            self.warn(f"link target '{url}' is not a web or e-mail address; kept as text")
            return inner
        if url.startswith("www."):
            url = "https://" + url
        elif safe:  # schemes are case-insensitive: write the canonical lower case (RFC 3986)
            url = safe.group(1).lower() + url[safe.end(1) :]
        rid = self.rels[self.part].add("hyperlink", url, external=True)
        return f'<w:hyperlink r:id="{rid}" w:history="1">{inner}</w:hyperlink>'

    def footnote(self, fn: Footnote) -> str:
        if self.part == "footnotes":  # footnote inside a footnote: inline it
            # Only its running text fits in the outer note. What goes (a heading, a list)
            # keeps its bookmarks, so that a \ref to a \label in it still has a target.
            inner = []
            for blk in fn.blocks:
                text = blk.inlines if isinstance(blk, Paragraph) else []
                names = blk.bookmarks if isinstance(blk, Paragraph) else bookmark_names(blk)
                bs, be = self.bookmarks(names)
                inner.append(bs + self.inlines(text) + be)
            return self.run(" (", Style()) + "".join(inner) + self.run(")", Style())
        self.stats["footnotes"] += 1
        fid = len(self.footnotes) + 1
        prev = self.part
        self.part = "footnotes"
        self._fnref_pending = True
        blocks = fn.blocks or [Paragraph([], "FootnoteText")]
        body = self.blocks(blocks, default_style="FootnoteText")
        if self._fnref_pending:  # first block was not a paragraph
            body = self.p("", style="FootnoteText") + body
        self.part = prev
        self.footnotes.append(f'<w:footnote w:id="{fid}">{body}</w:footnote>')
        return (
            f'<w:r><w:rPr><w:rStyle w:val="FootnoteReference"/></w:rPr>'
            f'<w:footnoteReference w:id="{fid}"/></w:r>'
        )

    # -- images -----------------------------------------------------------
    def _find_image(self, name: str) -> Path | None:
        base = Path(self.doc.base_dir)
        dirs = [base] + [base / g for g in self.doc.graphics_paths]
        exts = ["", ".png", ".jpg", ".jpeg", ".gif", ".bmp", ".pdf", ".eps"]
        for d in dirs:
            for ext in exts:
                p = find_file(d / (name + ext))
                if p is None:
                    continue
                if not self.doc.allow_outside:
                    try:
                        p.relative_to(base.resolve())
                    except ValueError:
                        self.warn(f"refused to embed '{name}': outside the document folder")
                        return None
                if is_file(p):
                    return p
        return None

    def _length_emu(self, spec: str) -> int | None:
        m = _LENGTH.match(spec)
        if not m:
            return None
        factor = float(m.group(1)) if m.group(1) not in ("", ".") else 1.0
        unit = m.group(2)
        twips = {
            "textwidth": self.text_w,
            "linewidth": self.text_w,
            "columnwidth": self.text_w,
            "hsize": self.text_w,
            "textheight": self.text_h,
            "paperwidth": self.page_w,
        }
        if unit in twips:
            return int(factor * twips[unit] * EMU_PER_TWIP)
        per = {
            "in": 914400,
            "cm": 360000,
            "mm": 36000,
            "pt": 12700,
            "bp": 12700,
            "pc": 152400,
            "em": int(self.font_size * 12700),
            "ex": int(self.font_size * 6350),
        }
        return int(factor * per[unit])

    def image(self, img: Image) -> str:
        path = self._find_image(img.path)
        if path is None:
            self.warn(f"figure file '{img.path}' not found")
            return self.run(f"[missing figure: {img.path}]", Style(italic=True))
        data: bytes | None = None
        suffix = path.suffix.lower()
        if suffix in VECTOR_EXT:
            for alt in (".png", ".jpg", ".jpeg"):
                cand = path.with_suffix(alt)
                if cand.is_file():
                    data = cand.read_bytes()
                    break
            if data is None and self.opts.rasterize:
                data = rasterize(path)
            if data is None:
                self.warn(
                    f"could not embed vector figure '{path.name}' "
                    "(install poppler or Ghostscript, or provide a PNG)"
                )
                return self.run(f"[figure: {path.name}]", Style(italic=True))
        elif suffix in RASTER_EXT or suffix == "":
            data = path.read_bytes()
        else:
            self.warn(f"unsupported image format '{path.name}'")
            return self.run(f"[figure: {path.name}]", Style(italic=True))
        fmt = sniff(data)
        if fmt is None:
            self.warn(f"'{path.name}' is not a recognised image")
            return self.run(f"[figure: {path.name}]", Style(italic=True))
        self.stats["figures"] += 1
        key = str(path) + ("#r" if suffix in VECTOR_EXT else "")
        name = self._media_part(data, "jpeg" if fmt == "jpeg" else fmt, key)
        rid = self.rels[self.part].add("image", f"media/{name}")
        wpx, hpx, dx, dy = image_size(data)
        if wpx <= 0 or hpx <= 0:
            wpx, hpx, dx, dy = 400, 300, 96.0, 96.0
        cx = int(wpx / dx * 914400)
        cy = int(hpx / dy * 914400)
        opts = img.options
        w = self._length_emu(opts["width"]) if "width" in opts else None
        h = self._length_emu(opts["height"]) if "height" in opts else None
        if w and h and "keepaspectratio" not in opts:
            cx, cy = w, h
        elif w and h:
            s = min(w / cx, h / cy)
            cx, cy = int(cx * s), int(cy * s)
        elif w:
            cy = int(cy * w / cx)
            cx = w
        elif h:
            cx = int(cx * h / cy)
            cy = h
        elif "scale" in opts:
            try:
                s = float(opts["scale"])
                cx, cy = int(cx * s), int(cy * s)
            except ValueError:
                pass  # scale=<not a number>: keep the natural size
        max_w = self.text_w * EMU_PER_TWIP
        if cx > max_w:
            cy = int(cy * max_w / cx)
            cx = max_w
        return self._drawing(rid, cx, cy, name, img.alt or name)

    def _drawing(
        self, rid: str, cx: int, cy: int, name: str, alt: str, svg_rid: str | None = None
    ) -> str:
        """An inline picture; with *svg_rid* Word 2016+ shows the SVG, older Word the PNG."""
        self._docpr += 1
        did = self._docpr
        ext = ""
        if svg_rid:
            ext = (
                '<a:extLst><a:ext uri="{96DAC541-7B7A-43D3-8B79-37D633B846F1}">'
                '<asvg:svgBlip xmlns:asvg="http://schemas.microsoft.com/office/drawing/2016/SVG/main" '  # DevSkim: ignore DS137138
                f'r:embed="{svg_rid}"/></a:ext></a:extLst>'
            )
        return (
            '<w:r><w:drawing><wp:inline distT="0" distB="0" distL="0" distR="0">'
            f'<wp:extent cx="{cx}" cy="{cy}"/><wp:effectExtent l="0" t="0" r="0" b="0"/>'
            f'<wp:docPr id="{did}" name="Picture {did}" descr="{attr(alt)}"/>'
            '<wp:cNvGraphicFramePr><a:graphicFrameLocks noChangeAspect="1"/></wp:cNvGraphicFramePr>'
            '<a:graphic><a:graphicData uri="http://schemas.openxmlformats.org/drawingml/2006/picture">'  # DevSkim: ignore DS137138
            f'<pic:pic><pic:nvPicPr><pic:cNvPr id="0" name="{attr(name)}"/><pic:cNvPicPr/></pic:nvPicPr>'
            f'<pic:blipFill><a:blip r:embed="{rid}">{ext}</a:blip>'
            "<a:stretch><a:fillRect/></a:stretch></pic:blipFill>"
            f'<pic:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm>'
            '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom></pic:spPr></pic:pic>'
            "</a:graphicData></a:graphic></wp:inline></w:drawing></w:r>"
        )

    def _media_part(self, data: bytes, ext: str, key: str) -> str:
        name = self._media_by_path.get(key)
        if name is None:
            name = f"image{len(self.media) + 1}.{ext}"
            self.media[name] = data
            self._media_by_path[key] = name
        return name

    # -- TikZ ---------------------------------------------------------------
    def _prepare_tikz(self) -> None:
        """Compile every TikZ picture in the document up front, in parallel."""
        sources = [t.source for t in _tikz_nodes(self.doc.blocks)]
        if not sources:
            return
        if not self.opts.tikz:
            self.warn(f"{len(sources)} TikZ figure(s) left out (TikZ rendering is turned off)")
            return
        cache = None
        if self.opts.tikz_cache:
            from ..security.nvd import default_cache_dir

            cache = default_cache_dir() / "tikz"
        renderer = TikzRenderer(
            self.doc.base_dir,
            self.doc.tikz_preamble,
            engine=self.opts.tikz_engine,
            cache_dir=cache,
            allow_outside=self.doc.allow_outside,
            warn=self.warn,
        )
        if not renderer.available:
            self.warn(
                f"{len(set(sources))} TikZ figure(s) not rendered: {renderer.why_unavailable()}"
            )
            return
        self._tikz = renderer.render_many(sources)

    def tikz(self, node: Tikz) -> str:
        r = self._tikz.get(node.source)
        if r is None:
            return self.run("[TikZ figure not rendered]", Style(italic=True))
        self.stats["figures"] += 1
        self.stats["tikz"] += 1
        key = "tikz:" + hashlib.sha256(node.source.encode("utf-8", "replace")).hexdigest()
        png = self._media_part(r.png, "png", key + ".png")
        rid = self.rels[self.part].add("image", f"media/{png}")
        svg_rid = None
        if r.svg is not None:
            svg = self._media_part(r.svg, "svg", key + ".svg")
            svg_rid = self.rels[self.part].add("image", f"media/{svg}")
        cx = int(r.width_pt * 12700)
        cy = int(r.height_pt * 12700)
        max_w = self.text_w * EMU_PER_TWIP
        if cx > max_w:
            cy = int(cy * max_w / cx)
            cx = max_w
        return self._drawing(rid, cx, cy, png, "TikZ figure", svg_rid)

    # ------------------------------------------------------------------
    # blocks
    # ------------------------------------------------------------------
    def blocks(
        self, blocks: list[Block], default_style: str | None = None, list_depth: int = 0
    ) -> str:
        out: list[str] = []
        runs_on = False
        for blk, after in zip_longest(blocks, blocks[1:]):
            if isinstance(blk, Paragraph):
                outer, self._after_heading = self._after_heading, runs_on
                prefix = self.run(" ") if runs_on else ""
                out.append(self.paragraph(blk, default_style, prefix=prefix))
                self._after_heading, runs_on = outer, False
            elif isinstance(blk, Heading):
                runs_on = (
                    self._is_run_in(blk)
                    and isinstance(after, Paragraph)
                    and after.style is None
                    and after.align is None
                )
                out.append(self.heading(blk, runs_on))
            elif isinstance(blk, Table):
                note = isinstance(after, Paragraph) and after.style == "TableNote"
                out.append(self.table(blk, spacer=not note))
            else:
                out.append(self.block(blk, default_style, list_depth))
        return "".join(out)

    def block(self, blk: Block, default_style: str | None = None, list_depth: int = 0) -> str:
        if isinstance(blk, Paragraph):
            return self.paragraph(blk, default_style)
        if isinstance(blk, Heading):
            return self.heading(blk)
        if isinstance(blk, MathBlock):
            return self.math_block(blk)
        if isinstance(blk, ListBlock):
            return self.list_block(blk, list_depth)
        if isinstance(blk, Table):
            return self.table(blk)
        if isinstance(blk, Figure):
            return self.figure(blk)
        if isinstance(blk, CodeBlock):
            return self.code(blk)
        if isinstance(blk, Theorem):
            return self.theorem(blk)
        if isinstance(blk, TitleBlock):
            return self.title(blk)
        if isinstance(blk, Abstract):
            head = self.p(self.run("Abstract"), style="AbstractTitle", page_break=self.manuscript)
            return head + self.blocks(blk.blocks, "Abstract")
        if isinstance(blk, Bibliography):
            return self.bibliography(blk)
        if isinstance(blk, TOC):
            return self.toc(blk)
        # the Block union is exhausted: what remains is a PageBreak
        return '<w:p><w:r><w:br w:type="page"/></w:r></w:p>'

    def paragraph(
        self,
        p: Paragraph,
        default_style: str | None = None,
        *,
        prefix: str = "",
        suffix: str = "",
        keep_next: bool = False,
        numpr: str = "",
        ind: str = "",
        style_override: str | None = None,
        spacing: str = "",
    ) -> str:
        if style_override:
            style = style_override
        elif p.style:
            style = p.style
        elif self._in_cell:
            style = "Compact"
        elif default_style:
            style = default_style
        else:
            # center, flushleft and \\raggedright set the first-line indent to zero
            style = "FirstParagraph" if p.first or p.align else "BodyText"
        jc = {"center": "center", "left": "left", "right": "right", "both": "both"}.get(
            p.align or ""
        )
        content = prefix + self.inlines(p.inlines) + suffix
        return self.p(
            content,
            style=style,
            jc=jc,
            numpr=numpr,
            ind=ind,
            keep_next=keep_next,
            bookmarks=p.bookmarks,
            spacing=spacing,
            page_break=self.manuscript and style == "TextTitle",
        )

    def _is_run_in(self, h: Heading) -> bool:
        """APA's lower headings start the first line of their text."""
        return self.apa is not None and h.level >= (4 if self.apa.edition >= 7 else 3)

    def _appendix_label(self, h: Heading) -> str:
        """The line above the title of an APA appendix: "Appendix", or "Appendix B"."""
        bs, be = self.bookmarks(h.bookmarks)
        content = self.run("Appendix") + bs + be
        if self._appendices > 1:
            letter = self.field(" SEQ Appendix \\* ALPHABETIC ", h.number)
            content = self.run("Appendix ") + bs + letter + be
        return self.p(content, style="AppendixLabel", page_break=self.manuscript)

    def heading(self, h: Heading, runs_on: bool = False) -> str:
        lvl = min(max(h.level, 1), 6)
        label = ""
        bookmarks = h.bookmarks
        if self._unnumbered:
            numpr = ""
            if h.numbered:
                label = self._appendix_label(h)
                bookmarks = []
        elif not h.numbered:
            numpr = _NUMPR_OFF if lvl <= 3 else ""
        elif h.appendix:
            numpr = (
                f'<w:numPr><w:ilvl w:val="{lvl - 1}"/>'
                f'<w:numId w:val="{parts.NUM_APPENDIX}"/></w:numPr>'
            )
        elif lvl > 3:
            numpr = (
                f'<w:numPr><w:ilvl w:val="{lvl - 1}"/>'
                f'<w:numId w:val="{parts.NUM_HEADINGS}"/></w:numPr>'
            )
        else:
            numpr = ""
        toc = self._toc_bm.get(id(h))
        content = self.inlines(h.inlines)
        if self._is_run_in(h) and _last_char(h.inlines) not in ".?!:":
            content += self.run(".")
        return label + self.p(
            content,
            style=f"Heading{lvl}",
            numpr=numpr,
            bookmarks=bookmarks + ([toc] if toc else []),
            runs_on=runs_on,
        )

    def title(self, tb: TitleBlock) -> str:
        out = []
        if tb.title:
            out.append(self.p(self.inlines(tb.title), style="Title"))
        for a in tb.authors:
            out.append(self.p(self.inlines(a), style="Author"))
        if tb.date:
            out.append(self.p(self.inlines(tb.date), style="Date"))
        if tb.note:
            out.append(self.p(self.run("Author Note"), style="AuthorNoteTitle"))
            out.append(self.blocks(tb.note, "AuthorNote"))
        return "".join(out)

    def toc(self, t: TOC) -> str:
        if t.kind == "contents":
            title, instr = "Contents", ' TOC \\o "1-3" \\h \\z \\u '
        elif t.kind == "figures":
            title, instr = "List of Figures", ' TOC \\h \\z \\c "Figure" '
        else:
            title, instr = "List of Tables", ' TOC \\h \\z \\c "Table" '
        placeholder = "Right-click here and choose Update Field (or press F9) to build this list."
        head = self.p(self.run(title), style="TOCHeading")
        entries = [h for h in self._headings if id(h) in self._toc_bm]
        if t.kind != "contents" or not entries:
            return head + self.p(self.field(instr, placeholder))
        # Pre-fill the TOC with clickable entries; F9 in Word adds page numbers.
        begin = (
            '<w:r><w:fldChar w:fldCharType="begin"/></w:r>'
            f'<w:r><w:instrText xml:space="preserve">{esc(instr)}</w:instrText></w:r>'
            '<w:r><w:fldChar w:fldCharType="separate"/></w:r>'
        )
        end = '<w:r><w:fldChar w:fldCharType="end"/></w:r>'
        out = [head]
        for i, h in enumerate(entries):
            label = (self.run(h.number) + "<w:r><w:tab/></w:r>") if h.numbered and h.number else ""
            link = (
                f'<w:hyperlink w:anchor="{self._toc_bm[id(h)]}" w:history="1">'
                f"{label}{self.inlines(self._toc_inlines(h.inlines))}"
                "</w:hyperlink>"
            )
            content = (begin if i == 0 else "") + link + (end if i == len(entries) - 1 else "")
            out.append(self.p(content, style=f"TOC{min(h.level, 3)}"))
        return "".join(out)

    def _toc_inlines(self, inl: list[Inline]) -> list[Inline]:
        """Heading text for a TOC entry: references become plain numbers, notes are dropped."""
        out: list[Inline] = []
        for x in inl:
            if isinstance(x, (Text, Math)):
                out.append(x)
            elif isinstance(x, Ref):
                info = self.doc.labels.get(x.label)
                num = info.number if info and info.number else "?"
                out.append(Text(f"({num})" if x.kind == "eqref" else num, x.style))
            elif isinstance(x, Link):
                out.extend(self._toc_inlines(x.children))
        return out

    def code(self, c: CodeBlock) -> str:
        lines = c.text.split("\n") or [""]
        return "".join(
            self.p(self.run(line.replace("\t", "    ")) if line else "", style="SourceCode")
            for line in lines
        )

    # -- display math -------------------------------------------------------
    def _justs(self, kind: str, ncols: int) -> list[str]:
        if kind == "eqnarray":
            return (["right", "center", "left"] * ncols)[:ncols]
        if kind == "align":
            return ["right" if i % 2 == 0 else "left" for i in range(ncols)]
        return ["center"] * ncols

    def math_block(self, mb: MathBlock) -> str:
        rows = mb.rows
        if not rows:
            return ""
        self.stats["equations"] += len(rows)
        bms = [b for r in rows for b in r.bookmarks]
        if all(r.number is None for r in rows):
            if len(rows) == 1 and len(rows[0].cells) == 1:
                return self.p(
                    self.math.omml_para(rows[0].cells[0]), style="Equation", bookmarks=bms
                )
            ncols = max(len(r.cells) for r in rows)
            omml = self.math.grid_omml([r.cells for r in rows], self._justs(mb.kind, ncols))
            return self.p(omml, style="Equation", bookmarks=bms)
        return self.numbered_math(mb)

    def numbered_math(self, mb: MathBlock) -> str:
        ncols = max(len(r.cells) for r in mb.rows)
        justs = self._justs(mb.kind, ncols)
        num_w = 1100
        mid = self.text_w - 2 * num_w
        col_w = mid // ncols
        widths = [num_w] + [col_w] * ncols + [num_w]
        grid = "".join(f'<w:gridCol w:w="{w}"/>' for w in widths)
        within = self.doc.eq_within_section
        rows_xml = []
        for r in mb.rows:
            cells = [self._tc(num_w, self.p("", style="Equation"))]
            for j in range(ncols):
                latex = r.cells[j] if j < len(r.cells) else ""
                jc = {"right": "right", "left": "left"}.get(justs[j], "center")
                content = self.math.omml_para(latex, jc, lead_rel=j > 0) if latex else ""
                cells.append(self._tc(col_w, self.p(content, style="Equation")))
            bs, be = self.bookmarks(r.bookmarks)
            if r.number is not None:
                if r.custom:
                    num = self.run(r.number)
                else:
                    num = self.number_field(r.number, "Equation", within)
                num_xml = self.run("(") + bs + num + be + self.run(")")
            else:  # a \label on an unnumbered row (align*) still needs its target
                num_xml = bs + be
            cells.append(self._tc(num_w, self.p(num_xml, style="Equation", jc="right")))
            rows_xml.append("<w:tr><w:trPr><w:cantSplit/></w:trPr>" + "".join(cells) + "</w:tr>")
        tbl_pr = (
            '<w:tblPr><w:tblW w:w="' + str(self.text_w) + '" w:type="dxa"/><w:jc w:val="center"/>'
            '<w:tblLayout w:type="fixed"/>'
            '<w:tblCellMar><w:left w:w="0" w:type="dxa"/><w:right w:w="0" w:type="dxa"/></w:tblCellMar>'
            '<w:tblLook w:val="0000" w:firstRow="0" w:lastRow="0" w:firstColumn="0" w:lastColumn="0" '
            'w:noHBand="1" w:noVBand="1"/></w:tblPr>'
        )
        return f"<w:tbl>{tbl_pr}<w:tblGrid>{grid}</w:tblGrid>{''.join(rows_xml)}</w:tbl>"

    @staticmethod
    def _tc(width: int, content: str, extra: str = "") -> str:
        return (
            f'<w:tc><w:tcPr><w:tcW w:w="{width}" w:type="dxa"/>{extra}'
            f'<w:vAlign w:val="center"/></w:tcPr>{content}</w:tc>'
        )

    # -- lists --------------------------------------------------------------
    def _new_num(self, abs_id: int, ilvl: int, start: int) -> int:
        nid = self._next_num
        self._next_num += 1
        self.nums.append((nid, abs_id, ilvl, start))
        return nid

    def list_block(self, lst: ListBlock, depth: int) -> str:
        depth = min(depth, 8)
        left = 360 + 360 * (depth + 1)
        if lst.kind == "description":
            out = []
            for item in lst.items:
                bold_label: list[Inline] = [
                    Text(x.text, x.style.but(bold=True)) if isinstance(x, Text) else x
                    for x in (item.label or [])
                ]
                label_xml = self.inlines(bold_label)
                out.append(
                    self._item_blocks(
                        item.blocks,
                        depth,
                        "",
                        label_xml + self.run(" "),
                        f'<w:ind w:left="{left}" w:hanging="360"/>',
                    )
                )
            return "".join(out)
        if lst.kind == "enumerate":
            if lst.fmt is not None:
                aid = self._next_abs
                self._next_abs += 1
                pre, fmt, suf = lst.fmt
                self.extra_abs.append(parts.list_abstract(aid, "enum", (depth, pre, fmt, suf)))
            else:
                aid = parts.ABS_ENUM
            num_id = self._new_num(aid, depth, lst.start)
        else:
            num_id = parts.NUM_BULLETS
        numpr = f'<w:numPr><w:ilvl w:val="{depth}"/><w:numId w:val="{num_id}"/></w:numPr>'
        out = []
        for item in lst.items:
            if item.label is not None:
                label = self.inlines(item.label) + "<w:r><w:tab/></w:r>"
                out.append(
                    self._item_blocks(
                        item.blocks, depth, "", label, f'<w:ind w:left="{left}" w:hanging="360"/>'
                    )
                )
            else:
                out.append(self._item_blocks(item.blocks, depth, numpr, "", ""))
        return "".join(out)

    def _item_blocks(
        self, blocks: list[Block], depth: int, numpr: str, prefix: str, ind: str
    ) -> str:
        left = 360 + 360 * (depth + 1)
        out = []
        first = True
        for blk in blocks:
            if isinstance(blk, Paragraph):
                if first:
                    out.append(
                        self.paragraph(
                            blk, prefix=prefix, numpr=numpr, ind=ind, style_override="ListParagraph"
                        )
                    )
                else:
                    out.append(
                        self.paragraph(
                            blk, ind=f'<w:ind w:left="{left}"/>', style_override="ListParagraph"
                        )
                    )
            else:
                if first:
                    out.append(self.p(prefix, style="ListParagraph", numpr=numpr, ind=ind))
                out.append(self.block(blk, None, depth + 1))
            first = False
        if first:
            out.append(self.p(prefix, style="ListParagraph", numpr=numpr, ind=ind))
        return "".join(out)

    # -- floats -------------------------------------------------------------
    def caption(self, cap: Caption, keep_next: bool) -> str:
        label = {"Figure": "Figure", "Table": "Table", "Algorithm": "Algorithm"}.get(
            cap.kind, cap.kind
        )
        st, sep = Style(), self.run(": ")
        if self.apa and (self.apa.edition >= 7 or label != "Figure"):
            # APA puts the title on a line of its own, below the number
            st, sep = Style(bold=self.apa.edition >= 7), "<w:r><w:br/></w:r>"
        elif self.apa:
            st, sep = Style(italic=True), self.run(". ")
        bs, be = self.bookmarks(cap.bookmarks)
        content = bs + be  # \caption*: no number, but a \label in it still needs its target
        if cap.number:
            number = self.number_field(cap.number, label, self.doc.float_within_section, st)
            content = self.run(label + " ", st) + bs + number + be + sep
        content += self.inlines(cap.inlines)
        return self.p(content, style="Caption", keep_next=keep_next)

    def figure(self, f: Figure) -> str:
        out = []
        if f.caption is not None and f.caption_above:
            out.append(self.caption(f.caption, True))
        caption_below = f.caption is not None and not f.caption_above
        for blk, after in zip_longest(f.blocks, f.blocks[1:]):
            if isinstance(blk, Paragraph):
                note = isinstance(after, Paragraph) and after.style == "TableNote"
                out.append(self.paragraph(blk, keep_next=caption_below or note))
            else:
                out.append(self.block(blk))
        if f.caption is not None and not f.caption_above:
            out.append(self.caption(f.caption, False))
        return "".join(out)

    def table(self, t: Table, spacer: bool = True) -> str:
        self.stats["tables"] += 1
        ncols = max((sum(c.span for c in r.cells) for r in t.rows), default=len(t.aligns))
        ncols = max(ncols, 1)
        col_w = self.text_w // ncols
        grid = "".join(f'<w:gridCol w:w="{col_w}"/>' for _ in range(ncols))
        vlines = (t.vlines + [False] * (ncols + 1))[: ncols + 1]
        rows_xml = []
        nrows = len(t.rows)
        prev_in_cell = self._in_cell
        self._in_cell = True
        try:
            for ri, row in enumerate(t.rows):
                cells = []
                col = 0
                for cell in row.cells:
                    span = max(1, cell.span)
                    borders = []
                    top = row.rule_above
                    for a, z, w in row.partial_rules:
                        if a - 1 <= col and col + span - 1 <= z - 1:
                            top = max(top, w)
                    if top:
                        borders.append(
                            f'<w:top w:val="single" w:sz="{int(top * 8)}" '
                            'w:space="0" w:color="000000"/>'
                        )
                    if vlines[col]:
                        borders.append(
                            '<w:left w:val="single" w:sz="4" w:space="0" w:color="000000"/>'
                        )
                    if ri == nrows - 1 and t.rule_below:
                        borders.append(
                            f'<w:bottom w:val="single" w:sz="{int(t.rule_below * 8)}" '
                            'w:space="0" w:color="000000"/>'
                        )
                    if vlines[min(col + span, ncols)]:
                        borders.append(
                            '<w:right w:val="single" w:sz="4" w:space="0" w:color="000000"/>'
                        )
                    tcpr = f'<w:tcW w:w="{col_w * span}" w:type="dxa"/>'
                    if span > 1:
                        tcpr += f'<w:gridSpan w:val="{span}"/>'
                    if cell.vmerge_continue:
                        tcpr += "<w:vMerge/>"
                    elif cell.rowspan > 1:
                        tcpr += '<w:vMerge w:val="restart"/>'
                    if borders:
                        tcpr += "<w:tcBorders>" + "".join(borders) + "</w:tcBorders>"
                    tcpr += '<w:vAlign w:val="center"/>'
                    jc = {"center": "center", "right": "right", "both": "both"}.get(
                        cell.align, "left"
                    )
                    body = ""
                    if not cell.vmerge_continue:
                        for blk in cell.blocks:
                            if isinstance(blk, Paragraph):
                                body += self.p(
                                    self.inlines(blk.inlines),
                                    style="Compact",
                                    jc=jc,
                                    bookmarks=blk.bookmarks,
                                )
                            else:
                                body += self.block(blk)
                    if not body.endswith("</w:p>"):
                        body += self.p("", style="Compact", jc=jc)
                    cells.append(f"<w:tc><w:tcPr>{tcpr}</w:tcPr>{body}</w:tc>")
                    col += span
                while col < ncols:  # pad short rows
                    cells.append(
                        f'<w:tc><w:tcPr><w:tcW w:w="{col_w}" w:type="dxa"/></w:tcPr>'
                        + self.p("", style="Compact")
                        + "</w:tc>"
                    )
                    col += 1
                trpr = "<w:trPr><w:cantSplit/></w:trPr>"
                rows_xml.append(f"<w:tr>{trpr}{''.join(cells)}</w:tr>")
        finally:
            self._in_cell = prev_in_cell
        tbl_pr = (
            '<w:tblPr><w:tblStyle w:val="AcademicTable"/><w:tblW w:w="0" w:type="auto"/>'
            f'<w:jc w:val="{"left" if self.apa else "center"}"/>'
            '<w:tblLook w:val="0000" w:firstRow="0" w:lastRow="0" '
            'w:firstColumn="0" w:lastColumn="0" w:noHBand="1" w:noVBand="1"/></w:tblPr>'
        )
        tbl = f"<w:tbl>{tbl_pr}<w:tblGrid>{grid}</w:tblGrid>{''.join(rows_xml)}</w:tbl>"
        if t.caption is not None and not t.caption_above:
            return tbl + self.caption(t.caption, False)
        head = self.caption(t.caption, True) if t.caption is not None else ""
        return head + tbl + (self.p("", style="Compact") if spacer else "")

    def theorem(self, th: Theorem) -> str:
        bs, be = self.bookmarks(th.bookmarks)
        if th.style == "proof":
            head = self.run(th.name, Style(italic=True))
            if th.title:
                head = self.inlines(th.title)
            head += self.run(". ", Style(italic=True))
        else:
            bold = th.style in ("plain", "definition")
            st = Style(bold=bold, italic=not bold)
            head = self.run(th.name, st)
            if th.number:
                # literal text: LaTeX theorem counters may be shared between environments,
                # which Word SEQ fields (one sequence per name) cannot express.
                head += self.run(" ", st) + bs + self.run(th.number, st) + be
            if th.title:
                head += self.run(" (", Style()) + self.inlines(th.title) + self.run(")", Style())
            head += self.run(". ", st)
        out = []
        blocks = th.blocks
        qed = self.run(" ∎") if th.style == "proof" else ""
        space = '<w:spacing w:before="160" w:after="60"/>'
        if not blocks or not isinstance(blocks[0], Paragraph):
            out.append(self.p(head, style="FirstParagraph", spacing=space))
            head = ""
        for i, blk in enumerate(blocks):
            last = i == len(blocks) - 1
            if isinstance(blk, Paragraph):
                out.append(
                    self.paragraph(
                        blk,
                        prefix=head if i == 0 else "",
                        suffix=qed if last else "",
                        style_override="FirstParagraph" if i == 0 else None,
                        spacing=space if (i == 0 and head) else "",
                    )
                )
                if last:
                    qed = ""
            else:
                out.append(self.block(blk))
        if qed:
            out.append(self.p(qed, style="FirstParagraph", jc="right"))
        return "".join(out)

    def bibliography(self, b: Bibliography) -> str:
        # One reference list, however many \bibliography, \printbibliography or
        # thebibliography ask for it: a copy would repeat every entry's bookmark, and
        # Word keeps only the first bookmark of a name, so citation links could land
        # on either copy.
        if self._bib_written:
            self.warn("more than one bibliography: the references are listed once, at the first")
            return ""
        self._bib_written = True
        head = self.p(
            self.run(b.title),
            style="ReferencesTitle" if self.apa else "Heading1",
            numpr="" if self._unnumbered else _NUMPR_OFF,
            page_break=self.manuscript,
        )
        if self.engine is None or not self.engine.order:
            if self.doc.cite_order:
                self.warn("no bibliography entries could be resolved")
            return head
        numeric = self.engine.numeric
        out = [head]
        for rec in self.engine.records():
            bm = self.bib_bookmark(rec.key)
            if numeric:
                content = self.run(rec.label) + "<w:r><w:tab/></w:r>" + self.inlines(rec.inlines)
                width = 680 if len(rec.label) <= 5 else 1000
                ind = f'<w:ind w:left="{width}" w:hanging="{width}"/>'
            else:
                content = self.inlines(rec.inlines)
                ind = ""
            out.append(self.p(content, style="Bibliography", ind=ind, bookmarks=[bm]))
        return "".join(out)

    def sect_pr(self, refs: str, columns: int = 1, first_page: bool = False) -> str:
        """The page setup; it starts with *refs*, the references to headers and footers."""
        cols = (
            f'<w:cols w:num="{columns}" w:space="720"/>'
            if columns > 1
            else '<w:cols w:space="720"/>'
        )
        m = self.margin
        return (
            f'<w:sectPr>{refs}<w:pgSz w:w="{self.page_w}" w:h="{self.page_h}"/>'
            f'<w:pgMar w:top="{m}" w:right="{m}" w:bottom="{m}" w:left="{m}" w:header="720" '
            f'w:footer="720" w:gutter="0"/>{cols}'
            f'{"<w:titlePg/>" if first_page else ""}<w:docGrid w:linePitch="360"/></w:sectPr>'
        )


def _last_char(inl: list[Inline]) -> str:
    """The last character, a space if that is not text, "" if there is nothing."""
    last = inl[-1] if inl else None
    return last.text.rstrip()[-1:] if isinstance(last, Text) else " " * bool(inl)


def _tikz_nodes(blocks: list[Block]) -> list[Tikz]:
    """Every Tikz inline anywhere in *blocks* (paragraphs, lists, tables, floats, notes)."""
    found: list[Tikz] = []

    def inl(items: list[Inline]) -> None:
        for x in items:
            if isinstance(x, Tikz):
                found.append(x)
            elif isinstance(x, Link):
                inl(x.children)
            elif isinstance(x, Footnote):
                blk(x.blocks)

    def blk(items: list[Block]) -> None:
        for b in items:
            if isinstance(b, (Paragraph, Heading)):
                inl(b.inlines)
            elif isinstance(b, ListBlock):
                for it in b.items:
                    inl(it.label or [])
                    blk(it.blocks)
            elif isinstance(b, Table):
                for row in b.rows:
                    for cell in row.cells:
                        blk(cell.blocks)
                if b.caption:
                    inl(b.caption.inlines)
            elif isinstance(b, Figure):
                blk(b.blocks)
                if b.caption:
                    inl(b.caption.inlines)
            elif isinstance(b, (Theorem, Abstract)):
                blk(b.blocks)
            elif isinstance(b, TitleBlock):
                inl(b.title)
                blk(b.note)

    blk(blocks)
    return found


def _zip(pkg: dict[str, bytes], fh: BinaryIO | io.BytesIO) -> None:
    """Write a deterministic ZIP (fixed timestamps, stable order)."""
    with zipfile.ZipFile(fh, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for name, data in pkg.items():
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            info.compress_type = (
                zipfile.ZIP_STORED if name.startswith("word/media/") else zipfile.ZIP_DEFLATED
            )
            info.external_attr = 0o644 << 16
            zf.writestr(info, data)
