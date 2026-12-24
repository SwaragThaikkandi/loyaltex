"""A small, forgiving BibTeX parser (``@string``, ``#`` concatenation, braces, quotes)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from ..latex.plain import to_plain

_MONTHS = {
    "jan": "January",
    "feb": "February",
    "mar": "March",
    "apr": "April",
    "may": "May",
    "jun": "June",
    "jul": "July",
    "aug": "August",
    "sep": "September",
    "oct": "October",
    "nov": "November",
    "dec": "December",
}
_ISO_DATE = re.compile(r"\d{4}-(\d{2})(?:-(\d{2}))?$", re.A)
_PUBSTATES = {
    "inpress": "in press",
    "forthcoming": "in press",
    "inpreparation": "in preparation",
    "submitted": "submitted",
    "prepublished": "advance online publication",
}
_NAME_CHARS = re.compile(r"[A-Za-z0-9_:\-+./'!?&*@]+")
_ENTRY_RE = re.compile(r"@\s*([A-Za-z]+)\s*([{(])")
_KEY_RE = re.compile(r"[^,\s}]*")
_DIGITS_RE = re.compile(r"\d+")


@dataclass(slots=True)
class Person:
    first: str = ""
    last: str = ""
    von: str = ""
    jr: str = ""
    corporate: bool = False
    others: bool = False  # the literal "others" -> et al.

    @property
    def last_full(self) -> str:
        return f"{self.von} {self.last}".strip()

    def initials(self) -> str:
        out = []
        for word in self.first.split():
            pieces = word.split("-")
            inits = []
            for p in pieces:
                p = p.strip(".")
                if p:
                    inits.append(p[0].upper() + ".")
            out.append("-".join(inits))
        return " ".join(x for x in out if x)


@dataclass(slots=True)
class Entry:
    key: str
    type: str
    fields: dict[str, str] = field(default_factory=dict)
    order: int = 0

    def raw(self, name: str) -> str:
        return self.fields.get(name, "")

    def get(self, name: str) -> str:
        """Field value converted to plain Unicode text ('' if missing)."""
        v = self.fields.get(name)
        if not v:
            return ""
        return to_plain(v)

    def persons(self, name: str = "author") -> list[Person]:
        v = self.fields.get(name, "")
        return parse_names(v) if v else []

    @property
    def year(self) -> str:
        y = self.get("year")
        if not y:
            d = self.get("date")
            y = d[:4] if d else _PUBSTATES.get(self.get("pubstate").lower(), "")
        return y

    @property
    def month_day(self) -> str:
        """``March 2`` or ``March`` from ``date`` (ISO) or ``month``; '' if unknown."""
        m = _ISO_DATE.match(self.get("date"))
        if m:
            month, day = int(m.group(1)), int(m.group(2) or 0)
        else:
            name = self.get("month")
            if not name.isdecimal():
                return _MONTHS.get(name[:3].lower(), "") if len(name.split()) == 1 else name
            month, day = int(name[:4]), 0
        if not 1 <= month <= 12:
            return ""
        return list(_MONTHS.values())[month - 1] + (f" {day}" if 1 <= day <= 31 else "")


class BibParseError(ValueError):
    pass


def parse_bibtex(text: str, strings: dict[str, str] | None = None) -> dict[str, Entry]:
    """Parse BibTeX source into ``{key: Entry}`` (first definition of a key wins)."""
    macros = dict(_MONTHS)
    if strings:
        macros.update(strings)
    entries: dict[str, Entry] = {}
    i = 0
    n = len(text)
    order = 0
    while True:
        at = text.find("@", i)
        if at < 0:
            break
        m = _ENTRY_RE.match(text, at)
        if not m:
            i = at + 1
            continue
        etype = m.group(1).lower()
        close = "}" if m.group(2) == "{" else ")"
        j = m.end()
        if etype == "comment":
            i = _skip_balanced(text, j, m.group(2), close)
            continue
        if etype == "preamble":
            i = _skip_balanced(text, j, m.group(2), close)
            continue
        if etype == "string":
            j = _ws(text, j)
            nm = _NAME_CHARS.match(text, j)
            if not nm:
                i = j
                continue
            name = nm.group().lower()
            j = _ws(text, nm.end())
            if j < n and text[j] == "=":
                value, j = _value(text, _ws(text, j + 1), macros)
                macros[name] = value
            j = _ws(text, j)
            i = j + 1 if j < n and text[j] == close else j
            continue
        # regular entry
        j = _ws(text, j)
        km = _KEY_RE.match(text, j)
        key = km.group() if km else ""
        j = _ws(text, km.end() if km else j)
        fields: dict[str, str] = {}
        if j < n and text[j] == ",":
            j += 1
        while j < n:
            j = _ws(text, j)
            if j >= n:
                break
            if text[j] == close:
                j += 1
                break
            if text[j] == ",":
                j += 1
                continue
            fm = _NAME_CHARS.match(text, j)
            if not fm:
                j += 1
                continue
            fname = fm.group().lower()
            j = _ws(text, fm.end())
            if j < n and text[j] == "=":
                value, j = _value(text, _ws(text, j + 1), macros)
                fields[fname] = value
        i = j
        if key and key not in entries:
            entries[key] = Entry(key, etype, fields, order)
            order += 1
    return entries


def _ws(text: str, j: int) -> int:
    n = len(text)
    while j < n:
        c = text[j]
        if c in " \t\r\n":
            j += 1
        elif c == "%":
            nl = text.find("\n", j)
            j = n if nl < 0 else nl + 1
        else:
            break
    return j


def _skip_balanced(text: str, j: int, open_c: str, close_c: str) -> int:
    depth = 1
    n = len(text)
    while j < n and depth:
        c = text[j]
        if c == open_c:
            depth += 1
        elif c == close_c:
            depth -= 1
        j += 1
    return j


def _value(text: str, j: int, macros: dict[str, str]) -> tuple[str, int]:
    parts: list[str] = []
    n = len(text)
    while j < n:
        c = text[j]
        if c == "{":
            k = _skip_balanced(text, j + 1, "{", "}")
            parts.append(text[j + 1 : k - 1])
            j = k
        elif c == '"':
            k = j + 1
            depth = 0
            while k < n:
                ch = text[k]
                if ch == "{":
                    depth += 1
                elif ch == "}":
                    depth -= 1
                elif ch == '"' and depth == 0 and text[k - 1] != "\\":
                    break
                k += 1
            parts.append(text[j + 1 : k])
            j = k + 1
        elif c.isdigit():
            m = _DIGITS_RE.match(text, j)
            if m is None:  # pragma: no cover - guarded by isdigit()
                break
            parts.append(m.group())
            j = m.end()
        else:
            m = _NAME_CHARS.match(text, j)
            if not m:
                break
            parts.append(macros.get(m.group().lower(), m.group()))
            j = m.end()
        j = _ws(text, j)
        if j < n and text[j] == "#":
            j = _ws(text, j + 1)
            continue
        break
    return re.sub(r"\s+", " ", "".join(parts)).strip(), j


# ---------------------------------------------------------------------------
# Names
# ---------------------------------------------------------------------------


def _split_depth0(s: str, sep: re.Pattern[str]) -> list[str]:
    out: list[str] = []
    depth = 0
    start = 0
    i = 0
    n = len(s)
    while i < n:
        c = s[i]
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
        elif depth == 0:
            m = sep.match(s, i)
            if m:
                out.append(s[start:i])
                start = i = m.end()
                continue
        i += 1
    out.append(s[start:])
    return out


_AND = re.compile(r"\s+and\s+", re.I)
_COMMA = re.compile(r",")
_SPACE = re.compile(r"\s+")


def parse_names(value: str) -> list[Person]:
    """Parse a BibTeX ``author``/``editor`` field into :class:`Person` objects."""
    people = []
    for raw in _split_depth0(value.strip(), _AND):
        raw = raw.strip()
        if not raw:
            continue
        if raw.lower() == "others":
            people.append(Person(others=True))
            continue
        people.append(_parse_name(raw))
    return people


def _parse_name(raw: str) -> Person:
    if raw.startswith("{") and raw.endswith("}") and _balanced_outer(raw):
        return Person(last=to_plain(raw[1:-1]), corporate=True)
    commas = [p.strip() for p in _split_depth0(raw, _COMMA)]
    if len(commas) >= 3:
        vonlast, jr, first = commas[0], commas[1], ", ".join(commas[2:])
        von, last = _split_von(vonlast)
        return Person(to_plain(first), to_plain(last), to_plain(von), to_plain(jr))
    if len(commas) == 2:
        von, last = _split_von(commas[0])
        return Person(to_plain(commas[1]), to_plain(last), to_plain(von))
    words = [w for w in _split_depth0(raw, _SPACE) if w]
    if len(words) == 1:
        return Person(last=to_plain(words[0]))
    # First von Last
    last_idx = len(words) - 1
    von_start = None
    for idx in range(len(words) - 1):
        if _is_lower(words[idx]) and idx > 0:
            von_start = idx
            break
    if von_start is None:
        first_words = words[:last_idx]
        von_words: list[str] = []
    else:
        first_words = words[:von_start]
        von_words = words[von_start:last_idx]
    return Person(
        to_plain(" ".join(first_words)), to_plain(words[last_idx]), to_plain(" ".join(von_words))
    )


def _balanced_outer(s: str) -> bool:
    depth = 0
    for i, c in enumerate(s):
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0 and i != len(s) - 1:
                return False
    return True


def _is_lower(word: str) -> bool:
    for c in word:
        if c.isalpha():
            return c.islower()
        if c == "{":
            return False
    return False


def _split_von(s: str) -> tuple[str, str]:
    words = [w for w in _split_depth0(s, _SPACE) if w]
    if len(words) <= 1:
        return "", s
    von = []
    i = 0
    while i < len(words) - 1 and _is_lower(words[i]):
        von.append(words[i])
        i += 1
    return " ".join(von), " ".join(words[i:])
