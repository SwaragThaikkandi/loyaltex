"""LaTeX math -> OMML (Office Math Markup Language).

OMML is the XML vocabulary Word uses for its built-in equation editor, so the
equations we emit are *real* Word equations: they can be edited, re-styled
and re-flowed by Word, and they print exactly like equations typed in Word.

The converter is a small recursive-descent parser that builds a light tree of
nodes and then serialises it.  Two post-passes give the output the structure
Word expects:

* function names (``\\sin``, ``\\lim``...) become ``m:func`` with their argument,
* n-ary operators (``\\sum``, ``\\int``...) become ``m:nary`` whose body extends
  to the next top-level relation, ``+``/``-`` or punctuation - the same rule
  Word applies when you type an equation.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence

from ..latex.plain import to_plain
from ..xmlutil import attr, t_elem
from .symbols import (
    ACCENTS,
    BIN,
    CHAR_CLASS,
    CLOSE,
    DELIMS,
    FUNCTIONS,
    FUNCTIONS_LIMITS,
    NARY,
    NEGATIONS,
    OPEN,
    ORD,
    PUNCT,
    REL,
    SPACES,
    SYMBOLS,
    function_text,
    map_alphabet,
)

_TOK = re.compile(r"\\(?:[A-Za-z]+|.)|\s+|.", re.S)
_ALPHABETS = frozenset({"bb", "cal", "frak", "sf", "tt"})
_STY = {"rm": "p", "bf": "b", "it": "i", "bi": "bi"}
_NARY_STOP_BIN = frozenset({"+", "−", "±", "∓"})

# ---------------------------------------------------------------------------
# Node classes
# ---------------------------------------------------------------------------


class Node:
    """Base class.  ``cls`` is the TeX math class (ord, bin, rel...)."""

    __slots__ = ()
    cls = ORD

    def xml(self, ctx: _Ctx) -> str:  # pragma: no cover - abstract
        raise NotImplementedError


class Run(Node):
    __slots__ = ("bold", "cls", "italic", "nor", "sty", "text")

    def __init__(
        self,
        text: str,
        cls: str = ORD,
        sty: str | None = None,
        nor: bool = False,
        bold: bool = False,
        italic: bool = False,
    ) -> None:
        self.text = text
        self.cls = cls
        self.sty = sty
        self.nor = nor
        self.bold = bold
        self.italic = italic

    def key(self) -> tuple[str | None, bool, bool, bool]:
        return (self.sty, self.nor, self.bold, self.italic)

    def xml(self, ctx: _Ctx) -> str:
        return ctx.run(self.text, self.sty, self.nor, self.bold, self.italic)


class Group(Node):
    __slots__ = ("items",)

    def __init__(self, items: list[Node]) -> None:
        self.items = items

    def xml(self, ctx: _Ctx) -> str:
        return ctx.seq(self.items)


class Frac(Node):
    __slots__ = ("den", "kind", "num")

    def __init__(self, num: list[Node], den: list[Node], kind: str = "bar") -> None:
        self.num, self.den, self.kind = num, den, kind

    def xml(self, ctx: _Ctx) -> str:
        pr = "" if self.kind == "bar" else f'<m:fPr><m:type m:val="{self.kind}"/></m:fPr>'
        return (
            f"<m:f>{pr}<m:num>{ctx.seq(self.num)}</m:num><m:den>{ctx.seq(self.den)}</m:den></m:f>"
        )


class Rad(Node):
    __slots__ = ("body", "deg")

    def __init__(self, deg: list[Node] | None, body: list[Node]) -> None:
        self.deg, self.body = deg, body

    def xml(self, ctx: _Ctx) -> str:
        if not self.deg:
            return (
                '<m:rad><m:radPr><m:degHide m:val="1"/></m:radPr><m:deg/>'
                f"<m:e>{ctx.seq(self.body)}</m:e></m:rad>"
            )
        return f"<m:rad><m:deg>{ctx.seq(self.deg)}</m:deg><m:e>{ctx.seq(self.body)}</m:e></m:rad>"


class Scr(Node):
    """Sub/superscript attached to a base."""

    __slots__ = ("base", "prime", "sub", "sup")

    def __init__(
        self,
        base: Node | None,
        sub: list[Node] | None,
        sup: list[Node] | None,
        prime: bool = False,
    ) -> None:
        self.base, self.sub, self.sup, self.prime = base, sub, sup, prime

    @property
    def cls(self) -> str:  # type: ignore[override]
        return self.base.cls if self.base is not None else ORD

    def xml(self, ctx: _Ctx) -> str:
        e = ctx.seq([self.base]) if self.base is not None else ""
        if self.sub is not None and self.sup is not None:
            return (
                f"<m:sSubSup><m:e>{e}</m:e><m:sub>{ctx.seq(self.sub)}</m:sub>"
                f"<m:sup>{ctx.seq(self.sup)}</m:sup></m:sSubSup>"
            )
        if self.sub is not None:
            return f"<m:sSub><m:e>{e}</m:e><m:sub>{ctx.seq(self.sub)}</m:sub></m:sSub>"
        return f"<m:sSup><m:e>{e}</m:e><m:sup>{ctx.seq(self.sup or [])}</m:sup></m:sSup>"


class NaryOp(Node):
    """An n-ary operator before its body has been attached (see ``_fold``)."""

    __slots__ = ("char", "limits", "sub", "sup")

    def __init__(self, char: str) -> None:
        self.char = char
        self.limits: bool | None = None
        self.sub: list[Node] | None = None
        self.sup: list[Node] | None = None

    def xml(self, ctx: _Ctx) -> str:
        return Nary(self, []).xml(ctx)


class Nary(Node):
    __slots__ = ("body", "op")

    def __init__(self, op: NaryOp, body: list[Node]) -> None:
        self.op, self.body = op, body

    def xml(self, ctx: _Ctx) -> str:
        op = self.op
        pr = [f'<m:chr m:val="{attr(op.char)}"/>']
        if op.limits is True:
            pr.append('<m:limLoc m:val="undOvr"/>')
        elif op.limits is False:
            pr.append('<m:limLoc m:val="subSup"/>')
        if not op.sub:
            pr.append('<m:subHide m:val="1"/>')
        if not op.sup:
            pr.append('<m:supHide m:val="1"/>')
        return (
            f"<m:nary><m:naryPr>{''.join(pr)}</m:naryPr>"
            f"<m:sub>{ctx.seq(op.sub or [])}</m:sub><m:sup>{ctx.seq(op.sup or [])}</m:sup>"
            f"<m:e>{ctx.seq(self.body)}</m:e></m:nary>"
        )


class FuncOp(Node):
    """A function name (``\\sin``, ``\\lim``, ``\\operatorname{...}``)."""

    __slots__ = ("limits", "name", "sub", "sup")

    def __init__(self, name: list[Node], limits: bool) -> None:
        self.name = name
        self.limits = limits
        self.sub: list[Node] | None = None
        self.sup: list[Node] | None = None

    def name_xml(self, ctx: _Ctx) -> str:
        base = ctx.seq(self.name)
        if self.sub is None and self.sup is None:
            return base
        if self.limits:
            out = base
            if self.sub is not None:
                out = f"<m:limLow><m:e>{out}</m:e><m:lim>{ctx.seq(self.sub)}</m:lim></m:limLow>"
            if self.sup is not None:
                out = f"<m:limUpp><m:e>{out}</m:e><m:lim>{ctx.seq(self.sup)}</m:lim></m:limUpp>"
            return out
        return Scr(Group(self.name), self.sub, self.sup).xml(ctx)

    def xml(self, ctx: _Ctx) -> str:
        return self.name_xml(ctx)


class Func(Node):
    __slots__ = ("arg", "op")

    def __init__(self, op: FuncOp, arg: list[Node]) -> None:
        self.op, self.arg = op, arg

    def xml(self, ctx: _Ctx) -> str:
        return (
            f"<m:func><m:fName>{self.op.name_xml(ctx)}</m:fName>"
            f"<m:e>{ctx.seq(self.arg)}</m:e></m:func>"
        )


class Delim(Node):
    __slots__ = ("beg", "end", "parts", "sep")

    def __init__(self, beg: str, end: str, parts: list[list[Node]], sep: str | None = None) -> None:
        self.beg, self.end, self.parts, self.sep = beg, end, parts, sep

    def xml(self, ctx: _Ctx) -> str:
        pr = f'<m:begChr m:val="{attr(self.beg)}"/>'
        if self.sep is not None and len(self.parts) > 1:
            pr += f'<m:sepChr m:val="{attr(self.sep)}"/>'
        pr += f'<m:endChr m:val="{attr(self.end)}"/>'
        es = "".join(f"<m:e>{ctx.seq(p)}</m:e>" for p in self.parts)
        return f"<m:d><m:dPr>{pr}</m:dPr>{es}</m:d>"


class Acc(Node):
    __slots__ = ("body", "char")

    def __init__(self, char: str, body: list[Node]) -> None:
        self.char, self.body = char, body

    def xml(self, ctx: _Ctx) -> str:
        return (
            f'<m:acc><m:accPr><m:chr m:val="{attr(self.char)}"/></m:accPr>'
            f"<m:e>{ctx.seq(self.body)}</m:e></m:acc>"
        )


class Bar(Node):
    __slots__ = ("body", "pos")

    def __init__(self, pos: str, body: list[Node]) -> None:
        self.pos, self.body = pos, body

    def xml(self, ctx: _Ctx) -> str:
        return (
            f'<m:bar><m:barPr><m:pos m:val="{self.pos}"/></m:barPr>'
            f"<m:e>{ctx.seq(self.body)}</m:e></m:bar>"
        )


class GroupChr(Node):
    __slots__ = ("body", "char", "pos")

    def __init__(self, char: str, pos: str, body: list[Node]) -> None:
        self.char, self.pos, self.body = char, pos, body

    def xml(self, ctx: _Ctx) -> str:
        vj = "bot" if self.pos == "top" else "top"
        return (
            f'<m:groupChr><m:groupChrPr><m:chr m:val="{attr(self.char)}"/>'
            f'<m:pos m:val="{self.pos}"/><m:vertJc m:val="{vj}"/></m:groupChrPr>'
            f"<m:e>{ctx.seq(self.body)}</m:e></m:groupChr>"
        )


class Lim(Node):
    """``m:limLow`` / ``m:limUpp``."""

    __slots__ = ("body", "lim", "upper")

    def __init__(self, upper: bool, body: list[Node], lim: list[Node]) -> None:
        self.upper, self.body, self.lim = upper, body, lim

    def xml(self, ctx: _Ctx) -> str:
        tag = "m:limUpp" if self.upper else "m:limLow"
        return f"<{tag}><m:e>{ctx.seq(self.body)}</m:e><m:lim>{ctx.seq(self.lim)}</m:lim></{tag}>"


class Matrix(Node):
    __slots__ = ("justs", "rows")

    def __init__(self, rows: list[list[list[Node]]], justs: Sequence[str] = ()) -> None:
        self.rows, self.justs = rows, list(justs)

    def xml(self, ctx: _Ctx) -> str:
        ncols = max((len(r) for r in self.rows), default=1) or 1
        justs = (self.justs + ["center"] * ncols)[:ncols]
        mcs: list[str] = []
        i = 0
        while i < ncols:
            j = i
            while j < ncols and justs[j] == justs[i]:
                j += 1
            mcs.append(
                f'<m:mc><m:mcPr><m:count m:val="{j - i}"/>'
                f'<m:mcJc m:val="{justs[i]}"/></m:mcPr></m:mc>'
            )
            i = j
        rows = []
        for r in self.rows:
            cells = [*r, *([[]] * (ncols - len(r)))]
            rows.append("<m:mr>" + "".join(f"<m:e>{ctx.seq(c)}</m:e>" for c in cells) + "</m:mr>")
        return (
            '<m:m><m:mPr><m:baseJc m:val="center"/><m:plcHide m:val="1"/>'
            f"<m:mcs>{''.join(mcs)}</m:mcs></m:mPr>{''.join(rows)}</m:m>"
        )


class EqArr(Node):
    __slots__ = ("rows",)

    def __init__(self, rows: list[list[Node]]) -> None:
        self.rows = rows

    def xml(self, ctx: _Ctx) -> str:
        return "<m:eqArr>" + "".join(f"<m:e>{ctx.seq(r)}</m:e>" for r in self.rows) + "</m:eqArr>"


class BorderBox(Node):
    __slots__ = ("body", "strike")

    def __init__(self, body: list[Node], strike: str | None = None) -> None:
        self.body, self.strike = body, strike

    def xml(self, ctx: _Ctx) -> str:
        pr = ""
        if self.strike:
            pr = (
                '<m:borderBoxPr><m:hideTop m:val="1"/><m:hideBot m:val="1"/>'
                '<m:hideLeft m:val="1"/><m:hideRight m:val="1"/>'
                f"{self.strike}</m:borderBoxPr>"
            )
        return f"<m:borderBox>{pr}<m:e>{ctx.seq(self.body)}</m:e></m:borderBox>"


class Phant(Node):
    __slots__ = ("body", "props")

    def __init__(self, body: list[Node], props: str) -> None:
        self.body, self.props = body, props

    def xml(self, ctx: _Ctx) -> str:
        return (
            f'<m:phant><m:phantPr><m:show m:val="0"/>{self.props}</m:phantPr>'
            f"<m:e>{ctx.seq(self.body)}</m:e></m:phant>"
        )


# ---------------------------------------------------------------------------
# Serialisation context
# ---------------------------------------------------------------------------


class _Ctx:
    __slots__ = ("font_rpr",)

    def __init__(self, font: str | None) -> None:
        if font:
            f = attr(font)
            self.font_rpr = f'<w:rPr><w:rFonts w:ascii="{f}" w:hAnsi="{f}"/></w:rPr>'
        else:
            self.font_rpr = ""

    def run(self, text: str, sty: str | None, nor: bool, bold: bool, italic: bool) -> str:
        if nor:
            rpr = "<m:rPr><m:nor/></m:rPr>"
            wpr = ""
            if bold or italic:
                wpr = (
                    "<w:rPr>"
                    + ("<w:b/>" if bold else "")
                    + ("<w:i/>" if italic else "")
                    + "</w:rPr>"
                )
        else:
            rpr = f'<m:rPr><m:sty m:val="{sty}"/></m:rPr>' if sty else ""
            wpr = self.font_rpr
        return f"<m:r>{rpr}{wpr}{t_elem(text, 'm:t')}</m:r>"

    def seq(self, items: Sequence[Node | None]) -> str:
        if any(type(it) is Group for it in items):
            items = _flatten(items)
        out: list[str] = []
        buf: list[str] = []
        proto: Run | None = None
        for it in items:
            if it is None:
                continue
            if type(it) is Run:
                if proto is not None and it.key() == proto.key():
                    buf.append(it.text)
                    continue
                if proto is not None:
                    out.append(
                        self.run("".join(buf), proto.sty, proto.nor, proto.bold, proto.italic)
                    )
                proto = it
                buf = [it.text]
                continue
            if proto is not None:
                out.append(self.run("".join(buf), proto.sty, proto.nor, proto.bold, proto.italic))
                proto = None
            out.append(it.xml(self))
        if proto is not None:
            out.append(self.run("".join(buf), proto.sty, proto.nor, proto.bold, proto.italic))
        return "".join(out)


def _flatten(items: Sequence[Node | None]) -> list[Node | None]:
    """Inline plain groups so adjacent runs can merge into one ``m:r``."""
    out: list[Node | None] = []
    for it in items:
        if type(it) is Group:
            out.extend(_flatten(it.items))
        else:
            out.append(it)
    return out


# ---------------------------------------------------------------------------
# Parser
# ---------------------------------------------------------------------------

_RBRACE = frozenset({"}"})
_LEFT_STOPS = frozenset({"\\right", "\\middle"})
_CELL_STOPS = frozenset({"&", "\\\\", "\\cr", "\\end"})
_ROW_STOPS = frozenset({"\\\\", "\\cr", "\\end"})

_MATRIX_DELIMS = {
    "matrix": ("", ""),
    "pmatrix": ("(", ")"),
    "bmatrix": ("[", "]"),
    "Bmatrix": ("{", "}"),
    "vmatrix": ("|", "|"),
    "Vmatrix": ("‖", "‖"),
    "smallmatrix": ("", ""),
    "psmallmatrix": ("(", ")"),
    "bsmallmatrix": ("[", "]"),
    "vsmallmatrix": ("|", "|"),
    "Vsmallmatrix": ("‖", "‖"),
}
_ALIGN_ENVS = frozenset(
    "aligned alignedat split align align* alignat alignat* eqnarray eqnarray* "
    "flalign flalign* xalignat xxalignat".split()
)
_GATHER_ENVS = frozenset("gathered gather gather* multline multline* multlined".split())

_STYLE_ARG = {
    "mathrm": "rm",
    "mathup": "rm",
    "mathnormal": None,
    "mathit": "it",
    "mathbf": "bf",
    "boldsymbol": "bi",
    "bm": "bi",
    "pmb": "bi",
    "mathbb": "bb",
    "Bbb": "bb",
    "mathbbm": "bb",
    "mathds": "bb",
    "mathcal": "cal",
    "mathscr": "cal",
    "mathfrak": "frak",
    "mathsf": "sf",
    "mathtt": "tt",
    "mathbfit": "bi",
}
_STYLE_DECL = {
    "rm": "rm",
    "bf": "bf",
    "it": "it",
    "cal": "cal",
    "sf": "sf",
    "tt": "tt",
    "mit": None,
    "boldmath": "bf",
    "unboldmath": None,
}
_TEXT_CMDS = {
    "text": (False, False),
    "textrm": (False, False),
    "textnormal": (False, False),
    "textup": (False, False),
    "textmd": (False, False),
    "mbox": (False, False),
    "hbox": (False, False),
    "textsf": (False, False),
    "texttt": (False, False),
    "textbf": (True, False),
    "textit": (False, True),
    "emph": (False, True),
    "textsl": (False, True),
    "intertext": (False, False),
    "shortintertext": (False, False),
    "fbox": (False, False),
    "unit": (False, False),
    "si": (False, False),
}
_IGNORE = frozenset(
    "displaystyle textstyle scriptstyle scriptscriptstyle mathstrut strut relax "
    "protect nonumber notag allowbreak displaybreak hline hdashline noindent "
    "centering nolimits limits left. right. normalfont mathpunct mathord mathrel mathbin "
    "mathopen mathclose mathinner big Big bigg Bigg leavevmode vfill "
    "newline linebreak qedhere".split()
)
_BIG = frozenset(
    "big Big bigg Bigg bigl Bigl biggl Biggl bigr Bigr biggr Biggr bigm Bigm biggm Biggm".split()
)


class _Parser:
    __slots__ = ("conv", "i", "n", "toks")

    def __init__(self, conv: MathConverter, src: str) -> None:
        self.conv = conv
        self.toks = _TOK.findall(src)
        self.i = 0
        self.n = len(self.toks)

    # -- token access -------------------------------------------------------
    def _skip(self) -> None:
        toks, n = self.toks, self.n
        while self.i < n and toks[self.i].isspace():
            self.i += 1

    def peek(self) -> str | None:
        self._skip()
        return self.toks[self.i] if self.i < self.n else None

    def next(self) -> str | None:
        t = self.peek()
        if t is not None:
            self.i += 1
        return t

    def _eat(self, tok: str) -> None:
        if self.peek() == tok:
            self.i += 1

    def raw_group(self) -> str:
        """Raw source of the next ``{...}`` argument, whitespace preserved."""
        self._skip()
        if self.i < self.n and self.toks[self.i] == "{":
            self.i += 1
            depth = 1
            parts: list[str] = []
            while self.i < self.n:
                t = self.toks[self.i]
                self.i += 1
                if t == "{":
                    depth += 1
                elif t == "}":
                    depth -= 1
                    if depth == 0:
                        break
                parts.append(t)
            return "".join(parts)
        t = self.next()
        return t or ""

    def raw_opt(self) -> str | None:
        if self.peek() != "[":
            return None
        self.i += 1
        parts: list[str] = []
        depth = 0
        while self.i < self.n:
            t = self.toks[self.i]
            self.i += 1
            if t == "{":
                depth += 1
            elif t == "}":
                depth -= 1
            elif t == "]" and depth == 0:
                break
            parts.append(t)
        return "".join(parts)

    def star(self) -> bool:
        if self.i < self.n and self.toks[self.i] == "*":
            self.i += 1
            return True
        return False

    # -- grammar --------------------------------------------------------------
    def expr(self, style: str | None, stops: frozenset[str]) -> list[Node]:
        items: list[Node] = []
        while True:
            t = self.peek()
            if t is None or t in stops:
                break
            if t == "}":  # stray closing brace
                self.i += 1
                continue
            if t in ("^", "_"):
                self.i += 1
                self._script(items, t, style)
                continue
            if t == "'":
                count = 0
                while self.peek() == "'":
                    self.i += 1
                    count += 1
                self._prime(items, count)
                continue
            if t in ("\\limits", "\\nolimits", "\\displaylimits"):
                self.i += 1
                if items and isinstance(items[-1], (NaryOp, FuncOp)):
                    items[-1].limits = t == "\\limits"
                continue
            self.i += 1
            node = self.atom(t, style, stops)
            if node is None:
                continue
            if isinstance(node, list):
                items.extend(node)
            else:
                items.append(node)
        return _fold(items)

    def arg(self, style: str | None) -> list[Node]:
        t = self.next()
        if t is None:
            return []
        if t == "{":
            items = self.expr(style, _RBRACE)
            self._eat("}")
            return items
        node = self.atom(t, style, frozenset())
        if node is None:
            return []
        return node if isinstance(node, list) else [node]

    def opt(self, style: str | None) -> list[Node] | None:
        if self.peek() != "[":
            return None
        self.i += 1
        items = self.expr(style, frozenset({"]"}))
        self._eat("]")
        return items

    def atom(self, t: str, style: str | None, stops: frozenset[str]) -> Node | list[Node] | None:
        if t == "{":
            items = self.expr(style, _RBRACE)
            self._eat("}")
            return Group(items)
        if t[0] == "\\" and len(t) > 1:
            return self.command(t[1:], style, stops)
        if t in ("&", "#", "^", "_"):
            return None
        if t == "~":
            return Run("\u00a0")
        return self.char(t, style)

    def char(self, ch: str, style: str | None) -> Run:
        if ch.isalnum():
            return self.styled(ch, ORD, style)
        text, cls = CHAR_CLASS.get(ch, (ch, ORD))
        return self.styled(text, cls, style)

    @staticmethod
    def styled(text: str, cls: str, style: str | None) -> Run:
        if style in _ALPHABETS:
            return Run(map_alphabet(style, text), cls)  # type: ignore[arg-type,unused-ignore]
        return Run(text, cls, sty=_STY.get(style or ""))

    def _script(self, items: list[Node], kind: str, style: str | None) -> None:
        arg = self.arg(style)
        base = items.pop() if items else None
        if isinstance(base, (NaryOp, FuncOp)):
            if kind == "_":
                base.sub = arg
            else:
                base.sup = arg
            items.append(base)
            return
        if isinstance(base, GroupChr):
            if base.pos == "top" and kind == "^":
                items.append(Lim(True, [base], arg))
                return
            if base.pos == "bot" and kind == "_":
                items.append(Lim(False, [base], arg))
                return
        if isinstance(base, Scr):
            if kind == "_" and base.sub is None:
                base.sub = arg
                items.append(base)
                return
            if kind == "^" and (base.sup is None or base.prime):
                base.sup = (base.sup or []) + arg
                base.prime = False
                items.append(base)
                return
        if kind == "_":
            items.append(Scr(base, arg, None))
        else:
            items.append(Scr(base, None, arg))

    @staticmethod
    def _prime(items: list[Node], count: int) -> None:
        mark = {1: "′", 2: "″", 3: "‴", 4: "⁗"}.get(count, "′" * count)
        base = items.pop() if items else None
        if isinstance(base, Scr) and base.sup is None:
            base.sup = [Run(mark)]
            base.prime = True
            items.append(base)
            return
        items.append(Scr(base, None, [Run(mark)], prime=True))

    def delim_char(self) -> str:
        t = self.next()
        if t is None or t == ".":
            return ""
        if t[0] == "\\" and len(t) > 1:
            name = t[1:]
            if name in DELIMS:
                return DELIMS[name]
            if name in SYMBOLS:
                return SYMBOLS[name][0]
            return ""
        return {"<": "⟨", ">": "⟩"}.get(t, t)

    def text_nodes(self, raw: str, bold: bool, italic: bool) -> list[Node]:
        out: list[Node] = []
        parts = raw.split("$")
        for idx, seg in enumerate(parts):
            if idx % 2:
                out.extend(_Parser(self.conv, seg).expr(None, frozenset()))
            elif seg:
                txt = self.conv.text_fn(seg).strip()
                if seg[:1].isspace():
                    txt = " " + txt
                if seg[-1:].isspace() and txt:
                    txt += " "
                if txt:
                    out.append(Run(txt, nor=True, bold=bold, italic=italic))
        return out

    # -- commands -----------------------------------------------------------
    def command(
        self, name: str, style: str | None, stops: frozenset[str]
    ) -> Node | list[Node] | None:
        sym = SYMBOLS.get(name)
        if sym is not None:
            return self.styled(sym[0], sym[1], style if style not in _ALPHABETS else None)
        if name in NARY:
            return NaryOp(NARY[name][0])
        if name in FUNCTIONS:
            return FuncOp([Run(function_text(name), sty="p")], False)
        if name in FUNCTIONS_LIMITS:
            return FuncOp([Run(function_text(name), sty="p")], True)
        if name in SPACES:
            sp = SPACES[name]
            return Run(sp) if sp else None
        if name in ACCENTS:
            return Acc(ACCENTS[name], self.arg(style))
        if name in _STYLE_ARG:
            return Group(self.arg(_STYLE_ARG[name]))
        if name in _STYLE_DECL:
            return Group(self.expr(_STYLE_DECL[name], stops))
        if name in _TEXT_CMDS:
            bold, italic = _TEXT_CMDS[name]
            return self.text_nodes(self.raw_group(), bold, italic)
        if name in _BIG:
            ch = self.delim_char()
            cls = OPEN if ch in "([{⟨⌈⌊" else CLOSE if ch in ")]}⟩⌉⌋" else ORD
            return Run(ch, cls) if ch else None
        if name in _IGNORE:
            return None
        handler = _HANDLERS.get(name)
        if handler is not None:
            return handler(self, name, style, stops)
        if len(name) == 1 and not name.isalpha():
            if name in ("\\",):
                return None
            return Run(name)
        self.conv.warn(f"unsupported math command \\{name}")
        return Run(name, sty="p")

    def h_frac(self, name: str, style: str | None, stops: frozenset[str]) -> Node:
        num = self.arg(style)
        den = self.arg(style)
        return Frac(num, den)

    def h_cfrac(self, name: str, style: str | None, stops: frozenset[str]) -> Node:
        self.raw_opt()
        return self.h_frac(name, style, stops)

    def h_binom(self, name: str, style: str | None, stops: frozenset[str]) -> Node:
        num = self.arg(style)
        den = self.arg(style)
        return Delim("(", ")", [[Frac(num, den, "noBar")]])

    def h_genfrac(self, name: str, style: str | None, stops: frozenset[str]) -> Node:
        left = self.raw_group().strip().lstrip("\\")
        right = self.raw_group().strip().lstrip("\\")
        thick = self.raw_group().strip()
        self.raw_group()  # style
        num = self.arg(style)
        den = self.arg(style)
        frac = Frac(num, den, "noBar" if thick.startswith("0") else "bar")
        lc = DELIMS.get(left, left)
        rc = DELIMS.get(right, right)
        return Delim(lc, rc, [[frac]]) if (lc or rc) else frac

    def h_sqrt(self, name: str, style: str | None, stops: frozenset[str]) -> Node:
        deg = self.opt(style)
        return Rad(deg, self.arg(style))

    def h_left(self, name: str, style: str | None, stops: frozenset[str]) -> Node:
        beg = self.delim_char()
        parts: list[list[Node]] = []
        seps: list[str] = []
        end = ""
        while True:
            parts.append(self.expr(style, _LEFT_STOPS | stops))
            t = self.peek()
            if t == "\\middle":
                self.i += 1
                seps.append(self.delim_char())
                continue
            if t == "\\right":
                self.i += 1
                end = self.delim_char()
            break
        return Delim(beg, end, parts, seps[0] if seps else None)

    def h_right(self, name: str, style: str | None, stops: frozenset[str]) -> Node | None:
        ch = self.delim_char()
        return Run(ch, CLOSE if name == "right" else REL) if ch else None

    def h_operatorname(self, name: str, style: str | None, stops: frozenset[str]) -> Node:
        star = self.star() or name == "operatornamewithlimits"
        text = to_plain(self.raw_group())
        return FuncOp([Run(text, sty="p")], star)

    def h_mathop(self, name: str, style: str | None, stops: frozenset[str]) -> Node:
        body = self.arg("rm")
        return FuncOp(body, True)

    def h_bar(self, name: str, style: str | None, stops: frozenset[str]) -> Node:
        return Bar("top" if name.startswith("over") else "bot", self.arg(style))

    def h_brace(self, name: str, style: str | None, stops: frozenset[str]) -> Node:
        table = {
            "overbrace": ("⏞", "top"),
            "underbrace": ("⏟", "bot"),
            "overparen": ("⏜", "top"),
            "underparen": ("⏝", "bot"),
            "overbracket": ("⎴", "top"),
            "underbracket": ("⎵", "bot"),
            "overrightarrow": ("→", "top"),
            "overleftarrow": ("←", "top"),
            "overleftrightarrow": ("↔", "top"),
            "underrightarrow": ("→", "bot"),
            "underleftarrow": ("←", "bot"),
            "underleftrightarrow": ("↔", "bot"),
        }
        char, pos = table[name]
        return GroupChr(char, pos, self.arg(style))

    def h_overset(self, name: str, style: str | None, stops: frozenset[str]) -> Node:
        top = self.arg(style)
        base = self.arg(style)
        return Lim(name != "underset", base, top)

    def h_xarrow(self, name: str, style: str | None, stops: frozenset[str]) -> Node:
        below = self.opt(style)
        above = self.arg(style)
        arrows = {
            "xrightarrow": "⟶",
            "xleftarrow": "⟵",
            "xleftrightarrow": "⟷",
            "xRightarrow": "⟹",
            "xLeftarrow": "⟸",
            "xLeftrightarrow": "⟺",
            "xmapsto": "⟼",
            "xhookrightarrow": "↪",
            "xhookleftarrow": "↩",
        }
        node: Node = Run(arrows.get(name, "⟶"), REL)
        if below:
            node = Lim(False, [node], below)
        if above:
            node = Lim(True, [node], above)
        return node

    def h_not(self, name: str, style: str | None, stops: frozenset[str]) -> Node | None:
        t = self.next()
        if t is None:
            return None
        key = t[1:] if t.startswith("\\") else t
        if key in NEGATIONS:
            return Run(NEGATIONS[key], REL)
        if t.startswith("\\") and key in SYMBOLS:
            return Run(SYMBOLS[key][0] + "\u0338", REL)
        return Run(t + "\u0338", REL)

    def h_box(self, name: str, style: str | None, stops: frozenset[str]) -> Node:
        strike = {
            "cancel": '<m:strikeBLTR m:val="1"/>',
            "bcancel": '<m:strikeTLBR m:val="1"/>',
            "xcancel": '<m:strikeBLTR m:val="1"/><m:strikeTLBR m:val="1"/>',
            "sout": '<m:strikeH m:val="1"/>',
        }.get(name)
        return BorderBox(self.arg(style), strike)

    def h_phantom(self, name: str, style: str | None, stops: frozenset[str]) -> Node:
        props = {
            "phantom": "",
            "hphantom": '<m:zeroAsc m:val="1"/><m:zeroDesc m:val="1"/>',
            "vphantom": '<m:zeroWid m:val="1"/>',
        }[name]
        return Phant(self.arg(style), props)

    def h_skip_arg(self, name: str, style: str | None, stops: frozenset[str]) -> None:
        self.raw_group()

    def h_space_arg(self, name: str, style: str | None, stops: frozenset[str]) -> Node:
        self.star()
        self.raw_group()
        return Run("\u2003")

    def h_content(self, name: str, style: str | None, stops: frozenset[str]) -> Node:
        if name in ("textcolor", "colorbox"):
            self.raw_group()
        if name in ("raisebox",):
            self.raw_group()
        return Group(self.arg(style))

    def h_color(self, name: str, style: str | None, stops: frozenset[str]) -> None:
        self.raw_opt()
        self.raw_group()

    def h_tag(self, name: str, style: str | None, stops: frozenset[str]) -> None:
        self.star()
        self.raw_group()

    def h_mod(self, name: str, style: str | None, stops: frozenset[str]) -> Node | list[Node]:
        if name in ("bmod", "mod"):
            return Run("\u2005mod\u2005", BIN, sty="p")
        body = self.arg(style)
        if name == "pod":
            return [Run("\u2003("), *body, Run(")")]
        return [Run("\u2003("), Run("mod", sty="p"), Run("\u2005"), *body, Run(")")]

    def h_paired(self, name: str, style: str | None, stops: frozenset[str]) -> Node:
        self.star()
        self.raw_opt()
        body = self.arg(style)
        pairs = {
            "abs": ("|", "|"),
            "norm": ("‖", "‖"),
            "ket": ("|", "⟩"),
            "bra": ("⟨", "|"),
            "braket": ("⟨", "⟩"),
            "ceil": ("⌈", "⌉"),
            "floor": ("⌊", "⌋"),
            "set": ("{", "}"),
            "lr": ("(", ")"),
            "inner": ("⟨", "⟩"),
        }
        beg, end = pairs[name]
        return Delim(beg, end, [body])

    def h_substack(self, name: str, style: str | None, stops: frozenset[str]) -> Node:
        if self.peek() != "{":
            return EqArr([self.arg(style)])
        self.i += 1
        rows: list[list[Node]] = []
        while True:
            rows.append(self.expr(style, frozenset({"\\\\", "}"})))
            t = self.next()
            if t != "\\\\":
                break
        return EqArr([r for r in rows if r] or [[]])

    def h_begin(self, name: str, style: str | None, stops: frozenset[str]) -> Node | None:
        env = self.raw_group().strip()
        base = env.rstrip("*")
        if base in _MATRIX_DELIMS or env in _MATRIX_DELIMS:
            beg, end = _MATRIX_DELIMS.get(env, _MATRIX_DELIMS.get(base, ("", "")))
            opt = self.raw_opt() if env.endswith("*") else None
            rows = self.rows(style)
            just = {"l": "left", "r": "right"}.get((opt or "c").strip(), "center")
            m = Matrix(rows, [just] * max((len(r) for r in rows), default=1))
            return Delim(beg, end, [[m]]) if (beg or end) else m
        if base in ("cases", "dcases", "rcases", "drcases"):
            rows = self.rows(style)
            m = Matrix(rows, ["left", "left"])
            if base.startswith(("r", "dr")):
                return Delim("", "}", [[m]])
            return Delim("{", "", [[m]])
        if base in ("array", "subarray", "tabular"):
            spec = self.raw_group()
            justs = [
                {"l": "left", "r": "right"}.get(c, "center")
                for c in re.sub(r"[|@!>\s]|\{[^}]*\}", "", spec)
                if c in "lcrpmb"
            ]
            rows = self.rows(style)
            return Matrix(rows, justs)
        if env in _ALIGN_ENVS or base in _ALIGN_ENVS:
            if base in ("alignedat", "alignat", "xalignat", "xxalignat"):
                self.raw_group()
            rows = self.rows(style)
            ncols = max((len(r) for r in rows), default=1)
            return Matrix(rows, ["right" if c % 2 == 0 else "left" for c in range(ncols)])
        if env in _GATHER_ENVS or base in _GATHER_ENVS:
            rows = self.rows(style)
            return Matrix(rows, ["center"])
        if base == "CD":
            self.rows(style)
            self.conv.warn("commutative diagrams (CD) are not supported")
            return None
        self.conv.warn(f"unsupported math environment {env}")
        rows = self.rows(style)
        return Matrix(rows, ["center"])

    def rows(self, style: str | None) -> list[list[list[Node]]]:
        rows: list[list[list[Node]]] = []
        row: list[list[Node]] = []
        while True:
            cell = self.expr(style, _CELL_STOPS)
            row.append(cell)
            t = self.next()
            if t == "&":
                continue
            if t in ("\\\\", "\\cr"):
                self.star()
                self.raw_opt()
                rows.append(row)
                row = []
                continue
            if t == "\\end":
                self.raw_group()
            rows.append(row)
            break
        if len(rows) > 1 and len(rows[-1]) == 1 and not rows[-1][0]:
            rows.pop()
        return rows


_Handler = Callable[[_Parser, str, "str | None", frozenset[str]], "Node | list[Node] | None"]
_HANDLERS: dict[str, _Handler] = {}
for _n in ("frac", "dfrac", "tfrac"):
    _HANDLERS[_n] = _Parser.h_frac
_HANDLERS["cfrac"] = _Parser.h_cfrac
for _n in ("binom", "dbinom", "tbinom"):
    _HANDLERS[_n] = _Parser.h_binom
_HANDLERS["genfrac"] = _Parser.h_genfrac
_HANDLERS["sqrt"] = _Parser.h_sqrt
_HANDLERS["left"] = _Parser.h_left
_HANDLERS["right"] = _Parser.h_right
_HANDLERS["middle"] = _Parser.h_right
for _n in ("operatorname", "operatornamewithlimits"):
    _HANDLERS[_n] = _Parser.h_operatorname
_HANDLERS["mathop"] = _Parser.h_mathop
for _n in ("overline", "underline"):
    _HANDLERS[_n] = _Parser.h_bar
for _n in (
    "overbrace",
    "underbrace",
    "overparen",
    "underparen",
    "overbracket",
    "underbracket",
    "overrightarrow",
    "overleftarrow",
    "overleftrightarrow",
    "underrightarrow",
    "underleftarrow",
    "underleftrightarrow",
):
    _HANDLERS[_n] = _Parser.h_brace
for _n in ("overset", "underset", "stackrel"):
    _HANDLERS[_n] = _Parser.h_overset
for _n in (
    "xrightarrow",
    "xleftarrow",
    "xleftrightarrow",
    "xRightarrow",
    "xLeftarrow",
    "xLeftrightarrow",
    "xmapsto",
    "xhookrightarrow",
    "xhookleftarrow",
):
    _HANDLERS[_n] = _Parser.h_xarrow
_HANDLERS["not"] = _Parser.h_not
for _n in ("boxed", "fbox", "cancel", "bcancel", "xcancel", "sout"):
    _HANDLERS[_n] = _Parser.h_box
for _n in ("phantom", "hphantom", "vphantom"):
    _HANDLERS[_n] = _Parser.h_phantom
for _n in ("label", "eqlabel", "vspace"):
    _HANDLERS[_n] = _Parser.h_skip_arg
for _n in ("hspace", "hskip", "kern", "mkern", "mspace", "mskip"):
    _HANDLERS[_n] = _Parser.h_space_arg
for _n in (
    "ensuremath",
    "mathclap",
    "mathllap",
    "mathrlap",
    "clap",
    "llap",
    "rlap",
    "smash",
    "textcolor",
    "colorbox",
    "raisebox",
    "underaccent",
    "mathchoice",
    "vcenter",
):
    _HANDLERS[_n] = _Parser.h_content
_HANDLERS["color"] = _Parser.h_color
_HANDLERS["tag"] = _Parser.h_tag
for _n in ("bmod", "mod", "pmod", "pod"):
    _HANDLERS[_n] = _Parser.h_mod
for _n in ("abs", "norm", "ket", "bra", "braket", "ceil", "floor", "set", "lr", "inner"):
    _HANDLERS[_n] = _Parser.h_paired
_HANDLERS["substack"] = _Parser.h_substack
_HANDLERS["begin"] = _Parser.h_begin
del _n


# ---------------------------------------------------------------------------
# Post-processing: attach function arguments and n-ary bodies
# ---------------------------------------------------------------------------


def _func_arg_end(items: list[Node], k: int) -> int:
    n = len(items)
    if k >= n:
        return k
    first = items[k]
    if isinstance(first, Run):
        if first.cls == OPEN:
            depth = 0
            j = k
            while j < n:
                it = items[j]
                if isinstance(it, Run):
                    if it.cls == OPEN:
                        depth += 1
                    elif it.cls == CLOSE:
                        depth -= 1
                        if depth == 0:
                            return j + 1
                j += 1
            return n
        if first.cls in (BIN, REL, PUNCT, CLOSE) or not first.text.strip(
            "\u2009\u2005\u2004\u2003\u00a0 "
        ):
            return k
    return k + 1


def _nary_end(items: list[Node], k: int) -> int:
    n = len(items)
    depth = 0
    j = k
    while j < n:
        it = items[j]
        if isinstance(it, Run):
            if it.cls == OPEN:
                depth += 1
            elif it.cls == CLOSE:
                depth -= 1
                if depth < 0:
                    return j
            elif depth == 0 and j > k:
                if it.cls in (REL, PUNCT):
                    return j
                if it.cls == BIN and it.text in _NARY_STOP_BIN:
                    return j
        j += 1
    return n


def _fold(items: list[Node]) -> list[Node]:
    if not any(isinstance(it, (FuncOp, NaryOp)) for it in items):
        return items
    i = len(items) - 1
    while i >= 0:
        it = items[i]
        if isinstance(it, FuncOp):
            j = _func_arg_end(items, i + 1)
            if j > i + 1:
                items[i:j] = [Func(it, items[i + 1 : j])]
        i -= 1
    i = len(items) - 1
    while i >= 0:
        it = items[i]
        if isinstance(it, NaryOp):
            j = _nary_end(items, i + 1)
            items[i:j] = [Nary(it, items[i + 1 : j])]
        i -= 1
    return items


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


class MathConverter:
    """Convert LaTeX math strings to OMML.

    Parameters
    ----------
    font:
        Optional OpenType math font (e.g. ``"Latin Modern Math"``) written on
        every math run; by default Word's document math font is used.
    text_fn:
        Function used to render ``\\text{...}`` contents (defaults to a plain
        LaTeX-to-Unicode conversion).
    warn:
        Callback receiving human-readable warnings.
    """

    def __init__(
        self,
        font: str | None = None,
        text_fn: Callable[[str], str] | None = None,
        warn: Callable[[str], None] | None = None,
    ) -> None:
        self._ctx = _Ctx(font)
        self.text_fn = text_fn or to_plain
        self._warn = warn
        self._cache: dict[str, str] = {}
        self._warned: set[str] = set()

    def warn(self, msg: str) -> None:
        if msg in self._warned:
            return
        self._warned.add(msg)
        if self._warn is not None:
            self._warn(msg)

    def parse(self, latex: str) -> list[Node]:
        """Parse *latex* into the intermediate node list."""
        return _Parser(self, latex).expr(None, frozenset())

    def inner(self, latex: str) -> str:
        """OMML content (without the ``m:oMath`` wrapper) for *latex*."""
        cached = self._cache.get(latex)
        if cached is not None:
            return cached
        try:
            out = self._ctx.seq(self.parse(latex))
        except RecursionError:
            self.warn("equation nested too deeply; inserted as plain text")
            out = self._ctx.run(latex, None, True, False, False)
        self._cache[latex] = out
        return out

    def omml(self, latex: str) -> str:
        """Inline equation: ``<m:oMath>...</m:oMath>``."""
        return f"<m:oMath>{self.inner(latex)}</m:oMath>"

    def omml_para(self, latex: str, jc: str = "centerGroup", lead_rel: bool = False) -> str:
        """Display equation: ``<m:oMathPara>`` (its own paragraph in Word).

        ``lead_rel`` restores the space before a leading relation (``&= b``), which
        Word would otherwise treat as a unary sign when a row is split into cells.
        """
        inner = self._ctx.seq(self.cell(latex)) if lead_rel else self.inner(latex)
        return (
            f'<m:oMathPara><m:oMathParaPr><m:jc m:val="{jc}"/></m:oMathParaPr>'
            f"<m:oMath>{inner}</m:oMath></m:oMathPara>"
        )

    def cell(self, latex: str) -> list[Node]:
        """Parse one alignment cell, keeping relation spacing at its left edge."""
        nodes = self.parse(latex)
        if nodes and isinstance(nodes[0], Run) and nodes[0].cls in (REL, BIN):
            nodes.insert(0, Run(" "))
        return nodes

    def grid_omml(self, rows: list[list[str]], justs: Sequence[str]) -> str:
        """A multi-line display (``align*``, ``gather*``) as one aligned equation."""
        parsed = [
            [self.cell(cell) if j else self.parse(cell) for j, cell in enumerate(row)]
            for row in rows
        ]
        inner = Matrix(parsed, justs).xml(self._ctx)
        return (
            '<m:oMathPara><m:oMathParaPr><m:jc m:val="center"/></m:oMathParaPr>'
            f"<m:oMath>{inner}</m:oMath></m:oMathPara>"
        )


def latex_to_omml(latex: str, display: bool = False) -> str:
    """Convenience wrapper: convert one LaTeX math string to OMML."""
    conv = MathConverter()
    return conv.omml_para(latex) if display else conv.omml(latex)
