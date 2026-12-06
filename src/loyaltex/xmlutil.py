"""Tiny, fast XML helpers.

The DOCX writer builds XML by string concatenation (much faster than building
an element tree), so every piece of user text must pass through :func:`esc`
or :func:`attr`.
"""

from __future__ import annotations

import re

# Characters that are not allowed in XML 1.0 documents at all.
_INVALID_XML = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]")

_TEXT_TABLE = str.maketrans({"&": "&amp;", "<": "&lt;", ">": "&gt;"})
_ATTR_TABLE = str.maketrans(
    {"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "\n": "&#10;", "\t": "&#9;"}
)


def esc(text: str) -> str:
    """Escape *text* for use as XML character data."""
    if _INVALID_XML.search(text):
        text = _INVALID_XML.sub("", text)
    return text.translate(_TEXT_TABLE)


def attr(text: str) -> str:
    """Escape *text* for use inside a double-quoted XML attribute."""
    if _INVALID_XML.search(text):
        text = _INVALID_XML.sub("", text)
    return text.translate(_ATTR_TABLE)


def t_elem(text: str, tag: str = "w:t") -> str:
    """Return a ``<w:t>``-like element, preserving significant whitespace."""
    body = esc(text)
    if text[:1].isspace() or text[-1:].isspace() or "  " in text:
        return f'<{tag} xml:space="preserve">{body}</{tag}>'
    return f"<{tag}>{body}</{tag}>"
