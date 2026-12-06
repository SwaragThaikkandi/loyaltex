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
from collections.abc import Callable
from dataclasses import dataclass

from ..model import BibItem, Cite, Document, Inline, Link, Style, Text
from .bibtex import Entry, Person

_ITALIC = Style(italic=True)
_PLAIN = Style()

_AUTHORYEAR_STYLES = frozenset(
    "apalike apacite apa apa6 apa7 chicago chicagoa harvard agsm dcu kluwer jfm ametsoc "
    "authordate1 authordate2 authordate3 authordate4 elsarticle-harv spbasic aer aea "
    "plainnat abbrvnat unsrtnat newapa named astron mla econ econometrica".split()
)
_NATBIB_NUMERIC_CAPABLE = frozenset({"plainnat", "abbrvnat", "unsrtnat"})
_SORTED_NUMERIC = frozenset(
    "plain abbrv siam acm amsplain plainurl abbrvurl plainnat abbrvnat ieeetr_sorted "
    "abbrvdin plaindin".split()
)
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
            keys.sort(key=lambda k: _sort_key(entries[k]))
        auth = {k: short_authors(_people(entries[k])) or entries[k].get("title") or k for k in keys}
        year = {k: entries[k].year or "n.d." for k in keys}
        if self.family == "authoryear":
            groups: dict[tuple[str, str], list[str]] = {}
            for k in keys:
                groups.setdefault((auth[k], year[k]), []).append(k)
            for members in groups.values():
                if len(members) > 1:
                    for i, k in enumerate(members):
                        year[k] = year[k] + chr(97 + i)
        alpha_seen: dict[str, int] = {}
        for i, k in enumerate(keys, start=1):
            e = entries[k]
            if self.family == "alpha":
                lab = alpha_label(e)
                cnt = alpha_seen.get(lab, 0)
                alpha_seen[lab] = cnt + 1
                if cnt:
                    lab += chr(97 + cnt)
                cite_label = lab
                label = f"[{lab}]"
            elif self.family == "numeric":
                cite_label = str(i)
                label = f"[{i}]"
            else:
                cite_label = ""
                label = ""
            inl = format_apa(e, year[k]) if self.family == "authoryear" else format_ieee(e)
            rec = _Rec(k, i, label, cite_label, auth[k], year[k], inl)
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
        keys = c.keys
        mode = c.mode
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
                out.append(Segment(e.get("title") if e else k, k if k in self.recs else None))
            return out
        if self.numeric:
            return self._cite_numeric(keys, mode, c.pre, c.post)
        return self._cite_authoryear(keys, mode, c.pre, c.post)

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
            for i, k in enumerate(found):
                if i:
                    out.append(Segment(", "))
                out.append(Segment(self.recs[k].cite_label, k))
            for k in keys:
                if k not in self.recs:
                    if found or out[-1].text not in ("[", ""):
                        out.append(Segment(", "))
                    out.append(self._missing(k))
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
            elif mode == "author":
                out.append(Segment(rec.auth, k))
            elif mode == "year":
                out.append(Segment(rec.year or rec.cite_label, k))
            else:  # num
                out.append(Segment(rec.cite_label, k))
        return out

    def _cite_authoryear(self, keys: list[str], mode: str, pre: str, post: str) -> list[Segment]:
        if mode == "cite":
            mode = "t_noparen" if self.biblatex else "t"
        out: list[Segment] = []
        if mode in ("p", "p_noparen"):
            paren = mode == "p"
            if paren:
                out.append(Segment("("))
            if pre:
                out.append(Segment(pre + " "))
            for i, k in enumerate(keys):
                if i:
                    out.append(Segment("; "))
                rec = self.recs.get(k)
                if rec is None:
                    out.append(self._missing(k))
                    continue
                out.append(Segment(f"{_amp(rec.auth)}, {rec.year}", k))
            if post:
                out.append(Segment(", " + post))
            if paren:
                out.append(Segment(")"))
            return out
        if mode == "yearpar":
            out.append(Segment("("))
        for i, k in enumerate(keys):
            if i:
                out.append(Segment("; " if mode == "yearpar" else ", "))
            rec = self.recs.get(k)
            if rec is None:
                out.append(self._missing(k))
                continue
            last = i == len(keys) - 1
            if mode == "t":
                extra = f", {post}" if (post and last) else ""
                prefix = f"{pre} " if (pre and i == 0) else ""
                out.append(Segment(f"{rec.auth} ({prefix}{rec.year}{extra})", k))
            elif mode == "t_noparen":
                out.append(Segment(f"{rec.auth} {rec.year}", k))
            elif mode == "author":
                out.append(Segment(rec.auth, k))
            elif mode in ("year", "yearpar"):
                out.append(Segment(rec.year, k))
            else:  # num
                out.append(Segment(str(rec.number), k))
        if mode == "yearpar":
            if post:
                out.append(Segment(", " + post))
            out.append(Segment(")"))
        return out


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _people(e: Entry) -> list[Person]:
    return e.persons("author") or e.persons("editor")


def _amp(auth: str) -> str:
    return auth.replace(" and ", " & ")


def short_authors(people: list[Person]) -> str:
    names = [p.last_full for p in people if not p.others]
    etal = any(p.others for p in people)
    if not names:
        return ""
    if len(names) == 1 and not etal:
        return names[0]
    if len(names) == 2 and not etal:
        return f"{names[0]} and {names[1]}"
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


def _sort_key(e: Entry) -> tuple[str, str, str]:
    people = _people(e)
    names = " ".join(f"{p.last} {p.first}" for p in people).lower() or e.get("title").lower()
    return (names, e.year, e.get("title").lower())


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
    url = e.get("url")
    if url:
        return (url, url)
    return None


def _apa_names(people: list[Person]) -> str:
    names = []
    for p in people:
        if p.others:
            continue
        if p.corporate:
            names.append(p.last)
            continue
        ini = p.initials()
        last = p.last_full + (f", {p.jr}" if p.jr else "")
        names.append(f"{last}, {ini}" if ini else last)
    etal = any(p.others for p in people)
    if not names:
        return ""
    if len(names) > 20:
        names = [*names[:19], "…", names[-1]]
    if etal:
        return ", ".join(names) + ", et al."
    if len(names) == 1:
        return names[0]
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


def format_apa(e: Entry, year: str) -> list[Inline]:
    o = _Out()
    t = e.type
    people = e.persons("author")
    editors = e.persons("editor")
    if people:
        _sentence(o, _apa_names(people))
    elif editors:
        _sentence(o, _apa_names(editors) + (" (Eds.)" if len(editors) > 1 else " (Ed.)"))
    o.add(f"({year}). ")
    title = e.get("title")
    container = e.get("journal") or e.get("journaltitle")
    if t == "article":
        _sentence(o, title)
        if container:
            o.add(container, italic=True)
            vol = e.get("volume")
            num = e.get("number") or e.get("issue")
            if vol:
                o.add(", ")
                o.add(vol, italic=True)
            if num:
                o.add(f"({num})")
            pages = e.get("pages")
            if pages:
                o.add(f", {_pages(pages)}")
            o.add(". ")
    elif t in ("book", "booklet", "proceedings", "manual", "collection"):
        o.add(title, italic=True)
        ed = e.get("edition")
        if ed:
            o.add(f" ({ed} ed.)")
        o.add(". ")
        _sentence(o, e.get("publisher") or e.get("organization"))
    elif t in ("inproceedings", "incollection", "inbook", "conference"):
        _sentence(o, title)
        book = e.get("booktitle") or e.get("maintitle")
        if book:
            o.add("In ")
            if people and editors:
                o.add(_apa_names(editors) + (" (Eds.), " if len(editors) > 1 else " (Ed.), "))
            o.add(book, italic=True)
            pages = e.get("pages")
            if pages:
                o.add(f" ({_pp(pages)} {_pages(pages)})")
            o.add(". ")
        _sentence(o, e.get("publisher") or e.get("organization"))
    elif t in ("phdthesis", "mastersthesis", "thesis"):
        o.add(title, italic=True)
        kind = (
            "Doctoral dissertation"
            if t == "phdthesis"
            else ("Master's thesis" if t == "mastersthesis" else (e.get("type") or "Thesis"))
        )
        school = e.get("school") or e.get("institution")
        o.add(f" [{kind}{', ' + school if school else ''}]. ")
    elif t in ("techreport", "report"):
        o.add(title, italic=True)
        num = e.get("number")
        if num:
            o.add(f" ({e.get('type') or 'Report'} No. {num})")
        o.add(". ")
        _sentence(o, e.get("institution"))
    else:
        o.add(title, italic=True)
        o.add(". ")
        _sentence(o, e.get("howpublished") or e.get("publisher") or e.get("eprint"))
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
    title = e.get("title")
    year = e.year
    month = e.get("month")
    date = (
        f"{month[:3]}. {year}"
        if (month and year and len(month) > 3)
        else (f"{month} {year}".strip() if month else year)
    )
    if t == "article":
        o.add(f"“{title},” ")
        container = e.get("journal") or e.get("journaltitle")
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
            o.add(f"{e.get('edition')} ed. ")
        addr = e.get("address") or e.get("location")
        pub = e.get("publisher") or e.get("organization")
        if addr and pub:
            o.add(f"{addr}: {pub}, ")
        elif pub:
            o.add(f"{pub}, ")
        o.add(f"{year}." if year else "")
    elif t in ("inproceedings", "incollection", "inbook", "conference"):
        o.add(f"“{title},” in ")
        o.add(e.get("booktitle") or e.get("maintitle") or "", italic=True)
        o.add(", ")
        if t == "incollection" and editors:
            o.add(_ieee_names(editors) + (", Eds. " if len(editors) > 1 else ", Ed. "))
        o.add(f"{year}" if year else "")
        if e.get("pages"):
            o.add(f", {_pp(e.get('pages'))} {_pages(e.get('pages'))}")
        o.add(".")
    elif t in ("phdthesis", "mastersthesis", "thesis"):
        kind = (
            "Ph.D. dissertation"
            if t == "phdthesis"
            else ("M.S. thesis" if t == "mastersthesis" else (e.get("type") or "Thesis"))
        )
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
