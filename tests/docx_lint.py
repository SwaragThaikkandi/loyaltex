"""A strict structural check of .docx packages, shared by the tests and the fuzzers.

Standard library only, so the fuzz targets in fuzz/ can use it without pytest.
"""

from __future__ import annotations

import io
import posixpath
import re
import xml.etree.ElementTree as ET
import zipfile
from collections import Counter

R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"  # DevSkim: ignore DS137138
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"  # DevSkim: ignore DS137138


def lint_docx(data: bytes) -> None:
    """Assert that a .docx package is internally consistent."""
    z = zipfile.ZipFile(io.BytesIO(data))
    names = set(z.namelist())
    assert "[Content_Types].xml" in names
    ct = ET.fromstring(z.read("[Content_Types].xml"))
    defaults = {e.get("Extension") for e in ct if e.tag.endswith("Default")}
    overrides = {e.get("PartName") for e in ct if e.tag.endswith("Override")}
    parsed: dict[str, ET.Element] = {}
    for n in names:
        ext = n.rsplit(".", 1)[-1]
        assert ("/" + n) in overrides or ext in defaults, f"no content type for {n}"
        if n.endswith((".xml", ".rels")):
            parsed[n] = ET.fromstring(z.read(n))  # well-formed
    for o in overrides:
        assert o.lstrip("/") in names, f"override for missing part {o}"
    for n in names:
        if not n.endswith(".rels"):
            continue
        base = posixpath.dirname(posixpath.dirname(n))
        for rel in parsed[n]:
            if rel.get("TargetMode") == "External":
                assert re.match(r"^(https?|mailto|ftp):", rel.get("Target", "")), rel.get("Target")
                continue
            target = posixpath.normpath(posixpath.join(base, rel.get("Target", "")))
            assert target in names, f"{n}: dangling relationship to {target}"
    # bookmarks & anchors
    bm_names: set[str] = set()
    texts = [n for n in ("word/document.xml", "word/footnotes.xml") if n in names]
    for part in texts:
        root = parsed[part]
        starts = {b.get(W + "id"): b.get(W + "name") for b in root.iter(W + "bookmarkStart")}
        ends = {b.get(W + "id") for b in root.iter(W + "bookmarkEnd")}
        assert set(starts) == ends, f"unbalanced bookmarks in {part}"
        for nm in starts.values():
            assert nm and len(nm) <= 40 and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", nm), nm
        # Word keeps only the first of two bookmarks with one name, breaking links to it.
        used = Counter(starts.values())
        dupes = sorted(nm for nm, n in used.items() if n > 1 or nm in bm_names)
        assert not dupes, f"duplicate bookmark names {dupes}"
        bm_names |= set(starts.values())
    for part in texts:
        root = parsed[part]
        for h in root.iter(W + "hyperlink"):
            anchor = h.get(W + "anchor")
            if anchor is not None:
                assert anchor in bm_names, f"hyperlink to missing bookmark {anchor}"
        # A REF or PAGEREF field to a missing bookmark shows Word's "Error! Reference
        # source not found." instead of the number or page.
        for instr in root.iter(W + "instrText"):
            m = re.match(r"\s*(?:REF|PAGEREF)\s+(\S+)", instr.text or "")
            if m:
                assert m[1] in bm_names, f"{instr.text.strip()}: field to missing bookmark"
    if "word/footnotes.xml" in names:
        fn_ids = {f.get(W + "id") for f in parsed["word/footnotes.xml"]}
        for ref in parsed["word/document.xml"].iter(W + "footnoteReference"):
            assert ref.get(W + "id") in fn_ids
    # every table cell must end with a paragraph
    root = parsed["word/document.xml"]
    for tc in root.iter(W + "tc"):
        assert list(tc)[-1].tag == W + "p", "table cell without trailing paragraph"
    body = root.find(W + "body")
    assert body is not None and list(body)[-1].tag == W + "sectPr"
    assert list(body)[-2].tag == W + "p", "document must not end with a table"
    # a header or footer that nothing refers to, or the reverse, is a half-written page setup
    kinds = {"header": W + "headerReference", "footer": W + "footerReference"}
    rels = {r.get("Id"): r.get("Target") for r in parsed["word/_rels/document.xml.rels"]}
    for kind, tag in kinds.items():
        shown = {f"word/{rels.get(r.get(R + 'id'))}" for r in body.iter(tag)}
        assert shown == {n for n in names if n.startswith(f"word/{kind}")}, f"unused {kind}"
    # every paragraph style that is used is defined
    defined = {s.get(W + "styleId") for s in parsed["word/styles.xml"].iter(W + "style")}
    for part in texts:
        for st in parsed[part].iter(W + "pStyle"):
            assert st.get(W + "val") in defined, f"undefined style {st.get(W + 'val')}"
