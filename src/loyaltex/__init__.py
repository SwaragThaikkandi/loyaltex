"""loyaltex - stay loyal to LaTeX, deliver in Word.

Convert LaTeX manuscripts into Microsoft Word documents with

* native, editable Word equations (OMML) - not pictures of equations,
* citations that are real hyperlinks to the reference list (with a tooltip
  showing the full reference) and a bibliography that Word's own
  *Source Manager* understands,
* cross-references, captions and headings backed by Word fields so that
  Word keeps numbering them after you hand the file over.

Everything runs locally using only the Python standard library.  No network
access is ever made during conversion.

Quick start::

    >>> import loyaltex
    >>> loyaltex.convert("paper.tex")              # doctest: +SKIP
    ConversionResult(output=PosixPath('paper.docx'), ...)
"""

from __future__ import annotations

from ._version import __version__
from .api import ConversionResult, ConvertOptions, convert, convert_string

__all__ = [
    "ConversionResult",
    "ConvertOptions",
    "__version__",
    "convert",
    "convert_string",
]
