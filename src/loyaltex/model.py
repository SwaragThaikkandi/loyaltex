"""Format-neutral document model produced by readers and consumed by writers.

Keeping the model independent of both LaTeX and DOCX makes it easy to add
other academic input formats later (Markdown with math, reStructuredText...).
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace

# ---------------------------------------------------------------------------
# Inline content
# ---------------------------------------------------------------------------


@dataclass(slots=True, frozen=True)
class Style:
    bold: bool = False
    italic: bool = False
    underline: bool = False
    smallcaps: bool = False
    mono: bool = False
    sans: bool = False
    strike: bool = False
    vert: str | None = None  # "superscript" | "subscript"
    color: str | None = None  # hex RRGGBB
    size: float | None = None  # relative to body size (1.0 = normal)

    def but(self, **kw: object) -> Style:
        return replace(self, **kw)  # type: ignore[arg-type]


PLAIN = Style()


@dataclass(slots=True)
class Text:
    text: str
    style: Style = PLAIN


@dataclass(slots=True)
class Math:
    latex: str


@dataclass(slots=True)
class Cite:
    keys: list[str]
    mode: str = "p"  # p (parenthetical) | t (textual) | author | year | num | plain
    pre: str = ""
    post: str = ""
    style: Style = PLAIN
    names: str = ""  # apacite: "full" or "short" author lists; "" = full the first time
    parts: list[Cite] = field(default_factory=list)  # biblatex \parencites{a}[p. 3]{b}


@dataclass(slots=True)
class Ref:
    label: str
    kind: str = "ref"  # ref | eqref | pageref | autoref | cref | Cref | nameref
    style: Style = PLAIN


@dataclass(slots=True)
class Link:
    url: str
    children: list[Inline]


@dataclass(slots=True)
class Footnote:
    blocks: list[Block]


@dataclass(slots=True)
class LineBreak:
    pass


@dataclass(slots=True)
class Image:
    path: str
    options: dict[str, str] = field(default_factory=dict)
    alt: str = ""


@dataclass(slots=True)
class Tikz:
    """A TikZ/PGF picture, kept as raw LaTeX and compiled by the writer with local TeX."""

    source: str


@dataclass(slots=True)
class Anchor:
    """A bookmark target inside running text (e.g. ``\\label`` in an item)."""

    names: list[str]


Inline = Text | Math | Cite | Ref | Link | Footnote | LineBreak | Image | Tikz | Anchor

# ---------------------------------------------------------------------------
# Blocks
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class Paragraph:
    inlines: list[Inline]
    style: str | None = None  # Word paragraph style id
    align: str | None = None  # left | center | right | both
    first: bool = False  # first paragraph after a heading/display (no indent)
    bookmarks: list[str] = field(default_factory=list)


@dataclass(slots=True)
class Heading:
    level: int
    inlines: list[Inline]
    numbered: bool = True
    appendix: bool = False
    number: str = ""
    bookmarks: list[str] = field(default_factory=list)


@dataclass(slots=True)
class MathRow:
    cells: list[str]
    number: str | None = None  # resolved equation number text, None = unnumbered
    custom: bool = False  # number comes from \tag
    bookmarks: list[str] = field(default_factory=list)


@dataclass(slots=True)
class MathBlock:
    rows: list[MathRow]
    kind: str = "single"  # single | align | gather | multline


@dataclass(slots=True)
class ListItem:
    blocks: list[Block]
    label: list[Inline] | None = None


@dataclass(slots=True)
class ListBlock:
    kind: str  # itemize | enumerate | description
    items: list[ListItem]
    start: int = 1
    fmt: tuple[str, str, str] | None = None  # (prefix, numFmt, suffix) from enumitem


@dataclass(slots=True)
class Caption:
    kind: str  # Figure | Table
    number: str
    inlines: list[Inline]
    bookmarks: list[str] = field(default_factory=list)


@dataclass(slots=True)
class TableCell:
    blocks: list[Block]
    span: int = 1
    align: str = "left"
    rowspan: int = 1
    vmerge_continue: bool = False


@dataclass(slots=True)
class TableRow:
    cells: list[TableCell]
    rule_above: float = 0.0  # line weight in points (0 = none)
    partial_rules: list[tuple[int, int, float]] = field(default_factory=list)


@dataclass(slots=True)
class Table:
    rows: list[TableRow]
    aligns: list[str]
    vlines: list[bool] = field(default_factory=list)  # len = ncols + 1
    rule_below: float = 0.0
    caption: Caption | None = None
    caption_above: bool = True


@dataclass(slots=True)
class Figure:
    blocks: list[Block]
    caption: Caption | None = None
    caption_above: bool = False


@dataclass(slots=True)
class CodeBlock:
    text: str
    language: str = ""


@dataclass(slots=True)
class Theorem:
    name: str
    number: str | None
    title: list[Inline] | None
    blocks: list[Block]
    style: str = "plain"  # plain | definition | remark | proof
    bookmarks: list[str] = field(default_factory=list)


@dataclass(slots=True)
class TitleBlock:
    title: list[Inline]
    authors: list[list[Inline]]
    date: list[Inline] | None
    note: list[Block] = field(default_factory=list)  # the author note of an APA manuscript


@dataclass(slots=True)
class Abstract:
    blocks: list[Block]


@dataclass(slots=True)
class BibItem:
    key: str
    label: str
    inlines: list[Inline]


@dataclass(slots=True)
class Bibliography:
    """Marks where the reference list goes.  ``items`` is used for thebibliography."""

    title: str = "References"
    items: list[BibItem] | None = None


@dataclass(slots=True)
class TOC:
    kind: str = "contents"  # contents | figures | tables


@dataclass(slots=True)
class PageBreak:
    pass


Block = (
    Paragraph
    | Heading
    | MathBlock
    | ListBlock
    | Table
    | Figure
    | CodeBlock
    | Theorem
    | TitleBlock
    | Abstract
    | Bibliography
    | TOC
    | PageBreak
)

# ---------------------------------------------------------------------------
# Document
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class LabelInfo:
    kind: str  # section | equation | figure | table | theorem | item | footnote | other
    number: str
    bookmark: str
    title: str = ""  # for \nameref
    display: str = ""  # e.g. "Theorem", "Lemma" for \autoref / \cref


@dataclass(slots=True)
class Apa:
    """Layout of a document that uses one of the APA manuscript classes."""

    edition: int = 7  # of the APA Publication Manual: 6 | 7
    mode: str = "jou"  # man (manuscript) | stu (student paper) | jou | doc
    running_head: str = ""

    @property
    def manuscript(self) -> bool:
        """Double-spaced, with a title page and each part starting a new page."""
        return self.mode in ("man", "stu")


@dataclass(slots=True)
class Meta:
    title: list[Inline] = field(default_factory=list)
    authors: list[list[Inline]] = field(default_factory=list)
    date: list[Inline] | None = None
    keywords: str = ""
    documentclass: str = "article"
    class_options: list[str] = field(default_factory=list)
    plain_title: str = ""
    plain_authors: str = ""
    apa: Apa | None = None  # set for the apa6 and apa7 classes


@dataclass(slots=True)
class Document:
    blocks: list[Block]
    meta: Meta
    labels: dict[str, LabelInfo]
    bib_files: list[str]
    bib_style: str | None
    cite_order: list[str]
    nocite_all: bool = False
    natbib_numbers: bool | None = None
    biblatex_style: str | None = None
    natbib: bool = False  # \cite is textual, as natbib defines it
    apacite: bool = False
    sort_cites: bool = False
    line_spacing: float | None = None  # from setspace: 1.5 | 2.0
    eq_within_section: bool = False
    float_within_section: bool = False
    paper: str | None = None
    twocolumn: bool = False
    base_dir: str = "."
    graphics_paths: list[str] = field(default_factory=list)
    allow_outside: bool = False
    tikz_preamble: str = ""  # raw preamble, so TikZ pictures compile with the user's setup
    warnings: list[str] = field(default_factory=list)
