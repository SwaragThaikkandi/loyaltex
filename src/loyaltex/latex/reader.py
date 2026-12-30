"""LaTeX -> document model.

The reader walks the token stream once.  Commands are dispatched through a
table of handlers; user macros (``\\newcommand``, ``\\def``,
``\\DeclareMathOperator``, ``\\newenvironment``) are expanded on the fly by
pushing their replacement text back onto the stream.

Numbering (sections, equations, floats, theorems, list items) is computed while
reading so that every ``\\label`` can be resolved to the number LaTeX would
print.  The DOCX writer turns those labels into Word bookmarks and fields.
"""

from __future__ import annotations

import datetime as _dt
import math
import os
import re
from collections.abc import Callable
from dataclasses import dataclass, field, fields, is_dataclass
from pathlib import Path

from ..model import (
    PLAIN,
    TOC,
    Abstract,
    Anchor,
    Apa,
    BibItem,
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
    LabelInfo,
    LineBreak,
    Link,
    ListBlock,
    ListItem,
    Math,
    MathBlock,
    MathRow,
    Meta,
    PageBreak,
    Paragraph,
    Ref,
    Style,
    Table,
    TableCell,
    TableRow,
    Text,
    Theorem,
    Tikz,
    TitleBlock,
)
from .plain import MAX_GROUP_DEPTH, to_plain
from .textsym import ACCENTS, SI_UNITS, SIZE_COMMANDS, TEXT_SYMBOLS, accent, ligatures
from .tokens import (
    BRACKET,
    CS,
    LB,
    MATH,
    PAR,
    RB,
    SPECIAL,
    TEXT,
    WS,
    Tok,
    TokenStream,
    detokenize,
    split_top_level,
    tokenize,
)

MAX_EXPANSIONS = 200_000
# Counting expansions is not enough: a macro that calls itself with text around the call,
# or doubles its argument, turns a few hundred bytes into gigabytes well before
# MAX_EXPANSIONS. So the tokens that expansion produces are limited too, to a multiple of
# the source's own size (with a floor, for short documents that build on long macros).
MIN_EXPANDED_TOKENS = 100_000
EXPANDED_TOKENS_PER_SOURCE_TOKEN = 10
MAX_INPUT_DEPTH = 16
MAX_ARGS = 9  # of a macro or environment, as in TeX
MAX_COUNTER = 2**31 - 1  # as in TeX
MAX_LIST_NUMBER = 32_767  # the highest number Word gives a list item
MAX_COLUMNS = 63  # Word opens no table with more

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


@dataclass(slots=True)
class Macro:
    nargs: int
    default: list[Tok] | None
    body: list[Tok | int]


@dataclass(slots=True)
class EnvMacro:
    nargs: int
    default: list[Tok] | None
    begin: list[Tok | int]
    end: list[Tok]


@dataclass(slots=True)
class TheoremDef:
    display: str
    counter: str | None  # None -> unnumbered
    style: str = "plain"


@dataclass(slots=True)
class _Target:
    kind: str
    number: str
    holder: list[str]
    title: str = ""
    display: str = ""


@dataclass(slots=True)
class _FloatCtx:
    kind: str  # Figure | Table
    caption: Caption | None = None
    caption_pos: int = 0
    sub_count: int = 0


@dataclass(slots=True)
class _GS:
    """Per-group state: the current character style."""

    style: Style


@dataclass(slots=True)
class _Pending:
    r"""What the preamble declares for \maketitle to print."""

    title: list[Tok] | None = None
    authors: list[list[Tok]] = field(default_factory=list)
    affiliations: list[list[Tok]] = field(default_factory=list)
    date: list[Tok] | None = None
    abstract: list[Tok] | None = None
    keywords: list[Tok] | None = None
    # APA classes only
    marks: list[list[Tok]] = field(default_factory=list)  # each author's affiliation numbers
    paired: bool = False  # apa6: each affiliation goes under its own author(s)
    note: list[Tok] | None = None
    lines: dict[str, list[Tok]] = field(default_factory=dict)  # \course, \duedate, ...


class BookmarkNamer:
    """Generate Word-legal, unique bookmark names (<= 40 chars, ``[A-Za-z0-9_]``)."""

    _BAD = re.compile(r"[^A-Za-z0-9_]")

    def __init__(self) -> None:
        self.used: set[str] = set()

    def make(self, prefix: str, label: str) -> str:
        base = (prefix + self._BAD.sub("_", label))[:40]
        name = base
        i = 2
        while name in self.used:
            suffix = f"_{i}"
            name = base[: 40 - len(suffix)] + suffix
            i += 1
        self.used.add(name)
        return name


class Builder:
    """Accumulates blocks and the paragraph currently being written."""

    __slots__ = ("align", "blocks", "cont", "heading_before", "inl", "noindent", "para_style")

    def __init__(self, para_style: str | None = None, align: str | None = None) -> None:
        self.blocks: list[Block] = []
        self.inl: list[Inline] = []
        self.para_style = para_style
        self.align = align
        self.heading_before = False
        self.cont = False
        self.noindent = False

    def add(self, node: Inline) -> None:
        inl = self.inl
        if type(node) is Text and inl:
            last = inl[-1]
            # Merging copies the text so far, so a long run of text starts a new node:
            # without the cap, building one long paragraph takes quadratic time.
            if type(last) is Text and last.style == node.style and len(last.text) < 4096:
                last.text += node.text
                return
        inl.append(node)

    def text(self, s: str, style: Style) -> None:
        if s:
            self.add(Text(s, style))

    def space(self, style: Style) -> None:
        inl = self.inl
        if not inl:
            return
        last = inl[-1]
        if type(last) is Text and last.text.endswith((" ", "\u00a0", "\n")):
            return
        if type(last) is Anchor and len(inl) == 1:
            return
        self.add(Text(" ", style))

    def has_content(self) -> bool:
        return any(type(node) is not Text or node.text.strip() for node in self.inl)

    def par(self) -> None:
        if not self.has_content():
            self.inl = []
            return
        inl = self.inl
        while inl and isinstance(inl[-1], Text) and not inl[-1].text.strip():
            inl.pop()
        last, head = (inl[-1], inl[0]) if inl else (None, None)
        if isinstance(last, Text):
            last.text = last.text.rstrip(" ")
        if isinstance(head, Text):
            head.text = head.text.lstrip(" ")
        first = self.heading_before or self.cont or self.noindent
        self.blocks.append(Paragraph(inl, self.para_style, self.align, first))
        self.inl = []
        self.heading_before = False
        self.cont = False
        self.noindent = False

    def par_break(self) -> None:
        """A blank line in the source."""
        had = self.has_content()
        self.par()
        if not had:
            self.cont = False

    def block(self, b: Block) -> None:
        self.par()
        self.blocks.append(b)


_SECTION_LEVELS_ARTICLE = {
    "part": 0,
    "section": 1,
    "subsection": 2,
    "subsubsection": 3,
    "paragraph": 4,
    "subparagraph": 5,
}
_SECTION_LEVELS_BOOK = {
    "part": 0,
    "chapter": 1,
    "section": 2,
    "subsection": 3,
    "subsubsection": 4,
    "paragraph": 5,
    "subparagraph": 6,
}
_CHAPTER_CLASSES = frozenset({"book", "report", "memoir", "scrbook", "scrreprt", "thesis"})

_MATH_ENVS = frozenset(
    "equation equation* displaymath math align align* alignat alignat* flalign flalign* "
    "gather gather* multline multline* eqnarray eqnarray* xalignat xxalignat dmath dmath*".split()
)
_LIST_ENVS = frozenset(
    {
        "itemize",
        "enumerate",
        "description",
        "compactitem",
        "compactenum",
        "inparaenum",
        "asparaenum",
        "APAitemize",
        "APAenumerate",
    }
)
_FLOAT_ENVS = frozenset(
    {
        "figure",
        "figure*",
        "table",
        "table*",
        "wrapfigure",
        "wraptable",
        "sidewaysfigure",
        "sidewaystable",
        "SCfigure",
        "subfigure",
        "subtable",
        "algorithm",
        "algorithm*",
        "longtable_wrapper",
    }
)
_TABULAR_ENVS = frozenset(
    {
        "tabular",
        "tabular*",
        "tabularx",
        "tabulary",
        "longtable",
        "longtable*",
        "array",
        "supertabular",
        "xtabular",
        "tblr",
    }
)
_VERB_ENVS = "verbatim|verbatim\\*|Verbatim|BVerbatim|lstlisting|minted|alltt|code|algorithmic"
_PASS_ENVS = frozenset(
    "document minipage multicols multicols* small footnotesize scriptsize large Large "
    "landscape adjustbox spacing singlespace doublespace onehalfspace frame mdframed "
    "tcolorbox savenotes threeparttable sloppypar frontmatter titlepage NoHyper "
    "otherlanguage otherlanguage* selectlanguage linenumbers center* fullwidth "
    "widetext ruledtabular figure-wrapper samepage normalsize".split()
)
_APA_CLASSES = {"apa7": 7, "apa6": 6, "apa6e": 6, "apa": 6}  # -> edition of the manual
_NATBIB_CLASSES = frozenset({"elsarticle", "cas-sc", "cas-dc"})  # that load natbib themselves
_LINE_SPACING = {"singlespacing": None, "onehalfspacing": 1.5, "doublespacing": 2.0}
# csquotes: opening and closing marks, outer then inner, by babel language
_QUOTES = {
    "english": ("“", "”", "‘", "’"),
    "british": ("‘", "’", "“", "”"),
    "french": ("«\u00a0", "\u00a0»", "“", "”"),
    **dict.fromkeys(("german", "ngerman", "austrian", "naustrian"), ("„", "“", "‚", "‘")),
}
_ENUM_FORMATS = {
    "arabic": "decimal",
    "alph": "lowerLetter",
    "Alph": "upperLetter",
    "roman": "lowerRoman",
    "Roman": "upperRoman",
}


def find_file(path: Path) -> Path | None:
    """``path`` resolved, or ``None`` if the OS rejects the name (a NUL byte, too long).

    A document can name any file, so no name may crash the conversion: Python before
    3.14 raises ValueError or OSError (ENAMETOOLONG) for such names instead of treating
    them as missing, and only on some systems.
    """
    try:
        return path.resolve()
    except (OSError, ValueError):
        return None


def is_file(path: Path) -> bool:
    """``path.is_file()``, but False rather than an error for a name the OS rejects."""
    try:
        return path.is_file()
    except (OSError, ValueError):
        return False


def bookmark_names(node: object) -> list[str]:
    """Every bookmark that *node* defines, however deeply it is nested.

    Bookmarks live in ``bookmarks`` fields (headings, captions, equation rows, ...) and
    in :class:`Anchor` inlines (a ``\\label`` in a list item or in running text). The walk
    is iterative, so a deeply nested document cannot exhaust the recursion limit here.
    """
    names: list[str] = []
    stack: list[object] = [node]
    while stack:
        item = stack.pop()
        if isinstance(item, Anchor):
            names.extend(item.names)
        elif isinstance(item, list):
            stack.extend(reversed(item))
        elif is_dataclass(item):
            for f in reversed(fields(item)):
                value = getattr(item, f.name)
                if f.name == "bookmarks":
                    names.extend(value)
                else:
                    stack.append(value)
    return names


# ---------------------------------------------------------------------------
# Raw-text protection (verbatim, \verb, \url) before tokenizing
# ---------------------------------------------------------------------------

_VERB_ENV_RE = re.compile(r"\\begin\{(" + _VERB_ENVS + r")\}(.*?)\\end\{\1\}", re.S)
_COMMENT_ENV_RE = re.compile(r"\\begin\{comment\}.*?\\end\{comment\}", re.S)
_IFFALSE_RE = re.compile(r"\\iffalse\b.*?\\fi\b", re.S)
_VERB_RE = re.compile(
    r"\\(?:verb|lstinline|mintinline\{[^}]*\})\*?(?:\[[^\]]*\])?([^A-Za-z\s{])(.*?)\1"
)
_VERB_BRACE_RE = re.compile(r"\\(?:lstinline|mintinline\{[^}]*\})(?:\[[^\]]*\])?\{([^{}]*)\}")
_URL_RE = re.compile(r"\\(url|nolinkurl|href)\s*\{((?:[^{}\\]|\\.)*)\}")
_URL_UNESC = re.compile(r"\\([%#&_~$])")
_OPT_PREFIX = re.compile(r"^\s*(\[[^\]]*\])?\s*(\{[^}]*\})?\n?", re.S)


TIKZ_ENVS = ("tikzpicture", "tikzcd", "circuitikz", "pgfpicture")
_TIKZ_BEGIN = re.compile(r"\\begin\{(" + "|".join(TIKZ_ENVS) + r")\}")
_TIKZ_CMD = re.compile(r"\\tikz(?![A-Za-z@])")


def _commented(source: str, pos: int) -> bool:
    """True if *pos* sits after an unescaped ``%`` on its line."""
    line = source[source.rfind("\n", 0, pos) + 1 : pos]
    return re.search(r"(?<!\\)%", line) is not None


def _env_end(source: str, env: str, start: int) -> int:
    """Index just past the ``\\end{env}`` that closes the environment opened before *start*."""
    pattern = re.compile(r"\\(begin|end)\{" + re.escape(env) + r"\}")
    depth = 1
    for m in pattern.finditer(source, start):
        if _commented(source, m.start()):
            continue
        depth += 1 if m.group(1) == "begin" else -1
        if depth == 0:
            return m.end()
    return -1


def _tikz_cmd_end(source: str, start: int) -> int:
    """End of a ``\\tikz[opts]{...}`` or ``\\tikz[opts] path;`` starting after ``\\tikz``."""
    i, n = start, len(source)
    while i < n and source[i] in " \t\n":
        i += 1
    if i < n and source[i] == "[":
        depth = 0
        while i < n:
            depth += {"[": 1, "]": -1}.get(source[i], 0)
            i += 1
            if depth == 0:
                break
        while i < n and source[i] in " \t\n":
            i += 1
    depth = 0
    braced = i < n and source[i] == "{"
    while i < n:
        c = source[i]
        if c == "\\":
            i += 2
            continue
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if braced and depth == 0:
                return i + 1
        elif c == ";" and depth == 0 and not braced:
            return i + 1
        i += 1
    return -1


def extract_tikz(source: str, replace: Callable[[str], str]) -> str:
    """Replace every TikZ picture with ``replace(raw_source)``.

    Handles the environments in :data:`TIKZ_ENVS` (nesting included) and the
    ``\\tikz`` short form, and leaves commented-out pictures alone. The raw text is
    kept byte-for-byte because it is compiled by TeX, not by loyaltex.
    """
    # cheap pre-check; note "\begin{tikzpicture}" contains "{tikz", not "\tikz"
    if "tikz" not in source and "pgfpicture" not in source:
        return source
    out: list[str] = []
    i = 0
    while True:
        m_env = _TIKZ_BEGIN.search(source, i)
        m_cmd = _TIKZ_CMD.search(source, i)
        hits = [h for h in (m_env, m_cmd) if h is not None]
        if not hits:
            break
        m = min(hits, key=lambda h: h.start())
        if _commented(source, m.start()):
            out.append(source[i : m.end()])
            i = m.end()
            continue
        end = (
            _env_end(source, m.group(1), m.end()) if m is m_env else _tikz_cmd_end(source, m.end())
        )
        if end < 0:  # unterminated: leave it for the normal reader
            out.append(source[i : m.end()])
            i = m.end()
            continue
        out.append(source[i : m.start()])
        out.append(replace(source[m.start() : end]))
        i = end
    out.append(source[i:])
    return "".join(out)


def _protect(source: str, store: list[str]) -> str:
    def keep(text: str) -> str:
        store.append(text)
        return str(len(store) - 1)

    source = _COMMENT_ENV_RE.sub("", source)
    # Only up to the last \fi: each \iffalse after it would search the rest in vain
    cut = source.rfind("\\fi") + 3
    source = _IFFALSE_RE.sub("", source[:cut]) + source[cut:]

    def verb_env(m: re.Match[str]) -> str:
        env, body = m.group(1), m.group(2)
        lang = ""
        if env in ("lstlisting", "minted"):
            pm = _OPT_PREFIX.match(body)
            if pm:
                opt = pm.group(1) or ""
                arg = pm.group(2) or ""
                lm = re.search(r"language\s*=\s*([\w+#-]+)", opt)
                if lm:
                    lang = lm.group(1)
                if env == "minted" and arg:
                    lang = arg.strip("{}")
                body = body[pm.end() :]
        else:
            body = body[1:] if body.startswith("\n") else body
        body = body.rstrip("\n ")
        return f"\\lxverbatim{{{keep(body)}}}{{{keep(lang)}}}"

    source = _VERB_ENV_RE.sub(verb_env, source)
    source = _VERB_RE.sub(lambda m: f"\\lxverb{{{keep(m.group(2))}}}", source)
    source = _VERB_BRACE_RE.sub(lambda m: f"\\lxverb{{{keep(m.group(1))}}}", source)
    source = extract_tikz(source, lambda raw: f"\\lxtikz{{{keep(raw)}}}")

    def url(m: re.Match[str]) -> str:
        raw = _URL_UNESC.sub(r"\1", m.group(2)).strip()
        return f"\\lx{m.group(1)}{{{keep(raw)}}}"

    return _URL_RE.sub(url, source)


# ---------------------------------------------------------------------------
# The reader
# ---------------------------------------------------------------------------

Handler = Callable[["LatexReader", str, TokenStream, Builder, _GS], None]
_H: dict[str, Handler] = {}
_ENV: dict[str, Callable[[LatexReader, str, TokenStream, Builder, _GS], None]] = {}
_APA: dict[str, Handler] = {}  # commands of the apa6 and apa7 classes


def _h(*names: str) -> Callable[[Handler], Handler]:
    def deco(fn: Handler) -> Handler:
        for n in names:
            _H[n] = fn
        return fn

    return deco


def _apa(*names: str) -> Callable[[Handler], Handler]:
    def deco(fn: Handler) -> Handler:
        for n in names:
            _APA[n] = fn
        return fn

    return deco


def _env(*names: str) -> Callable[[Handler], Handler]:
    def deco(fn: Handler) -> Handler:
        for n in names:
            _ENV[n] = fn
        return fn

    return deco


class LatexReader:
    """Read a LaTeX document into a :class:`~loyaltex.model.Document`."""

    def __init__(
        self,
        source: str,
        base_dir: str | os.PathLike[str] = ".",
        *,
        allow_outside: bool = False,
        today: _dt.date | None = None,
    ) -> None:
        self.source = source
        self.base_dir = Path(base_dir).resolve()
        self.allow_outside = allow_outside
        self.today = today or _dt.date.today()
        self.raw: list[str] = []
        self.macros: dict[str, Macro] = {}
        self.envdefs: dict[str, EnvMacro] = {}
        self.theorems: dict[str, TheoremDef] = {}
        self.theorem_style = "plain"
        self.counters: dict[str, int] = {}
        self.reset_on_l1: set[str] = set()
        self.sec = [0] * 9
        self.secnumdepth = 3
        self.appendix = False
        self.labels: dict[str, LabelInfo] = {}
        self.bm = BookmarkNamer()
        self.target: _Target | None = None
        self.floats: list[_FloatCtx] = []
        self.list_depth = 0
        self.enum_depth = 0
        self.meta = Meta()
        self.pending = _Pending()
        self.bib_files: list[str] = []
        self.bib_style: str | None = None
        self.cite_order: list[str] = []
        self._cited: set[str] = set()
        self.nocite_all = False
        self.natbib_numbers: bool | None = None
        self.biblatex_style: str | None = None
        self.eq_within = False
        self.float_within = False
        self.paper: str | None = None
        self.twocolumn = False
        self.class_read = False
        self.held_notes: list[Block] | None = None
        self.line_spacing: float | None = None
        self.natbib = False
        self.apacite = ""  # "" | native | natbib (which commands \cite and friends are)
        self.sort_cites = False
        self.titled = False
        self.quotes = _QUOTES["english"]
        self.quote_depth = 0
        self.graphics_paths: list[str] = []
        self.warnings: list[str] = []
        self._warned: set[str] = set()
        self.in_preamble = False
        self.expansions = 0
        self.expanded_tokens = 0
        self.source_tokens = 0
        self.input_depth = 0
        self.group_depth = 0
        self._inputs_read: set[Path] = set()
        self.levels = _SECTION_LEVELS_ARTICLE
        self.done = False

    @property
    def apa(self) -> Apa | None:
        return self.meta.apa

    # -- diagnostics --------------------------------------------------------
    def warn(self, msg: str) -> None:
        if msg not in self._warned:
            self._warned.add(msg)
            self.warnings.append(msg)

    # -- entry point ----------------------------------------------------------
    def read(self) -> Document:
        src = _protect(self.source, self.raw)
        self.in_preamble = "\\begin{document}" in src
        toks = tokenize(src)
        self.source_tokens = len(toks)
        ts = TokenStream(toks)
        b = Builder()
        self.process(ts, b, PLAIN)
        b.par()
        if self.pending.abstract is not None or self.pending.keywords is not None:
            # \abstract{...} and \keywords{...} without a \maketitle to print them
            self.done = False  # \\end{document} set it, and nothing more would be read
            front = Builder()
            self.front_matter(front)
            b.blocks[:0] = front.blocks
        if self.bib_files and not any(isinstance(x, Bibliography) for x in _walk_blocks(b.blocks)):
            b.blocks.append(Bibliography(self._bib_title()))
        self.meta.plain_title = _plain_inlines(self.meta.title) or to_plain(
            _strip_thanks(detokenize(self.pending.title or []))
        )
        if self.apa and "mask" in self.meta.class_options:
            self.pending.authors = []
        self.meta.plain_authors = "; ".join(_plain_inlines(a) for a in self.meta.authors) or (
            "; ".join(to_plain(_strip_thanks(detokenize(a))) for a in self.pending.authors)
        )
        return Document(
            blocks=b.blocks,
            meta=self.meta,
            labels=self.labels,
            bib_files=self.bib_files,
            bib_style=self.bib_style,
            cite_order=self.cite_order,
            nocite_all=self.nocite_all,
            natbib_numbers=self.natbib_numbers,
            biblatex_style=self.biblatex_style,
            natbib=self.natbib,
            apacite=bool(self.apacite),
            sort_cites=self.sort_cites,
            line_spacing=self.line_spacing,
            eq_within_section=self.eq_within,
            float_within_section=self.float_within,
            paper=self.paper,
            twocolumn=self.twocolumn,
            base_dir=str(self.base_dir),
            graphics_paths=self.graphics_paths,
            allow_outside=self.allow_outside,
            tikz_preamble=_raw_preamble(self.source),
            warnings=self.warnings,
        )

    def _bib_title(self) -> str:
        return "Bibliography" if self.meta.documentclass in _CHAPTER_CLASSES else "References"

    # -- main loop --------------------------------------------------------------
    def process(self, ts: TokenStream, b: Builder, style: Style) -> None:
        st = _GS(style)
        while not self.done:
            t = ts.next()
            if t is None:
                return
            k = t.kind
            if k == TEXT:
                if not self.in_preamble:
                    b.text(ligatures(t.text), st.style)
            elif k == WS:
                if not self.in_preamble:
                    b.space(st.style)
            elif k == CS:
                self.command(t.text, ts, b, st)
            elif k == LB:
                # Beyond MAX_GROUP_DEPTH the braces are ignored: the text is all kept
                if self.group_depth < MAX_GROUP_DEPTH:
                    self.group_depth += 1
                    self.process(TokenStream(ts.read_group_body()), b, st.style)
                    self.group_depth -= 1
            elif k == PAR:
                if not self.in_preamble:
                    b.par_break()
            elif k == MATH:
                if not self.in_preamble:
                    self.math_shift(t.text, ts, b)
            elif k == SPECIAL:
                if t.text == "~" and not self.in_preamble:
                    b.text("\u00a0", st.style)
            elif k == BRACKET and not self.in_preamble:
                b.text(t.text, st.style)

    def command(self, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
        if name in self.macros:
            self.expand(name, ts)
            return
        h = (_APA.get(name) if self.apa else None) or _H.get(name)
        if h is not None:
            h(self, name, ts, b, st)
            return
        if self.in_preamble:
            self._skip_args(ts)
            return
        if name in TEXT_SYMBOLS:
            sym = TEXT_SYMBOLS[name]
            if sym == "\t":
                b.space(st.style)
            else:
                b.text(sym, st.style)
            return
        if name in ACCENTS:
            b.text(accent(name, to_plain(detokenize(ts.read_arg()))), st.style)
            return
        if name in SIZE_COMMANDS:
            st.style = st.style.but(size=SIZE_COMMANDS[name] if name != "normalsize" else None)
            return
        self.unknown(name, ts, b, st)

    def unknown(self, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
        self.warn(f"unknown command \\{name} (its text, if any, was kept)")
        ts.read_optarg()
        nxt = ts.peek()
        if nxt is not None and nxt.kind == LB:
            self.process(TokenStream(ts.read_arg()), b, st.style)

    @staticmethod
    def _skip_args(ts: TokenStream) -> None:
        ts.read_star()
        while True:
            ts.skip_ws()
            nxt = ts.peek()
            if nxt is None:
                return
            if nxt.kind == LB:
                ts.read_arg()
            elif nxt.kind == BRACKET and nxt.text == "[":
                ts.read_optarg()
            else:
                return

    # -- macro expansion ----------------------------------------------------------
    def spend(self, what: str, tokens: int) -> bool:
        """Count one expansion of *what* into *tokens* tokens; False once over the limit.

        Going over ends the document there, like TeX's "TeX capacity exceeded".
        """
        self.expansions += 1
        self.expanded_tokens += tokens
        limit = max(MIN_EXPANDED_TOKENS, EXPANDED_TOKENS_PER_SOURCE_TOKEN * self.source_tokens)
        if self.expansions <= MAX_EXPANSIONS and self.expanded_tokens <= limit:
            return True
        self.warn(
            f"macro expansion limit reached at {what} (does it call itself?); "
            "the rest of the document was left out"
        )
        self.done = True
        return False

    def expand(self, name: str, ts: TokenStream) -> None:
        m = self.macros[name]
        args: list[list[Tok]] = []
        if m.default is not None:
            opt = ts.read_optarg()
            args.append(opt if opt is not None else m.default)
        while len(args) < m.nargs:
            args.append(ts.read_arg())
        if self.spend(f"\\{name}", _expanded_size(m.body, args)):
            ts.push(_substitute(m.body, args))

    def expand_tokens(self, toks: list[Tok]) -> list[Tok]:
        """Expand user macros in *toks* (used for math, which bypasses ``process``)."""
        if not self.macros:
            return toks
        if not any(t.kind == CS and t.text in self.macros for t in toks):
            return toks
        ts = TokenStream(toks)
        out: list[Tok] = []
        while True:
            t = ts.next()
            if t is None:
                return out
            if t.kind == CS and t.text in self.macros:
                self.expand(t.text, ts)
                if self.done:
                    return out
                continue
            out.append(t)

    # -- inline helpers -------------------------------------------------------------
    def inlines(self, toks: list[Tok], style: Style = PLAIN) -> list[Inline]:
        target = self.target
        sub = Builder()
        self.process(TokenStream(toks), sub, style)
        sub.par()
        # Anything numbered in here (a \caption in a \caption) went with its dropped
        # block; as in LaTeX, where the argument is a group, a later \label refers to
        # what was current before it.
        self.target = target
        out: list[Inline] = []
        for blk in sub.blocks:
            if isinstance(blk, Paragraph):
                if out:
                    out.append(Text(" ", style))
                out.extend(blk.inlines)
            # A heading or caption holds running text only, so other blocks (a list in
            # \section{...}) are dropped. Their \labels are registered all the same:
            # keep the bookmarks so that a \ref to one still has a target.
            names = list(blk.bookmarks) if isinstance(blk, Paragraph) else bookmark_names(blk)
            if names:
                out.append(Anchor(names))
        return out

    def blocks(
        self,
        toks: list[Tok],
        para_style: str | None = None,
        align: str | None = None,
        style: Style = PLAIN,
    ) -> list[Block]:
        sub = Builder(para_style, align)
        self.process(TokenStream(toks), sub, style)
        sub.par()
        return sub.blocks

    # -- counters & labels ------------------------------------------------------------
    def step(self, counter: str) -> int:
        n = self.counters.get(counter, 0) + 1
        self.counters[counter] = n
        return n

    def l1_prefix(self) -> str:
        n = self.sec[1]
        if self.appendix and n:
            return _letter(n)
        return str(n)

    def fmt_counter(self, counter: str, within: bool) -> str:
        n = self.step(counter)
        if self.apa and self.appendix and self.sec[1]:
            return f"{self.l1_prefix()}{n}"  # Table A1
        return f"{self.l1_prefix()}.{n}" if within else str(n)

    def label(self, key: str, b: Builder | None, holder: list[str] | None = None) -> None:
        """Define *key*; with nothing numbered to refer to, the bookmark goes in the text
        being built (*b*) or, where there is none (an equation row), in *holder*."""
        key = key.strip()
        if not key:
            return
        if key in self.labels:
            self.warn(f"label '{key}' multiply defined")
        bm = self.bm.make("ref_", key)
        t = self.target
        if t is None:
            info = LabelInfo("other", "", bm)
            if b is not None:
                b.add(Anchor([bm]))
            elif holder is not None:
                holder.append(bm)
        else:
            t.holder.append(bm)
            info = LabelInfo(t.kind, t.number, bm, t.title, t.display)
        self.labels[key] = info

    def anchor(self, key: str, b: Builder) -> None:
        """Make the place that is being built the target of links to *key*."""
        if key and key not in self.labels:
            bm = self.bm.make("ref_", key)
            b.add(Anchor([bm]))
            self.labels[key] = LabelInfo("other", "", bm)

    def cite_keys(self, raw: str) -> list[str]:
        keys = [k.strip() for k in raw.split(",") if k.strip()]
        for k in keys:
            if k == "*":
                self.nocite_all = True
            elif k not in self._cited:
                self._cited.add(k)
                self.cite_order.append(k)
        return [k for k in keys if k != "*"]

    # -- file access ----------------------------------------------------------------------
    def resolve_path(self, name: str, exts: tuple[str, ...]) -> Path | None:
        """Find a local file relative to the document, refusing to escape its folder."""
        candidates = [name] + [name + e for e in exts if not name.endswith(e)]
        for cand in candidates:
            p = find_file(self.base_dir / cand)
            if p is None:
                return None
            if not self.allow_outside and not _is_within(p, self.base_dir):
                self.warn(
                    f"refused to read '{name}': outside the document folder "
                    "(use --allow-outside-files to permit)"
                )
                return None
            if is_file(p):
                return p
        return None

    # -- math ---------------------------------------------------------------------------
    def collect_math(self, ts: TokenStream, kind: str, text: str) -> str:
        toks: list[Tok] = []
        depth = 0
        while True:
            t = ts.next()
            if t is None:
                break
            if depth == 0 and t.kind == kind and t.text == text:
                break
            if depth == 0 and kind == MATH and text == "$" and t.kind == MATH:  # "$x$$y$"
                ts.push1(Tok(MATH, "$"))
                break
            if t.kind == LB:
                depth += 1
            elif t.kind == RB:
                depth -= 1
            elif t.kind == CS and t.text in self.macros:
                self.expand(t.text, ts)
                if self.done:
                    break
                continue
            toks.append(t)
        return detokenize(toks).strip()

    def math_shift(self, delim: str, ts: TokenStream, b: Builder) -> None:
        if delim == "$$":
            self.display_math(b, self.collect_math(ts, MATH, "$$"))
        else:
            self.inline_math(b, self.collect_math(ts, MATH, "$"))

    def take_tikz(self, latex: str) -> tuple[list[Tikz], str]:
        """Split TikZ pictures out of math (e.g. tikz-cd in ``\\[ \\]``): (pictures, rest)."""
        found: list[Tikz] = []

        def grab(m: re.Match[str]) -> str:
            idx = _bounded_int(m.group(1), -1, -1, MAX_COUNTER)
            if 0 <= idx < len(self.raw):
                found.append(Tikz(self.raw[idx]))
            return " "

        return found, _LXTIKZ.sub(grab, latex).strip()

    def inline_math(self, b: Builder, latex: str) -> None:
        pictures, rest = self.take_tikz(latex)
        for pic in pictures:
            b.add(pic)
        if rest or not pictures:
            b.add(Math(rest))

    def display_math(self, b: Builder, latex: str) -> None:
        pictures, rest = self.take_tikz(latex)
        for pic in pictures:
            b.block(Paragraph([pic], None, "center"))
        if rest or not pictures:
            self.display(b, MathBlock([MathRow([rest])]))
        else:
            b.cont = True

    @staticmethod
    def display(b: Builder, blk: Block) -> None:
        b.block(blk)
        b.cont = True

    # -- floats ---------------------------------------------------------------------------
    def make_caption(self, kind: str, toks: list[Tok], numbered: bool) -> Caption:
        within = self.float_within
        if numbered:
            number = self.fmt_counter(kind.lower(), within)
        else:
            number = ""
        cap = Caption(kind, number, [])
        if numbered:
            self.target = _Target(kind.lower(), number, cap.bookmarks, display=kind)
        # APA sets the title of a table, and since the seventh edition of a figure, in italics
        italic = self.apa is not None and (kind == "Table" or self.apa.edition >= 7)
        cap.inlines = self.inlines(toks, PLAIN.but(italic=italic))
        return cap

    def front_matter(self, b: Builder) -> None:
        """The abstract and keywords given as commands, printed once."""
        p = self.pending
        if p.abstract is not None:
            b.block(Abstract(self.blocks(p.abstract, "Abstract")))
        if p.keywords is not None:
            b.block(self.keywords(p.keywords))
        p.abstract = p.keywords = None
        b.heading_before = self.apa is None

    def keywords(self, toks: list[Tok]) -> Paragraph:
        self.meta.keywords = to_plain(detokenize(toks))
        label = PLAIN.but(italic=True) if self.apa else PLAIN.but(bold=True)
        return Paragraph([Text("Keywords: ", label), *self.inlines(toks)], "Keywords", None, True)


_LXTIKZ = re.compile(r"\\lxtikz\s*\{\s*(\d+)\s*\}")


def _raw_preamble(source: str) -> str:
    """Everything before ``\\begin{document}``, comments and all (empty for fragments)."""
    idx = source.find("\\begin{document}")
    return source[:idx] if idx >= 0 else ""


def _walk_blocks(blocks: list[Block]) -> list[Block]:
    out: list[Block] = []
    for blk in blocks:
        out.append(blk)
        if isinstance(blk, (Abstract, Figure)):
            out.extend(_walk_blocks(blk.blocks))
    return out


def _plain_inlines(inl: list[Inline]) -> str:
    return "".join(
        x.text if isinstance(x, Text) else " " if isinstance(x, LineBreak) else "" for x in inl
    ).strip()


_THANKS_RE = re.compile(r"\\(?:thanks|footnote|inst|IEEEauthorrefmark)\{(?:[^{}]|\{[^{}]*\})*\}")


def _strip_thanks(s: str) -> str:
    return _THANKS_RE.sub("", s)


def _letter(n: int) -> str:
    s = ""
    while n > 0:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def _is_within(p: Path, base: Path) -> bool:
    try:
        p.relative_to(base)
    except ValueError:
        return False
    return True


def _expanded_size(body: list[Tok | int], args: list[list[Tok]]) -> int:
    """How many tokens :func:`_substitute` would return, without building them."""
    return sum(
        1 if not isinstance(x, int) else len(args[x]) if 0 <= x < len(args) else 0 for x in body
    )


def _substitute(body: list[Tok | int], args: list[list[Tok]]) -> list[Tok]:
    out: list[Tok] = []
    for x in body:
        if isinstance(x, int):
            if 0 <= x < len(args):
                out.extend(args[x])
        else:
            out.append(x)
    return out


def _compile_body(toks: list[Tok]) -> list[Tok | int]:
    """Turn ``#1``.. into integer placeholders."""
    out: list[Tok | int] = []
    i = 0
    n = len(toks)
    while i < n:
        t = toks[i]
        if t.kind == SPECIAL and t.text == "#" and i + 1 < n:
            nxt = toks[i + 1]
            if nxt.kind == TEXT and "1" <= nxt.text[:1] <= "9":  # isdigit() takes a "²" too
                out.append(int(nxt.text[0]) - 1)
                if len(nxt.text) > 1:
                    out.append(Tok(TEXT, nxt.text[1:]))
                i += 2
                continue
            if nxt.kind == SPECIAL and nxt.text == "#":
                out.append(Tok(SPECIAL, "#"))
                i += 2
                continue
        out.append(t)
        i += 1
    return out


def _cs_name(toks: list[Tok]) -> str:
    for t in toks:
        if t.kind == CS:
            return t.text
        if t.kind == TEXT:
            return t.text.lstrip("\\")
    return ""


def _bounded_int(s: str, default: int, low: int, high: int) -> int:
    """The integer in *s* (or *default*), kept within what the caller can represent.

    int() refuses thousands of digits, and a huge number that is accepted costs that much
    memory or time as soon as it counts something (columns, arguments, roman "M"s).
    """
    try:
        return max(low, min(int(s), high))
    except ValueError:
        return default


def _parse_int(
    toks: list[Tok] | None, default: int = 0, low: int = -MAX_COUNTER, high: int = MAX_COUNTER
) -> int:
    return _bounded_int(detokenize(toks).strip(), default, low, high) if toks else default


# ---------------------------------------------------------------------------
# Command handlers
# ---------------------------------------------------------------------------


@_h("begin")
def _begin(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    env = detokenize(ts.read_arg()).strip()
    if env == "document":
        outer = r.in_preamble  # not that of a file that is read with \\input and has its own
        if outer:
            b.par()
            b.blocks.clear()  # \\ifx\\paragraph\\undefined in the preamble makes no heading
            r.in_preamble = False
        body = ts.read_env_body(env)
        r.process(TokenStream(body), b, st.style)
        r.done = r.done or outer
        return
    em = r.envdefs.get(env)
    if em is not None:
        args: list[list[Tok]] = []
        if em.default is not None:
            opt = ts.read_optarg()
            args.append(opt if opt is not None else em.default)
        while len(args) < em.nargs:
            args.append(ts.read_arg())
        if not r.spend(f"environment '{env}'", _expanded_size(em.begin, args) + len(em.end)):
            return
        body = ts.read_env_body(env)
        toks = [*_substitute(em.begin, args), *body, *em.end]
        r.process(TokenStream(toks), b, st.style)
        return
    if env in r.theorems:
        _theorem(r, env, ts, b, st)
        return
    handler = _ENV.get(env)
    if handler is not None:
        handler(r, env, ts, b, st)
        return
    body = ts.read_env_body(env)
    if env not in _PASS_ENVS and not r.in_preamble:
        r.warn(f"unknown environment '{env}' (its contents were kept)")
    r.process(TokenStream(body), b, st.style)


@_h("end")
def _end(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    env = detokenize(ts.read_arg()).strip()
    if env == "document":
        r.done = True


@_h("documentclass")
def _documentclass(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    opts = ts.read_optarg()
    cls = detokenize(ts.read_arg()).strip()
    if r.class_read:  # a second one, of a file that is read with \\input, is not for us
        return
    r.class_read = True
    options = [o.strip() for o in detokenize(opts or []).split(",") if o.strip()]
    r.meta.documentclass = cls
    r.meta.class_options = options
    if cls in _CHAPTER_CLASSES:
        r.levels = _SECTION_LEVELS_BOOK
        r.eq_within = True
        r.float_within = True
    if cls in _APA_CLASSES:
        r.meta.apa = Apa(
            _APA_CLASSES[cls], next((o for o in ("stu", "man", "doc") if o in options), "jou")
        )
        r.secnumdepth = 0
        r.twocolumn = r.meta.apa.mode == "jou"
        r.natbib = r.sort_cites = "natbib" in options  # which stands for natbibapa
        r.apacite = "natbib" if r.natbib else "native" if "apacite" in options else ""
        if "biblatex" in options:
            r.biblatex_style = f"apa{'' if r.meta.apa.edition == 7 else 6}"
    elif cls in _NATBIB_CLASSES:
        r.natbib = True
    for o in options:
        if o in ("a4paper", "letterpaper", "a5paper", "legalpaper", "b5paper"):
            r.paper = o.replace("paper", "")
        elif o == "twocolumn":
            r.twocolumn = True


@_h("usepackage", "RequirePackage")
def _usepackage(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    opts = detokenize(ts.read_optarg() or [])
    pkgs = [p.strip() for p in detokenize(ts.read_arg()).split(",")]
    ts.read_optarg()  # date
    for p in pkgs:
        if p == "natbib":
            r.natbib = True
            r.natbib_numbers = "numbers" in opts
            r.sort_cites = "sort" in opts
        elif p == "apacite":
            r.apacite = "natbib" if "natbib" in opts else "native"
            r.natbib = r.sort_cites = r.apacite == "natbib"
            r.bib_style = r.bib_style or "apacite"
        elif p == "setspace":
            for o in opts.split(","):
                _spacing(r, o.strip(), ts, b, st)
        elif p == "babel":
            main = re.search(r"main\s*=\s*(\w+)", opts)
            language = main.group(1) if main else opts.split(",")[-1].strip()
            r.quotes = _QUOTES.get(language, r.quotes)
        elif p == "biblatex":
            m = re.search(r"(?:^|,)\s*(?:style|citestyle|bibstyle)\s*=\s*([\w-]+)", opts)
            r.biblatex_style = m.group(1) if m else "numeric"
        elif p == "geometry":
            if "a4paper" in opts:
                r.paper = "a4"
            elif "letterpaper" in opts:
                r.paper = "letter"
        elif p == "chngcntr":
            pass


@_h("graphicspath")
def _graphicspath(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    raw = detokenize(ts.read_arg())
    r.graphics_paths.extend(re.findall(r"\{([^{}]*)\}", raw) or [raw])


@_h("title")
def _title(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    ts.read_optarg()
    r.pending.title = ts.read_arg()


@_h("author")
def _author(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    ts.read_optarg()
    toks = ts.read_arg()
    for part in split_top_level(toks, CS, "and"):
        if any(t.kind not in (WS, PAR) for t in part):
            r.pending.authors.append(part)


@_h("affiliation", "affil", "address", "institute", "institution", "email")
def _affil(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    ts.read_optarg()
    r.pending.affiliations.append(ts.read_arg())


@_h("date")
def _date(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    r.pending.date = ts.read_arg()


@_h("abstract")
def _abstract(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    r.pending.abstract = ts.read_arg()
    if r.titled:
        r.front_matter(b)


@_h("maketitle")
def _maketitle(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    p = r.pending
    r.titled = True
    if r.apa:
        _apa_title(r, r.apa, b)
        return
    title = r.inlines(p.title or [])
    main_authors = [r.inlines(a) for a in p.authors]
    italic = PLAIN.but(italic=True)
    authors = main_authors + [r.inlines(a, italic) for a in p.affiliations]
    if p.date is None:
        d = r.today
        date: list[Inline] | None = [Text(f"{d:%B} {d.day}, {d.year}")]
    else:
        date = r.inlines(p.date) or None
    r.meta.title = title
    r.meta.authors = main_authors
    r.meta.date = date
    b.block(TitleBlock(title, authors, date))
    b.heading_before = True
    r.front_matter(b)


# -- APA manuscript classes (apa6, apa7) ----------------------------------------------


def _split_commas(toks: list[Tok]) -> list[list[Tok]]:
    """The items of a comma-separated list; commas in braces do not count."""
    parts: list[list[Tok]] = [[]]
    depth = 0
    for t in toks:
        depth += {LB: 1, RB: -1}.get(t.kind, 0)
        if t.kind == TEXT and depth == 0 and "," in t.text:
            first, *rest = t.text.split(",")
            parts[-1].append(Tok(TEXT, first))
            parts += [[Tok(TEXT, piece)] for piece in rest]
        else:
            parts[-1].append(t)
    return [part for part in parts if any(t.kind not in (WS, PAR) and t.text for t in part)]


def _apa_title(r: LatexReader, apa: Apa, b: Builder) -> None:
    """The title page, the abstract page and the title that starts the text."""
    p = r.pending
    title = r.inlines(p.title or [])
    lines: list[list[Inline]] = []
    note: list[Block] = []
    if "mask" in r.meta.class_options:  # for blind review: no name may reach the .docx
        p.authors, p.affiliations, p.note = [], [], None
    names = [r.inlines(a) for a in p.authors]
    places = [r.inlines(a) for a in p.affiliations]
    if p.paired:
        for i in range(max(len(names), len(places))):
            lines += [x[i] for x in (names, places) if i < len(x)]
    else:
        byline: list[Inline] = []
        for i, who in enumerate(names):
            if i:
                last = " and " if len(names) == 2 else ", and "
                own = i < len(p.authors) and detokenize(p.authors[i]).strip().startswith("\\&")
                byline.append(Text(last if i == len(names) - 1 and not own else ", "))
            byline += who
            if i < len(p.marks):
                byline += r.inlines(p.marks[i], PLAIN.but(vert="superscript"))
        lines += [byline] if byline else []
        for i, place in enumerate(places, start=1):
            mark: list[Inline] = [Text(str(i), PLAIN.but(vert="superscript"))] if p.marks else []
            lines.append(mark + place)
    if apa.mode == "stu":
        lines += [r.inlines(p.lines[k]) for k in ("course", "professor", "duedate") if k in p.lines]
    if "note" in p.lines:
        lines.append(r.inlines(p.lines["note"]))
    if p.note is not None:
        note = r.blocks(p.note, "AuthorNote")
    r.meta.title, r.meta.authors = title, names
    b.block(TitleBlock(title, lines, None, note))
    r.front_matter(b)
    if apa.manuscript and title:
        if "donotrepeattitle" in r.meta.class_options:
            b.block(PageBreak())
        else:  # once more without the parts that may exist only once (notes, bookmarks)
            again: list[Inline] = [x for x in title if isinstance(x, (Text, Math, LineBreak))]
            b.block(Paragraph(again, "TextTitle"))


@_apa("author", "authorsnames")
def _apa_authors(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    r.pending.marks = _split_commas(ts.read_optarg() or [])
    toks = ts.read_arg()
    both = split_top_level(toks, CS, "and")
    # Only \authorsnames (which apa7's \author stands for) takes a comma-separated list
    is_list = name == "authorsnames" or (r.apa is not None and r.apa.edition >= 7)
    r.pending.authors = [a for part in both for a in (_split_commas(part) if is_list else [part])]


@_apa("affiliation", "authorsaffiliations")
def _apa_affiliations(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    toks = ts.read_arg()
    r.pending.affiliations = _split_commas(toks) if name == "authorsaffiliations" else [toks]


_NUMBERS = {"two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "onetwo": 3, "twoone": 3}


@_apa(*[n + "authors" for n in _NUMBERS])
def _apa_several_authors(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    kind = name.removesuffix("authors")
    who = [ts.read_arg() for _ in range(_NUMBERS[kind])]
    joint = {"onetwo": 1, "twoone": 0}.get(kind)  # these two share an affiliation
    if joint is not None:
        who[joint : joint + 2] = [[*who[joint], *tokenize(" and "), *who[joint + 1]]]
    r.pending.authors = who
    r.pending.paired = True


@_apa(*[n + "affiliations" for n in _NUMBERS])
def _apa_several_affiliations(
    r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS
) -> None:
    count = _NUMBERS[name.removesuffix("affiliations")]
    r.pending.affiliations = [ts.read_arg() for _ in range(count)]
    r.pending.paired = True


@_apa("authornote")
def _apa_authornote(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    r.pending.note = ts.read_arg()


@_apa("note", "course", "professor", "duedate")
def _apa_title_line(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    r.pending.lines[name] = ts.read_arg()


@_apa("shorttitle")
def _apa_shorttitle(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    if r.apa:
        r.apa.running_head = to_plain(detokenize(ts.read_arg())).upper()


@_apa("ifapamode", "ifapamodeman", "ifapamodejou", "ifapamodedoc")
def _apa_ifmode(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    modes = [name.removeprefix("ifapamode"), "else"] if name != "ifapamode" else _APA_MODES
    choices = {mode: ts.read_arg() for mode in modes}
    mode = "man" if r.apa is None or r.apa.manuscript else r.apa.mode
    ts.push(choices.get(mode, choices.get("else", [])))


_APA_MODES = ["man", "jou", "doc"]


@_apa("leftheader", "rightheader", "journal", "volume", "ccoppy", "copnum", "footmark", "helvetica")
def _apa_skip(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    ts.read_arg()


@_apa("addORCIDlink")
def _apa_orcid(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    r.process(TokenStream(ts.read_arg()), b, st.style)
    url = "https://orcid.org/" + to_plain(detokenize(ts.read_arg()))
    b.space(st.style)
    b.add(Link(url, [Text(url, st.style)]))


@_apa("fitfigure", "fitbitmap")
def _apa_fitfigure(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    ts.read_optarg()
    path = detokenize(ts.read_arg()).strip()
    size = {"width": "\\linewidth", "height": "0.7\\textheight", "keepaspectratio": ""}
    b.add(Image(path, size, os.path.basename(path)))


@_apa("figurenote", "tablenote")
def _apa_floatnote(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    label = Text("Note. ", PLAIN.but(italic=True))
    b.block(Paragraph([label, *r.inlines(ts.read_arg())], "TableNote"))


@_h("tabfnm", "tabfnt", "tnote")
def _tablemark(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    r.process(TokenStream(ts.read_arg()), b, st.style.but(vert="superscript"))


@_env("seriate")
def _env_seriate(r: LatexReader, env: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    """A lettered list within the sentence: (a) first, (b) second."""
    before, *items = split_top_level(ts.read_env_body(env), CS, "item")
    r.process(TokenStream(before), b, st.style)
    for i, item in enumerate(items, start=1):
        b.space(st.style)
        b.text(f"({_letter(i).lower()}) ", st.style)
        its = TokenStream(item)
        its.skip_ws_par()
        r.process(its, b, st.style)


# -- csquotes -------------------------------------------------------------------------


def _quoted(r: LatexReader, toks: list[Tok], b: Builder, st: _GS, inner: bool = False) -> None:
    """*toks* in quotation marks; a quotation inside another gets the other kind."""
    second = inner or r.quote_depth % 2 == 1
    left, right = r.quotes[2:] if second else r.quotes[:2]
    depth = r.quote_depth
    r.quote_depth = 2 if inner else depth + 1
    b.text(left, st.style)
    r.process(TokenStream(toks), b, st.style)
    b.text(right, st.style)
    r.quote_depth = depth


@_h("enquote", "textquote", "blockquote", "textcquote", "blockcquote", "parentext", "brackettext")
def _enquote(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    if name in ("parentext", "brackettext"):
        left, right = "()" if name == "parentext" else "[]"
        b.text(left, st.style)
        r.process(TokenStream(ts.read_arg()), b, st.style)
        b.text(right, st.style)
        return
    if name == "enquote":
        inner = ts.read_star()
        _quoted(r, ts.read_arg(), b, st, inner)
        return
    ts.read_star()
    source: list[Inline] = []
    if name.endswith("cquote"):  # [prenote][postnote]{key}[punctuation]{text}
        source = [_read_cite(r, ts, "p" if name == "blockcquote" else "cite", st)]
        punctuation = ts.read_optarg()
    else:  # [source][punctuation]{text}
        cited = ts.read_optarg()
        source = r.inlines(cited, st.style) if cited else []
        punctuation = ts.read_optarg()
    toks = [*ts.read_arg(), *(punctuation or [])]
    if name.startswith("block") and len(to_plain(detokenize(toks)).split()) >= _BLOCK_QUOTE_WORDS:
        _block_quote(r, toks, source, b, st)
        return
    _quoted(r, toks, b, st)
    if source:
        b.space(st.style)
        for x in source:
            b.add(x)


_BLOCK_QUOTE_WORDS = 40  # APA's rule for setting a quotation as a block


def _block_quote(
    r: LatexReader, toks: list[Tok], source: list[Inline], b: Builder, st: _GS
) -> None:
    blocks = r.blocks(toks, "Quote", style=st.style)
    if source:
        last = blocks[-1] if blocks else None
        if isinstance(last, Paragraph):
            last.inlines += [Text(" ", st.style), *source]
        else:
            blocks.append(Paragraph(source, "Quote"))
    for blk in blocks:
        b.block(blk)
    b.cont = True


@_env("displaycquote")
def _env_displaycquote(r: LatexReader, env: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    source: list[Inline] = [_read_cite(r, ts, "p", st)]
    ts.read_optarg()
    _block_quote(r, ts.read_env_body(env), source, b, st)


@_h("lipsum", "blindtext", "Blindtext", "kant")
def _lipsum(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    """Filler text of templates: the same words for every paragraph, but as many of them."""
    ts.read_star()
    wanted = detokenize(ts.read_optarg() or []) if name in ("lipsum", "kant") else "1"
    ts.read_optarg()
    m = re.fullmatch(r"\s*(\d+)\s*(?:-\s*(\d+)\s*)?", wanted or "1-7")
    first = _bounded_int(m[1], 1, 1, _LIPSUM_PARAGRAPHS) if m else 1
    last = _bounded_int(m[2] or m[1], first, first, _LIPSUM_PARAGRAPHS) if m else first
    for i in range(last - first + 1):
        if not r.spend(f"\\{name}", len(_LIPSUM.split())):
            return
        if i:
            b.par()
        b.text(_LIPSUM, st.style)


_LIPSUM_PARAGRAPHS = 150
_LIPSUM = (
    "Lorem ipsum dolor sit amet, consectetuer adipiscing elit. Ut purus elit, vestibulum ut, "
    "placerat ac, adipiscing vitae, felis. Curabitur dictum gravida mauris. Nam arcu libero, "
    "nonummy eget, consectetuer id, vulputate a, magna."
)


@_h("today")
def _today(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    d = r.today
    b.text(f"{d:%B} {d.day}, {d.year}", st.style)


@_h("thanks")
def _thanks(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    b.add(Footnote(r.blocks(ts.read_arg(), "FootnoteText")))


@_h("footnote", "footnotetext")
def _footnote(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    ts.read_optarg()
    saved = r.target
    r.target = None
    fn = Footnote(r.blocks(ts.read_arg(), "FootnoteText"))
    r.target = saved
    b.add(fn)


@_h("footnotemark")
def _footnotemark(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    ts.read_optarg()


@_h("keywords", "IEEEkeywords", "kwd")
def _keywords(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    toks = ts.read_arg()
    if r.in_preamble or (r.apa and not r.titled):
        r.pending.keywords = toks
    else:
        b.block(r.keywords(toks))


# -- sectioning ---------------------------------------------------------------------


@_h("part", "chapter", "section", "subsection", "subsubsection", "paragraph", "subparagraph")
def _section(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    star = ts.read_star()
    ts.read_optarg()
    title_toks = ts.read_arg()
    level = r.levels.get(name, 1)
    if name == "part":
        n = r.step("part")
        inl: list[Inline] = [Text(f"Part {_roman(n)} ")]
        inl += r.inlines(title_toks)
        b.block(Heading(1, inl, numbered=False))
        b.heading_before = True
        return
    numbered = not star and (
        level <= r.secnumdepth or (r.apa is not None and r.appendix and level == 1)
    )
    number = ""
    if numbered:
        r.sec[level] += 1
        for lv in range(level + 1, len(r.sec)):
            r.sec[lv] = 0
        parts = []
        for lv in range(1, level + 1):
            n = r.sec[lv]
            parts.append(_letter(n) if (lv == 1 and r.appendix) else str(n))
        number = ".".join(parts)
        if level == 1:
            for c in r.reset_on_l1:
                r.counters[c] = 0
            if r.eq_within:
                r.counters["equation"] = 0
            if r.float_within or (r.apa and r.appendix):
                r.counters["figure"] = 0
                r.counters["table"] = 0
            if r.apa and r.appendix:
                r.counters["equation"] = 0
    h = Heading(level, [], numbered, r.appendix, number)
    display = (
        "Appendix"
        if (r.appendix and level == 1)
        else ("Chapter" if name == "chapter" else "Section")
    )
    kind = (
        "appendix" if r.appendix and level == 1 else "chapter" if name == "chapter" else "section"
    )
    r.target = _Target(kind, number, h.bookmarks, to_plain(detokenize(title_toks)), display)
    h.inlines = r.inlines(title_toks)
    b.block(h)
    b.heading_before = r.apa is None  # APA indents the paragraph after a heading too


def _roman(n: int) -> str:
    vals = [
        (1000, "M"),
        (900, "CM"),
        (500, "D"),
        (400, "CD"),
        (100, "C"),
        (90, "XC"),
        (50, "L"),
        (40, "XL"),
        (10, "X"),
        (9, "IX"),
        (5, "V"),
        (4, "IV"),
        (1, "I"),
    ]
    if n > MAX_LIST_NUMBER:
        return str(n)
    out = ""
    for v, s in vals:
        while n >= v:
            out += s
            n -= v
    return out


@_h("appendix")
def _appendix(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    r.appendix = True
    r.sec[1] = 0


@_h("setcounter")
def _setcounter(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    cname = detokenize(ts.read_arg()).strip()
    value = _parse_int(ts.read_arg())
    if cname == "secnumdepth":
        offset = 1 if r.levels is _SECTION_LEVELS_BOOK else 0
        r.secnumdepth = value + offset
    elif cname in r.levels and r.levels[cname] >= 1:
        r.sec[r.levels[cname]] = value
    elif cname in ("equation", "figure", "table"):
        r.counters[cname] = value


@_h("numberwithin", "counterwithin")
def _numberwithin(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    ts.read_optarg()
    what = detokenize(ts.read_arg()).strip()
    ts.read_arg()
    if what == "equation":
        r.eq_within = True
    elif what in ("figure", "table"):
        r.float_within = True
    else:
        r.reset_on_l1.add(what)


@_h("counterwithout")
def _counterwithout(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    what = detokenize(ts.read_arg()).strip()
    ts.read_arg()
    if what == "equation":
        r.eq_within = False
    elif what in ("figure", "table"):
        r.float_within = False


# -- definitions -------------------------------------------------------------------------


@_h(
    "newcommand",
    "renewcommand",
    "providecommand",
    "DeclareRobustCommand",
    "newcommand*",
    "renewcommand*",
)
def _newcommand(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    ts.read_star()
    cname = _cs_name(ts.read_arg())
    nargs = _parse_int(ts.read_optarg(), 0, 0, MAX_ARGS)
    default = ts.read_optarg()
    body = ts.read_arg()
    if cname in _PANDOC or (name == "providecommand" and (cname in r.macros or cname in _H)):
        return
    r.macros[cname] = Macro(nargs, default, _compile_body(body))


@_h(
    "NewDocumentCommand", "RenewDocumentCommand", "ProvideDocumentCommand", "DeclareDocumentCommand"
)
def _newdocumentcommand(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    cname = _cs_name(ts.read_arg())
    spec = detokenize(ts.read_arg())
    body = ts.read_arg()
    if cname in _PANDOC:
        return
    spec = re.sub(r"\{[^{}]*\}", "", spec)
    nargs = sum(1 for c in spec if c in "mvRr")
    r.macros[cname] = Macro(nargs, None, _compile_body(body))
    if any(c in spec for c in "oOsdD"):
        r.warn(f"\\{cname}: optional xparse arguments are not supported")


@_h("def", "gdef", "edef", "xdef")
def _def(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    t = ts.next()
    if t is None or t.kind != CS:
        return
    nargs = 0
    while True:
        nxt = ts.peek()
        if nxt is None or nxt.kind == LB:
            break
        ts.next()
        if nxt.kind == SPECIAL and nxt.text == "#":
            nargs += 1
    r.macros[t.text] = Macro(nargs, None, _compile_body(ts.read_arg()))


@_h("let")
def _let(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    t = ts.next()
    ts.skip_ws()
    nxt = ts.next()
    if nxt is not None and nxt.kind == TEXT and nxt.text == "=":
        ts.skip_ws()
        nxt = ts.next()
    if t is None or t.kind != CS or nxt is None:
        return
    if nxt.kind == CS and nxt.text in r.macros:
        r.macros[t.text] = r.macros[nxt.text]
    else:
        r.macros[t.text] = Macro(0, None, [nxt])


@_h("DeclareMathOperator")
def _mathop(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    star = ts.read_star()
    cname = _cs_name(ts.read_arg())
    body = ts.read_arg()
    opname = "operatorname*" if star else "operatorname"
    r.macros[cname] = Macro(0, None, [Tok(CS, opname), Tok(LB, "{"), *body, Tok(RB, "}")])


@_h("newenvironment", "renewenvironment")
def _newenvironment(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    ts.read_star()
    env = detokenize(ts.read_arg()).strip()
    nargs = _parse_int(ts.read_optarg(), 0, 0, MAX_ARGS)
    default = ts.read_optarg()
    begin = ts.read_arg()
    end = ts.read_arg()
    if env in _PANDOC:
        return
    r.envdefs[env] = EnvMacro(nargs, default, _compile_body(begin), end)


@_h("newtheorem")
def _newtheorem(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    star = ts.read_star()
    env = detokenize(ts.read_arg()).strip()
    shared = ts.read_optarg()
    display = to_plain(detokenize(ts.read_arg()))
    within = ts.read_optarg()
    if star:
        counter = None
    elif shared is not None:
        counter = detokenize(shared).strip()
    else:
        counter = env
    if within is not None and counter:
        r.reset_on_l1.add(counter)
        r.counters.setdefault("__within__" + counter, 1)
    r.theorems[env] = TheoremDef(display, counter, r.theorem_style)


@_h("theoremstyle")
def _theoremstyle(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    r.theorem_style = detokenize(ts.read_arg()).strip()


@_h(
    "makeatletter",
    "makeatother",
    "relax",
    "protect",
    "phantomsection",
    "nobreak",
    "centering_noop",
    "noindent_noop",
    "selectfont",
    "sloppy",
    "fussy",
    "frenchspacing",
    "nonfrenchspacing",
    "onecolumn",
    "twocolumn_noop",
    "raggedbottom",
    "flushbottom",
    "normalcolor",
    "ignorespaces",
    "unskip",
    "null",
    "strut",
    "leavevmode",
    "clearfloat",
    "FloatBarrier",
    "balance",
    "IEEEpeerreviewmaketitle",
    "IEEEoverridecommandlockouts",
    "tightlist",
    "boldmath",
    "unboldmath",
    "printindex",
    "makeindex",
    "frontmatter",
    "mainmatter",
    "backmatter",
    "listfiles",
    "nocopyright",
    "acmConference",
    "linenumbers",
    "nolinenumbers",
    "hline",
    "toprule",
    "midrule",
    "bottomrule",
    "endfirsthead",
    "endhead",
    "endfoot",
    "endlastfoot",
    "item_noop",
    "fi",
    "else",
    "newpage_noop",
    "par_noop",
    "indent",
)
def _noop(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    return


@_h(
    "pagestyle",
    "thispagestyle",
    "pagenumbering",
    "hypersetup",
    "geometry",
    "setlength_1",
    "newcounter",
    "stepcounter",
    "refstepcounter",
    "markboth_1",
    "markright",
    "bibliographystyle_noop",
    "captionsetup",
    "setlist",
    "lstset",
    "pgfplotsset",
    "tikzset",
    "usetikzlibrary",
    "usepgfplotslibrary",
    "sisetup",
    "ExecuteOptions",
    "ProcessOptions",
    "PassOptionsToPackage",
    "includeonly",
    "newlength",
    "settowidth_1",
    "hyphenation",
    "urlstyle",
    "linespread",
    "fontsize_1",
    "definecolor_1",
    "setmainfont",
    "setsansfont",
    "setmonofont",
    "babelprovide",
    "newacronym_1",
    "graphicspath_noop",
    "theoremheaderfont",
    "allowdisplaybreaks",
    "vspace",
    "vspace*",
    "addvspace",
    "enlargethispage",
    "nocite_noop",
    "label_noop",
    "special",
    "input_noop",
    "ProvidesPackage",
    "NeedsTeXFormat",
    "ProvidesFile",
    "AtBeginDocument",
    "AtEndDocument",
    "tableofcontents_noop",
    "bibliographystyle_x",
    "DeclareGraphicsExtensions",
    "newsavebox",
    "crefname",
    "Crefname",
    "creflabelformat",
    "newfloat",
    "restylefloat",
    "floatname",
    "floatstyle",
    "renewbibmacro",
    "DeclareFieldFormat",
    "DefineBibliographyStrings",
    "AtEveryBibitem",
    "journal",
    "orcid",
    "corref",
    "cortext",
    "fntext",
    "acmYear",
    "acmDOI",
    "copyrightyear",
    "setcopyright",
    "acmJournal",
    "acmVolume",
    "acmNumber",
    "acmArticle",
    "acmMonth",
    "ccsdesc",
    "settopmatter",
    "shorttitle",
    "shortauthors",
    "runningtitle",
    "runningauthor",
    "titlerunning",
    "authorrunning",
    "received",
    "accepted",
    "subjclass",
    "MSC",
    "PACS",
    "dedicatory",
    "pacs",
    "preprint",
    "arxiv",
)
def _skip1(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    ts.read_star()
    ts.read_optarg()
    ts.read_arg()


@_h(
    "setlength",
    "addtolength",
    "settowidth",
    "settoheight",
    "markboth",
    "newcolumntype",
    "definecolor",
    "setcounter_2",
    "addtocounter",
    "fontsize",
    "SetKwInput",
    "renewcaptionname",
    "captionsetup_2",
    "setlistdepth_2",
    "newacronym",
    "newglossaryentry",
    "setbeamertemplate",
)
def _skip2(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    ts.read_star()
    ts.read_optarg()
    ts.read_arg()
    ts.read_optarg()
    ts.read_arg()
    if name in ("definecolor", "newacronym"):
        ts.read_arg()


@_h("addcontentsline")
def _skip3(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    ts.read_arg()
    ts.read_arg()
    ts.read_arg()


@_h("input", "include", "subfile", "import", "subimport", "includefrom")
def _input(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    if name in ("import", "subimport", "includefrom"):
        d = detokenize(ts.read_arg()).strip()
        f = detokenize(ts.read_arg()).strip()
        target = os.path.join(d, f)
    else:
        target = detokenize(ts.read_arg()).strip()
    if not target:
        return
    if r.input_depth >= MAX_INPUT_DEPTH:
        r.warn("\\input nesting too deep; stopped")
        return
    path = r.resolve_path(target, (".tex",))
    if path is None:
        r.warn(f"could not find input file '{target}'")
        return
    text = path.read_text(encoding="utf-8", errors="replace")
    sub = _protect(text, r.raw)
    toks = tokenize(sub)
    # A file's first reading is source; reading it again (files that \\input each other)
    # multiplies text the way a macro does.
    if path not in r._inputs_read:
        r._inputs_read.add(path)
        r.source_tokens += len(toks)
    elif not r.spend(f"\\{name}{{{target}}}", len(toks)):
        return
    r.input_depth += 1
    if name == "include":
        b.block(PageBreak())
    ts.push([*toks, Tok(CS, "lxinputend")])


@_h("lxinputend")
def _inputend(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    r.input_depth = max(0, r.input_depth - 1)


# -- text styling ------------------------------------------------------------------------

_STYLE_CMDS: dict[str, dict[str, object]] = {
    "textbf": {"bold": True},
    "textit": {"italic": True},
    "textsl": {"italic": True},
    "underline": {"underline": True},
    "uline": {"underline": True},
    "ul": {"underline": True},
    "sout": {"strike": True},
    "st": {"strike": True},
    "xout": {"strike": True},
    "texttt": {"mono": True},
    "textsc": {"smallcaps": True},
    "textsf": {"sans": True},
    "textrm": {"sans": False, "mono": False},
    "textup": {"italic": False},
    "textmd": {"bold": False},
    "textnormal": {
        "bold": False,
        "italic": False,
        "mono": False,
        "sans": False,
        "smallcaps": False,
    },
    "textsuperscript": {"vert": "superscript"},
    "textsubscript": {"vert": "subscript"},
    "emph_dummy": {},
}
_DECL_CMDS: dict[str, dict[str, object]] = {
    "bfseries": {"bold": True},
    "bf": {"bold": True},
    "itshape": {"italic": True},
    "it": {"italic": True},
    "slshape": {"italic": True},
    "sl": {"italic": True},
    "ttfamily": {"mono": True},
    "tt": {"mono": True},
    "scshape": {"smallcaps": True},
    "sc": {"smallcaps": True},
    "sffamily": {"sans": True},
    "sf": {"sans": True},
    "rmfamily": {"sans": False, "mono": False},
    "rm": {"sans": False, "mono": False},
    "upshape": {"italic": False},
    "mdseries": {"bold": False},
    "normalfont": {
        "bold": False,
        "italic": False,
        "mono": False,
        "sans": False,
        "smallcaps": False,
    },
}


@_h(*[k for k in _STYLE_CMDS if k != "emph_dummy"])
def _textstyle(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    r.process(TokenStream(ts.read_arg()), b, st.style.but(**_STYLE_CMDS[name]))


@_h("emph")
def _emph(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    r.process(TokenStream(ts.read_arg()), b, st.style.but(italic=not st.style.italic))


@_h("em")
def _em(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    st.style = st.style.but(italic=not st.style.italic)


@_h(*_DECL_CMDS)
def _decl(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    st.style = st.style.but(**_DECL_CMDS[name])


_COLORS = {
    "red": "C00000",
    "blue": "0070C0",
    "green": "00A050",
    "black": "000000",
    "white": "FFFFFF",
    "gray": "808080",
    "grey": "808080",
    "cyan": "00B0F0",
    "magenta": "C000C0",
    "yellow": "C0A000",
    "orange": "E07000",
    "purple": "7030A0",
    "brown": "8B4513",
    "violet": "7F00FF",
    "teal": "008080",
    "olive": "808000",
    "darkgray": "404040",
    "lightgray": "C0C0C0",
    "pink": "FF66B2",
    "lime": "70C000",
}


def _color_value(model: str, spec: str) -> str | None:
    spec = spec.strip()
    if model == "HTML" and re.fullmatch(r"[0-9A-Fa-f]{6}", spec):
        return spec.upper()
    if model == "rgb":
        try:
            vals = [float(x) for x in spec.split(",")]
        except ValueError:
            return None
        if len(vals) != 3 or any(math.isnan(v) for v in vals):
            return None
        return "".join(f"{round(max(0.0, min(v, 1.0)) * 255):02X}" for v in vals)
    base = spec.split("!")[0]
    return _COLORS.get(base)


@_h("textcolor")
def _textcolor(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    model = detokenize(ts.read_optarg() or []).strip()
    col = _color_value(model, detokenize(ts.read_arg()))
    r.process(TokenStream(ts.read_arg()), b, st.style.but(color=col) if col else st.style)


@_h("color")
def _color(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    model = detokenize(ts.read_optarg() or []).strip()
    col = _color_value(model, detokenize(ts.read_arg()))
    if col and not r.in_preamble:
        st.style = st.style.but(color=col)


@_h(
    "mbox",
    "hbox",
    "text",
    "makebox",
    "fbox",
    "framebox",
    "colorbox",
    "fcolorbox",
    "parbox",
    "raisebox",
    "scalebox",
    "resizebox",
    "rotatebox",
    "foreignlanguage",
    "textnormal_box",
    "texorpdfstring",
    "ensuretext",
    "NoCaseChange",
    "acs",
    "mbox_",
    "smash",
    "underaccent",
    "ding_",
    "adjustbox",
    "IEEEauthorblockN",
    "IEEEauthorblockA",
    "IEEEPARstart",
    "textls",
    "lowercase",
    "uppercase",
    "MakeUppercase",
    "MakeLowercase",
    "MakeTextUppercase",
    "phantom",
    "hphantom",
    "vphantom",
    "noindent_box",
)
def _box(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    pre_args = {
        "colorbox": 1,
        "fcolorbox": 2,
        "parbox": 1,
        "raisebox": 1,
        "scalebox": 1,
        "resizebox": 2,
        "rotatebox": 1,
        "foreignlanguage": 1,
        "adjustbox": 1,
    }.get(name, 0)
    while True:
        if ts.read_optarg() is None:
            break
    for _ in range(pre_args):
        ts.read_arg()
        while ts.read_optarg() is not None:
            pass
    if name == "texorpdfstring":
        toks = ts.read_arg()
        ts.read_arg()
    elif name == "IEEEPARstart":
        toks = ts.read_arg() + ts.read_arg()
    else:
        toks = ts.read_arg()
    if name in ("phantom", "hphantom", "vphantom"):
        return
    style = st.style
    if name in ("MakeUppercase", "uppercase", "MakeTextUppercase"):
        b.text(to_plain(detokenize(toks)).upper(), style)
        return
    if name in ("MakeLowercase", "lowercase"):
        b.text(to_plain(detokenize(toks)).lower(), style)
        return
    r.process(TokenStream(toks), b, style)


@_h("centering", "raggedright", "raggedleft", "Centering", "RaggedRight", "RaggedLeft")
def _align(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    b.par()
    b.align = {"centering": "center", "raggedright": "left", "raggedleft": "right"}[name.lower()]


@_h("singlespacing", "onehalfspacing", "doublespacing")
def _spacing(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    # Word's line spacing is a property of the styles, so only a document-wide one is kept
    if (r.in_preamble or not b.blocks) and name in _LINE_SPACING:
        r.line_spacing = _LINE_SPACING[name]


@_h("noindent")
def _noindent(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    if not b.has_content():
        b.noindent = True


@_h("par")
def _par(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    b.par()


@_h("\\", "newline", "linebreak", "tabularnewline", "cr")
def _newline(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    ts.read_star()
    ts.read_optarg()
    if b.has_content():
        b.add(LineBreak())
        ts.skip_ws()


@_h("newpage", "clearpage", "pagebreak", "cleardoublepage", "newpage*")
def _newpage(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    ts.read_optarg()
    b.block(PageBreak())


@_h(
    "hspace",
    "hspace*",
    "hskip",
    "quad",
    "qquad",
    "enskip",
    "hfill",
    "hfil",
    "dotfill",
    "hrulefill",
    "smallskip",
    "medskip",
    "bigskip",
    "vskip",
    "vfill",
    "kern",
)
def _hspace(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    if name in ("hspace", "hspace*", "vskip", "hskip", "kern"):
        ts.read_star()
        if name in ("vskip", "hskip", "kern"):
            # TeX dimension without braces: consume one text token
            nxt = ts.peek()
            if nxt is not None and nxt.kind == TEXT:
                ts.next()
            else:
                ts.read_arg()
        else:
            ts.read_arg()
    if name in ("smallskip", "medskip", "bigskip", "vskip", "vfill"):
        b.par()
        return
    b.text(
        "\u2003"
        if name in ("quad", "hfill", "hfil")
        else "\u2003\u2003"
        if name == "qquad"
        else " ",
        st.style,
    )


@_h("lxverb")
def _lxverb(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    idx = _parse_int(ts.read_arg(), -1)
    b.text(r.raw[idx] if 0 <= idx < len(r.raw) else "", st.style.but(mono=True))


@_h("lxtikz")
def _lxtikz(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    idx = _parse_int(ts.read_arg(), -1)
    if 0 <= idx < len(r.raw):
        b.add(Tikz(r.raw[idx]))


@_h("lxverbatim")
def _lxverbatim(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    idx = _parse_int(ts.read_arg(), -1)
    lang_idx = _parse_int(ts.read_arg(), -1)
    text = r.raw[idx] if 0 <= idx < len(r.raw) else ""
    lang = r.raw[lang_idx] if 0 <= lang_idx < len(r.raw) else ""
    b.block(CodeBlock(text, lang))
    b.cont = True


@_h("lxurl", "lxnolinkurl")
def _lxurl(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    idx = _parse_int(ts.read_arg(), -1)
    url = r.raw[idx] if 0 <= idx < len(r.raw) else ""
    if name == "lxnolinkurl":
        b.text(url, st.style.but(mono=True))
    else:
        b.add(Link(url, [Text(url, st.style)]))


@_h("lxhref")
def _lxhref(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    idx = _parse_int(ts.read_arg(), -1)
    url = r.raw[idx] if 0 <= idx < len(r.raw) else ""
    text = r.inlines(ts.read_arg(), st.style)
    b.add(Link(url, text or [Text(url, st.style)]))


@_h("ensuremath")
def _ensuremath(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    r.inline_math(b, detokenize(r.expand_tokens(ts.read_arg())))


@_h("(")
def _inline_math(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    r.inline_math(b, r.collect_math(ts, CS, ")"))


@_h("[")
def _display_math(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    r.display_math(b, r.collect_math(ts, CS, "]"))


@_h("SI", "qty", "si", "unit", "num", "ang", "SIrange", "numrange")
def _siunitx(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    ts.read_optarg()
    a = ts.read_arg()
    num_text = _si_number(detokenize(a)) if name not in ("si", "unit") else ""
    if name in ("SIrange", "numrange"):
        b2 = ts.read_arg()
        num_text = f"{_si_number(detokenize(a))}–{_si_number(detokenize(b2))}"
    unit = ""
    if name in ("SI", "qty", "SIrange"):
        unit = _si_unit(detokenize(ts.read_arg()))
    elif name in ("si", "unit"):
        unit = _si_unit(detokenize(a))
    elif name == "ang":
        unit = "°"
    if num_text and unit:
        sep = "" if unit in ("°", "%") else "\u00a0"
        b.text(num_text + sep + unit, st.style)
    else:
        b.text(num_text or unit, st.style)


def _si_number(s: str) -> str:
    s = s.strip().replace("\\pm", "±").replace("+-", "±").replace(" ", "")
    m = re.fullmatch(r"([-+]?[\d.,]+)[eE]([-+]?\d+)", s)
    if m:
        sup = str.maketrans("-+0123456789", "⁻⁺⁰¹²³⁴⁵⁶⁷⁸⁹")
        exp = m.group(2).lstrip("+").translate(sup)
        return f"{m.group(1)}\u2009×\u200910{exp}"
    return s.replace("-", "−")


def _si_unit(s: str) -> str:
    parts: list[str] = []
    prefix = ""
    per = False
    for tok in re.findall(r"\\[A-Za-z]+|[^\\\s]+", s):
        if tok.startswith("\\"):
            name = tok[1:]
            val = SI_UNITS.get(name, name)
            if name == "per":
                per = True
                continue
            if name in (
                "kilo",
                "mega",
                "giga",
                "tera",
                "milli",
                "micro",
                "nano",
                "pico",
                "femto",
                "centi",
                "deci",
            ):
                prefix += val
                continue
            if name in ("squared", "cubed"):
                if parts:
                    parts[-1] += val
                continue
            unit = prefix + val
            prefix = ""
            parts.append(("/" if per else "") + unit)
            per = False
        else:
            parts.append(tok.replace(".", "\u00b7").replace("^", ""))
    out = ""
    for p in parts:
        if out and not p.startswith("/"):
            out += "\u2009"
        out += p
    return out


# -- references, citations, links ----------------------------------------------------------


@_h("label")
def _label(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    r.label(detokenize(ts.read_arg()), b)


@_h(
    "ref",
    "eqref",
    "pageref",
    "autoref",
    "cref",
    "Cref",
    "nameref",
    "vref",
    "Vref",
    "cpageref",
    "autopageref",
    "labelcref",
    "subref",
    "ref*",
    "autoref*",
)
def _ref(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    ts.read_star()
    keys = [k.strip() for k in detokenize(ts.read_arg()).split(",") if k.strip()]
    kind = {
        "vref": "ref",
        "Vref": "ref",
        "cpageref": "pageref",
        "autopageref": "pageref",
        "labelcref": "ref",
        "subref": "ref",
    }.get(name, name)
    for i, key in enumerate(keys):
        if i:
            b.text(" and " if i == len(keys) - 1 else ", ", st.style)
        b.add(Ref(key, kind, st.style))


# \command -> (mode, author list). The mode says what surrounds the names and years; see
# CitationEngine. A capital first letter (\Citet, \Textcite) means the same command.
_CITES: dict[str, tuple[str, str]] = {
    "cite": ("cite", ""),
    "citep": ("p", ""),
    "citet": ("t", ""),
    "citealt": ("t_noparen", ""),
    "citealp": ("p_noparen", ""),
    "citeauthor": ("author", ""),
    "citefullauthor": ("author", "full"),
    "citeyear": ("year", ""),
    "citeyearpar": ("yearpar", ""),
    "citenum": ("num", ""),
    # biblatex
    "parencite": ("p", ""),
    "textcite": ("t", ""),
    "nptextcite": ("p_noparen", ""),
    "autocite": ("p", ""),
    "smartcite": ("p", ""),
    "supercite": ("p", ""),
    "footcite": ("p", ""),
    "footcitetext": ("p", ""),
    "footfullcite": ("full", ""),
    "fullcite": ("full", ""),
    "citeurl": ("p", ""),
    "citedate": ("year", ""),
    "citetitle": ("title", ""),
    # apacite and its relatives
    "citeA": ("t", ""),
    "citeNP": ("p_noparen", ""),
    "citeyearNP": ("year", ""),
    "citeauthorNP": ("author_paren", ""),
    "shortcite": ("cite", "short"),
    "shortciteA": ("t", "short"),
    "shortciteNP": ("p_noparen", "short"),
    "shortciteauthor": ("author", "short"),
    "shortcitet": ("t", "short"),
    "shortcitep": ("p", "short"),
    "fullciteA": ("t", "full"),
    "fullciteNP": ("p_noparen", "full"),
    "fullciteauthor": ("author", "full"),
}
_CITES |= {name[0].upper() + name[1:]: value for name, value in _CITES.items()}
# What apacite makes of these when it is not in its natbib mode
_APACITE = {
    "cite": ("p", ""),
    "shortcite": ("p", "short"),
    "fullcite": ("p", "full"),
    "citeyear": ("yearpar", ""),
}
_NATBIB_ONLY = frozenset({"citet", "citep", "citealt", "citealp"})
_MULTICITES = frozenset(
    {"cites", "parencites", "textcites", "autocites", "footcites", "smartcites"}
)


def _read_angle(ts: TokenStream) -> str:
    r"""apacite's ``<prenote>``, as in ``\cite<e.g.,>[p. 3]{key}``."""
    ts.skip_ws()
    t = ts.peek()
    if t is None or t.kind != TEXT or not t.text.startswith("<"):
        return ""
    ts.next()
    note: list[Tok] = []
    t = Tok(TEXT, t.text[1:])
    while t is not None and t.kind != PAR:
        if t.kind == TEXT and ">" in t.text:
            inside, _, after = t.text.partition(">")
            note.append(Tok(TEXT, inside))
            if after:
                ts.push1(Tok(TEXT, after))
            return to_plain(detokenize(note))
        note.append(t)
        t = ts.next()
    # no closing ">": what was read is text, not a note
    ts.push([Tok(TEXT, "<"), *note, *([t] if t else [])])
    return ""


def _read_notes(ts: TokenStream) -> tuple[str, str]:
    """``[prenote][postnote]``, or a single ``[postnote]``."""
    first = ts.read_optarg()
    second = ts.read_optarg() if first is not None else None
    if second is None:
        return "", to_plain(detokenize(first or []))
    return to_plain(detokenize(first or [])), to_plain(detokenize(second))


def _read_cite(r: LatexReader, ts: TokenStream, mode: str, st: _GS, names: str = "") -> Cite:
    pre, post = _read_notes(ts)
    return Cite(r.cite_keys(detokenize(ts.read_arg())), mode, pre, post, st.style, names)


@_h(*_CITES, "nocite")
def _cite(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    star = ts.read_star()
    if name == "nocite":
        r.cite_keys(detokenize(ts.read_arg()))
        return
    mode, names = _CITES[name]
    base = name[0].lower() + name[1:]
    r.natbib = r.natbib or base in _NATBIB_ONLY
    if r.apacite == "native":
        mode, names = _APACITE.get(base, (mode, names))
    if star:  # natbib's \citet* lists every author; biblatex's \parencite* leaves them out
        if base in ("parencite", "autocite"):
            mode = "yearpar"
        elif not r.biblatex_style:
            names = "full"
    before = _read_angle(ts)
    cite = _read_cite(r, ts, mode, st, names)
    if before and mode == "t":  # apacite: see Lee (2015); natbib's prenote: Lee (see 2015)
        b.text(before + " ", st.style)
    elif before:
        cite.pre = before
    _add_cite(b, cite, base.startswith("foot"))


def _add_cite(b: Builder, cite: Cite, in_note: bool) -> None:
    b.add(Footnote([Paragraph([cite], "FootnoteText")]) if in_note else cite)


@_h(*_MULTICITES, *[n[0].upper() + n[1:] for n in _MULTICITES])
def _multicite(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    r"""``\parencites(pre)(post)[pre][post]{key}[pre][post]{key}...``"""
    base = name.lower().removesuffix("s")
    mode = _CITES[base][0]
    notes = [_read_round(ts), _read_round(ts)]
    pre, post = (notes[0], notes[1]) if notes[1] is not None else ("", notes[0])
    parts: list[Cite] = []
    while True:
        blanks: list[Tok] = []
        while (t := ts.peek()) is not None and t.kind == WS:
            blanks.append(t)
            ts.next()
        if t is None or not (t.kind == LB or (t.kind == BRACKET and t.text == "[")):
            ts.push(blanks)
            break
        parts.append(_read_cite(r, ts, mode, st))
    keys = [k for part in parts for k in part.keys]
    if keys:
        cite = Cite(keys, mode, pre or "", post or "", st.style, parts=parts)
        _add_cite(b, cite, base.startswith("foot"))


def _read_round(ts: TokenStream) -> str | None:
    """A ``(note)`` of a multicite command."""
    t = ts.peek()
    if t is None or t.kind != TEXT or not t.text.startswith("("):
        return None
    note: list[Tok] = []
    while (t := ts.next()) is not None and t.kind != PAR:
        inside, closing, after = t.text.partition(")") if t.kind == TEXT else (t.text, "", "")
        note.append(Tok(t.kind, inside))
        if closing:
            if after:
                ts.push1(Tok(TEXT, after))
            break
    return to_plain(detokenize(note).removeprefix("("))


@_h(*["mask" + n for n in _CITES])
def _maskcite(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    """A citation that would give the author away; hidden by the class option ``mask``."""
    if "mask" not in r.meta.class_options:
        _cite(r, name.removeprefix("mask"), ts, b, st)
        return
    ts.read_star()
    _read_angle(ts)
    _read_notes(ts)
    n = detokenize(ts.read_arg()).count(",") + 1
    text = f"{n} citation{'s' if n > 1 else ''} removed for masked review"
    b.text("(", st.style)
    b.text(text, st.style.but(italic=True))
    b.text(")", st.style)


@_h("bibliography")
def _bibliography(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    for f in detokenize(ts.read_arg()).split(","):
        f = f.strip()
        if f:
            r.bib_files.append(f if f.endswith(".bib") else f + ".bib")
    if not r.in_preamble:
        b.block(Bibliography(r._bib_title()))


@_h("addbibresource", "addglobalbib", "bibdata")
def _addbibresource(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    ts.read_optarg()
    f = detokenize(ts.read_arg()).strip()
    if f:
        r.bib_files.append(f)


@_h("printbibliography", "printbib")
def _printbibliography(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    opt = detokenize(ts.read_optarg() or [])
    m = re.search(r"title\s*=\s*\{?([^},]*)\}?", opt)
    b.block(Bibliography(to_plain(m.group(1)) if m else r._bib_title()))


@_h("bibliographystyle")
def _bibliographystyle(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    r.bib_style = detokenize(ts.read_arg()).strip()


@_h("tableofcontents", "listoffigures", "listoftables")
def _toc(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    kind = {"tableofcontents": "contents", "listoffigures": "figures", "listoftables": "tables"}[
        name
    ]
    b.block(TOC(kind))


def _set_float_caption(r: LatexReader, fctx: _FloatCtx, cap: Caption) -> None:
    """A float holds one caption, so a second \\caption replaces the first. The first's
    labels move to the one kept: a \\ref to them would otherwise show Word's "Error!
    Reference source not found."."""
    if fctx.caption is not None:
        r.warn(f"{fctx.kind.lower()} with more than one \\caption: only the last is kept")
        cap.bookmarks[:0] = bookmark_names(fctx.caption)
    fctx.caption = cap


@_h("caption", "captionof", "caption*", "subcaption")
def _caption(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    star = ts.read_star() or name == "caption*"
    kind_override = None
    if name == "captionof":
        kind_override = (
            "Table" if detokenize(ts.read_arg()).strip().startswith("table") else "Figure"
        )
    ts.read_optarg()
    toks = ts.read_arg()
    fctx = r.floats[-1] if r.floats else None
    if fctx is not None and fctx.kind in ("Subfigure", "Subtable"):
        fctx.sub_count += 1
        letter = chr(96 + fctx.sub_count) if fctx.sub_count <= 26 else str(fctx.sub_count)
        cap = Caption("Sub", letter, [])
        r.target = _Target(
            "figure" if fctx.kind == "Subfigure" else "table",
            letter,
            cap.bookmarks,
            display="Figure",
        )
        cap.inlines = r.inlines(toks)
        _set_float_caption(r, fctx, cap)
        fctx.caption_pos = len(b.blocks) + (1 if b.has_content() else 0)
        return
    if fctx is not None and kind_override is None:
        cap = r.make_caption(fctx.kind, toks, not star)
        _set_float_caption(r, fctx, cap)
        fctx.caption_pos = len(b.blocks) + (1 if b.has_content() else 0)
        return
    cap = r.make_caption(kind_override or "Figure", toks, not star)
    b.block(Figure([], cap, False))


@_h("includegraphics", "includesvg", "includepdf")
def _includegraphics(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    ts.read_star()
    opt = detokenize(ts.read_optarg() or [])
    path = detokenize(ts.read_arg()).strip()
    options: dict[str, str] = {}
    for part in re.split(r",(?![^{]*\})", opt):
        k, _, v = part.partition("=")
        if k.strip():
            options[k.strip()] = v.strip().strip("{}")
    b.add(Image(path, options, os.path.basename(path)))


@_h("item")
def _stray_item(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    lab = ts.read_optarg()
    b.par()
    if lab:
        b.add(Text(to_plain(detokenize(lab)) + " ", st.style.but(bold=True)))


@_h("and", "AND")
def _and(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    b.text(", ", st.style)


@_h("bibitem")
def _stray_bibitem(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    ts.read_optarg()
    key = detokenize(ts.read_arg()).strip()
    b.par()
    r.anchor(key, b)


# -- pandoc and R Markdown (papaja) -----------------------------------------------------
# Their citations and references are text that citeproc has formatted, with links from one
# to the other. The preamble defines these names with TeX code that says nothing to us.

_PANDOC = frozenset({"citeproc", "citeproctext", "CSLReferences"})


@_h("citeproc", "hyperlink")
def _citeproc(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    key = detokenize(ts.read_arg()).strip()
    toks = ts.read_arg()
    if key.startswith("ref-"):
        b.add(Link("#" + key, r.inlines(toks, st.style)))
    else:
        r.process(TokenStream(toks), b, st.style)


@_h("citeproctext")
def _citeproctext(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    pass


@_h("hypertarget")
def _hypertarget(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    key = detokenize(ts.read_arg()).strip()
    if key.startswith("ref-"):
        r.anchor(key, b)
    r.process(TokenStream(ts.read_arg()), b, st.style)


@_h("vadjust")
def _vadjust(r: LatexReader, name: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    ts.skip_ws()
    t = ts.peek()
    if t is not None and t.kind == TEXT and t.text.startswith("pre"):
        ts.next()
        ts.push1(Tok(TEXT, t.text[3:]))
        ts.skip_ws()
    r.process(TokenStream(ts.read_arg()), b, st.style)


# ---------------------------------------------------------------------------
# Environment handlers
# ---------------------------------------------------------------------------


@_env("abstract")
def _env_abstract(r: LatexReader, env: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    b.block(Abstract(r.blocks(ts.read_env_body(env), "Abstract")))
    b.heading_before = True


@_env("keywords", "IEEEkeywords", "keyword")
def _env_keywords(r: LatexReader, env: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    b.block(r.keywords(ts.read_env_body(env)))


@_env("quote", "quotation", "verse", "displayquote", "epigraph")
def _env_quote(r: LatexReader, env: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    for blk in r.blocks(ts.read_env_body(env), "Quote", style=st.style):
        b.block(blk)
    b.cont = True


@_env("center", "flushleft", "flushright", "centering")
def _env_center(r: LatexReader, env: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    align = {"center": "center", "centering": "center", "flushleft": "left", "flushright": "right"}[
        env
    ]
    for blk in r.blocks(ts.read_env_body(env), b.para_style, align, st.style):
        b.block(blk)


@_env("acknowledgments", "acknowledgements", "acks", "ack")
def _env_acks(r: LatexReader, env: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    b.block(Heading(1, [Text("Acknowledgments")], numbered=False))
    for blk in r.blocks(ts.read_env_body(env)):
        b.block(blk)


@_env("appendices", "subappendices")
def _env_appendices(r: LatexReader, env: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    r.appendix = True
    r.sec[1] = 0
    r.process(TokenStream(ts.read_env_body(env)), b, st.style)


@_env(*_MATH_ENVS)
def _env_math(r: LatexReader, env: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    base = env.rstrip("*")
    if base in ("alignat", "xalignat", "xxalignat"):
        ts.read_arg()
    body = r.expand_tokens(ts.read_env_body(env))
    numbered = not env.endswith("*") and base not in ("displaymath", "math")
    if base == "math":
        r.inline_math(b, detokenize(body).strip())
        return
    if any(t.kind == CS and t.text == "lxtikz" for t in body):
        pictures, rest = r.take_tikz(detokenize(body))
        for pic in pictures:
            b.block(Paragraph([pic], None, "center"))
        if not rest:
            b.cont = True
            return
        body = tokenize(rest)
    kind = {
        "align": "align",
        "alignat": "align",
        "flalign": "align",
        "eqnarray": "eqnarray",
        "xalignat": "align",
        "xxalignat": "align",
        "gather": "gather",
        "multline": "multline",
    }.get(base, "single")
    if kind == "single":
        raw_rows = [body]
    else:
        raw_rows = split_top_level(body, CS, "\\")
    rows: list[MathRow] = []
    pending_text: list[tuple[int, list[Tok]]] = []
    for idx, row_toks in enumerate(raw_rows):
        row_toks = _strip_row_opt(row_toks)
        labels: list[str] = []
        tag: str | None = None
        nonumber = False
        kept: list[Tok] = []
        rs = TokenStream(row_toks)
        while True:
            t = rs.next()
            if t is None:
                break
            if t.kind == CS and t.text == "label":
                labels.append(detokenize(rs.read_arg()).strip())
                continue
            if t.kind == CS and t.text == "tag":
                rs.read_star()
                tag = to_plain(detokenize(rs.read_arg()))
                continue
            if t.kind == CS and t.text in ("nonumber", "notag"):
                nonumber = True
                continue
            if t.kind == CS and t.text in ("intertext", "shortintertext"):
                pending_text.append((len(rows), rs.read_arg()))
                continue
            kept.append(t)
        if not any(t.kind not in (WS, PAR) for t in kept) and labels == [] and tag is None:
            if idx == len(raw_rows) - 1 and rows:
                continue
            if kind != "single":
                continue
        if kind in ("align", "eqnarray"):
            cells = [detokenize(c).strip() for c in split_top_level(kept, SPECIAL, "&")]
        else:
            cells = [detokenize(kept).strip()]
        row = MathRow(cells)
        is_numbered = (numbered and not nonumber) or tag is not None
        if kind == "multline" and idx != len(raw_rows) - 1:
            is_numbered = tag is not None
        if is_numbered:
            if tag is not None:
                row.number = tag
                row.custom = True
            else:
                row.number = r.fmt_counter("equation", r.eq_within)
        for lab in labels:
            if row.number is not None:
                r.target = _Target("equation", row.number, row.bookmarks, display="Equation")
            r.label(lab, None, row.bookmarks)
        rows.append(row)
    if kind == "multline" and numbered and rows and all(rw.number is None for rw in rows):
        rows[-1].number = r.fmt_counter("equation", r.eq_within)
    if not pending_text:
        r.display(b, MathBlock(rows, kind))
        return
    start = 0
    for pos, toks in pending_text:
        if rows[start:pos]:
            b.block(MathBlock(rows[start:pos], kind))
        b.block(Paragraph(r.inlines(toks), None, None, True))
        start = pos
    if rows[start:]:
        b.block(MathBlock(rows[start:], kind))
    b.cont = True


def _strip_row_opt(toks: list[Tok]) -> list[Tok]:
    """Drop a ``[2pt]``/``*`` that followed the preceding ``\\\\``."""
    i = 0
    n = len(toks)
    while i < n and toks[i].kind in (WS, PAR):
        i += 1
    if i < n and toks[i].kind == TEXT and toks[i].text == "*":
        i += 1
    if i < n and toks[i].kind == BRACKET and toks[i].text == "[":
        j = i
        while j < n and not (toks[j].kind == BRACKET and toks[j].text == "]"):
            j += 1
        return toks[j + 1 :]
    return toks[i:] if i else toks


def _parse_enum_label(opt: str) -> tuple[str, str, str] | None:
    """enumitem ``label=(\\alph*)`` or enumerate-package ``[(a)]`` -> (prefix, fmt, suffix)."""
    m = re.search(r"label\s*=\s*\{?(.*?)\}?\s*(?:,|$)", opt)
    spec = m.group(1) if m else opt
    m2 = re.search(r"\\(arabic|alph|Alph|roman|Roman)\*", spec)
    if m2:
        return (
            spec[: m2.start()].strip("{}"),
            _ENUM_FORMATS[m2.group(1)],
            spec[m2.end() :].strip("{}"),
        )
    if not m:
        m3 = re.fullmatch(r"(\W*)(1|a|A|i|I)(\W*)", opt.strip())
        if m3:
            fmt = {
                "1": "decimal",
                "a": "lowerLetter",
                "A": "upperLetter",
                "i": "lowerRoman",
                "I": "upperRoman",
            }[m3.group(2)]
            return (m3.group(1), fmt, m3.group(3))
    return None


def _format_item(n: int, fmt: str) -> str:
    if fmt == "lowerLetter":
        return _letter(n).lower()
    if fmt == "upperLetter":
        return _letter(n)
    if fmt == "lowerRoman":
        return _roman(n).lower()
    if fmt == "upperRoman":
        return _roman(n)
    return str(n)


@_env("ThreePartTable")
def _env_long_threeparttable(
    r: LatexReader, env: str, ts: TokenStream, b: Builder, st: _GS
) -> None:
    """threeparttablex: the notes come first and are printed below the longtable."""
    outer, r.held_notes = r.held_notes, []
    r.process(TokenStream(ts.read_env_body(env)), b, st.style)
    for blk in r.held_notes:
        b.block(blk)
    r.held_notes = outer


@_env("tablenotes", "TableNotes")
def _env_tablenotes(r: LatexReader, env: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    """The notes under a table: a paragraph each, or all in one with ``[para]``."""
    run_on = "para" in detokenize(ts.read_optarg() or [])
    before, *items = split_top_level(ts.read_env_body(env), CS, "item")
    sub = Builder("TableNote", "left")
    r.process(TokenStream(before), sub, st.style)
    for item in items:
        if run_on:
            sub.space(st.style)
        else:
            sub.par()
        its = TokenStream(item)
        mark = its.read_optarg()
        if mark:
            r.process(TokenStream(mark), sub, st.style.but(vert="superscript"))
            sub.space(st.style)
        r.process(its, sub, st.style)
    sub.par()
    if env == "TableNotes" and r.held_notes is not None:
        r.held_notes += sub.blocks
        return
    for blk in sub.blocks:
        b.block(blk)


@_env(*_LIST_ENVS)
def _env_list(r: LatexReader, env: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    opt = ts.read_optarg()
    body = ts.read_env_body(env)
    kind = {
        "compactitem": "itemize",
        "compactenum": "enumerate",
        "inparaenum": "enumerate",
        "asparaenum": "enumerate",
        "APAitemize": "itemize",
        "APAenumerate": "enumerate",
    }.get(env, env)
    fmt = _parse_enum_label(detokenize(opt)) if (opt and kind == "enumerate") else None
    start = 1
    if opt:
        sm = re.search(r"start\s*=\s*(\d+)", detokenize(opt))
        if sm:
            start = _bounded_int(sm.group(1), 1, 0, MAX_LIST_NUMBER)
    default_fmt = ["decimal", "lowerLetter", "lowerRoman", "upperLetter"][min(r.enum_depth, 3)]
    num_fmt = fmt[1] if fmt else default_fmt
    parts = split_top_level(body, CS, "item")
    # LaTeX wants an \item first, but threeparttable's notes often have none
    r.process(TokenStream(parts[0]), b, st.style)
    items: list[ListItem] = []
    r.list_depth += 1
    if kind == "enumerate":
        r.enum_depth += 1
    saved = r.target
    try:
        for i, part in enumerate(parts[1:]):
            its = TokenStream(part)
            lab = its.read_optarg()
            sub = Builder()
            anchor = Anchor([])
            sub.add(anchor)
            number = _format_item(start + i, num_fmt) if kind == "enumerate" else ""
            r.target = _Target("item", number, anchor.names)
            r.process(its, sub, st.style)
            sub.par()
            blocks = sub.blocks
            if not blocks:
                blocks = [Paragraph([anchor])]
            label = r.inlines(lab, st.style) if lab is not None else None
            items.append(ListItem(blocks, label))
    finally:
        r.list_depth -= 1
        if kind == "enumerate":
            r.enum_depth -= 1
        r.target = saved
    b.block(ListBlock(kind, items, start, fmt))


@_env("thebibliography")
def _env_thebibliography(r: LatexReader, env: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    ts.read_arg()  # widest label
    body = ts.read_env_body(env)
    items: list[BibItem] = []
    for i, part in enumerate(split_top_level(body, CS, "bibitem")[1:], start=1):
        its = TokenStream(part)
        lab = its.read_optarg()
        key = detokenize(its.read_arg()).strip()
        rest: list[Tok] = []
        while True:
            t = its.next()
            if t is None:
                break
            rest.append(t)
        label = to_plain(detokenize(lab)) if lab is not None else str(i)
        items.append(BibItem(key, label, r.inlines(rest)))
    b.block(Bibliography(r._bib_title(), items))


@_env("CSLReferences")
def _env_cslreferences(r: LatexReader, env: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    ts.read_arg()  # hanging indent
    ts.read_arg()  # space between the entries
    for blk in r.blocks(ts.read_env_body(env), "Bibliography"):
        b.block(blk)


@_env(*_FLOAT_ENVS)
def _env_float(r: LatexReader, env: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    base = env.rstrip("*")
    if base in ("wrapfigure", "wraptable"):
        ts.read_optarg()
        ts.read_arg()
        ts.read_optarg()
        ts.read_arg()
    elif base in ("subfigure", "subtable"):
        ts.read_optarg()
        ts.read_arg()
    else:
        ts.read_optarg()
    body = ts.read_env_body(env)
    is_sub = base in ("subfigure", "subtable")
    if is_sub:
        kind = "Subfigure" if base == "subfigure" else "Subtable"
    elif "table" in base:
        kind = "Table"
    elif base.startswith("algorithm"):
        kind = "Algorithm"
    else:
        kind = "Figure"
    ctx = _FloatCtx(kind)
    r.floats.append(ctx)
    sub = Builder(None, "left" if r.apa else "center")
    try:
        r.process(TokenStream(body), sub, st.style)
        sub.par()
    finally:
        r.floats.pop()
    cap = ctx.caption
    if kind == "Algorithm":
        for blk in sub.blocks:
            b.block(blk)
        if cap is not None:
            b.block(Figure([], cap, False))
        return
    if is_sub:
        for blk in sub.blocks:
            b.block(blk)
        if cap is not None:
            inl: list[Inline] = [Text(f"({cap.number}) ")]
            inl += cap.inlines
            # The caption's own list, which a \label after \end{subfigure} still adds to
            p = Paragraph(inl, "Caption", "center", True, cap.bookmarks)
            b.block(p)
        return
    above = cap is not None and ctx.caption_pos == 0
    if kind == "Table":
        # A table that has a caption (from a table float inside this one) keeps it.
        tables = [blk for blk in sub.blocks if isinstance(blk, Table) and blk.caption is None]
        if tables and cap is not None:
            tables[0].caption = cap
            tables[0].caption_above = above
            cap = None
        for blk in sub.blocks:
            b.block(blk)
        if cap is not None:
            b.block(Figure([], cap, above))
        return
    b.block(Figure(sub.blocks, cap, above))


_MAX_COLSPEC = 10_000  # characters: *{n}{...} nests, so n alone does not bound the result


def _parse_colspec(spec: str) -> tuple[list[str], list[bool]]:
    # expand *{n}{spec}
    for _ in range(10):
        m = re.search(r"\*\{(\d+)\}\{([^{}]*)\}", spec)
        if not m:
            break
        repeat = _bounded_int(m.group(1), MAX_COLUMNS, 0, MAX_COLUMNS)
        spec = spec[: m.start()] + (m.group(2) * repeat)[:_MAX_COLSPEC] + spec[m.end() :]
    spec = re.sub(r"[@!<>]\{(?:[^{}]|\{[^{}]*\})*\}", "", spec)
    aligns: list[str] = []
    vlines: list[bool] = [False]
    i = 0
    while i < len(spec):
        c = spec[i]
        if c == "|":
            vlines[-1] = True
        elif c in "lcrSXLCRJ":
            aligns.append(
                {
                    "l": "left",
                    "c": "center",
                    "r": "right",
                    "S": "center",
                    "X": "left",
                    "L": "left",
                    "C": "center",
                    "R": "right",
                    "J": "both",
                }[c]
            )
            vlines.append(False)
        elif c in "pmb":
            aligns.append("left")
            vlines.append(False)
            if i + 1 < len(spec) and spec[i + 1] == "{":
                depth = 0
                j = i + 1
                while j < len(spec):
                    if spec[j] == "{":
                        depth += 1
                    elif spec[j] == "}":
                        depth -= 1
                        if depth == 0:
                            break
                    j += 1
                i = j
        i += 1
    return aligns or ["left"], vlines


_RULES = {
    "hline": 0.5,
    "toprule": 1.0,
    "midrule": 0.5,
    "bottomrule": 1.0,
    "Xhline": 1.0,
    "hhline": 0.5,
    "specialrule": 1.0,
    "hdashline": 0.5,
    "firsthline": 0.5,
    "lasthline": 0.5,
    "thickhline": 1.0,
}


@_env(*_TABULAR_ENVS)
def _env_tabular(r: LatexReader, env: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    if env in ("tabular*", "tabularx", "tabulary", "xtabular"):
        ts.read_arg()
    ts.read_optarg()
    spec = detokenize(ts.read_arg())
    body = ts.read_env_body(env)
    if env.startswith("longtable"):
        body = _one_page(body)
    aligns, vlines = _parse_colspec(spec)
    raw_rows = split_top_level(body, CS, "\\")
    extra: list[list[Tok]] = []
    for rr in raw_rows:
        extra.extend(split_top_level(rr, CS, "tabularnewline"))
    rows: list[TableRow] = []
    pending_rule = 0.0
    pending_partial: list[tuple[int, int, float]] = []
    pending_rows: dict[int, int] = {}
    caption_toks: list[Tok] | None = None
    numbered = True
    for row_toks in extra:
        row_toks = _strip_row_opt(row_toks)
        rule = 0.0
        partial: list[tuple[int, int, float]] = []
        rs = TokenStream(row_toks)
        # leading rules
        while True:
            rs.skip_ws_par()
            t = rs.peek()
            if t is None or t.kind != CS:
                break
            if t.text in _RULES:
                rs.next()
                if t.text == "specialrule":
                    rs.read_arg()
                    rs.read_arg()
                    rs.read_arg()
                elif t.text in ("Xhline", "hhline"):
                    rs.read_arg()
                rule = max(rule, _RULES[t.text])
            elif t.text in ("cline", "cmidrule", "cdashline"):
                rs.next()
                rs.read_optarg()
                if t.text == "cmidrule":
                    nxt = rs.peek()
                    if nxt is not None and nxt.kind == TEXT and nxt.text.startswith("("):
                        while True:
                            x = rs.next()
                            if x is None or ")" in x.text:
                                break
                rng = detokenize(rs.read_arg())
                m = re.match(r"\s*(\d+)\s*-\s*(\d+)", rng)
                if m:
                    first, last = (_bounded_int(g, 1, 1, MAX_COLUMNS) for g in m.groups())
                    partial.append((first, last, 0.5))
            elif t.text in (
                "addlinespace",
                "noalign",
                "rowcolor",
                "morecmidrules",
                "insertTableNotes",
            ):
                rs.next()
                rs.read_optarg()
                if t.text in ("noalign", "rowcolor"):
                    rs.read_arg()
            elif t.text == "caption":
                rs.next()
                numbered = not rs.read_star()
                rs.read_optarg()
                caption_toks = rs.read_arg()
            else:
                break
        remaining: list[Tok] = []
        while True:
            t = rs.next()
            if t is None:
                break
            remaining.append(t)
        if not any(t.kind not in (WS, PAR) for t in remaining):
            # a segment holding only rules: they sit above the next row (or below the table)
            pending_rule = max(pending_rule, rule)
            pending_partial.extend(partial)
            continue
        rule = max(rule, pending_rule)
        partial = partial + pending_partial
        pending_rule = 0.0
        pending_partial = []
        cells: list[TableCell] = []
        col = 0
        for cell_toks in split_top_level(remaining, SPECIAL, "&"):
            span = 1
            align = aligns[col] if col < len(aligns) else "left"
            cs = TokenStream(cell_toks)
            cs.skip_ws_par()
            t0 = cs.peek()
            rowspan = 1
            if t0 is not None and t0.kind == CS and t0.text == "multicolumn":
                cs.next()
                span = _parse_int(cs.read_arg(), 1, 1, MAX_COLUMNS)
                cspec = detokenize(cs.read_arg())
                a2, _ = _parse_colspec(cspec)
                align = a2[0]
                cell_toks = cs.read_arg()
                cs = TokenStream(cell_toks)
                cs.skip_ws_par()
                t0 = cs.peek()
            if t0 is not None and t0.kind == CS and t0.text == "multirow":
                cs.next()
                cs.read_optarg()
                rowspan = _parse_int(cs.read_arg(), 1, 1)
                cs.read_optarg()
                cs.read_arg()
                cs.read_optarg()
                cell_toks = cs.read_arg()
                cs = TokenStream(cell_toks)
            rest: list[Tok] = []
            while True:
                t = cs.next()
                if t is None:
                    break
                rest.append(t)
            blocks = r.blocks(rest, None, None, st.style)
            cell = TableCell(blocks or [Paragraph([])], span, align, rowspan)
            if pending_rows.get(col, 0) > 0 and not blocks:
                cell.vmerge_continue = True
                pending_rows[col] -= 1
            elif rowspan > 1:
                pending_rows[col] = rowspan - 1
            cells.append(cell)
            col += span
        rows.append(TableRow(cells, rule, partial))
    tbl = Table(rows, aligns, vlines, pending_rule)
    if caption_toks is not None:
        tbl.caption = r.make_caption("Table", caption_toks, numbered)
        tbl.caption_above = True
    b.block(tbl)


def _one_page(body: list[Tok]) -> list[Tok]:
    """A longtable as it would print on a single page.

    It defines headers and footers for the first, the following and the last page before
    its rows; the "continued" ones have no place in Word, which breaks the pages itself.
    """
    parts: dict[str, list[Tok]] = {}
    start = depth = 0
    for i, t in enumerate(body):
        depth += {LB: 1, RB: -1}.get(t.kind, 0)
        if depth == 0 and t.kind == CS and t.text in _PAGE_PARTS:
            parts[t.text] = body[start:i]
            start = i + 1
    head = parts.get("endfirsthead", parts.get("endhead", []))
    foot = parts.get("endlastfoot", parts.get("endfoot", []))
    return [*head, *body[start:], *foot]


_PAGE_PARTS = frozenset({"endfirsthead", "endhead", "endfoot", "endlastfoot"})


def _theorem(r: LatexReader, env: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    td = r.theorems[env]
    title = ts.read_optarg()
    body = ts.read_env_body(env)
    number: str | None = None
    if td.counter:
        within = ("__within__" + td.counter) in r.counters
        number = r.fmt_counter(td.counter, within)
    thm = Theorem(td.display, number, None, [], td.style)
    if number:
        r.target = _Target("theorem", number, thm.bookmarks, display=td.display)
    if title is not None:
        thm.title = r.inlines(title)
    style = st.style.but(italic=True) if td.style == "plain" else st.style
    thm.blocks = r.blocks(body, None, None, style)
    b.block(thm)


@_env("proof")
def _env_proof(r: LatexReader, env: str, ts: TokenStream, b: Builder, st: _GS) -> None:
    title = ts.read_optarg()
    body = ts.read_env_body(env)
    thm = Theorem(
        "Proof",
        None,
        r.inlines(title) if title is not None else None,
        r.blocks(body, None, None, st.style),
        "proof",
    )
    b.block(thm)
