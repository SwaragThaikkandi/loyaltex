"""Shared fixtures and a strict DOCX package linter used across the suite."""

from __future__ import annotations

import io
import posixpath
import re
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass
from pathlib import Path

import pytest

from loyaltex import ConvertOptions, convert_string

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"  # DevSkim: ignore DS137138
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


def lint_docx(data: bytes) -> None:
    """Assert that a .docx package is internally consistent."""
    z = zipfile.ZipFile(io.BytesIO(data))
    names = set(z.namelist())
    assert "[Content_Types].xml" in names
    ct = ET.fromstring(z.read("[Content_Types].xml"))
    defaults = {e.get("Extension") for e in ct if e.tag.endswith("Default")}
    overrides = {e.get("PartName") for e in ct if e.tag.endswith("Override")}
    for n in names:
        ext = n.rsplit(".", 1)[-1]
        assert ("/" + n) in overrides or ext in defaults, f"no content type for {n}"
        if n.endswith((".xml", ".rels")):
            ET.fromstring(z.read(n))  # well-formed
    for o in overrides:
        assert o.lstrip("/") in names, f"override for missing part {o}"
    for n in names:
        if not n.endswith(".rels"):
            continue
        base = posixpath.dirname(posixpath.dirname(n))
        for rel in ET.fromstring(z.read(n)):
            if rel.get("TargetMode") == "External":
                assert re.match(r"^(https?|mailto|ftp):", rel.get("Target", "")), rel.get("Target")
                continue
            target = posixpath.normpath(posixpath.join(base, rel.get("Target", "")))
            assert target in names, f"{n}: dangling relationship to {target}"
    # bookmarks & anchors
    bm_names: set[str] = set()
    for part in ("word/document.xml", "word/footnotes.xml"):
        if part not in names:
            continue
        root = ET.fromstring(z.read(part))
        starts = {b.get(W + "id"): b.get(W + "name") for b in root.iter(W + "bookmarkStart")}
        ends = {b.get(W + "id") for b in root.iter(W + "bookmarkEnd")}
        assert set(starts) == ends, f"unbalanced bookmarks in {part}"
        for nm in starts.values():
            assert nm and len(nm) <= 40 and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", nm), nm
        bm_names |= set(starts.values())
    for part in ("word/document.xml", "word/footnotes.xml"):
        if part not in names:
            continue
        root = ET.fromstring(z.read(part))
        for h in root.iter(W + "hyperlink"):
            anchor = h.get(W + "anchor")
            if anchor is not None:
                assert anchor in bm_names, f"hyperlink to missing bookmark {anchor}"
    if "word/footnotes.xml" in names:
        fn_ids = {f.get(W + "id") for f in ET.fromstring(z.read("word/footnotes.xml"))}
        for ref in ET.fromstring(z.read("word/document.xml")).iter(W + "footnoteReference"):
            assert ref.get(W + "id") in fn_ids
    # every table cell must end with a paragraph
    root = ET.fromstring(z.read("word/document.xml"))
    for tc in root.iter(W + "tc"):
        assert list(tc)[-1].tag == W + "p", "table cell without trailing paragraph"
    body = root.find(W + "body")
    assert body is not None and list(body)[-1].tag == W + "sectPr"
    assert list(body)[-2].tag == W + "p", "document must not end with a table"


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
