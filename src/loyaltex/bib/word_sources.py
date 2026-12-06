"""Export BibTeX entries as Word's own bibliography *sources* (``customXml``).

Word keeps a document's references in a custom XML part using the Office Open XML
bibliography schema (namespace :data:`NS`).
Writing that part means every reference shows up in
*References > Manage Sources* in Word, so co-authors who live in Word can keep
citing the same sources with *Insert Citation*.
"""

from __future__ import annotations

import uuid

from ..xmlutil import esc
from .bibtex import Entry, Person

NS = (
    "http://schemas.openxmlformats.org/officeDocument/2006/bibliography"  # DevSkim: ignore DS137138
)
_GUID_NS = uuid.UUID("6f1f4c3e-6c4b-4f7e-9a45-1b8f0d2c7a10")

_TYPE_MAP = {
    "article": "JournalArticle",
    "book": "Book",
    "booklet": "Book",
    "manual": "Book",
    "proceedings": "ConferenceProceedings",
    "inproceedings": "ConferenceProceedings",
    "conference": "ConferenceProceedings",
    "incollection": "BookSection",
    "inbook": "BookSection",
    "phdthesis": "Report",
    "mastersthesis": "Report",
    "thesis": "Report",
    "techreport": "Report",
    "report": "Report",
    "online": "InternetSite",
    "electronic": "InternetSite",
    "www": "InternetSite",
    "patent": "Patent",
}

_FIELD_MAP = (
    ("title", "Title"),
    ("year", "Year"),
    ("month", "Month"),
    ("volume", "Volume"),
    ("pages", "Pages"),
    ("publisher", "Publisher"),
    ("address", "City"),
    ("edition", "Edition"),
    ("doi", "DOI"),
    ("url", "URL"),
    ("isbn", "StandardNumber"),
    ("issn", "StandardNumber"),
    ("chapter", "ChapterNumber"),
    ("note", "Comments"),
)


def _name_list(people: list[Person]) -> str:
    persons = []
    for p in people:
        if p.others or p.corporate:
            continue
        first, _, middle = p.first.partition(" ")
        xml = f"<b:Last>{esc(p.last_full)}</b:Last>"
        if first:
            xml += f"<b:First>{esc(first)}</b:First>"
        if middle:
            xml += f"<b:Middle>{esc(middle)}</b:Middle>"
        persons.append(f"<b:Person>{xml}</b:Person>")
    return "".join(persons)


def _role(tag: str, people: list[Person]) -> str:
    if not people:
        return ""
    corp = [p for p in people if p.corporate]
    if corp and len(corp) == len([p for p in people if not p.others]):
        return f"<b:{tag}><b:Corporate>{esc(corp[0].last)}</b:Corporate></b:{tag}>"
    names = _name_list(people)
    if not names:
        return ""
    return f"<b:{tag}><b:NameList>{names}</b:NameList></b:{tag}>"


def source_xml(e: Entry) -> str:
    stype = _TYPE_MAP.get(e.type, "Misc")
    guid = "{" + str(uuid.uuid5(_GUID_NS, e.key)).upper() + "}"
    parts = [
        f"<b:Tag>{esc(e.key)}</b:Tag>",
        f"<b:SourceType>{stype}</b:SourceType>",
        f"<b:Guid>{guid}</b:Guid>",
    ]
    roles = _role("Author", e.persons("author")) + _role("Editor", e.persons("editor"))
    if roles:
        parts.append(f"<b:Author>{roles}</b:Author>")
    seen: set[str] = set()
    for bib, word in _FIELD_MAP:
        val = e.get(bib)
        if val and word not in seen:
            seen.add(word)
            parts.append(f"<b:{word}>{esc(val)}</b:{word}>")
    container = e.get("journal") or e.get("journaltitle")
    if container:
        parts.append(f"<b:JournalName>{esc(container)}</b:JournalName>")
    num = e.get("number") or e.get("issue")
    if num:
        parts.append(f"<b:Issue>{esc(num)}</b:Issue>")
    book = e.get("booktitle")
    if book:
        tag = "ConferenceName" if stype == "ConferenceProceedings" else "BookTitle"
        parts.append(f"<b:{tag}>{esc(book)}</b:{tag}>")
    inst = e.get("school") or e.get("institution")
    if inst:
        parts.append(f"<b:Institution>{esc(inst)}</b:Institution>")
    if e.type in ("phdthesis", "mastersthesis", "thesis"):
        kind = "PhD thesis" if e.type == "phdthesis" else "Master's thesis"
        parts.append(f"<b:ThesisType>{esc(kind)}</b:ThesisType>")
    return "<b:Source>" + "".join(parts) + "</b:Source>"


def sources_part(entries: list[Entry], numeric: bool) -> str:
    """Return the complete ``customXml/item1.xml`` document."""
    if numeric:
        sel, name, ver = "\\IEEE2006OfficeOnline.xsl", "IEEE", "2006"
    else:
        sel, name, ver = "\\APASixthEditionOfficeOnline.xsl", "APA", "6"
    body = "".join(source_xml(e) for e in entries)
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        f'<b:Sources xmlns:b="{NS}" xmlns="{NS}" SelectedStyle="{esc(sel)}" '
        f'StyleName="{name}" Version="{ver}">{body}</b:Sources>'
    )


def item_props(guid: str) -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8" standalone="no"?>\n'
        '<ds:datastoreItem ds:itemID="' + guid + '" '
        'xmlns:ds="http://schemas.openxmlformats.org/officeDocument/2006/customXml">'  # DevSkim: ignore DS137138
        f'<ds:schemaRefs><ds:schemaRef ds:uri="{NS}"/></ds:schemaRefs></ds:datastoreItem>'
    )
