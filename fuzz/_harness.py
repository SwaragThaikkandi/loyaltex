"""Set-up shared by the Atheris fuzz targets in this folder."""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# loyaltex from this checkout, and tests/docx_lint.py for the .docx invariants.
sys.path[:0] = [str(ROOT / "src"), str(ROOT)]

from tests.docx_lint import lint_docx  # noqa: E402

# \input, \includegraphics and \bibliography resolve against this empty folder (and
# outside files are refused by default), so no input can make the converter read the
# runner's files.
EMPTY_DIR = tempfile.mkdtemp(prefix="loyaltex-fuzz-")

M_NS = "http://schemas.openxmlformats.org/officeDocument/2006/math"  # DevSkim: ignore DS137138
W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"  # DevSkim: ignore DS137138


def decode(data: bytes) -> str:
    """Decode bytes the way loyaltex reads a .tex or .bib file."""
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("latin-1")


__all__ = ["EMPTY_DIR", "M_NS", "W_NS", "decode", "lint_docx"]
