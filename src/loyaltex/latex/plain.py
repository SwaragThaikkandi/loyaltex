"""Convert small LaTeX fragments (BibTeX fields, ``\\text{}`` arguments) to plain Unicode."""

from __future__ import annotations

import re

from ..math.symbols import FUNCTIONS, FUNCTIONS_LIMITS, NARY, SYMBOLS, function_text
from .textsym import ACCENTS, TEXT_SYMBOLS, accent, ligatures
from .tokens import BRACKET, CS, LB, MATH, PAR, RB, SPECIAL, TEXT, WS, TokenStream, tokenize

# Commands whose first argument should simply be dropped.
_DROP_ARG = frozenset(
    "label ref eqref cite citep citet nocite pageref footnote thanks index "
    "hspace vspace color".split()
)
# Commands rendered as their (last) argument.
_KEEP_LAST = frozenset("href textcolor".split())

_SPACES = re.compile(r"[ \t\n]+")

# TeX's own limit on nested groups. Reading a group copies it, so without a limit a long
# text in very many braces takes time proportional to length times depth.
MAX_GROUP_DEPTH = 255


def to_plain(src: str) -> str:
    """Return a readable Unicode rendering of a LaTeX fragment."""
    if not src:
        return ""
    if "\\" not in src and "{" not in src and "$" not in src and "~" not in src:
        return _SPACES.sub(" ", ligatures(src)).strip()
    out: list[str] = []
    _walk(TokenStream(tokenize(src)), out, False)
    return _SPACES.sub(" ", "".join(out)).strip()


def _walk(ts: TokenStream, out: list[str], in_math: bool, depth: int = 0) -> None:
    while True:
        t = ts.next()
        if t is None:
            return
        k = t.kind
        if k == TEXT:
            out.append(t.text if in_math else ligatures(t.text))
        elif k in (WS, PAR):
            out.append(" ")
        elif k == LB:
            if depth < MAX_GROUP_DEPTH:  # deeper braces are ignored, not their text
                _walk(TokenStream(ts.read_group_body()), out, in_math, depth + 1)
        elif k == RB:
            continue
        elif k == MATH:
            in_math = not in_math
        elif k == SPECIAL:
            if t.text == "~":
                out.append(" ")
            elif t.text in "&#":
                out.append(t.text)
            # ^ and _ are dropped (super/subscript markers)
        elif k == BRACKET:
            out.append(t.text)
        elif k == CS:
            _command(t.text, ts, out, in_math, depth + 1)


def _command(name: str, ts: TokenStream, out: list[str], in_math: bool, depth: int) -> None:
    if name in ACCENTS and not in_math:
        inner: list[str] = []
        _walk(TokenStream(ts.read_arg()), inner, False, depth)
        out.append(accent(name, "".join(inner)))
        return
    if in_math:
        if name in SYMBOLS:
            out.append(SYMBOLS[name][0])
            return
        if name in NARY:
            out.append(NARY[name][0])
            return
        if name in FUNCTIONS or name in FUNCTIONS_LIMITS:
            out.append(function_text(name) + " ")
            return
    if name in TEXT_SYMBOLS:
        out.append(TEXT_SYMBOLS[name])
        return
    if name in _DROP_ARG:
        ts.read_optarg()
        ts.read_arg()
        return
    if name in _KEEP_LAST:
        ts.read_arg()
        _walk(TokenStream(ts.read_arg()), out, in_math, depth)
        return
    if name == "\\":
        out.append(" ")
        return
    nxt = ts.peek()
    if nxt is not None and nxt.kind == LB:
        _walk(TokenStream(ts.read_arg()), out, in_math, depth)
