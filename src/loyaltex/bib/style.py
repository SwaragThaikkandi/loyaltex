"""Citation and reference-list formatting.

Three families are supported, chosen from ``\\bibliographystyle``, natbib or
biblatex options (or overridden by the user):

* ``numeric``    -  ``[1]``, IEEE-like reference list,
* ``alpha``      -  ``[Smi20]`` labels,
* ``authoryear`` -  ``(Smith et al., 2020)``, APA-like reference list.

The engine produces *segments*: pieces of citation text, each optionally tied
to a bibliography key so the writer can turn it into a hyperlink that jumps to
the reference entry.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from unicodedata import combining

from ..latex.plain import to_plain
from ..model import BibItem, Cite, Document, Inline, Link, Style, Text
from .bibtex import Entry, Person

_ITALIC = Style(italic=True)
_PLAIN = Style()

_AUTHORYEAR_STYLES = frozenset(
    "apalike apacite apa apa6 apa7 chicago chicagoa harvard agsm dcu kluwer jfm ametsoc "
    "authordate1 authordate2 authordate3 authordate4 apacitex elsarticle-harv spbasic aer aea "
    "plainnat abbrvnat unsrtnat newapa named astron mla econ econometrica".split()
)
_NATBIB_NUMERIC_CAPABLE = frozenset({"plainnat", "abbrvnat", "unsrtnat"})
_SORTED_NUMERIC = frozenset(
    "plain abbrv siam acm amsplain plainurl abbrvurl plainnat abbrvnat ieeetr_sorted "
    "abbrvdin plaindin".split()
)
# Styles that print titles in sentence case; apalike does so for articles only
_SENTENCE_CASE = frozenset("apacite apacitex apa apa6 apa7 newapa".split())
_ALPHA = frozenset({"alpha", "alphaurl", "amsalpha", "alphadin"})


def detect_style(doc: Document, override: str | None = None) -> tuple[str, bool]:
    """Return ``(family, sorted)`` for the document."""
    if override:
        o = override.lower()
        if o in ("authoryear", "author-year", "apa", "harvard"):
            return "authoryear", True
        if o == "alpha":
            return "alpha", True
        return "numeric", False
    if doc.biblatex_style:
        s = doc.biblatex_style.lower()
        if s.startswith(
            ("authoryear", "apa", "chicago", "author", "mla", "harvard", "ext-authoryear")
        ):
            return "authoryear", True
        if s.startswith("alphabetic"):
            return "alpha", True
        return "numeric", True
    if doc.meta.apa and not doc.bib_style:
        return "authoryear", True
    bs = (doc.bib_style or "").strip()
    low = bs.lower()
    if low in _ALPHA:
        return "alpha", True
    if low in _AUTHORYEAR_STYLES:
        if low in _NATBIB_NUMERIC_CAPABLE and doc.natbib_numbers:
            return "numeric", low != "unsrtnat"
        return "authoryear", True
    if low in _SORTED_NUMERIC:
        return "numeric", True
    return "numeric", False


@dataclass(slots=True)
class Segment:
    text: str
    key: str | None = None


# What biblatex's \\citetitle puts in quotation marks
_QUOTED_TITLES = frozenset(
    "article inbook incollection inproceedings patent thesis unpublished phdthesis "
    "mastersthesis".split()
)


@dataclass(slots=True)
class _Rec:
    key: str
    number: int
    label: str  # label shown in the reference list ("[1]", "[Smi20]" or "")
    cite_label: str  # label used in citations ("1", "Smi20")
    auth: str
    year: str
    inlines: list[Inline]
    tooltip: str = ""
    auth_paren: str = ""  # inside parentheses: "Lee & Park" for "Lee and Park"
    full: str = ""  # every author, for the first citation of a work with apacite
    full_paren: str = ""
    count: int = 1  # number of authors


class CitationEngine:
    """Resolve citations against a bibliography and format the reference list."""

    def __init__(
        self,
        doc: Document,
        entries: dict[str, Entry] | None = None,
        items: list[BibItem] | None = None,
        style: str | None = None,
        warn: Callable[[str], None] | None = None,
    ) -> None:
        self.doc = doc
        self.family, self.sorted = detect_style(doc, style)
        self.biblatex = doc.biblatex_style is not None
        self.apa_biblatex = (doc.biblatex_style or "").lower().startswith("apa")
        self.sort_cites = doc.sort_cites or self.apa_biblatex
        self.full_first = doc.apacite or (doc.biblatex_style or "").lower() == "apa6"
        self.sentence_case = self.apa_biblatex or (
            not self.biblatex and (doc.apacite or (doc.bib_style or "").lower() in _SENTENCE_CASE)
        )
        self._cited: set[str] = set()
        self._warn = warn or (lambda _m: None)
        self._warned: set[str] = set()
        self.entries = entries or {}
        self.recs: dict[str, _Rec] = {}
        self.order: list[str] = []
        if items is not None:
            self._from_items(items)
        else:
            self._from_entries()

    # -- construction ----------------------------------------------------------
    def warn(self, msg: str) -> None:
        if msg not in self._warned:
            self._warned.add(msg)
            self._warn(msg)

    def _from_entries(self) -> None:
        entries = self.entries
        keys = [k for k in self.doc.cite_order if k in entries]
        for k in self.doc.cite_order:
            if k not in entries:
                self.warn(f"citation '{k}' not found in the bibliography")
        if self.doc.nocite_all:
            seen = set(keys)
            keys += [k for k in sorted(entries, key=lambda x: entries[x].order) if k not in seen]
        if self.sorted:
            # "von Davier" is under V in every BibTeX style and in APA; biblatex uses D
            von = self.apa_biblatex or not self.biblatex
            keys.sort(key=lambda k: _sort_key(entries[k], von))
        auth = {k: short_authors(_people(entries[k])) or entries[k].get("title") or k for k in keys}
        year = {k: entries[k].year or "n.d." for k in keys}
        if self.family == "authoryear":
            groups: dict[tuple[str, str], list[str]] = {}
            for k in keys:
                groups.setdefault((auth[k], year[k]), []).append(k)
            for members in groups.values():
                if len(members) > 1:
                    dash = "" if year[members[0]][-1:].isdigit() else "-"  # n.d.-a
                    for i, k in enumerate(members):
                        year[k] += dash + _suffix(i)
        alpha_seen: dict[str, int] = {}
        for i, k in enumerate(keys, start=1):
            e = entries[k]
            if self.family == "alpha":
                lab = alpha_label(e)
                cnt = alpha_seen.get(lab, 0)
                alpha_seen[lab] = cnt + 1
                if cnt:
                    lab += _suffix(cnt)
                cite_label = lab
                label = f"[{lab}]"
            elif self.family == "numeric":
                cite_label = str(i)
                label = f"[{i}]"
            else:
                cite_label = ""
                label = ""
            if self.family == "authoryear":
                inl = format_apa(e, year[k], self.sentence_case)
            else:
                inl = format_ieee(e)
            rec = _Rec(k, i, label, cite_label, auth[k], year[k], inl)
            people = _people(e)
            rec.auth_paren = short_authors(people, " & ") or auth[k]
            if not any(p.others for p in people):
                surnames = [p.last_full for p in people]
                rec.full, rec.full_paren = _join(surnames, "and"), _join(surnames, "&")
            rec.count = len(people)
            rec.tooltip = _tooltip(inl)
            self.recs[k] = rec
            self.order.append(k)

    def _from_items(self, items: list[BibItem]) -> None:
        # As with BibTeX entries, the first \bibitem of a key wins: one key is one
        # bookmark in Word, and a second one with the same name would break the links.
        unique: list[BibItem] = []
        keys: set[str] = set()
        for it in items:
            if it.key in keys:
                self.warn(f"bibliography item '{it.key}' multiply defined; keeping the first")
            else:
                keys.add(it.key)
                unique.append(it)
        for k in self.doc.cite_order:
            if k not in keys:
                self.warn(f"citation '{k}' not found in thebibliography")
        natbib_label = re.compile(r"^(.*?)\s*\((\d{4}[a-z]?|n\.d\.)\)\s*(.*)$")
        for i, it in enumerate(unique, start=1):
            m = natbib_label.match(it.label) if it.label else None
            if m and self.family == "authoryear":
                auth, year = m.group(1).strip() or m.group(3).strip(), m.group(2)
                label, cite_label = "", ""
            elif m:  # natbib labels but numeric citations
                auth, year = m.group(1).strip(), m.group(2)
                label, cite_label = f"[{i}]", str(i)
            else:
                auth, year = it.label, ""
                shown = it.label if it.label and not it.label.isdigit() else str(i)
                label, cite_label = f"[{shown}]", shown
                if self.family == "authoryear":
                    self.family = "numeric"
            rec = _Rec(it.key, i, label, cite_label, auth, year, it.inlines)
            rec.auth_paren = auth.replace(" and ", " & ")
            rec.tooltip = _tooltip(it.inlines)
            self.recs[it.key] = rec
            self.order.append(it.key)

    # -- public API ------------------------------------------------------------------
    @property
    def numeric(self) -> bool:
        return self.family in ("numeric", "alpha")

    def records(self) -> list[_Rec]:
        return [self.recs[k] for k in self.order]

    def cite(self, c: Cite) -> list[Segment]:
        if c.parts:
            return self._cite_multi(c)
        keys = c.keys
        mode = c.mode
        post = _page_prefix(c.post) if self.biblatex else c.post
        out: list[Segment] = []
        if mode == "full":
            for i, k in enumerate(keys):
                if i:
                    out.append(Segment("; "))
                rec = self.recs.get(k)
                out.append(Segment(rec.tooltip if rec else f"[{k}?]", k if rec else None))
            return out
        if mode == "title":
            for i, k in enumerate(keys):
                if i:
                    out.append(Segment(", "))
                e = self.entries.get(k)
                title = e.get("title") if e else k
                if self.biblatex and e and e.type in _QUOTED_TITLES:
                    title = f"“{title}”"
                out.append(Segment(title, k if k in self.recs else None))
            return out
        if self.numeric:
            return self._cite_numeric(keys, mode, c.pre, post)
        return self._cite_authoryear(keys, mode, c.pre, post, c.names)

    def _missing(self, key: str) -> Segment:
        self.warn(f"citation '{key}' is undefined")
        return Segment("?")

    def _cite_numeric(self, keys: list[str], mode: str, pre: str, post: str) -> list[Segment]:
        out: list[Segment] = []
        if mode in ("cite", "p", "p_noparen", "yearpar"):
            found = [k for k in keys if k in self.recs]
            if self.family == "numeric":
                found.sort(key=lambda k: self.recs[k].number)
            brackets = mode != "p_noparen"
            if brackets:
                out.append(Segment("["))
            if pre:
                out.append(Segment(pre + " "))
            missing = [k for k in keys if k not in self.recs]
            for i, k in enumerate(found + missing):
                if i:
                    out.append(Segment(", "))
                rec = self.recs.get(k)
                out.append(Segment(rec.cite_label, k) if rec else self._missing(k))
            if post:
                out.append(Segment(", " + post))
            if brackets:
                out.append(Segment("]"))
            return out
        for i, k in enumerate(keys):
            if i:
                out.append(Segment(" and " if i == len(keys) - 1 else ", "))
            rec = self.recs.get(k)
            if rec is None:
                out.append(self._missing(k))
                continue
            if mode in ("t", "t_noparen"):
                extra = f", {post}" if (post and i == len(keys) - 1) else ""
                out.append(Segment(f"{rec.auth} [{rec.cite_label}{extra}]", k))
            elif mode in ("author", "author_paren"):
                out.append(Segment(rec.auth if mode == "author" else rec.auth_paren, k))
            elif mode == "year":
                out.append(Segment(rec.year or rec.cite_label, k))
            else:  # num
                out.append(Segment(rec.cite_label, k))
        return out

    def _cite_multi(self, c: Cite) -> list[Segment]:
        """biblatex's \\parencites(pre)(post)[a][b]{key}[c]{key}...: notes for each key."""
        out: list[Segment] = []
        bracket = ("[", "]") if self.numeric else ("(", ")")
        inner = {"p": "p_noparen"}.get(c.mode, c.mode)
        if c.mode == "p":
            out.append(Segment(bracket[0]))
        if c.pre:
            out.append(Segment(c.pre + " "))
        for i, part in enumerate(c.parts):
            if i and c.mode == "t":
                out.append(Segment(_and_separator(i, len(c.parts))))
            elif i:
                out.append(Segment(", " if self.numeric else "; "))
            mode = "p_noparen" if self.numeric and inner == "cite" else inner
            out += self.cite(Cite(part.keys, mode, part.pre, part.post, c.style, c.names))
        if c.post:
            out.append(Segment(", " + c.post))
        if c.mode == "p":
            out.append(Segment(bracket[1]))
        return out

    def _author(self, rec: _Rec, paren: bool, names: str) -> str:
        """The authors as this citation shows them. The sixth edition (apacite) lists up to
        five in full the first time a work is cited; the seventh always shortens three."""
        full = names == "full"
        if self.full_first and not names and rec.full and rec.key not in self._cited:
            full = 3 <= rec.count <= 5
        self._cited.add(rec.key)
        if full and rec.full:
            return rec.full_paren if paren else rec.full
        return rec.auth_paren if paren else rec.auth

    def _groups(self, keys: list[str]) -> list[list[_Rec | str]]:
        """Neighbouring works of the same authors, which share one name: (Lee, 2019, 2020)."""
        groups: list[list[_Rec | str]] = []
        for k in keys:
            rec = self.recs.get(k)
            last = groups[-1][-1] if groups else None
            if rec is not None and isinstance(last, _Rec) and last.auth == rec.auth:
                groups[-1].append(rec)
            else:
                groups.append([rec if rec is not None else k])
        return groups

    def _cite_authoryear(
        self, keys: list[str], mode: str, pre: str, post: str, names: str
    ) -> list[Segment]:
        if mode == "cite":
            mode = "t_noparen" if self.biblatex else "t" if self.doc.natbib else "p"
        if self.sort_cites:
            rank = {k: i for i, k in enumerate(self.order)}
            keys = sorted(keys, key=lambda k: rank.get(k, len(rank)))
        pre = f"{pre} " if pre else ""
        post = f", {post}" if post else ""
        textual = mode == "t"
        groups = self._groups(keys)
        out: list[Segment] = []
        if mode in ("p", "yearpar"):
            out.append(Segment("("))
        if pre and not textual:
            out.append(Segment(pre))
        for i, group in enumerate(groups):
            if i and textual and self.biblatex:
                out.append(Segment(_and_separator(i, len(groups))))
            elif i:
                out.append(Segment("; "))
            for j, rec in enumerate(group):
                if j:
                    out.append(Segment(", "))
                if isinstance(rec, str):
                    out.append(self._missing(rec))
                    continue
                text = rec.year
                if mode in ("author", "author_paren"):
                    text = self._author(rec, mode != "author", names) if j == 0 else ""
                elif mode == "num":
                    text = str(rec.number)
                elif mode in ("year", "yearpar"):
                    pass
                elif j == 0:
                    auth = self._author(rec, mode in ("p", "p_noparen"), names)
                    if textual:
                        text = f"{auth} ({pre if i == 0 else ''}{rec.year}"
                    elif mode == "t_noparen" and not self.apa_biblatex:
                        text = f"{auth} {rec.year}"
                    else:
                        text = f"{auth}, {rec.year}"
                if textual and j == len(group) - 1:
                    text += (post if i == len(groups) - 1 else "") + ")"
                if text:
                    out.append(Segment(text, rec.key))
                elif j:
                    out.pop()  # the separator before a repeated author's name
        if post and not textual:
            out.append(Segment(post))
        if mode in ("p", "yearpar"):
            out.append(Segment(")"))
        return out


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _people(e: Entry) -> list[Person]:
    return e.persons("author") or e.persons("editor")


def _suffix(i: int) -> str:
    """a, b, ... z, aa, ab: what tells apart works with the same authors and year."""
    return (chr(96 + i // 26) if i >= 26 else "") + chr(97 + i % 26) if i < 702 else str(i)


def _and_separator(i: int, n: int) -> str:
    """What goes before item *i* > 0 of *n* in running text: A and B; A, B, and C."""
    return ", " if i < n - 1 else " and " if n == 2 else ", and "


def _join(names: list[str], word: str) -> str:
    """APA style: A & B; A, B, & C."""
    if len(names) <= 2:
        return f" {word} ".join(names)
    return ", ".join(names[:-1]) + f", {word} {names[-1]}"


def _page_prefix(note: str) -> str:
    """biblatex turns a bare page number into a page reference: [3] -> p. 3."""
    if re.fullmatch(r"\d+", note):
        return "p. " + note
    return "pp. " + note if re.fullmatch(r"\d+(\s*[-–,]+\s*\d+)+", note) else note


def short_authors(people: list[Person], conjunction: str = " and ") -> str:
    names = [p.last_full for p in people if not p.others]
    etal = any(p.others for p in people)
    if not names:
        return ""
    if len(names) == 1 and not etal:
        return names[0]
    if len(names) == 2 and not etal:
        return names[0] + conjunction + names[1]
    return f"{names[0]} et al."


def alpha_label(e: Entry) -> str:
    people = [p for p in _people(e) if not p.others]
    y = e.year[-2:] if e.year else ""
    if not people:
        base = re.sub(r"\W", "", e.key)[:3].capitalize()
    elif len(people) == 1:
        base = re.sub(r"\W", "", people[0].last)[:3]
    else:
        base = "".join(re.sub(r"\W", "", p.last)[:1] for p in people[:4])
        if len(people) > 4:
            base += "+"
    return base + y


def _sort_key(e: Entry, von: bool = True) -> tuple[str, str, str]:
    people = _people(e)
    names = " ".join(f"{p.von if von else ''} {p.last} {p.first}".strip() for p in people)
    names = names or e.get("title")
    return (_fold(names), e.year, _fold(e.get("title")))


def _fold(s: str) -> str:
    """Lower case without accents, so that Öhman sorts under O."""
    return "".join(c for c in unicodedata.normalize("NFKD", s.lower()) if not combining(c))


def _tooltip(inl: list[Inline]) -> str:
    text = "".join(
        x.text
        if isinstance(x, Text)
        else "".join(c.text for c in x.children if isinstance(c, Text))
        if isinstance(x, Link)
        else ""
        for x in inl
    )
    text = re.sub(r"\s+", " ", text).strip()
    return text if len(text) <= 250 else text[:247] + "…"


def _pages(p: str) -> str:
    return re.sub(r"\s*[-–]+\s*", "–", p)


def _pp(pages: str) -> str:
    """'pp.' for a range, 'p.' for a single page."""
    return "pp." if re.search(r"[-–—,]", pages) else "p."


def _clean_doi(e: Entry) -> str:
    return re.sub(r"^(https?://(dx\.)?doi\.org/|doi:\s*)", "", e.get("doi"), flags=re.I)


def _doi_url(e: Entry) -> tuple[str, str] | None:
    doi = _clean_doi(e)
    if doi:
        return (f"https://doi.org/{doi}", f"https://doi.org/{doi}")
    url = e.get("url") or _arxiv(e)
    if url:
        return (url, url)
    return None


def _arxiv(e: Entry) -> str:
    """The address of an arXiv preprint, or ''."""
    if "arxiv" not in (e.get("archiveprefix") + e.get("eprinttype")).lower():
        return ""
    return f"https://arxiv.org/abs/{e.get('eprint')}" if e.get("eprint") else ""


def _apa_names(people: list[Person], initials_first: bool = False) -> str:
    """Lee, K., & Park, J. S. - or K. Lee & J. S. Park for the editors of a chapter's book."""
    names = []
    for p in people:
        if p.others:
            continue
        ini = p.initials()
        if p.corporate or not ini:
            names.append(p.last_full + (f", {p.jr}" if p.jr else ""))
        elif initials_first:
            names.append(f"{ini} {p.last_full}" + (f", {p.jr}" if p.jr else ""))
        else:
            names.append(f"{p.last_full}, {ini}" + (f", {p.jr}" if p.jr else ""))
    if not names:
        return ""
    if any(p.others for p in people):
        return ", ".join(names) + ", et al."
    if len(names) > 20:
        return ", ".join(names[:19]) + ", … " + names[-1]
    if initials_first or len(names) == 1:
        return _join(names, "&")
    return ", ".join(names[:-1]) + ", & " + names[-1]


def _ieee_names(people: list[Person]) -> str:
    names = []
    for p in people:
        if p.others:
            continue
        if p.corporate:
            names.append(p.last)
            continue
        ini = p.initials()
        full = f"{ini} {p.last_full}".strip() + (f", {p.jr}" if p.jr else "")
        names.append(full)
    etal = any(p.others for p in people)
    if not names:
        return ""
    if len(names) > 6 or etal:
        return names[0] + " et al."
    if len(names) == 1:
        return names[0]
    if len(names) == 2:
        return f"{names[0]} and {names[1]}"
    return ", ".join(names[:-1]) + ", and " + names[-1]


class _Out:
    """Tiny helper to build a list of inlines with clean punctuation."""

    def __init__(self) -> None:
        self.parts: list[Inline] = []

    def add(self, text: str, italic: bool = False) -> None:
        if not text:
            return
        style = _ITALIC if italic else _PLAIN
        last = self.parts[-1] if self.parts else None
        if isinstance(last, Text) and last.style == style:
            last.text += text
        else:
            self.parts.append(Text(text, style))

    def link(self, url: str, text: str) -> None:
        self.parts.append(Link(url, [Text(text)]))

    def ends_with(self, chars: str) -> bool:
        last = self.parts[-1] if self.parts else None
        return isinstance(last, Text) and last.text.rstrip().endswith(tuple(chars))


def _sentence(o: _Out, text: str, italic: bool = False) -> None:
    """Add *text* followed by a period unless it already ends with punctuation."""
    if not text:
        return
    o.add(text, italic)
    if not text.rstrip().endswith((".", "?", "!")):
        o.add(".")
    o.add(" ")


def _sentence_case(raw: str) -> str:
    """Lower-case a title the way BibTeX and biblatex do for APA: all but the first letter
    and the first after a colon, leaving what is in braces, math or a command name."""
    out: list[str] = []
    depth = 0
    math = False
    keep = True
    for m in re.finditer(r"\\[A-Za-z]+|\\.|.", raw, re.S):
        c = m.group()
        if c == "{":
            depth += 1
            keep = False
        elif c == "}":
            depth = max(0, depth - 1)
        elif c == "$":
            math = not math
        elif c == ":" and depth == 0:
            keep = True
        elif len(c) == 1 and c.isalpha() and depth == 0 and not math:
            out.append(c if keep else c.lower())
            keep = False
            continue
        out.append(c)
    return "".join(out)


def _title(e: Entry, name: str = "title", sentence: bool = False) -> str:
    """A title with its biblatex subtitle, as plain text."""
    raw = e.raw(name)
    sub = e.raw({"journaltitle": "journalsubtitle"}.get(name, name.replace("title", "subtitle")))
    if raw and sub:
        raw += " " + sub if raw.rstrip().endswith(("?", "!", ":")) else ": " + sub
    return to_plain(_sentence_case(raw) if sentence else raw)


def _journal(e: Entry) -> str:
    return e.get("journal") or _title(e, "journaltitle")


def _edition(e: Entry) -> str:
    """``2nd ed.`` from ``2``, ``2nd``, ``Second`` or ``2nd ed.``"""
    ed = e.get("edition")
    if ed.isdecimal() and len(ed) < 5:
        n = int(ed)
        ed += "th" if n % 100 in (11, 12, 13) else {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return f"{ed} ed." if ed and not re.search(r"\bed(\.|ition)", ed) else ed


def _in_parens(*parts: str) -> str:
    text = ", ".join(p for p in parts if p)
    return f" ({text})" if text else ""


def _volume(e: Entry) -> str:
    return f"Vol. {e.get('volume')}" if e.get("volume") else ""


def _thesis_kind(e: Entry, doctoral: str, masters: str) -> str:
    """What to call a thesis. biblatex says ``@thesis{..., type = {phdthesis}}``."""
    kind = e.get("type")
    if (e.type == "phdthesis" and not kind) or kind.lower() == "phdthesis":
        return doctoral
    if (e.type == "mastersthesis" and not kind) or kind.lower() in ("mathesis", "mastersthesis"):
        return masters
    return kind or "Thesis"


# Works that change or appear by the day, so APA gives their full date
_DATED = frozenset({"online", "electronic", "www", "misc", "unpublished"})


def format_apa(e: Entry, year: str, sentence_case: bool = False) -> list[Inline]:
    o = _Out()
    t = e.type
    people = e.persons("author")
    editors = e.persons("editor")
    names = _apa_names(people)
    title = _title(e, sentence=sentence_case)
    if not people and editors:
        names = _apa_names(editors) + (" (Eds.)" if len(editors) > 1 else " (Ed.)")
    if names:
        _sentence(o, names)
    elif title:  # a work without an author starts with its title
        _sentence(o, title, italic=t not in ("article", "incollection", "inproceedings"))
        title = ""
    exact = e.month_day if t in _DATED and e.year else ""
    o.add(f"({year}{', ' + exact if exact else ''}). ")

    def publisher(*fields: str) -> None:
        """The first of *fields* given, unless the author is the publisher (APA 7, 9.29)."""
        name = next((v for v in map(e.get, fields) if v), "")
        if name != _apa_names(people):
            _sentence(o, name)

    def work(*details: str) -> None:
        """The title of a work that stands alone, and what identifies it."""
        extra = _in_parens(*details)
        o.add(title, italic=True)
        o.add(extra if title else extra.lstrip())
        if extra or (title and not title.endswith((".", "?", "!"))):
            o.add(".")
        o.add(" ")

    if t == "article":
        _sentence(o, title)
        container = _journal(e)
        if container:
            o.add(container, italic=True)
            vol = e.get("volume")
            num = e.get("number") or e.get("issue")
            if vol:
                o.add(", ")
                o.add(vol, italic=True)
            if num:
                o.add(f"({num})" if vol else f", ({num})")
            pages = e.get("pages")
            if pages:
                o.add(f", {_pages(pages)}")
            elif e.get("eid"):
                o.add(f", Article {e.get('eid')}")
            o.add(". ")
    elif t in ("book", "booklet", "proceedings", "manual", "collection", "mvbook"):
        work(_edition(e), _volume(e))
        publisher("publisher", "organization")
    elif t in ("inproceedings", "incollection", "inbook", "conference"):
        _sentence(o, title)
        book = _title(e, "booktitle", sentence_case) or _title(e, "maintitle", sentence_case)
        if book:
            o.add("In ")
            if people and editors:
                role = " (Eds.), " if len(editors) > 1 else " (Ed.), "
                o.add(_apa_names(editors, initials_first=True) + role)
            o.add(book, italic=True)
            pages = e.get("pages")
            where = f"{_pp(pages)} {_pages(pages)}" if pages else ""
            o.add(_in_parens(_edition(e), _volume(e), where) + ". ")
        publisher("publisher", "organization")
    elif t in ("phdthesis", "mastersthesis", "thesis"):
        o.add(title, italic=True)
        kind = _thesis_kind(e, "Doctoral dissertation", "Master's thesis")
        school = e.get("school") or e.get("institution")
        o.add(f" [{kind}{', ' + school if school else ''}]. ")
    elif t in ("techreport", "report"):
        num = e.get("number")
        kind = e.get("type")
        if not kind or kind.lower() in ("techreport", "resreport"):
            kind = "Report"
        work(f"{kind} No. {num}" if num else "")
        publisher("institution", "publisher")
    else:
        work()
        if _arxiv(e):
            o.add("arXiv. ")
        else:
            publisher("howpublished", "publisher", "organization", "eprint")
        _sentence(o, e.get("note"))
    link = _doi_url(e)
    if link:
        o.link(*link)
    _strip_trailing(o)
    return o.parts


def format_ieee(e: Entry) -> list[Inline]:
    o = _Out()
    t = e.type
    people = e.persons("author")
    editors = e.persons("editor")
    names = _ieee_names(people) or (
        _ieee_names(editors) + (", Eds." if len(editors) > 1 else ", Ed.") if editors else ""
    )
    if names:
        o.add(names + ", ")
    title = _title(e)
    year = e.year
    month = e.get("month")
    date = (
        f"{month[:3]}. {year}"
        if (month and year and len(month) > 3)
        else (f"{month} {year}".strip() if month else year)
    )
    if t == "article":
        o.add(f"“{title},” ")
        container = _journal(e)
        if container:
            o.add(container, italic=True)
            o.add(", ")
        if e.get("volume"):
            o.add(f"vol. {e.get('volume')}, ")
        num = e.get("number") or e.get("issue")
        if num:
            o.add(f"no. {num}, ")
        if e.get("pages"):
            o.add(f"{_pp(e.get('pages'))} {_pages(e.get('pages'))}, ")
        o.add(f"{date}." if date else "")
    elif t in ("book", "booklet", "proceedings", "manual", "collection"):
        o.add(title, italic=True)
        o.add(", ")
        if e.get("edition"):
            o.add(f"{_edition(e)} ")
        addr = e.get("address") or e.get("location")
        pub = e.get("publisher") or e.get("organization")
        if addr and pub:
            o.add(f"{addr}: {pub}, ")
        elif pub:
            o.add(f"{pub}, ")
        o.add(f"{year}." if year else "")
    elif t in ("inproceedings", "incollection", "inbook", "conference"):
        o.add(f"“{title},” in ")
        o.add(_title(e, "booktitle") or _title(e, "maintitle"), italic=True)
        o.add(", ")
        if t == "incollection" and editors:
            o.add(_ieee_names(editors) + (", Eds. " if len(editors) > 1 else ", Ed. "))
        o.add(f"{year}" if year else "")
        if e.get("pages"):
            o.add(f", {_pp(e.get('pages'))} {_pages(e.get('pages'))}")
        o.add(".")
    elif t in ("phdthesis", "mastersthesis", "thesis"):
        kind = _thesis_kind(e, "Ph.D. dissertation", "M.S. thesis")
        school = e.get("school") or e.get("institution")
        o.add(f"“{title},” {kind}, {school + ', ' if school else ''}{year}.")
    elif t in ("techreport", "report"):
        inst = e.get("institution")
        num = e.get("number")
        o.add(
            f"“{title},” {inst + ', ' if inst else ''}"
            f"{'Tech. Rep. ' + num + ', ' if num else ''}{year}."
        )
    else:
        o.add(f"“{title},” " if title else "")
        how = e.get("howpublished") or e.get("publisher")
        if how:
            o.add(f"{how}, ")
        o.add(f"{year}." if year else "")
        if e.get("note"):
            o.add(f" {e.get('note')}.")
    link = _doi_url(e)
    if link:
        if e.get("doi"):
            o.add(" doi: ")
            o.link(link[0], _clean_doi(e))
        else:
            o.add(" [Online]. Available: ")
            o.link(*link)
    _strip_trailing(o)
    return o.parts


def _strip_trailing(o: _Out) -> None:
    while o.parts and isinstance(o.parts[-1], Text) and not o.parts[-1].text.strip():
        o.parts.pop()
    if o.parts and isinstance(o.parts[-1], Text):
        txt = o.parts[-1].text.rstrip()
        txt = re.sub(r",\s*$", ".", txt)
        o.parts[-1].text = txt
