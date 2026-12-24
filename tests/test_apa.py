"""APA papers: the apa6 and apa7 classes, apacite, natbib and biblatex-apa, csquotes.

The expected citations, headings and title pages are what pdflatex prints for the same
source (TeX Live 2023: apa7 with biblatex-apa, apa6 and article with apacite).
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET

import pytest

from loyaltex.latex.reader import _CITES, _MULTICITES

from .conftest import W_NS

W = f"{{{W_NS}}}"

BIB = r"""
@article{smith2019, author={Smith, John A. and Doe, Jane},
  title={The Effect of {GPU} Loads on Working Memory: A Review}, year=2019,
  journal={Journal of Experimental Psychology}, volume=12, number=3, pages={100--120},
  doi={10.1037/xge0000001}}
@article{smith2020, author={Smith, John A. and Doe, Jane}, title={Another Study},
  journal={Psychological Bulletin}, volume=146, pages={1--20}, year=2020}
@article{smithb, author={Smith, John A. and Doe, Jane}, title={Yet Another Study},
  journal={Psychological Bulletin}, volume=147, pages={21--40}, year=2020}
@article{adams2018, author={Adams, Amy and Brown, Bob and Clark, Cid},
  title={Attention and Load}, journal={Cognition}, volume=5, pages={e123}, year=2018}
@incollection{lee2015, author={Lee, Kim}, title={Memory in Context},
  booktitle={Handbook of Memory}, editor={Jones, Mary B. and Hall, Tom}, edition={2nd},
  volume=2, pages={33--58}, publisher={Oxford University Press}, year=2015}
@book{ed2010, editor={Kay, Alan and Lee, Bo}, title={The Big Book}, edition=3,
  volume=2, publisher={Wiley}, year=2010}
@online{who, author={{World Health Organization}}, title={Depression Fact Sheet},
  date={2022-03-02}, url={https://www.who.int/depression}}
@article{nodate, author={Zed, Al}, title={Undated Work}, journal={J}, pubstate={inpress}}
"""


def paragraphs(xml: str) -> list[tuple[str, str]]:
    """(style, text) of every paragraph with text; a line break counts as a newline."""
    out = []
    for p in ET.fromstring(xml).iter(W + "p"):
        style = p.find(f"{W}pPr/{W}pStyle")
        text = "".join(
            (t.text or "") if t.tag.endswith("}t") else "\n" if t.tag == W + "br" else ""
            for t in p.iter()
        )
        text = re.sub(" *\n *", "\n", text.replace("\N{NO-BREAK SPACE}", " ")).strip()
        out.append((style.get(W + "val", "") if style is not None else "", text))
    return [x for x in out if x[1]]


def cited(make_docx, preamble: str, body: str, cls: str = "article") -> str:
    d = make_docx(
        rf"\documentclass{{{cls}}}{preamble}\begin{{document}}{body}\end{{document}}", BIB
    )
    assert not d.warnings, d.warnings
    return paragraphs(d.document)[0][1]


# -- citations ------------------------------------------------------------------------

BIBLATEX = r"\usepackage[american]{babel}\usepackage{csquotes}\usepackage[style=apa]{biblatex}"
APACITE = r"\usepackage{apacite}"
NATBIBAPA = r"\usepackage[natbibapa]{apacite}"
ALPHA = r"\bibliographystyle{alpha}"
AUTHORYEAR = r"\usepackage[style=authoryear]{biblatex}"


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        (r"\cite{smith2019}", "Smith and Doe, 2019"),
        (r"\cite[see][p.~3]{smith2019}", "see Smith and Doe, 2019, p. 3"),
        (
            r"\parencite[see][p.~3]{smith2019,adams2018}",
            "(see Adams et al., 2018; Smith & Doe, 2019, p. 3)",
        ),
        (r"\textcite[see][p.~3]{smith2019}", "Smith and Doe (see 2019, p. 3)"),
        (
            r"\textcite{smith2019,smith2020,adams2018}\nocite{smithb}",
            "Adams et al. (2018) and Smith and Doe (2019, 2020a)",
        ),
        (r"\citeauthor{smith2019} \citeyear{smith2019}", "Smith and Doe 2019"),
        (r"\citeauthor*{adams2018}", "Adams et al."),
        (
            r"\citetitle{smith2019}",
            "“The Effect of GPU Loads on Working Memory: A Review”",
        ),
        (r"\citetitle{ed2010}", "The Big Book"),
        (
            r"\parencites(see)(end)[a][1]{smith2019}[2]{lee2015}.",
            "(see a Smith & Doe, 2019, p. 1; Lee, 2015, p. 2, end).",
        ),
        (r"\textcites{smith2019}[2]{lee2015}", "Smith and Doe (2019) and Lee (2015, p. 2)"),
        (r"\cites{smith2019}{lee2015} x", "Smith and Doe, 2019; Lee, 2015 x"),
        (r"\parencites(see){smith2019}", "(Smith & Doe, 2019, see)"),
        (r"\parencite{smith2020,smithb}", "(Smith & Doe, 2020a, 2020b)"),
        (r"\parencite{ed2010}", "(Kay & Lee, 2010)"),
        (r"\nptextcite{smith2019}", "Smith & Doe, 2019"),
        (r"\parencite*{smith2019}", "(2019)"),
        (
            r"\parencite[3]{smith2019} \parencite[3--5]{smith2019}",
            "(Smith & Doe, 2019, p. 3) (Smith & Doe, 2019, pp. 3–5)",
        ),
        (
            r"\textcquote[12]{adams2018}{Load matters} \textquote{Q}",
            "“Load matters” Adams et al., 2018, p. 12 “Q”",
        ),
    ],
)
def test_biblatex_apa_citations(make_docx, source, expected):
    assert cited(make_docx, BIBLATEX, source) == expected


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        (r"\cite{smith2019}", "(Smith & Doe, 2019)"),
        (r"\cite<see>[p.~3]{smith2019}", "(see Smith & Doe, 2019, p. 3)"),
        (r"\cite<e.g.,>{lee2015}", "(e.g., Lee, 2015)"),
        (r"\citeA<see>[p.~3]{smith2019}", "see Smith and Doe (2019, p. 3)"),
        (r"\citeauthor{smith2019} \citeyear{smith2019}", "Smith and Doe (2019)"),
        (r"\citeauthorNP{smith2019} \citeyearNP{smith2019}", "Smith & Doe 2019"),
        (r"\citeNP{smith2019}", "Smith & Doe, 2019"),
        # the first citation names three to five authors, later ones only the first
        (
            r"\cite{adams2018} \cite{adams2018} \fullciteA{adams2018}",
            "(Adams, Brown, & Clark, 2018) (Adams et al., 2018) Adams, Brown, and Clark (2018)",
        ),
        (r"\shortciteNP{adams2018}", "Adams et al., 2018"),
    ],
)
def test_apacite_citations(make_docx, source, expected):
    assert cited(make_docx, APACITE, source + r"\bibliography{x}".replace("x", "")) == expected


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        (r"\citep{smith2019,adams2018}", "(Adams, Brown, & Clark, 2018; Smith & Doe, 2019)"),
        (r"\cite{smith2019}", "Smith and Doe (2019)"),
        (r"\citet[p.~3]{lee2015}", "Lee (2015, p. 3)"),
        (r"\citealp{lee2015} \citealt{lee2015}", "Lee, 2015 Lee 2015"),
        (
            r"\shortcitet{adams2018} \citet*{adams2018}",
            "Adams et al. (2018) Adams, Brown, and Clark (2018)",
        ),
    ],
)
def test_natbibapa_citations(make_docx, source, expected):
    assert cited(make_docx, NATBIBAPA, source) == expected


@pytest.mark.parametrize("setup", [BIBLATEX, APACITE, NATBIBAPA, "", ALPHA], ids=str)
def test_every_citation_command_takes_any_keys(make_docx, setup):
    """Known, unknown, repeated and no keys, with and without notes."""
    keys = ["smith2019", "none", "none,smith2019,smith2020,smith2019", "who,none", ""]
    body = "".join(
        rf"\{cmd}{star}{notes}{{{key}}} "
        for cmd in _CITES
        for star in ("", "*")
        for notes in ("", "[3]", "[see][3]")
        for key in keys
    )
    body += "".join(rf"\{cmd}(a)(b)[c]{{none}}{{lee2015}}{{}} \{cmd} x " for cmd in _MULTICITES)
    d = make_docx(setup + r"\begin{document}" + body + r"\end{document}", BIB)
    assert d.warnings and all("citation 'none'" in w for w in d.warnings)


def test_names_with_a_prefix_sort_by_it_except_in_biblatex(make_docx):
    bib = """@book{d, author={von Davier, Ann}, title={T}, year=2001}
@book{l, author={Lee, Kim}, title={T}, year=2001}"""
    for setup, first in ((BIBLATEX, "Lee"), (APACITE, "Lee"), (AUTHORYEAR, "von Davier")):
        d = make_docx(setup + r"\begin{document}\cite{d,l}\printbibliography\end{document}", bib)
        refs = [text for style, text in paragraphs(d.document) if style == "Bibliography"]
        assert refs[0].startswith(first)


def test_an_unclosed_apacite_prenote_is_text(make_docx):
    d = make_docx(APACITE + r"\begin{document}\cite <3 \emph{x} y\end{document}", BIB)
    assert d.text().endswith("3 x y")


def test_references(make_docx):
    d = make_docx(BIBLATEX + r"\begin{document}x\nocite{*}\printbibliography\end{document}", BIB)
    refs = [text for style, text in paragraphs(d.document) if style == "Bibliography"]
    assert refs == [
        "Adams, A., Brown, B., & Clark, C. (2018). Attention and load. Cognition, 5, e123.",
        "Kay, A., & Lee, B. (Eds.). (2010). The big book (3rd ed., Vol. 2). Wiley.",
        (
            "Lee, K. (2015). Memory in context. In M. B. Jones & T. Hall (Eds.), Handbook of "
            "memory (2nd ed., Vol. 2, pp. 33–58). Oxford University Press."
        ),
        (
            "Smith, J. A., & Doe, J. (2019). The effect of GPU loads on working memory: A review. "
            "Journal of Experimental Psychology, 12(3), 100–120. https://doi.org/10.1037/xge0000001"
        ),
        "Smith, J. A., & Doe, J. (2020a). Another study. Psychological Bulletin, 146, 1–20.",
        "Smith, J. A., & Doe, J. (2020b). Yet another study. Psychological Bulletin, 147, 21–40.",
        (
            "World Health Organization. (2022, March 2). Depression fact sheet. "
            "https://www.who.int/depression"
        ),
        "Zed, A. (in press). Undated work. J.",
    ]


# -- csquotes -------------------------------------------------------------------------


def test_quotation_commands(make_docx):
    src = r"\usepackage{csquotes}\begin{document}"
    d = make_docx(
        src + r"\enquote{a \enquote{b} c} \enquote*{d} \blockquote{short} \textquote[Me][.]{e}"
        r" \parentext{f} \brackettext{g}\end{document}"
    )
    assert d.text() == "“a ‘b’ c” ‘d’ “short” “e.” Me (f) [g]"
    german = make_docx(
        r"\usepackage[ngerman]{babel}" + src + r"\enquote{a \enquote{b}}\end{document}"
    )
    assert german.text() == "„a ‚b‘“"


def test_long_quotations_are_blocks(make_docx):
    long = " ".join(["word"] * 40)
    d = make_docx(
        BIBLATEX
        + rf"\begin{{document}}Before \blockcquote[3]{{lee2015}}{{{long}}} after."
        + r"\begin{displaycquote}[4]{lee2015}Shown.\end{displaycquote}"
        + r"\blockquote[\begin{itemize}\item x\end{itemize}]{"
        + long
        + r"}\end{document}",
        BIB,
    )
    quotes = [text for style, text in paragraphs(d.document) if style == "Quote"]
    assert quotes[:2] == [long + " (Lee, 2015, p. 3)", "Shown. (Lee, 2015, p. 4)"]


# -- the classes ------------------------------------------------------------------------

APA7 = r"""\documentclass[%s,12pt,floatsintext]{apa7}
\usepackage[american]{babel}\usepackage{csquotes}\usepackage[style=apa]{biblatex}
\title{Working Memory Under Load: \\ A Two-Site Replication\thanks{Funded.}}
\shorttitle{Memory Under Load}
\authorsnames[1,{1,2},2]{Ana M. Lopez, Ben Carter, Chen Wu}
\authorsaffiliations{{Department of Psychology, University of Somewhere}, Elsewhere}
\leftheader{Lopez}\journal{J}\volume{1}
\course{PSY 101}\professor{Dr. Poe}\duedate{May 1}
\abstract{We tested working memory.}
\keywords{working memory, load}
\authornote{\addORCIDlink{Ana M. Lopez}{0000-0002-1825-0097}

Correspondence to Ana.}
\begin{document}
\maketitle
Text \parencite{smith2019}. See Table~\ref{tab:m}, Figure~\ref{fig:a} in Appendix~\ref{app:a}
and \ref{sec:method}.
\section{Method}\label{sec:method}
\subsubsection{Site A}
Sixty.
\paragraph{Exclusions}
Five \textit{people}.\footnote{Asleep.} More.
\subparagraph{Why?}
Two were asleep.
\paragraph{Lists}
\begin{seriate}\item first, \item second.\end{seriate}
\begin{APAenumerate}\item One\end{APAenumerate}
\begin{table}
\begin{threeparttable}
\caption{Mean Accuracy}\label{tab:m}
\begin{tabular}{lr}Load\tabfnm{a} & 1\end{tabular}
\begin{tablenotes}[para,flushleft]
\textit{Note.} All. \tabfnt{a}One removed. \item[b] Another.
\end{tablenotes}
\end{threeparttable}
\end{table}
\printbibliography
\appendix
\section{Stimuli}\label{app:a}
\begin{figure}
\caption{Load}\label{fig:a}
\fitfigure{none.png}
\figurenote{Bars show \textit{SE}.}
\end{figure}
\end{document}
"""


def test_apa7_manuscript(make_docx):
    d = make_docx(APA7 % "man", BIB)
    assert d.warnings == ["figure file 'none.png' not found"]
    assert paragraphs(d.document) == [
        ("Title", "Working Memory Under Load:\nA Two-Site Replication"),
        ("Author", "Ana M. Lopez1, Ben Carter1,2, and Chen Wu2"),
        ("Author", "1Department of Psychology, University of Somewhere"),
        ("Author", "2Elsewhere"),
        ("AuthorNoteTitle", "Author Note"),
        ("AuthorNote", "Ana M. Lopez https://orcid.org/0000-0002-1825-0097"),
        ("AuthorNote", "Correspondence to Ana."),
        ("AbstractTitle", "Abstract"),
        ("Abstract", "We tested working memory."),
        ("Keywords", "Keywords: working memory, load"),
        ("TextTitle", "Working Memory Under Load:\nA Two-Site Replication"),
        (
            "BodyText",
            "Text (Smith & Doe, 2019). See Table 1, Figure A1 in Appendix A and Method.",
        ),
        ("Heading1", "Method"),
        ("Heading3", "Site A"),
        ("BodyText", "Sixty."),
        ("Heading4", "Exclusions."),
        ("BodyText", "Five people. More."),
        ("Heading5", "Why?"),
        ("BodyText", "Two were asleep."),
        ("Heading4", "Lists."),
        ("BodyText", "(a) first, (b) second."),
        ("ListParagraph", "One"),
        ("Caption", "Table 1\nMean Accuracy"),
        ("Compact", "Loada"),
        ("Compact", "1"),
        ("TableNote", "Note. All. aOne removed. b Another."),
        ("ReferencesTitle", "References"),
        (
            "Bibliography",
            "Smith, J. A., & Doe, J. (2019). The effect of GPU loads on working memory: A review. "
            "Journal of Experimental Psychology, 12(3), 100–120. "
            "https://doi.org/10.1037/xge0000001",
        ),
        ("AppendixLabel", "Appendix"),
        ("Heading1", "Stimuli"),
        ("Caption", "Figure A1\nLoad"),
        ("FirstParagraph", "[missing figure: none.png]"),
        ("TableNote", "Note. Bars show SE."),
    ]
    doc, styles = d.document, d.part("word/styles.xml")
    # Abstract, text, references and appendix each start a page; no date, no thanks twice
    assert doc.count("<w:pageBreakBefore/>") == 4
    assert doc.count("<w:footnoteReference ") == 2
    # Each heading that starts the line of its text ends in a hidden paragraph mark
    assert doc.count("<w:specVanish/>") == 3
    assert "Times New Roman" in styles and '<w:sz w:val="24"/>' in styles
    assert 'w:line="480"' in styles
    assert '<w:numId w:val="1"/>' not in styles  # the headings are not numbered
    header = d.part("word/header1.xml")
    assert "MEMORY UNDER LOAD" in header and " PAGE " in header
    assert "word/footer1.xml" not in d.zip.namelist() and "<w:titlePg/>" not in doc
    assert "SEQ Figure_A " in doc
    core = d.part("docProps/core.xml")
    assert "Ana M. Lopez; Ben Carter; Chen Wu" in core and "working memory, load" in core


def test_apa7_student_paper_and_options(make_docx):
    d = make_docx(APA7 % "stu,donotrepeattitle", BIB, page_numbers=False, font="Arial")
    text = paragraphs(d.document)
    assert [t for s, t in text if s == "Author"][-3:] == ["PSY 101", "Dr. Poe", "May 1"]
    assert "TextTitle" not in dict(text) and '<w:br w:type="page"/>' in d.document
    assert " PAGE " not in d.part("word/header1.xml")
    assert "Arial" in d.part("word/styles.xml")
    bare = make_docx(
        r"\documentclass[man]{apa7}\begin{document}x\end{document}", page_numbers=False
    )
    assert "word/header1.xml" not in bare.zip.namelist()


def test_masked_manuscript_names_nobody(make_docx):
    src = (APA7 % "man,mask").replace(r"\textit{people}", r"\maskparencite{lee2015,ed2010}")
    d = make_docx(src, BIB)
    package = "".join(d.part(n) for n in d.zip.namelist() if n.endswith(".xml"))
    for name in ("Lopez", "Carter", "Correspondence", "Somewhere"):
        assert name not in package
    assert "Five (2 citations removed for masked review)." in d.text()
    # ... nor does a masked paper that has no \maketitle
    source = r"\documentclass[mask]{apa7}\author{Ana Lopez}\begin{document}x\end{document}"
    assert "Lopez" not in make_docx(source).part("docProps/core.xml")
    shown = make_docx((APA7 % "man").replace("Sixty", r"\maskCite{lee2015}"), BIB)
    assert "Lee, 2015." in shown.text()


def test_apa7_journal_mode(make_docx):
    d = make_docx(APA7 % "jou", BIB)
    assert "<w:pageBreakBefore/>" not in d.document
    # the title, abstract and keywords span both columns
    parts = ["Keywords: ", '<w:cols w:space="720"/>', "Text ", "continuous", '<w:cols w:num="2"']
    places = [d.document.index(x) for x in parts]
    assert places == sorted(places)
    assert "TextTitle" not in dict(paragraphs(d.document))
    assert "word/footer1.xml" in d.zip.namelist()
    assert "Cambria" in d.part("word/styles.xml")


APA6 = r"""\documentclass[man,natbib,floatsintext]{apa6}
\title{Your Manuscript}\shorttitle{Your Paper}
\twoauthors{First One}{Second Two}
\twoaffiliations{Place A}{Place B}
\abstract{Words.}\authornote{Thanks.}
\begin{document}\maketitle
\citep{smith2019} \ref{one} \ref{two} \ref{f} \autoref{two}
\subsubsection{Third}
Text.
\begin{figure}\fitbitmap{none.png}\caption{A figure.}\label{f}\end{figure}
\begin{table}\caption{A Table}\begin{tabular}{l}x\end{tabular}\tablenote{N.}\end{table}
\bibliography{none}
\appendix
\section{First}\label{one}
\begin{equation}x\label{e}\end{equation}
\section{Second}\label{two}
\begin{table}\caption{T}\begin{tabular}{l}x\end{tabular}\end{table}
\end{document}
"""


def test_apa6_manuscript(make_docx):
    d = make_docx(APA6, BIB)
    text = paragraphs(d.document)
    assert [t for s, t in text if s == "Author"] == [
        "First One",
        "Place A",
        "Second Two",
        "Place B",
    ]
    assert ("BodyText", "(Smith & Doe, 2019) A B 1 Appendix B") in text
    assert ("Heading3", "Third.") in text
    captions = [t for s, t in text if s == "Caption"]
    assert captions == ["Figure 1. A figure.", "Table 1\nA Table", "Table B1\nT"]
    assert [t for s, t in text if s == "AppendixLabel"] == ["Appendix A", "Appendix B"]
    assert "SEQ Appendix " in d.document and "(A1)" in d.text()
    assert "Running head: YOUR PAPER" in d.part("word/header2.xml")
    assert "Running head" not in d.part("word/header1.xml")
    assert '<w:headerReference w:type="first"' in d.document and "<w:titlePg/>" in d.document
    # the sixth edition does not set titles in bold
    title = re.search(r'w:styleId="Title">.*?</w:style>', d.part("word/styles.xml"))
    assert title and "<w:b/>" not in title[0]


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        (r"\author{A One and B Two}\affiliation{P}", ["A One and B Two", "P"]),
        (r"\onetwoauthors{A}{B}{C}\onetwoaffiliations{P}{Q}{}", ["A", "P", "B and C", "Q"]),
        (r"\twooneauthors{A}{B}{C}\twooneaffiliations{P}{Q}{}", ["A and B", "P", "C", "Q"]),
        (r"\threeauthors{A}{B}{C}\threeaffiliations{P}{Q}{R}", ["A", "P", "B", "Q", "C", "R"]),
        (r"\author{A}\note{Draft}", ["A", "Draft"]),
    ],
)
def test_apa6_author_commands(make_docx, source, expected):
    d = make_docx(
        rf"\documentclass[doc]{{apa6}}\title{{T}}{source}\begin{{document}}\maketitle x\end{{document}}"
    )
    assert [t for s, t in paragraphs(d.document) if s == "Author"] == expected


def test_apa_modes_and_numbered_headings(make_docx):
    d = make_docx(
        r"\documentclass[man]{apa7}\setcounter{secnumdepth}{3}\begin{document}"
        r"\ifapamode{man}{jou}{doc} \ifapamodeman{yes}{no} \ifapamodejou{yes}{no}"
        r"\section{A}\ref{b}\appendix\section{B}\label{b}\subsection{C}\end{document}"
    )
    assert "man yes no" in d.text()
    assert "<w:numPr>" in d.part("word/styles.xml") and "AppendixLabel" not in d.document


def test_only_the_first_documentclass_counts(make_docx, tmp_path):
    (tmp_path / "part.tex").write_text(r"\documentclass[jou]{apa7}Part.", encoding="utf-8")
    d = make_docx(
        r"\documentclass[man]{apa6}\title{T}\begin{document}\maketitle\input{part}\end{document}",
        base_dir=tmp_path,
    )
    assert "Times New Roman" in d.part("word/styles.xml") and "Part." in d.text()


def test_abstract_and_keywords_without_maketitle(make_docx):
    d = make_docx(r"\abstract{Short.}\keywords{a, b}\begin{document}Text.\end{document}")
    assert paragraphs(d.document) == [
        ("AbstractTitle", "Abstract"),
        ("Abstract", "Short."),
        ("Keywords", "Keywords: a, b"),
        ("BodyText", "Text."),
    ]


def test_filler_text(make_docx):
    d = make_docx(r"\lipsum[1] \section{A}\lipsum[2-4]\section{B}\lipsum\section{C}\blindtext")
    assert not d.warnings
    styles = [style for style, _ in paragraphs(d.document)]
    assert styles.count("Heading1") == 3 and len(styles) == 3 + 1 + 3 + 7 + 1
    d = make_docx(r"\lipsum[1-999999999]" * 500)
    assert any("limit" in w for w in d.warnings)


def test_line_spacing(make_docx):
    body = r"\begin{document}x\end{document}"
    for source, line in (
        (r"\usepackage[doublespacing]{setspace}", 480),
        (r"\usepackage{setspace}\onehalfspacing", 360),
        (r"\usepackage{setspace}\doublespacing\singlespacing", 264),
    ):
        styles = make_docx(source + body).part("word/styles.xml")
        assert f'<w:spacing w:after="120" w:line="{line}"' in styles


PAPAJA = r"""
\documentclass[man,floatsintext]{apa7}
\NewDocumentCommand\citeproctext{}{}
\NewDocumentCommand\citeproc{mm}{\begingroup\def\citeproctext{#2}\cite{#1}\endgroup}
\newenvironment{CSLReferences}[2]{\begin{list}{}{\setlength{\itemindent}{0pt}}}{\end{list}}
\ifx\paragraph\undefined\else\let\oldparagraph\paragraph
\renewcommand{\paragraph}[1]{\oldparagraph{#1}\mbox{}}\fi
\newenvironment{lltable}{\begin{landscape}\begin{ThreePartTable}}{\end{ThreePartTable}\end{landscape}}
\title{The title}
\author{Ann First\textsuperscript{1}, \& Bo Second\textsuperscript{2}}
\affiliation{\vspace{0.5cm}\textsuperscript{1} Place A\\\textsuperscript{2} Place B}
\begin{document}
\maketitle
Sizes (Lakens, \citeproc{ref-lakens2013}{2013}), books (Old, \protect\hyperlink{ref-old}{2001}),
none (\citeproc{ref-none}{2020}), \hyperlink{x}{plain} and Table \ref{tab:long}.
\begin{lltable}
\begin{TableNotes}[para]
\normalsize{\textit{Note.} Long note.}
\end{TableNotes}
\begin{longtable}{ll}\noalign{\getlongtablewidth\global\LTcapwidth=\longtablewidth}
\caption{\label{tab:long}A long table.}\\
\toprule Group & $M$\\ \midrule
\endfirsthead
\caption*{\normalfont{Table \ref{tab:long} continued}}\\
\toprule Group & $M$\\ \midrule
\endhead
A & 1\\ \bottomrule \addlinespace
\insertTableNotes
\end{longtable}
\end{lltable}
\section{References}
\phantomsection\label{refs}
\begin{CSLReferences}{1}{0}
\bibitem[\citeproctext]{ref-lakens2013}
Lakens, D. (2013). \emph{Effect sizes}.

\leavevmode\vadjust pre{\hypertarget{ref-old}{}}%
Old, A. (2001). \emph{A book}.
\end{CSLReferences}
\end{document}
"""


def test_r_markdown_manuscript(make_docx):
    """The LaTeX that papaja and pandoc's citeproc write."""
    d = make_docx(PAPAJA)
    assert d.warnings == ["internal link to unknown label 'ref-none'"]
    assert paragraphs(d.document) == [
        ("Title", "The title"),
        ("Author", "Ann First1, & Bo Second2"),
        ("Author", "1 Place A\n2 Place B"),
        ("TextTitle", "The title"),
        (
            "BodyText",
            "Sizes (Lakens, 2013), books (Old, 2001), none (2020), plain and Table 1.",
        ),
        ("Caption", "Table 1\nA long table."),
        ("Compact", "Group"),
        ("Compact", "M"),
        ("Compact", "A"),
        ("Compact", "1"),
        ("TableNote", "Note. Long note."),
        ("Heading1", "References"),
        ("Bibliography", "Lakens, D. (2013). Effect sizes."),
        ("Bibliography", "Old, A. (2001). A book."),
    ]
    for key in ("lakens2013", "old"):
        assert f'<w:hyperlink w:anchor="ref_ref_{key}"' in d.document
        assert f'w:name="ref_ref_{key}"' in d.document


def test_longtable_footers_go_below_the_rows(make_docx):
    d = make_docx(
        r"\begin{longtable}{ll}\caption*{Plain}\\ H & I\\ \endhead more\\ \endfoot"
        r" end\\ \endlastfoot a & b\\ c & d\\ \end{longtable}"
    )
    texts = [t for _, t in paragraphs(d.document)]
    assert texts == ["Plain", "H", "I", "a", "b", "c", "d", "end"]


def test_an_input_file_with_its_own_document_environment(make_docx, tmp_path):
    (tmp_path / "sub.tex").write_text(
        r"\documentclass{standalone}\begin{document}Inside.\end{document} no", encoding="utf-8"
    )
    d = make_docx(
        r"\documentclass{article}\begin{document}Before. \input{sub} After.\end{document} no",
        base_dir=tmp_path,
    )
    assert "Before. Inside." in d.text() and "After." in d.text()
