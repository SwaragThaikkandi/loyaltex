"""Static or lightly-parameterised OOXML parts (styles, numbering, settings...)."""

from __future__ import annotations

from ..model import Apa
from ..xmlutil import attr, esc, t_elem

# XML namespace names are identifiers, not addresses: nothing is ever fetched from them,
# and Word only accepts these exact http:// strings. DevSkim's insecure-URL rule
# (DS137138) is therefore suppressed on each namespace line, here and elsewhere.
W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"  # DevSkim: ignore DS137138
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"  # DevSkim: ignore DS137138
M_NS = "http://schemas.openxmlformats.org/officeDocument/2006/math"  # DevSkim: ignore DS137138
PKG_REL_NS = (
    "http://schemas.openxmlformats.org/package/2006/relationships"  # DevSkim: ignore DS137138
)
REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/"  # DevSkim: ignore DS137138
XML_DECL = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'

DOC_NS = (
    f'xmlns:w="{W_NS}" xmlns:r="{R_NS}" xmlns:m="{M_NS}" '
    'xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing" '  # DevSkim: ignore DS137138
    'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '  # DevSkim: ignore DS137138
    'xmlns:pic="http://schemas.openxmlformats.org/drawingml/2006/picture"'  # DevSkim: ignore DS137138
)

# Numbering ids used by styles and the writer
NUM_HEADINGS = 1
NUM_APPENDIX = 2
NUM_BULLETS = 3
ABS_HEADINGS = 0
ABS_APPENDIX = 1
ABS_BULLETS = 2
ABS_ENUM = 3


def content_types(
    media_exts: set[str],
    has_footnotes: bool,
    has_sources: bool,
    has_footer: bool = True,
    headers: list[str] | None = None,
) -> str:
    defaults = [
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>',
        '<Default Extension="xml" ContentType="application/xml"/>',
    ]
    types = {
        "png": "image/png",
        "jpeg": "image/jpeg",
        "gif": "image/gif",
        "bmp": "image/bmp",
        "svg": "image/svg+xml",
    }
    for ext in sorted(media_exts):
        defaults.append(
            f'<Default Extension="{ext}" ContentType="{types.get(ext, "application/octet-stream")}"/>'
        )
    wml = "application/vnd.openxmlformats-officedocument.wordprocessingml."
    overrides = [
        ("/word/document.xml", wml + "document.main+xml"),
        ("/word/styles.xml", wml + "styles+xml"),
        ("/word/settings.xml", wml + "settings+xml"),
        ("/word/numbering.xml", wml + "numbering+xml"),
        ("/word/fontTable.xml", wml + "fontTable+xml"),
        ("/docProps/core.xml", "application/vnd.openxmlformats-package.core-properties+xml"),
        (
            "/docProps/app.xml",
            "application/vnd.openxmlformats-officedocument.extended-properties+xml",
        ),
    ]
    overrides += [(f"/word/{name}", wml + "header+xml") for name in headers or []]
    if has_footer:
        overrides.append(("/word/footer1.xml", wml + "footer+xml"))
    if has_footnotes:
        overrides.append(("/word/footnotes.xml", wml + "footnotes+xml"))
    if has_sources:
        overrides.append(
            (
                "/customXml/itemProps1.xml",
                "application/vnd.openxmlformats-officedocument.customXmlProperties+xml",
            )
        )
    body = "".join(defaults) + "".join(
        f'<Override PartName="{p}" ContentType="{c}"/>' for p, c in overrides
    )
    return (
        XML_DECL
        + '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'  # DevSkim: ignore DS137138
        f"{body}</Types>"
    )


def root_rels() -> str:
    return (
        XML_DECL + f'<Relationships xmlns="{PKG_REL_NS}">'
        f'<Relationship Id="rId1" Type="{REL}officeDocument" Target="word/document.xml"/>'
        '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/'  # DevSkim: ignore DS137138
        'relationships/metadata/core-properties" Target="docProps/core.xml"/>'
        f'<Relationship Id="rId3" Type="{REL}extended-properties" Target="docProps/app.xml"/>'
        "</Relationships>"
    )


def rels_xml(rels: list[tuple[str, str, str, bool]]) -> str:
    """``rels`` = [(id, type-suffix, target, external)]."""
    items = []
    for rid, typ, target, external in rels:
        mode = ' TargetMode="External"' if external else ""
        full = typ if typ.startswith("http") else REL + typ
        items.append(f'<Relationship Id="{rid}" Type="{full}" Target="{attr(target)}"{mode}/>')
    return XML_DECL + f'<Relationships xmlns="{PKG_REL_NS}">' + "".join(items) + "</Relationships>"


def core_props(title: str, creator: str, keywords: str, created: str | None) -> str:
    parts = []
    if title:
        parts.append(f"<dc:title>{esc(title)}</dc:title>")
    if creator:
        parts.append(f"<dc:creator>{esc(creator)}</dc:creator>")
    if keywords:
        parts.append(f"<cp:keywords>{esc(keywords)}</cp:keywords>")
    if created:
        parts.append(f'<dcterms:created xsi:type="dcterms:W3CDTF">{created}</dcterms:created>')
        parts.append(f'<dcterms:modified xsi:type="dcterms:W3CDTF">{created}</dcterms:modified>')
    return (
        XML_DECL
        + '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '  # DevSkim: ignore DS137138
        'xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" '  # DevSkim: ignore DS137138
        'xmlns:dcmitype="http://purl.org/dc/dcmitype/" '  # DevSkim: ignore DS137138
        'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'  # DevSkim: ignore DS137138
         + "".join(parts) + "</cp:coreProperties>"
    )


def app_props() -> str:
    return (
        XML_DECL
        + '<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties" '  # DevSkim: ignore DS137138
        'xmlns:vt="http://schemas.openxmlformats.org/officeDocument/2006/docPropsVTypes">'  # DevSkim: ignore DS137138
        "<Application>loyaltex</Application><DocSecurity>0</DocSecurity></Properties>"
    )


def font_table(fonts: list[str]) -> str:
    items = "".join(f'<w:font w:name="{attr(f)}"/>' for f in dict.fromkeys(fonts))
    return XML_DECL + f'<w:fonts xmlns:w="{W_NS}">{items}</w:fonts>'


def settings(math_font: str, has_footnotes: bool, update_fields: bool) -> str:
    fn = (
        '<w:footnotePr><w:footnote w:id="-1"/><w:footnote w:id="0"/></w:footnotePr>'
        if has_footnotes
        else ""
    )
    upd = '<w:updateFields w:val="true"/>' if update_fields else ""
    return (
        XML_DECL + f'<w:settings xmlns:w="{W_NS}" xmlns:m="{M_NS}">'
        '<w:zoom w:percent="100"/>'
        '<w:defaultTabStop w:val="720"/>'
        '<w:characterSpacingControl w:val="doNotCompress"/>'
        f"{upd}{fn}"
        '<w:compat><w:compatSetting w:name="compatibilityMode" '
        'w:uri="http://schemas.microsoft.com/office/word" w:val="15"/>'  # DevSkim: ignore DS137138
        '<w:compatSetting w:name="overrideTableStyleFontSizeAndJustification" '
        'w:uri="http://schemas.microsoft.com/office/word" w:val="1"/>'  # DevSkim: ignore DS137138
        '<w:compatSetting w:name="enableOpenTypeFeatures" '
        'w:uri="http://schemas.microsoft.com/office/word" w:val="1"/>'  # DevSkim: ignore DS137138
        '<w:compatSetting w:name="doNotFlipMirrorIndents" '
        'w:uri="http://schemas.microsoft.com/office/word" w:val="1"/></w:compat>'  # DevSkim: ignore DS137138
        f'<m:mathPr><m:mathFont m:val="{attr(math_font)}"/><m:brkBin m:val="before"/>'
        '<m:brkBinSub m:val="--"/><m:smallFrac m:val="0"/><m:dispDef/>'
        '<m:lMargin m:val="0"/><m:rMargin m:val="0"/><m:defJc m:val="centerGroup"/>'
        '<m:wrapIndent m:val="1440"/><m:intLim m:val="subSup"/><m:naryLim m:val="undOvr"/>'
        "</m:mathPr>"
        '<w:decimalSymbol w:val="."/><w:listSeparator w:val=","/>'
        "</w:settings>"
    )


def _style(
    sid: str,
    name: str,
    kind: str = "paragraph",
    based: str | None = None,
    nxt: str | None = None,
    ppr: str = "",
    rpr: str = "",
    extra: str = "",
    qformat: bool = True,
) -> str:
    parts = [f'<w:name w:val="{name}"/>']
    if based:
        parts.append(f'<w:basedOn w:val="{based}"/>')
    if nxt:
        parts.append(f'<w:next w:val="{nxt}"/>')
    parts.append(extra)
    if qformat:
        parts.append("<w:qFormat/>")
    if ppr:
        parts.append(f"<w:pPr>{ppr}</w:pPr>")
    if rpr:
        parts.append(f"<w:rPr>{rpr}</w:rPr>")
    return f'<w:style w:type="{kind}" w:styleId="{sid}">{"".join(parts)}</w:style>'


def styles(
    font: str,
    size_pt: float,
    mono: str = "Consolas",
    sans: str = "Calibri",
    link_color: str | None = None,
    line_spacing: float | None = None,
    apa: Apa | None = None,
    numbered: bool = True,
) -> str:
    """The style sheet; *line_spacing* is for the text, not for tables, captions and notes."""
    f = attr(font)
    line = int(240 * line_spacing) if line_spacing else 264
    hs = int(round(size_pt * 2))

    def sz(rel: float) -> str:
        v = int(round(size_pt * rel * 2))
        return f'<w:sz w:val="{v}"/><w:szCs w:val="{v}"/>'

    head = f'<w:rFonts w:ascii="{f}" w:hAnsi="{f}" w:eastAsia="{f}" w:cs="{f}"/>'
    heading_numpr = {
        1: '<w:numPr><w:numId w:val="1"/></w:numPr>',
        2: '<w:numPr><w:ilvl w:val="1"/><w:numId w:val="1"/></w:numPr>',
        3: '<w:numPr><w:ilvl w:val="2"/><w:numId w:val="1"/></w:numPr>',
    }
    hsizes = {1: 1.45, 2: 1.2, 3: 1.05, 4: 1.0, 5: 1.0, 6: 1.0}
    out = [
        XML_DECL + f'<w:styles xmlns:w="{W_NS}">',
        "<w:docDefaults><w:rPrDefault><w:rPr>"
        f'<w:rFonts w:ascii="{f}" w:hAnsi="{f}" w:eastAsia="{f}" w:cs="{f}"/>'
        f'<w:sz w:val="{hs}"/><w:szCs w:val="{hs}"/>'
        '<w:lang w:val="en-US" w:eastAsia="en-US" w:bidi="ar-SA"/></w:rPr></w:rPrDefault>'
        '<w:pPrDefault><w:pPr><w:spacing w:after="120" '
        f'w:line="{line}" w:lineRule="auto"/>'
        "</w:pPr></w:pPrDefault></w:docDefaults>",
        '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/>'
        "<w:qFormat/></w:style>",
        _style(
            "BodyText",
            "Body Text",
            based="Normal",
            ppr='<w:spacing w:after="0"/><w:ind w:firstLine="360"/><w:jc w:val="both"/>',
        ),
        _style(
            "FirstParagraph",
            "First Paragraph",
            based="BodyText",
            nxt="BodyText",
            ppr='<w:ind w:firstLine="0"/>',
        ),
        _style(
            "Compact",
            "Compact",
            based="Normal",
            ppr='<w:spacing w:before="20" w:after="20" w:line="240" w:lineRule="auto"/>',
        ),
        _style(
            "Title",
            "Title",
            based="Normal",
            nxt="Author",
            ppr='<w:keepNext/><w:spacing w:before="240" w:after="180"/><w:jc w:val="center"/>',
            rpr=head + sz(1.55),
        ),
        _style(
            "Author",
            "Author",
            based="Normal",
            nxt="Date",
            ppr='<w:keepNext/><w:spacing w:after="40"/><w:jc w:val="center"/>',
            rpr=sz(1.1),
        ),
        _style(
            "Date",
            "Date",
            based="Normal",
            nxt="BodyText",
            ppr='<w:spacing w:before="120" w:after="240"/><w:jc w:val="center"/>',
            rpr=sz(1.05),
        ),
        _style(
            "AbstractTitle",
            "Abstract Title",
            based="Normal",
            nxt="Abstract",
            ppr='<w:keepNext/><w:spacing w:before="120" w:after="60"/><w:jc w:val="center"/>',
            rpr="<w:b/><w:bCs/>" + sz(0.92),
        ),
        _style(
            "Abstract",
            "Abstract",
            based="Normal",
            ppr='<w:spacing w:after="60"/><w:ind w:left="720" w:right="720"/><w:jc w:val="both"/>',
            rpr=sz(0.92),
        ),
        _style(
            "Keywords", "Keywords", based="Abstract", ppr='<w:spacing w:before="60" w:after="240"/>'
        ),
    ]
    for lv in range(1, 7):
        ppr = (
            "<w:keepNext/><w:keepLines/>"
            + heading_numpr.get(lv, "")
            + f'<w:spacing w:before="{360 if lv == 1 else 240}" w:after="120"/>'
            + f'<w:outlineLvl w:val="{lv - 1}"/>'
        )
        rpr = "<w:b/><w:bCs/>" + ("<w:i/><w:iCs/>" if lv >= 4 else "") + sz(hsizes[lv])
        out.append(
            _style(
                f"Heading{lv}",
                f"heading {lv}",
                based="Normal",
                nxt="FirstParagraph",
                ppr=ppr,
                rpr=rpr,
            )
        )
    lc = f'<w:color w:val="{link_color}"/>' if link_color else ""
    out += [
        _style(
            "TOCHeading",
            "TOC Heading",
            based="Heading1",
            nxt="Normal",
            ppr='<w:numPr><w:ilvl w:val="0"/><w:numId w:val="0"/></w:numPr><w:outlineLvl w:val="9"/>',
        ),
        _style(
            "TOC1",
            "toc 1",
            based="Normal",
            nxt="Normal",
            ppr='<w:tabs><w:tab w:val="left" w:pos="440"/></w:tabs><w:spacing w:before="60" '
            'w:after="40"/>',
            rpr="<w:b/><w:bCs/>",
        ),
        _style(
            "TOC2",
            "toc 2",
            based="Normal",
            nxt="Normal",
            ppr='<w:tabs><w:tab w:val="left" w:pos="880"/></w:tabs><w:spacing w:after="20"/>'
            '<w:ind w:left="220"/>',
        ),
        _style(
            "TOC3",
            "toc 3",
            based="Normal",
            nxt="Normal",
            ppr='<w:tabs><w:tab w:val="left" w:pos="1320"/></w:tabs><w:spacing w:after="20"/>'
            '<w:ind w:left="440"/>',
        ),
        _style(
            "Caption",
            "caption",
            based="Normal",
            nxt="BodyText",
            ppr='<w:spacing w:before="120" w:after="240" w:line="264" w:lineRule="auto"/>'
            '<w:jc w:val="center"/>',
            rpr=sz(0.92),
        ),
        _style(
            "TableNote",
            "Table Note",
            based="Normal",
            nxt="BodyText",
            ppr='<w:spacing w:before="60" w:after="60" w:line="240" w:lineRule="auto"/>',
            rpr=sz(0.92),
        ),
        _style(
            "Quote",
            "Quote",
            based="Normal",
            nxt="BodyText",
            ppr='<w:spacing w:before="60" w:after="120"/><w:ind w:left="720" w:right="720"/>'
            '<w:jc w:val="both"/>',
        ),
        _style(
            "SourceCode",
            "Source Code",
            based="Normal",
            ppr='<w:spacing w:after="0" w:line="240" w:lineRule="auto"/>'
            '<w:shd w:val="clear" w:color="auto" w:fill="F4F4F4"/>',
            rpr=f'<w:rFonts w:ascii="{attr(mono)}" w:hAnsi="{attr(mono)}" w:cs="{attr(mono)}"/>'
            + sz(0.85),
        ),
        _style(
            "Equation",
            "Equation",
            based="Normal",
            ppr='<w:spacing w:before="120" w:after="120"/><w:jc w:val="center"/>',
        ),
        _style(
            "Bibliography",
            "Bibliography",
            based="Normal",
            ppr='<w:spacing w:after="80"/><w:ind w:left="720" w:hanging="720"/>'
            '<w:jc w:val="left"/>',
            rpr=sz(0.95),
        ),
        _style(
            "ListParagraph",
            "List Paragraph",
            based="Normal",
            ppr='<w:spacing w:after="60"/><w:contextualSpacing/><w:jc w:val="both"/>',
        ),
        _style(
            "FootnoteText",
            "footnote text",
            based="Normal",
            ppr='<w:spacing w:after="0" w:line="240" w:lineRule="auto"/><w:jc w:val="both"/>',
            rpr=sz(0.82),
        ),
        _style("Footer", "footer", based="Normal", ppr='<w:jc w:val="center"/>'),
        _style(
            "FootnoteReference",
            "footnote reference",
            kind="character",
            rpr='<w:vertAlign w:val="superscript"/>',
            qformat=False,
        ),
        _style(
            "Hyperlink",
            "Hyperlink",
            kind="character",
            rpr='<w:color w:val="0563C1"/><w:u w:val="single"/>',
            qformat=False,
        ),
        _style("CitationLink", "Citation Link", kind="character", rpr=lc),
        _style("CrossReference", "Cross Reference", kind="character", rpr=lc),
        (
            '<w:style w:type="table" w:default="1" w:styleId="TableNormal"><w:name w:val="Normal Table"/>'
            '<w:uiPriority w:val="99"/><w:semiHidden/><w:unhideWhenUsed/><w:tblPr><w:tblInd w:w="0" w:type="dxa"/>'
            '<w:tblCellMar><w:top w:w="0" w:type="dxa"/><w:left w:w="108" w:type="dxa"/>'
            '<w:bottom w:w="0" w:type="dxa"/><w:right w:w="108" w:type="dxa"/></w:tblCellMar></w:tblPr></w:style>'
        ),
        _style(
            "AcademicTable",
            "Academic Table",
            kind="table",
            based="TableNormal",
            extra="",
            ppr="",
            rpr=sz(0.95),
        ),
    ]
    if apa is not None:
        own = _apa_styles(apa, "".join(heading_numpr.values()) if numbered else "")
        out = [x for x in out if _style_id(x) not in own] + list(own.values())
    return "".join(out) + "</w:styles>"


def _style_id(xml: str) -> str:
    return xml.partition('w:styleId="')[2].partition('"')[0]


def _apa_styles(apa: Apa, heading_numpr: str) -> dict[str, str]:
    """The styles that the APA Publication Manual defines otherwise, by style id."""
    seventh = apa.edition >= 7
    bold, italic = "<w:b/><w:bCs/>", "<w:i/><w:iCs/>"
    title = bold if seventh else ""  # the sixth edition sets titles in regular type
    center, left = '<w:jc w:val="center"/>', '<w:jc w:val="left"/>'
    indent = f'<w:ind w:firstLine="{720 if apa.manuscript else 360}"/>'  # as in Body Text
    keep = "<w:keepNext/><w:keepLines/>"
    man = apa.manuscript
    gap = (
        '<w:spacing w:before="0" w:after="0"/>'
        if man
        else '<w:spacing w:before="160" w:after="60"/>'
    )
    # The lower headings start a paragraph of the text, so they are set like one
    run_in = '<w:spacing w:before="0" w:after="0"/>' + indent
    run_in += left if man else '<w:jc w:val="both"/>'
    levels = {
        1: (gap + center, bold),
        2: (gap + left, bold),
        3: (gap + left, bold + italic) if seventh else (run_in, bold),
        4: (run_in, bold) if seventh else (run_in, bold + italic),
        5: (run_in, bold + italic) if seventh else (run_in, italic),
        6: (run_in, italic),
    }
    numpr = heading_numpr.split("</w:numPr>")
    own = []
    for lv, (position, look) in levels.items():
        own.append(
            _style(
                f"Heading{lv}",
                f"heading {lv}",
                based="Normal",
                nxt="BodyText",
                ppr=keep
                + (numpr[lv - 1] + "</w:numPr>" if lv < len(numpr) else "")
                + position
                + f'<w:outlineLvl w:val="{lv - 1}"/>',
                rpr=look,
            )
        )

    def headline(sid: str, name: str) -> str:
        return _style(sid, name, based="Normal", nxt="BodyText", ppr=keep + gap + center, rpr=title)

    own += [
        headline("AppendixLabel", "Appendix Label"),
        headline("ReferencesTitle", "References Title"),
        _style(
            "AuthorNoteTitle",
            "Author Note Title",
            rpr=title,
            based="Normal",
            nxt="AuthorNote",
            ppr=keep + f'<w:spacing w:before="{1440 if man else 120}" w:after="0"/>' + center,
        ),
        _style("AuthorNote", "Author Note", based="BodyText"),
        _style(
            "Caption",
            "caption",
            based="Normal",
            nxt="BodyText",
            ppr='<w:spacing w:before="120" w:after="120"/>' + left,
        ),
    ]
    if man:  # everything is double-spaced, flush left and in one size
        own += [
            _style("BodyText", "Body Text", based="Normal", ppr=gap + indent + left),
            _style(
                "Title",
                "Title",
                based="Normal",
                nxt="Author",
                rpr=title,
                ppr='<w:keepNext/><w:spacing w:before="1920" w:after="480"/>' + center,
            ),
            headline("TextTitle", "Text Title"),
            _style("Author", "Author", based="Normal", ppr=gap + center),
            headline("AbstractTitle", "Abstract Title"),
            _style("Abstract", "Abstract", based="Normal", ppr=gap + left),
            _style("Keywords", "Keywords", based="Normal", ppr=gap + indent + left),
            _style("Compact", "Compact", based="Normal", ppr=gap + left),
            _style(
                "TableNote",
                "Table Note",
                based="Normal",
                nxt="BodyText",
                ppr='<w:spacing w:before="0" w:after="240"/>' + left,
            ),
            _style(
                "Quote",
                "Quote",
                based="Normal",
                nxt="BodyText",
                ppr=gap + '<w:ind w:left="720"/>' + left,
            ),
            _style("ListParagraph", "List Paragraph", based="Normal", ppr=gap + left),
            _style(
                "Bibliography",
                "Bibliography",
                based="Normal",
                ppr=gap + '<w:ind w:left="720" w:hanging="720"/>' + left,
            ),
            _style(
                "Header",
                "header",
                based="Normal",
                ppr='<w:spacing w:before="0" w:after="0" w:line="240" w:lineRule="auto"/>',
            ),
        ]
    return {_style_id(x): x for x in own}


def _lvl(
    ilvl: int,
    fmt: str,
    text: str,
    left: int,
    hanging: int,
    start: int = 1,
    pstyle: str | None = None,
    suffix: str | None = None,
    font: str | None = None,
) -> str:
    ps = f'<w:pStyle w:val="{pstyle}"/>' if pstyle else ""
    suff = f'<w:suff w:val="{suffix}"/>' if suffix else ""
    rpr = (
        f'<w:rPr><w:rFonts w:ascii="{font}" w:hAnsi="{font}" w:hint="default"/></w:rPr>'
        if font
        else ""
    )
    return (
        f'<w:lvl w:ilvl="{ilvl}"><w:start w:val="{start}"/><w:numFmt w:val="{fmt}"/>{ps}{suff}'
        f'<w:lvlText w:val="{attr(text)}"/><w:lvlJc w:val="left"/>'
        f'<w:pPr><w:ind w:left="{left}" w:hanging="{hanging}"/></w:pPr>{rpr}</w:lvl>'
    )


def _heading_abstract(aid: int, first_fmt: str, link: bool) -> str:
    lvls = []
    for i in range(9):
        if i < 6:
            text = ".".join(f"%{k + 1}" for k in range(i + 1))
            fmt = first_fmt if i == 0 else "decimal"
        else:
            text, fmt = "", "none"
        pstyle = f"Heading{i + 1}" if (link and i < 3) else None
        lvls.append(_lvl(i, fmt, text, 720, 720, pstyle=pstyle))
    return (
        f'<w:abstractNum w:abstractNumId="{aid}"><w:multiLevelType w:val="multilevel"/>'
        + "".join(lvls)
        + "</w:abstractNum>"
    )


def list_abstract(aid: int, kind: str, custom: tuple[int, str, str, str] | None = None) -> str:
    """Bullet or enumerate abstract numbering; ``custom`` = (level, prefix, fmt, suffix)."""
    lvls = []
    bullets = ["•", "–", "∗", "·"]
    enum = [
        ("decimal", "%{n}."),
        ("lowerLetter", "(%{n})"),
        ("lowerRoman", "%{n}."),
        ("upperLetter", "%{n}."),
    ]
    for i in range(9):
        left = 360 + 360 * (i + 1)
        if kind == "bullet":
            lvls.append(_lvl(i, "bullet", bullets[i % 4], left, 360))
        else:
            fmt, pattern = enum[i % 4]
            if custom is not None and custom[0] == i:
                _, pre, fmt, suf = custom
                pattern = pre + "%{n}" + suf
            lvls.append(_lvl(i, fmt, pattern.replace("{n}", str(i + 1)), left, 360))
    return (
        f'<w:abstractNum w:abstractNumId="{aid}"><w:multiLevelType w:val="hybridMultilevel"/>'
        + "".join(lvls)
        + "</w:abstractNum>"
    )


def numbering(
    extra_abstracts: list[str],
    nums: list[tuple[int, int, int, int]],
    numbered_headings: bool = True,
) -> str:
    """``nums`` = [(numId, abstractId, ilvl, start)] for list instances (numId >= 4)."""
    absn = [
        _heading_abstract(ABS_HEADINGS, "decimal", numbered_headings),
        _heading_abstract(ABS_APPENDIX, "upperLetter", False),
        list_abstract(ABS_BULLETS, "bullet"),
        list_abstract(ABS_ENUM, "enum"),
        *extra_abstracts,
    ]
    num_xml = [
        f'<w:num w:numId="{NUM_HEADINGS}"><w:abstractNumId w:val="{ABS_HEADINGS}"/></w:num>',
        f'<w:num w:numId="{NUM_APPENDIX}"><w:abstractNumId w:val="{ABS_APPENDIX}"/></w:num>',
        f'<w:num w:numId="{NUM_BULLETS}"><w:abstractNumId w:val="{ABS_BULLETS}"/></w:num>',
    ]
    for num_id, abs_id, ilvl, start in nums:
        num_xml.append(
            f'<w:num w:numId="{num_id}"><w:abstractNumId w:val="{abs_id}"/>'
            f'<w:lvlOverride w:ilvl="{ilvl}"><w:startOverride w:val="{start}"/></w:lvlOverride>'
            "</w:num>"
        )
    return (
        XML_DECL
        + f'<w:numbering xmlns:w="{W_NS}">'
        + "".join(absn)
        + "".join(num_xml)
        + "</w:numbering>"
    )


def footnotes(items: list[str]) -> str:
    sep = (
        '<w:footnote w:type="separator" w:id="-1"><w:p><w:pPr><w:spacing w:after="0" '
        'w:line="240" w:lineRule="auto"/></w:pPr><w:r><w:separator/></w:r></w:p></w:footnote>'
        '<w:footnote w:type="continuationSeparator" w:id="0"><w:p><w:pPr><w:spacing w:after="0" '
        'w:line="240" w:lineRule="auto"/></w:pPr><w:r><w:continuationSeparator/></w:r></w:p>'
        "</w:footnote>"
    )
    return XML_DECL + f"<w:footnotes {DOC_NS}>" + sep + "".join(items) + "</w:footnotes>"


_PAGE = (
    '<w:r><w:fldChar w:fldCharType="begin"/></w:r>'
    '<w:r><w:instrText xml:space="preserve"> PAGE </w:instrText></w:r>'
    '<w:r><w:fldChar w:fldCharType="separate"/></w:r><w:r><w:t>1</w:t></w:r>'
    '<w:r><w:fldChar w:fldCharType="end"/></w:r>'
)


def header(text: str, page_number: bool, width: int) -> str:
    """The running head at the left and the page number at the right margin."""
    return (
        XML_DECL + f'<w:hdr {DOC_NS}><w:p><w:pPr><w:pStyle w:val="Header"/>'
        f'<w:tabs><w:tab w:val="right" w:pos="{width}"/></w:tabs></w:pPr>'
        f"<w:r>{t_elem(text)}</w:r>"
        + (f"<w:r><w:tab/></w:r>{_PAGE}" if page_number else "")
        + "</w:p></w:hdr>"
    )


def footer() -> str:
    return (
        XML_DECL + f'<w:ftr {DOC_NS}><w:p><w:pPr><w:pStyle w:val="Footer"/></w:pPr>'
        f"{_PAGE}</w:p></w:ftr>"
    )
