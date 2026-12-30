"""Public Python API.

>>> from loyaltex import convert
>>> result = convert("paper.tex")                 # doctest: +SKIP
>>> result.output, len(result.warnings)          # doctest: +SKIP
(PosixPath('paper.docx'), 0)
"""

from __future__ import annotations

import datetime as _dt
import os
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

from .bib.bibtex import Entry, parse_bibtex
from .bib.style import CitationEngine
from .docx.writer import DocxWriter, WriterOptions
from .latex.reader import LatexReader
from .model import BibItem, Bibliography, Document

PathLike = str | os.PathLike[str]


@dataclass(slots=True)
class ConvertOptions:
    """Options for :func:`convert` (all optional)."""

    bib: list[PathLike] = field(default_factory=list)
    cite_style: str | None = None  # numeric | authoryear | alpha (default: from the document)
    font: str | None = None  # default: Cambria, or Times New Roman for an APA manuscript
    math_font: str = "Cambria Math"
    font_size: float | None = None  # default: 11 pt, or 12 pt for an APA manuscript
    paper: str | None = None
    margin_in: float = 1.0
    link_color: str | None = None
    update_fields: bool = False
    embed_sources: bool = True
    tooltips: bool = True
    rasterize: bool = True
    page_numbers: bool = True
    allow_outside_files: bool = False
    timestamp: bool = False
    today: _dt.date | None = None
    tikz: bool = True  # compile TikZ pictures with the local TeX installation
    tikz_engine: str | None = None  # pdflatex (default) | lualatex | xelatex
    tikz_cache: bool = True

    def writer_options(self) -> WriterOptions:
        created = None
        if self.timestamp:
            epoch = os.environ.get("SOURCE_DATE_EPOCH")
            when = (
                _dt.datetime.fromtimestamp(int(epoch), _dt.UTC)
                if epoch
                else _dt.datetime.now(_dt.UTC)
            )
            created = when.strftime("%Y-%m-%dT%H:%M:%SZ")
        return WriterOptions(
            font=self.font,
            math_font=self.math_font,
            font_size=self.font_size,
            paper=self.paper,
            margin_in=self.margin_in,
            link_color=self.link_color,
            update_fields=self.update_fields,
            embed_sources=self.embed_sources,
            tooltips=self.tooltips,
            rasterize=self.rasterize,
            page_numbers=self.page_numbers,
            created=created,
            tikz=self.tikz,
            tikz_engine=self.tikz_engine,
            tikz_cache=self.tikz_cache,
        )


@dataclass(slots=True)
class ConversionResult:
    output: Path | None
    warnings: list[str]
    stats: dict[str, int]
    seconds: float
    data: bytes | None = None

    def __repr__(self) -> str:
        return (
            f"ConversionResult(output={self.output!r}, warnings={len(self.warnings)}, "
            f"seconds={self.seconds:.3f})"
        )


class ConversionError(RuntimeError):
    """Raised when the input cannot be read or is beyond what can be converted."""


@contextmanager
def _nesting_guard() -> Iterator[None]:
    """Report runaway nesting as a :class:`ConversionError`.

    The reader and writer are recursive, so groups, environments, arguments or macro
    expansions nested hundreds deep (or a macro that expands into itself) exhaust
    Python's recursion limit. TeX rejects such input too ("TeX capacity exceeded").
    Equations already degrade on their own: one nested too deeply becomes plain text.
    """
    try:
        yield
    except RecursionError:
        raise ConversionError(
            "the document nests groups, environments or macro expansions too deeply to convert"
        ) from None


def _read_text(path: Path) -> str:
    data = path.read_bytes()
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("latin-1")


def _prepare(
    text: str, base_dir: PathLike, opts: ConvertOptions, bib_text: str | None
) -> tuple[Document, DocxWriter]:
    reader = LatexReader(text, base_dir, allow_outside=opts.allow_outside_files, today=opts.today)
    doc = reader.read()
    warnings = doc.warnings

    def warn(msg: str) -> None:
        if msg not in warnings:
            warnings.append(msg)

    entries: dict[str, Entry] = {}
    for name in doc.bib_files:
        path = reader.resolve_path(name, (".bib",))
        if path is None:
            warn(f"bibliography file '{name}' not found")
            continue
        for k, v in parse_bibtex(_read_text(path)).items():
            entries.setdefault(k, v)
    for extra in opts.bib:
        p = Path(extra)
        if not p.is_file():
            warn(f"bibliography file '{extra}' not found")
            continue
        for k, v in parse_bibtex(_read_text(p)).items():
            entries.setdefault(k, v)
    if bib_text:
        for k, v in parse_bibtex(bib_text).items():
            entries.setdefault(k, v)

    items: list[BibItem] | None = None
    has_bib_block = False
    for blk in doc.blocks:
        if isinstance(blk, Bibliography):
            has_bib_block = True
            if blk.items is not None:
                items = (items or []) + blk.items

    engine: CitationEngine | None = None
    if items is not None and not entries:
        engine = CitationEngine(doc, items=items, style=opts.cite_style, warn=warn)
    elif entries or doc.cite_order:
        engine = CitationEngine(doc, entries=entries, style=opts.cite_style, warn=warn)
        if not has_bib_block and engine.order:
            doc.blocks.append(
                Bibliography(
                    "Bibliography" if doc.meta.documentclass in ("book", "report") else "References"
                )
            )
    writer = DocxWriter(doc, engine, opts.writer_options(), warn=warn)
    return doc, writer


def convert(
    source: PathLike,
    output: PathLike | None = None,
    options: ConvertOptions | None = None,
    **kwargs: object,
) -> ConversionResult:
    """Convert the LaTeX file *source* to a Word document.

    *output* defaults to the source name with a ``.docx`` suffix.  Keyword
    arguments are shortcuts for :class:`ConvertOptions` fields.
    """
    opts = options or ConvertOptions()
    for k, v in kwargs.items():
        if not hasattr(opts, k):
            raise TypeError(f"unknown option {k!r}")
        setattr(opts, k, v)
    t0 = time.perf_counter()
    src = Path(source)
    if not src.is_file():
        raise ConversionError(f"input file not found: {src}")
    out = Path(output) if output is not None else src.with_suffix(".docx")
    if out.resolve() == src.resolve():
        raise ConversionError("output would overwrite the input file")
    with _nesting_guard():
        doc, writer = _prepare(_read_text(src), src.parent, opts, None)
        writer.write(out)
    return ConversionResult(out, doc.warnings, writer.stats, time.perf_counter() - t0)


def convert_string(
    latex: str,
    *,
    base_dir: PathLike = ".",
    bib_text: str | None = None,
    options: ConvertOptions | None = None,
) -> ConversionResult:
    """Convert LaTeX source held in memory; the .docx bytes are in ``result.data``."""
    t0 = time.perf_counter()
    with _nesting_guard():
        doc, writer = _prepare(latex, base_dir, options or ConvertOptions(), bib_text)
        data = writer.to_bytes()
    return ConversionResult(None, doc.warnings, writer.stats, time.perf_counter() - t0, data)
