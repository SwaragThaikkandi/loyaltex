"""Shared fixtures and a strict DOCX package linter used across the suite."""

from __future__ import annotations

import io
import re
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass
from pathlib import Path

import pytest

from loyaltex import ConvertOptions, convert_string

from .docx_lint import lint_docx

M_NS = "http://schemas.openxmlformats.org/officeDocument/2006/math"  # DevSkim: ignore DS137138
W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"  # DevSkim: ignore DS137138
EXAMPLES = Path(__file__).resolve().parent.parent / "examples"


@dataclass
class Docx:
    data: bytes
    warnings: list[str]
    stats: dict[str, int]

    @property
    def zip(self) -> zipfile.ZipFile:
        return zipfile.ZipFile(io.BytesIO(self.data))

    def part(self, name: str) -> str:
        return self.zip.read(name).decode("utf-8")

    @property
    def document(self) -> str:
        return self.part("word/document.xml")

    def text(self) -> str:
        """Visible text of the main document (w:t and m:t)."""
        return "".join(re.findall(r"<(?:w|m):t(?: [^>]*)?>([^<]*)</(?:w|m):t>", self.document))


@pytest.fixture(autouse=True)
def _isolated_cache(tmp_path_factory, monkeypatch):
    """Never let tests read or write the user's real NVD / TikZ cache."""
    monkeypatch.setenv("LOYALTEX_CACHE_DIR", str(tmp_path_factory.mktemp("cache")))


@pytest.fixture
def make_docx():
    def _make(latex: str, bib: str | None = None, base_dir: str | Path = ".", **opts) -> Docx:
        options = ConvertOptions(**opts)
        res = convert_string(latex, base_dir=base_dir, bib_text=bib, options=options)
        assert res.data is not None
        lint_docx(res.data)
        return Docx(res.data, res.warnings, res.stats)

    return _make


def omml_root(xml: str) -> ET.Element:
    """Parse an OMML fragment (wrapped with the needed namespaces)."""
    return ET.fromstring(f'<root xmlns:m="{M_NS}" xmlns:w="{W_NS}">{xml}</root>')
