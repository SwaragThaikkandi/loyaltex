"""A fast, regex-driven LaTeX tokenizer and a token stream with push-back.

The tokenizer is deliberately simple: it understands the default TeX category
codes well enough for real-world manuscripts while staying linear in the size
of the input.  A single compiled regular expression does all the work.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

# Token kinds -------------------------------------------------------------
CS = "cs"  # control sequence; text = name without the backslash
TEXT = "text"  # run of ordinary characters
WS = "ws"  # inter-word whitespace (at most one newline)
PAR = "par"  # blank line(s) - paragraph break
LB = "lb"  # {
RB = "rb"  # }
MATH = "math"  # $ or $$
SPECIAL = "special"  # & # ^ _ ~
BRACKET = "bracket"  # [ or ] (kept separate so optional args are easy)


class Tok:
    """A single token.  ``kind`` is one of the module-level constants."""

    __slots__ = ("kind", "text")

    def __init__(self, kind: str, text: str) -> None:
        self.kind = kind
        self.text = text

    def __repr__(self) -> str:
        return f"Tok({self.kind}, {self.text!r})"

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Tok) and other.kind == self.kind and other.text == self.text

    def __hash__(self) -> int:
        return hash((self.kind, self.text))

    def source(self) -> str:
        """Return LaTeX source that re-creates this token."""
        if self.kind == CS:
            return "\\" + self.text
        if self.kind == PAR:
            return "\n\n"
        return self.text


_TOKEN_RE = re.compile(
    r"(?P<cs>\\(?:[A-Za-z@]+|.))"
    r"|(?P<comment>%[^\n]*(?:\n(?![ \t]*\n)[ \t]*)?)"
    r"|(?P<par>\n[ \t]*(?:\n[ \t]*)+)"
    r"|(?P<ws>[ \t\n]+)"
    r"|(?P<lb>\{)|(?P<rb>\})"
    r"|(?P<math>\$\$?)"
    r"|(?P<special>[&#^_~])"
    r"|(?P<bracket>[\[\]])"
    r"|(?P<text>[^\\%{}$&#^_~\[\] \t\n]+)",
    re.S,
)

_KIND = {
    "cs": CS,
    "par": PAR,
    "ws": WS,
    "lb": LB,
    "rb": RB,
    "math": MATH,
    "special": SPECIAL,
    "bracket": BRACKET,
    "text": TEXT,
}


def tokenize(source: str) -> list[Tok]:
    """Split LaTeX *source* into a list of :class:`Tok`.

    Comments are dropped.  A control word swallows the spaces after it, as in
    TeX, so ``\\LaTeX is`` produces ``CS(LaTeX)``, ``TEXT(is)``.
    """
    if "\r" in source:
        source = source.replace("\r\n", "\n").replace("\r", "\n")
    out: list[Tok] = []
    append = out.append
    after_word = False
    for m in _TOKEN_RE.finditer(source):
        group = m.lastgroup
        if group == "comment":
            continue
        text = m.group()
        if group == "cs":
            name = text[1:]
            append(Tok(CS, name))
            after_word = name[:1].isalpha() or name[:1] == "@"
            continue
        if group == "ws":
            if after_word:
                continue
            append(Tok(WS, " "))
        else:
            append(Tok(_KIND[group], text))  # type: ignore[index]
        after_word = False
    return out


def detokenize(tokens: Iterable[Tok]) -> str:
    """Join tokens back into LaTeX source (used to hand math to the math engine)."""
    parts: list[str] = []
    prev_cs_word = False
    for t in tokens:
        if prev_cs_word and t.kind == TEXT and (t.text[:1].isalpha() or t.text[:1] == "@"):
            parts.append(" ")
        parts.append(t.source())
        prev_cs_word = t.kind == CS and (t.text[:1].isalpha() or t.text[:1] == "@")
    return "".join(parts)


class TokenStream:
    """Sequential access to a token list with cheap push-back.

    Macro expansion pushes replacement tokens to the front of the stream; using
    a stack for that keeps expansion O(length of replacement) rather than
    O(length of document).
    """

    __slots__ = ("_i", "_n", "_pending", "_toks")

    def __init__(self, toks: list[Tok]) -> None:
        self._toks = toks
        self._i = 0
        self._n = len(toks)
        self._pending: list[Tok] = []

    # -- basic access -----------------------------------------------------
    def next(self) -> Tok | None:
        if self._pending:
            return self._pending.pop()
        if self._i < self._n:
            t = self._toks[self._i]
            self._i += 1
            return t
        return None

    def peek(self) -> Tok | None:
        if self._pending:
            return self._pending[-1]
        if self._i < self._n:
            return self._toks[self._i]
        return None

    def push(self, toks: list[Tok]) -> None:
        """Push *toks* so that ``toks[0]`` is returned by the next :meth:`next`."""
        self._pending.extend(reversed(toks))

    def push1(self, tok: Tok) -> None:
        self._pending.append(tok)

    def at_end(self) -> bool:
        return not self._pending and self._i >= self._n

    # -- argument helpers ---------------------------------------------------
    def skip_ws(self) -> None:
        while True:
            t = self.peek()
            if t is None or t.kind != WS:
                return
            self.next()

    def skip_ws_par(self) -> None:
        while True:
            t = self.peek()
            if t is None or t.kind not in (WS, PAR):
                return
            self.next()

    def read_group_body(self) -> list[Tok]:
        """Read tokens up to the ``}`` matching an already consumed ``{``."""
        depth = 1
        out: list[Tok] = []
        while self._pending:
            t = self._pending.pop()
            if t.kind == LB:
                depth += 1
            elif t.kind == RB:
                depth -= 1
                if depth == 0:
                    return out
            out.append(t)
        # The hot path: find the end, then copy the group in one slice
        toks, start = self._toks, self._i
        for i in range(start, self._n):
            kind = toks[i].kind
            if kind == LB:
                depth += 1
            elif kind == RB:
                depth -= 1
                if depth == 0:
                    self._i = i + 1
                    out += toks[start:i]
                    return out
        self._i = self._n
        out += toks[start:]
        return out

    def read_arg(self) -> list[Tok]:
        """Read a mandatory argument: a brace group or a single token."""
        self.skip_ws()
        t = self.next()
        if t is None:
            return []
        if t.kind == LB:
            return self.read_group_body()
        if t.kind == TEXT and len(t.text) > 1:
            self.push1(Tok(TEXT, t.text[1:]))
            return [Tok(TEXT, t.text[0])]
        return [t]

    def read_optarg(self) -> list[Tok] | None:
        """Read ``[...]`` if present (respecting nested braces/brackets)."""
        save: list[Tok] = []
        while True:
            t = self.peek()
            if t is not None and t.kind == WS:
                save.append(self.next())  # type: ignore[arg-type]
                continue
            break
        t = self.peek()
        if t is None or t.kind != BRACKET or t.text != "[":
            if save:
                self.push(save)
            return None
        self.next()
        depth = 0
        bdepth = 0
        out: list[Tok] = []
        while True:
            t = self.next()
            if t is None:
                return out
            if t.kind == LB:
                depth += 1
            elif t.kind == RB:
                depth -= 1
            elif t.kind == BRACKET and depth == 0:
                if t.text == "[":
                    bdepth += 1
                elif bdepth == 0:
                    return out
                else:
                    bdepth -= 1
            out.append(t)

    def read_star(self) -> bool:
        """Consume a ``*`` immediately following a command, if present."""
        t = self.peek()
        if t is not None and t.kind == TEXT and t.text.startswith("*"):
            self.next()
            if len(t.text) > 1:
                self.push1(Tok(TEXT, t.text[1:]))
            return True
        return False

    def read_text_arg(self) -> str:
        """Read an argument and return its plain source text (for names, keys...)."""
        return detokenize(self.read_arg()).strip()

    def read_env_body(self, name: str) -> list[Tok]:
        """Read tokens until the ``\\end{name}`` that closes the current environment."""
        depth = 0
        out: list[Tok] = []
        while True:
            t = self.next()
            if t is None:
                return out
            if t.kind == CS and t.text in ("begin", "end"):
                arg = self.read_arg()
                env = "".join(x.text for x in arg).strip()
                if env == name:
                    if t.text == "begin":
                        depth += 1
                    elif depth == 0:
                        return out
                    else:
                        depth -= 1
                out.append(t)
                out.append(Tok(LB, "{"))
                out.extend(arg)
                out.append(Tok(RB, "}"))
                continue
            out.append(t)


def split_top_level(toks: list[Tok], kind: str, text: str | None = None) -> list[list[Tok]]:
    """Split *toks* on tokens of *kind* (and *text*) at brace/environment depth 0."""
    parts: list[list[Tok]] = [[]]
    depth = 0
    env_depth = 0
    i = 0
    n = len(toks)
    while i < n:
        t = toks[i]
        if t.kind == LB:
            depth += 1
        elif t.kind == RB:
            depth -= 1
        elif t.kind == CS and t.text == "begin":
            env_depth += 1
        elif t.kind == CS and t.text == "end":
            env_depth -= 1
        if depth == 0 and env_depth == 0 and t.kind == kind and (text is None or t.text == text):
            parts.append([])
        else:
            parts[-1].append(t)
        i += 1
    return parts
