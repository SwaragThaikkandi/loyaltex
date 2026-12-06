import datetime as dt

from loyaltex.latex.reader import BookmarkNamer, LatexReader, _parse_enum_label, _si_unit
from loyaltex.model import (
    TOC,
    Abstract,
    Anchor,
    Bibliography,
    Cite,
    CodeBlock,
    Figure,
    Footnote,
    Heading,
    Image,
    LineBreak,
    Link,
    ListBlock,
    Math,
    MathBlock,
    PageBreak,
    Paragraph,
    Ref,
    Table,
    Text,
    Theorem,
    TitleBlock,
)


def read(src: str, **kw):
    return LatexReader(src, **kw).read()


def text_of(blocks) -> str:
    out = []
    for b in blocks:
        if isinstance(b, Paragraph):
            out.append("".join(x.text for x in b.inlines if isinstance(x, Text)))
    return "\n".join(out)


def test_preamble_is_ignored_and_body_read():
    doc = read(r"""\documentclass[a4paper,twocolumn]{article}
\usepackage{foo}\setlength{\parindent}{0pt}\somepreamblecmd{junk}[x]
text before doc is ignored
\begin{document}
Hello \emph{world}.
\end{document}
after end is ignored""")
    assert doc.paper == "a4" and doc.twocolumn
    assert text_of(doc.blocks) == "Hello world."
    assert not doc.warnings


def test_fragment_without_document_env():
    doc = read("Just a fragment with $x$ math.")
    p = doc.blocks[0]
    assert isinstance(p, Paragraph) and any(isinstance(i, Math) for i in p.inlines)


def test_macros_expand_in_text_and_math():
    doc = read(r"""
\newcommand{\name}{World}
\newcommand{\greet}[2][Hello]{#1, #2!}
\renewcommand*{\v}[1]{\mathbf{#1}}
\providecommand{\name}{Ignored}
\def\twice#1{#1#1}
\let\hi\name
\let\equals=\relax
\DeclareMathOperator{\Tr}{Tr}
\DeclareMathOperator*{\amax}{arg\,max}
\NewDocumentCommand{\pair}{m m}{(#1,#2)}
\NewDocumentCommand{\opt}{o m}{#1}
\newenvironment{boxed}[1][Note]{\textbf{#1:} }{ (end)}
\greet{\name} \greet[Hi]{you} \twice{ab} \hi{} \pair{1}{2}
$\v{x} + \Tr A + \amax_x f$ ##
\begin{boxed}inside\end{boxed} \begin{boxed}[Tip]x\end{boxed}
""")
    txt = text_of(doc.blocks)
    assert "Hello, World!" in txt and "Hi, you!" in txt and "abab" in txt and "World" in txt
    assert "(1,2)" in txt and "Note: inside (end)" in txt and "Tip: x" in txt
    m = next(i for i in doc.blocks[0].inlines if isinstance(i, Math))
    assert r"\mathbf{x}" in m.latex and r"\operatorname{Tr}" in m.latex
    assert r"\operatorname*{arg\,max}" in m.latex
    assert any("optional xparse" in w for w in doc.warnings)


def test_recursive_macro_is_stopped():
    doc = read(r"\newcommand{\loop}{\loop}\loop")
    assert any("expansion limit" in w for w in doc.warnings)


def test_sections_numbering_labels_appendix():
    doc = read(r"""
\section{Intro}\label{s:intro}
\subsection{Sub}\label{s:sub}
\subsubsection{SubSub}
\paragraph{Para}
\section*{Unnumbered}
\section{Two}
\appendix
\section{App}\label{s:app}
\subsection{AppSub}
\part{Big}
\setcounter{secnumdepth}{1}
\subsection{NotNumbered}
""")
    heads = [b for b in doc.blocks if isinstance(b, Heading)]
    nums = [h.number for h in heads]
    assert nums[:6] == ["1", "1.1", "1.1.1", "", "", "2"]
    assert nums[6:8] == ["A", "A.1"] and heads[6].appendix
    assert doc.labels["s:intro"].number == "1" and doc.labels["s:sub"].kind == "section"
    assert doc.labels["s:app"].kind == "appendix" and doc.labels["s:app"].display == "Appendix"
    assert heads[8].inlines[0].text.startswith("Part I")
    assert not heads[9].numbered


def test_book_class_chapters_and_equation_numbering():
    doc = read(r"""\documentclass{book}\begin{document}
\chapter{One}\label{ch}
\begin{equation}a\label{e1}\end{equation}
\begin{figure}\caption{F}\label{f}\end{figure}
\chapter{Two}
\begin{equation}b\label{e2}\end{equation}
\end{document}""")
    assert doc.labels["ch"].kind == "chapter"
    assert doc.labels["e1"].number == "1.1" and doc.labels["e2"].number == "2.1"
    assert doc.labels["f"].number == "1.1"
    assert doc.eq_within_section


def test_title_block_and_meta():
    doc = read(r"""\title{The \emph{Title}\thanks{Funded.}}
\author{A. One \and B. Two}\affiliation{Uni}\email{a@b.c}
\begin{document}\maketitle\end{document}""")
    tb = doc.blocks[0]
    assert isinstance(tb, TitleBlock)
    assert any(isinstance(x, Footnote) for x in tb.title)
    assert len(tb.authors) == 4
    assert doc.meta.plain_title == "The Title" and doc.meta.plain_authors == "A. One; B. Two"
    assert tb.date is not None


def test_default_date_and_today():
    doc = read(
        r"\title{T}\begin{document}\maketitle \today\end{document}", today=dt.date(2026, 3, 4)
    )
    assert doc.blocks[0].date[0].text == "March 4, 2026"
    assert "March 4, 2026" in text_of(doc.blocks)


def test_meta_without_maketitle():
    doc = read(r"\title{Plain \thanks{x}}\author{Me}\begin{document}x\end{document}")
    assert doc.meta.plain_title == "Plain" and doc.meta.plain_authors == "Me"


def test_inline_formatting_and_symbols():
    doc = read(r"""\textbf{b} \textit{i} {\bfseries B} {\itshape I \upshape U} \emph{e \emph{n}}
\texttt{t} \textsc{s} \underline{u} \sout{x} \textsuperscript{2} \textsubscript{0}
{\em em} {\small sm \normalsize n} \textcolor{red}{r} \textcolor[HTML]{00FF00}{g}
\textcolor[rgb]{1,0,0}{c} \textcolor[rgb]{bad}{d} {\color{blue} b2} \textcolor{nocolor}{z}
\'e \c{c} \"{o} \ss{} \LaTeX\ rules ~ \% \& \# \$ \_ \{ \} -- --- ``q'' \ldots
\mbox{box} \fbox{f} \makebox[2cm][l]{mb} \resizebox{1cm}{!}{rs} \texorpdfstring{A}{B}
\MakeUppercase{up} \MakeLowercase{LOW} \phantom{gone} \IEEEPARstart{T}{his}
\hspace{1em} \quad \qquad \hfill \kern 2pt x \vskip 3pt y \noindent \indent \relax
\SI{3e8}{\meter\per\second} \si{\kilo\gram\squared} \num{1.5} \ang{30} \SI{5}{\percent}
\SIrange{1}{2}{\milli\meter} \SI{2}{m.s^{-1}}
""")
    para = doc.blocks[0]
    styles = {
        (x.text.strip(), x.style.bold, x.style.italic) for x in para.inlines if isinstance(x, Text)
    }
    assert ("b", True, False) in styles and ("B", True, False) in styles
    txt = text_of(doc.blocks)
    for frag in (
        "é",
        "ç",
        "ö",
        "ß",
        "LaTeX rules",
        "% & # $ _ { }",
        "– —",
        "“q”",
        "…",
        "UP",
        "low",
        "This",
        "3 × 10⁸ m/s",
        "kg²",
        "1.5",
        "30°",
        "5%",
        "1–2 mm",
    ):
        assert frag in txt, frag
    assert "gone" not in txt
    colors = {x.style.color for x in para.inlines if isinstance(x, Text)}
    assert {"C00000", "00FF00", "FF0000", "0070C0"} <= colors


def test_lists_and_items():
    doc = read(r"""
\begin{itemize}\item one \item two
  \begin{enumerate}[label=(\alph*), start=3]\item a\label{it:a} \item b\end{enumerate}
\end{itemize}
\begin{enumerate}[(i)]\item x\end{enumerate}
\begin{description}\item[Term] def \item[Other] more\end{description}
\begin{compactitem}\item c\end{compactitem}
\begin{enumerate}\item[*] custom\item\end{enumerate}
\item stray[x] \item[Q] stray2
""")
    lists = [b for b in doc.blocks if isinstance(b, ListBlock)]
    assert lists[0].kind == "itemize" and len(lists[0].items) == 2
    nested = lists[0].items[1].blocks[-1]
    assert isinstance(nested, ListBlock) and nested.fmt == ("(", "lowerLetter", ")")
    assert nested.start == 3
    assert doc.labels["it:a"].kind == "item" and doc.labels["it:a"].number == "c"
    assert lists[1].fmt == ("(", "lowerRoman", ")")
    assert lists[2].kind == "description" and lists[2].items[0].label[0].text == "Term"
    assert lists[3].kind == "itemize"
    assert lists[4].items[0].label is not None
    assert isinstance(lists[4].items[1].blocks[0].inlines[0], Anchor)


def test_enum_label_parsing():
    assert _parse_enum_label(r"label=\arabic*.") == ("", "decimal", ".")
    assert _parse_enum_label("A)") == ("", "upperLetter", ")")
    assert _parse_enum_label("label=foo") is None
    assert _parse_enum_label("I.") == ("", "upperRoman", ".")


def test_math_environments_and_numbering():
    doc = read(r"""
\begin{equation}a=b\label{eq:a}\end{equation}
\begin{equation*}c\end{equation*}
\begin{align}x&=1\label{eq:x}\\y&=2\nonumber\\z&=3\tag{T}\label{eq:t}\\[2pt]\end{align}
\begin{gather*}p\\q\end{gather*}
\begin{multline}m_1\\m_2\label{eq:m}\end{multline}
\begin{eqnarray}a&=&b\end{eqnarray}
\begin{alignat}{2}a&=b&c&=d\end{alignat}
\begin{align}u&=v\intertext{and}w&=x\end{align}
\begin{math}inline\end{math}
\[ disp \] \( inl \) $$ dd $$ $a$$b$ \ensuremath{\alpha}
\begin{displaymath}dm\end{displaymath}
\numberwithin{equation}{section}
\section{S}
\begin{equation}k\label{eq:k}\end{equation}
""")
    lab = doc.labels
    assert lab["eq:a"].number == "1" and lab["eq:x"].number == "2"
    assert lab["eq:t"].number == "T" and lab["eq:m"].number == "3"  # \tag does not step
    assert lab["eq:k"].number == "1.1"
    blocks = [b for b in doc.blocks if isinstance(b, MathBlock)]
    align = blocks[2]
    assert align.kind == "align" and [r.number for r in align.rows] == ["2", None, "T"]
    assert align.rows[2].custom
    assert blocks[4].kind == "multline" and blocks[4].rows[0].number is None
    assert blocks[5].kind == "eqnarray" and len(blocks[5].rows[0].cells) == 3
    assert any(isinstance(b, Paragraph) and "and" in text_of([b]) for b in doc.blocks)
    maths = [
        i for b in doc.blocks if isinstance(b, Paragraph) for i in b.inlines if isinstance(i, Math)
    ]
    assert {"inline", "inl", "a", "b", r"\alpha"} <= {m.latex for m in maths}


def test_floats_tables_and_captions():
    doc = read(r"""
\graphicspath{{figs/}{img/}}
\begin{figure}[ht]\centering\includegraphics[width=.5\textwidth,height=2cm]{plot}
\caption[short]{A plot.}\label{fig:p}\end{figure}
\begin{figure*}\caption{Above}\includegraphics{x}\end{figure*}
\begin{figure}\begin{subfigure}{0.4\textwidth}\includegraphics{a}\caption{sa}\label{fig:sa}
\end{subfigure}\caption{Two}\end{figure}
\begin{table}\caption{T.}\label{tab:t}\centering
\begin{tabular}{|l|c|r|}\hline
\multicolumn{2}{c}{Head} & R\\ \midrule
\multirow{2}{*}{M} & a & b\\ \cline{2-3}
 & c & d\\ \cmidrule(lr){1-2}
e & f & g \\ \bottomrule
\end{tabular}\end{table}
\begin{table}\begin{tabular}{p{2cm}*{2}{c}@{}S}a&b&c&d\end{tabular}\caption{Below}\end{table}
\begin{table}\caption{No tabular}\end{table}
\captionof{table}{Free caption}
\begin{longtable}{ll}\caption{LT}\\ a & b \\\end{longtable}
\begin{wrapfigure}{r}{0.3\textwidth}\includegraphics{w}\end{wrapfigure}
\begin{algorithm}\caption{Algo}\end{algorithm}
\begin{figure}\caption*{Unnumbered}\end{figure}
""")
    figs = [b for b in doc.blocks if isinstance(b, Figure)]
    tables = [b for b in doc.blocks if isinstance(b, Table)]
    assert doc.graphics_paths == ["figs/", "img/"]
    assert figs[0].caption.number == "1" and not figs[0].caption_above
    img = figs[0].blocks[0].inlines[0]
    assert isinstance(img, Image) and img.options["width"] == r".5\textwidth"
    assert figs[1].caption_above
    assert doc.labels["fig:sa"].number == "a"
    t = tables[0]
    assert t.caption.number == "1" and t.caption_above and doc.labels["tab:t"].number == "1"
    assert t.vlines == [True, True, True, True]
    assert t.rows[0].rule_above == 0.5 and t.rows[0].cells[0].span == 2
    assert t.rows[1].rule_above == 0.5 and t.rows[1].cells[0].rowspan == 2
    assert t.rows[2].cells[0].vmerge_continue and t.rows[2].partial_rules
    assert t.rule_below == 1.0
    assert tables[1].aligns == ["left", "center", "center", "center"]
    assert not tables[1].caption_above
    caps = [f.caption for f in figs if f.caption]
    kinds = [(c.kind, c.number) for c in caps]
    assert ("Table", "3") in kinds and ("Table", "4") in kinds and ("Algorithm", "1") in kinds
    assert ("Figure", "") in kinds
    assert tables[2].caption.number == "5"


def test_theorems_and_proofs():
    doc = read(r"""
\newtheorem{thm}{Theorem}[section]
\newtheorem{lem}[thm]{Lemma}
\theoremstyle{remark}
\newtheorem*{rem}{Remark}
\section{A}
\begin{thm}[Main]\label{t}Statement.\end{thm}
\begin{lem}L\end{lem}
\begin{rem}R\end{rem}
\begin{proof}[Proof of everything]P\end{proof}
""")
    thms = [b for b in doc.blocks if isinstance(b, Theorem)]
    assert thms[0].number == "1.1" and thms[0].title[0].text == "Main"
    assert thms[1].number == "1.2" and thms[1].name == "Lemma"
    assert thms[2].number is None and thms[2].style == "remark"
    assert thms[3].style == "proof" and thms[3].title is not None
    assert doc.labels["t"].kind == "theorem"


def test_citations_refs_links_footnotes():
    doc = read(r"""
\cite{a} \citep[see][p.~2]{b,c} \citet*{a} \citeauthor{a} \citeyear{a} \citeyearpar{a}
\parencite{d} \textcite{d} \footcite{e} \nocite{f,*} \citenum{a} \fullcite{a}
\ref{x} \eqref{x} \autoref{x,y} \cref{x} \pageref{x} \nameref{x}
\url{https://a.b/c_d%20} \href{https://x.y}{\textbf{link}} \nolinkurl{raw}
\footnote{note \label{fn}} \footnotemark \footnotetext{text}
\label{orphan}
""")
    p = doc.blocks[0]
    cites = [i for i in p.inlines if isinstance(i, Cite)]
    assert cites[1].pre == "see" and cites[1].post == "p. 2" and cites[1].keys == ["b", "c"]
    assert [c.mode for c in cites] == [
        "cite",
        "p",
        "t",
        "author",
        "year",
        "yearpar",
        "p",
        "t",
        "num",
        "full",
    ]
    assert doc.cite_order == ["a", "b", "c", "d", "e", "f"] and doc.nocite_all
    refs = [i for i in p.inlines if isinstance(i, Ref)]
    assert [r.kind for r in refs] == [
        "ref",
        "eqref",
        "autoref",
        "autoref",
        "cref",
        "pageref",
        "nameref",
    ]
    links = [i for i in p.inlines if isinstance(i, Link)]
    assert links[0].url == "https://a.b/c_d%20" and links[1].children[0].style.bold
    fns = [i for i in p.inlines if isinstance(i, Footnote)]
    assert len(fns) == 3
    assert doc.labels["orphan"].kind == "other"
    assert any(isinstance(i, Anchor) for i in p.inlines)


def test_bibliography_commands():
    doc = read(r"""\usepackage[style=authoryear,backend=biber]{biblatex}
\addbibresource{refs.bib}\bibliographystyle{plain}
\begin{document}x\printbibliography[title={Works Cited}]\end{document}""")
    assert doc.bib_files == ["refs.bib"] and doc.biblatex_style == "authoryear"
    assert doc.bib_style == "plain"
    assert any(isinstance(b, Bibliography) and b.title == "Works Cited" for b in doc.blocks)
    doc2 = read(
        r"\usepackage[numbers]{natbib}\begin{document}x\bibliography{a,b.bib}\end{document}"
    )
    assert doc2.bib_files == ["a.bib", "b.bib"] and doc2.natbib_numbers is True
    doc3 = read(r"\addbibresource{r.bib} x")
    assert isinstance(doc3.blocks[-1], Bibliography)


def test_thebibliography():
    doc = read(r"""\begin{thebibliography}{9}
\bibitem{k1} First \emph{ref}.
\bibitem[Smith et~al.(2020)]{k2} Second.
\end{thebibliography}""")
    bib = doc.blocks[0]
    assert isinstance(bib, Bibliography) and [i.key for i in bib.items] == ["k1", "k2"]
    assert bib.items[1].label == "Smith et al.(2020)"


def test_verbatim_toc_breaks_and_misc():
    doc = read(r"""
\tableofcontents \listoffigures \listoftables
\begin{verbatim}
  x = 1 % not a comment
\end{verbatim}
\begin{lstlisting}[language=Python]
print("hi")
\end{lstlisting}
\begin{minted}{rust}
fn main() {}
\end{minted}
Inline \verb|a_b%c| and \lstinline{code}.
\begin{comment} hidden \end{comment}
\iffalse also hidden \fi
\newpage \clearpage
\begin{abstract}Abs\end{abstract}
\begin{keywords}k1, k2\end{keywords} \keywords{k3}
\begin{quote}Q\end{quote} \begin{center}C\end{center} \begin{flushright}R\end{flushright}
\begin{acknowledgments}Thanks\end{acknowledgments}
\begin{appendices}\section{X}\end{appendices}
\begin{weirdenv}kept\end{weirdenv}
\begin{minipage}{3cm}mini\end{minipage}
line\\break \newline more \par next
\unknowncmd{kept arg} \unknownnoarg
\item stray
\and \bibitem{z}
""")
    kinds = [type(b) for b in doc.blocks]
    assert kinds.count(TOC) == 3 and kinds.count(PageBreak) == 2
    codes = [b for b in doc.blocks if isinstance(b, CodeBlock)]
    assert codes[0].text == "  x = 1 % not a comment"
    assert codes[1].language == "Python" and codes[2].language == "rust"
    txt = text_of(doc.blocks)
    assert "a_b%c" in txt and "code" in txt and "hidden" not in txt
    assert any(isinstance(b, Abstract) for b in doc.blocks)
    assert any(isinstance(b, Paragraph) and b.style == "Quote" for b in doc.blocks)
    assert any(isinstance(b, Paragraph) and b.align == "right" for b in doc.blocks)
    assert "kept" in txt and "kept arg" in txt and "mini" in txt
    assert any(
        isinstance(i, LineBreak) for b in doc.blocks if isinstance(b, Paragraph) for i in b.inlines
    )
    assert any("unknown environment 'weirdenv'" in w for w in doc.warnings)
    assert any("\\unknowncmd" in w for w in doc.warnings)
    assert doc.meta.keywords == "k3"


def test_input_files_and_sandbox(tmp_path):
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "part.tex").write_text(r"Included \textbf{text}.", encoding="utf-8")
    (tmp_path.parent / "secret.tex").write_text("SECRET", encoding="utf-8")
    src = (
        r"\input{sub/part} \include{sub/part.tex} \input{../secret} \input{missing}"
        r" \import{sub/}{part} \input{}"
    )
    doc = read(src, base_dir=tmp_path)
    txt = text_of(doc.blocks)
    assert txt.count("Included text.") == 3 and "SECRET" not in txt
    assert any("outside the document folder" in w for w in doc.warnings)
    assert any("could not find input file 'missing'" in w for w in doc.warnings)
    doc2 = read(r"\input{../secret}", base_dir=tmp_path, allow_outside=True)
    assert "SECRET" in text_of(doc2.blocks)


def test_input_recursion_guard(tmp_path):
    (tmp_path / "self.tex").write_text(r"x\input{self}", encoding="utf-8")
    doc = read(r"\input{self}", base_dir=tmp_path)
    assert any("too deep" in w for w in doc.warnings)


def test_bookmark_namer_and_si_units():
    n = BookmarkNamer()
    a = n.make("ref_", "fig:a b")
    b = n.make("ref_", "fig:a b")
    long = n.make("ref_", "x" * 80)
    assert a == "ref_fig_a_b" and b == "ref_fig_a_b_2" and len(long) == 40
    assert _si_unit(r"\metre\per\second\squared") == "m/s²"
    assert _si_unit(r"\squared") == ""


def test_counters_and_misc_commands():
    doc = read(r"""
\setcounter{section}{4}\section{Five}\label{s5}
\setcounter{equation}{9}\begin{equation}e\label{e10}\end{equation}
\counterwithin{figure}{section}\counterwithout{figure}{section}
\counterwithout{equation}{section}\numberwithin{thm}{section}
\addcontentsline{toc}{section}{x}\pagestyle{empty}\markboth{a}{b}
\theoremstyle{plain}\definecolor{my}{RGB}{1,2,3}
""")
    assert doc.labels["s5"].number == "5" and doc.labels["e10"].number == "10"


def test_a_long_paragraph_is_built_in_linear_time():
    # Found by fuzzing: merging each piece of text into one string copied the text so
    # far every time, so a 2 MB paragraph took minutes. Runs of text are now capped.
    doc = read("word " * 20000)
    (para,) = doc.blocks
    assert isinstance(para, Paragraph)
    assert "".join(t.text for t in para.inlines) == ("word " * 20000).strip()
    assert len(para.inlines) > 1
    assert all(len(t.text) < 4096 + 16 for t in para.inlines)
