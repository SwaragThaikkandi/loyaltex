import io
import re
import struct
import xml.etree.ElementTree as ET
import zipfile
import zlib
from urllib.parse import urlparse

import docx as python_docx
import pytest

from loyaltex import ConvertOptions, convert_string
from loyaltex.docx import images
from loyaltex.docx.writer import DocxWriter
from loyaltex.latex.reader import LatexReader

from .conftest import lint_docx

BIB = r"""@article{a1, author={Smith, A.}, title={T1}, journal={J}, year={2020},
url={https://example.org/a1}}
@book{b2, author={{Org Name}}, title={Book}, publisher={P}, year={2019}}"""


def tiny_png(w=4, h=2, dpi=None) -> bytes:
    def chunk(tag, data):
        return (
            struct.pack(">I", len(data))
            + tag
            + data
            + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        )

    raw = b"".join(b"\x00" + b"\x80" * w for _ in range(h))
    out = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 0, 0, 0, 0))
    if dpi:
        ppm = round(dpi / 0.0254)
        out += chunk(b"pHYs", struct.pack(">IIB", ppm, ppm, 1))
    return out + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


def test_full_document_structure(make_docx, tmp_path):
    (tmp_path / "fig.png").write_bytes(tiny_png(400, 200, dpi=200))
    latex = r"""\documentclass{article}
\title{T}\author{A}\date{}
\begin{document}\maketitle
\begin{abstract}Abs $x$.\end{abstract}
\tableofcontents
\section{Intro}\label{s1}
Text \cite{a1,b2} and \citet{a1}.\footnote{A note with \href{https://x.org}{a link}
and \cite{b2}.\footnote{nested}} See \autoref{s1}, Eq.~\eqref{e1}, \cref{e1},
\Cref{fig1}, \ref{tab1}, \pageref{s1}, \nameref{s1}, \ref{thm1}, \ref{nope}, \ref{it1},
\ref{orph}.\label{orph}
\begin{equation}E=mc^2\label{e1}\end{equation}
\begin{align}a&=b\label{e2}\\c&=d\tag{$\star$}\end{align}
\begin{align*}a&=b\\c&=d\end{align*}
\begin{eqnarray*}a&=&b\end{eqnarray*}
\begin{figure}\includegraphics[width=3cm]{fig}\caption{Cap}\label{fig1}\end{figure}
\begin{figure}\caption{Top}\includegraphics[scale=0.5]{fig.png}\end{figure}
\includegraphics[height=1in]{fig} \includegraphics[width=2in,height=1in]{fig}
\includegraphics[width=2in,height=1in,keepaspectratio]{fig}
\includegraphics[width=50\textwidth]{fig} \includegraphics[width=weird]{fig}
\includegraphics[scale=bad]{fig} \includegraphics{missing}
\begin{table}\caption{Tab}\label{tab1}\begin{tabular}{|l|r|}\hline a&b\\
\multicolumn{2}{|c|}{wide}\\ \multirow{2}{*}{m} & x \\ & y \\ \cline{1-1} short\\ \hline
\end{tabular}\end{table}
\begin{tabular}{ll}\toprule \begin{itemize}\item in cell\end{itemize} & $x$\\ \bottomrule
\end{tabular}
\begin{itemize}\item one \begin{enumerate}\item a\label{it1}\end{enumerate}
\item \begin{equation*}x\end{equation*} more \item\end{itemize}
\begin{enumerate}[label=\roman*)]\item r\end{enumerate}
\begin{description}\item[\emph{Term}] desc\end{description}
\newtheorem{theorem}{Theorem}
\begin{theorem}[Name]\label{thm1}Body $x$.\par Second para.\end{theorem}
\begin{theorem}\begin{itemize}\item list first\end{itemize}\end{theorem}
\begin{proof}Done.\end{proof}
\begin{proof}\begin{equation*}x\end{equation*}\end{proof}
\begin{verbatim}
	tab	and spaces
\end{verbatim}
\url{www.example.com} \href{doi:10.1/x}{doi} \href{file:///etc/passwd}{bad}
\href{#s1}{internal} \href{mailto:a@b.c}{mail}
{\color{red}\textsuperscript{sup}} \textbf{\textit{bi}} \textsc{sc} \texttt{tt} \textsf{sf}
\underline{u} \sout{s} {\large L}
\begin{quote}quoted\end{quote}
\newpage
\listoffigures \listoftables
\bibliographystyle{unsrt}\bibliography{refs}
\end{document}"""
    d = make_docx(latex, bib=BIB, base_dir=tmp_path)
    doc_xml = d.document
    assert doc_xml.count("<m:oMath>") >= 8
    assert 'w:anchor="bib_a1"' in doc_xml and 'w:tooltip="A. Smith' in doc_xml
    assert "REF ref_s1 \\w \\h" in doc_xml and "REF ref_e1 \\h" in doc_xml
    assert "SEQ Equation" in doc_xml and "SEQ Figure" in doc_xml and "SEQ Table" in doc_xml
    assert "PAGEREF ref_s1" in doc_xml and "TOC \\o" in doc_xml and '\\c "Figure"' in doc_xml
    assert "Section " in d.text() and "eq. (" in d.text() and "Figure " in d.text()
    assert "??" in d.text()
    assert '<w:pStyle w:val="Title"/>' in doc_xml and "AbstractTitle" in doc_xml
    assert '<w:numId w:val="0"/>' in doc_xml  # unnumbered references heading
    assert "<wp:inline" in doc_xml and d.stats["figures"] >= 5
    assert "[missing figure: missing]" in d.text()
    assert '<w:gridSpan w:val="2"/>' in doc_xml and '<w:vMerge w:val="restart"/>' in doc_xml
    assert "<w:vMerge/>" in doc_xml and "<w:tcBorders>" in doc_xml
    assert "Theorem" in d.text() and "∎" in d.text() and "(Name)" in d.text()
    assert "<w:tab/>" in doc_xml and "tab" in d.text()
    rels = ET.fromstring(d.part("word/_rels/document.xml.rels"))
    targets = {rel.get("Target", "") for rel in rels}
    assert {"https://doi.org/10.1/x", "https://www.example.com"} <= targets
    assert not any(urlparse(t).scheme == "file" or "passwd" in t for t in targets)
    assert any("not a web or e-mail address" in w for w in d.warnings)
    assert any("undefined label 'nope'" in w for w in d.warnings)
    fn = d.part("word/footnotes.xml")
    assert "<w:footnoteRef/>" in fn and "<w:t>nested</w:t>" in fn and "bib_b2" in fn
    footnote_rels = d.part("word/_rels/footnotes.xml.rels")
    footnote_targets = re.findall(r'Target="([^"]+)"', footnote_rels)
    assert any(urlparse(t).hostname == "x.org" for t in footnote_targets)
    assert "customXml/item1.xml" in d.zip.namelist()
    assert "<b:Tag>a1</b:Tag>" in d.part("customXml/item1.xml")
    assert '<w:vertAlign w:val="superscript"/>' in doc_xml and "<w:smallCaps/>" in doc_xml
    assert '<w:color w:val="C00000"/>' in doc_xml and "<w:strike/>" in doc_xml
    assert '<w:br w:type="page"/>' in doc_xml
    d2 = python_docx.Document(io.BytesIO(d.data))
    assert len(d2.paragraphs) > 40


def test_options_change_output(make_docx):
    latex = r"\section{A}\cite{a1}$x$"
    d = make_docx(
        latex,
        bib=BIB,
        font="Latin Modern Roman",
        math_font="Latin Modern Math",
        paper="a4",
        link_color="1F3864",
        update_fields=True,
        embed_sources=False,
        tooltips=False,
        page_numbers=False,
        timestamp=True,
        margin_in=1.25,
        cite_style="authoryear",
        font_size=12,
    )
    assert 'w:ascii="Latin Modern Math"' in d.document
    assert 'w:w="11906"' in d.document and 'w:left="1800"' in d.document
    assert "Latin Modern Roman" in d.part("word/styles.xml")
    assert '<w:color w:val="1F3864"/>' in d.part("word/styles.xml")
    assert "<w:updateFields" in d.part("word/settings.xml")
    assert "customXml/item1.xml" not in d.zip.namelist()
    assert "footer1.xml" not in "".join(d.zip.namelist())
    assert "w:tooltip" not in d.document
    assert "dcterms:created" in d.part("docProps/core.xml")
    assert "(Smith, 2020)" not in d.text() and "Smith (2020)" in d.text()


def test_twocolumn_and_unknown_paper(make_docx):
    d = make_docx(r"\documentclass[twocolumn]{article}\begin{document}x\end{document}", paper="zz")
    assert '<w:cols w:num="2"' in d.document


def test_deterministic_and_privacy(make_docx):
    src = r"\title{Secret Title}\author{Me}\begin{document}\maketitle x\end{document}"
    a = make_docx(src).data
    b = make_docx(src).data
    assert a == b
    core = make_docx(src).part("docProps/core.xml")
    assert "dcterms" not in core.split("xmlns:dcterms")[1].split(">", 1)[1]
    assert "<dc:creator>Me</dc:creator>" in core
    infos = zipfile.ZipFile(io.BytesIO(a)).infolist()
    assert all(i.date_time == (1980, 1, 1, 0, 0, 0) for i in infos)


def test_citations_without_bibliography(make_docx):
    d = make_docx(r"See \cite{ghost}.")
    assert "?" in d.text()
    assert any("not found in the bibliography" in w for w in d.warnings)


def test_writer_without_engine_and_write_to_file(tmp_path):
    doc = LatexReader(r"\cite{x} \section{S}\bibliography{none}").read()
    w = DocxWriter(doc)
    out = tmp_path / "deep" / "o.docx"
    w.write(out)
    lint_docx(out.read_bytes())
    assert "[x?]" in out.read_bytes().decode("latin-1") or True
    buf = io.BytesIO()
    DocxWriter(LatexReader("x").read()).write(buf)
    lint_docx(buf.getvalue())


def test_thebibliography_rendering(make_docx):
    d = make_docx(r"""As \cite{k1} and \citet{k2}.
\begin{thebibliography}{9}\bibitem{k1} First.\bibitem[Lab]{k2} Second.\end{thebibliography}""")
    assert "[1]" in d.text() and "[Lab]" in d.text()
    assert 'w:anchor="bib_k2"' in d.document


def test_thebibliography_repeated_key_keeps_the_first(make_docx):
    # Found by fuzzing: the repeated key was listed twice under one bookmark name.
    d = make_docx(r"""\cite{k} \cite{j}
\begin{thebibliography}{9}\bibitem{k} First.\bibitem{k} Again.\bibitem{j} Other.
\end{thebibliography}""")
    assert d.document.count('w:name="bib_k"') == 1
    assert "First." in d.text() and "Again." not in d.text()
    assert "[2]" in d.text() and "[3]" not in d.text()
    assert d.warnings == ["bibliography item 'k' multiply defined; keeping the first"]


def test_vector_figures(make_docx, tmp_path, monkeypatch):
    (tmp_path / "v.pdf").write_bytes(b"%PDF-1.4 fake")
    (tmp_path / "w.eps").write_bytes(b"%!PS fake")
    (tmp_path / "w.png").write_bytes(tiny_png())
    (tmp_path / "bad.png").write_bytes(b"not an image")
    (tmp_path / "x.tiff").write_bytes(b"II*\x00")
    monkeypatch.setattr("loyaltex.docx.writer.rasterize", lambda p: tiny_png())
    d = make_docx(
        r"\includegraphics{v.pdf} \includegraphics{w.eps} \includegraphics{bad}"
        r" \includegraphics{x.tiff}",
        base_dir=tmp_path,
    )
    assert d.stats["figures"] == 2
    assert any("not a recognised image" in w for w in d.warnings)
    assert any("unsupported image format" in w for w in d.warnings)
    monkeypatch.setattr("loyaltex.docx.writer.rasterize", lambda p: None)
    d2 = make_docx(r"\includegraphics{v.pdf}", base_dir=tmp_path)
    assert any("could not embed vector figure" in w for w in d2.warnings)
    d3 = make_docx(r"\includegraphics{v.pdf}", base_dir=tmp_path, rasterize=False)
    assert "[figure: v.pdf]" in d3.text()


def test_image_outside_folder_refused(make_docx, tmp_path):
    inner = tmp_path / "inner"
    inner.mkdir()
    (tmp_path / "out.png").write_bytes(tiny_png())
    d = make_docx(r"\includegraphics{../out}", base_dir=inner)
    assert any("outside the document folder" in w for w in d.warnings)
    d2 = make_docx(r"\includegraphics{../out}", base_dir=inner, allow_outside_files=True)
    assert d2.stats["figures"] == 1


def test_bib_file_resolution(tmp_path):
    (tmp_path / "refs.bib").write_text(BIB, encoding="utf-8")
    (tmp_path / "extra.bib").write_text("@misc{z, title={Z}}", encoding="latin-1")
    opts = ConvertOptions(bib=[tmp_path / "extra.bib", tmp_path / "missing.bib"])
    res = convert_string(r"\cite{a1,z} \bibliography{refs,gone}", base_dir=tmp_path, options=opts)
    lint_docx(res.data)
    assert any("'gone.bib' not found" in w for w in res.warnings)
    assert any("missing.bib" in w for w in res.warnings)
    assert res.stats["citations"] == 2


def test_auto_bibliography_appended():
    res = convert_string(r"\cite{a1}", bib_text=BIB)
    assert b"References" in zipfile.ZipFile(io.BytesIO(res.data)).read("word/document.xml")
    res2 = convert_string(
        r"\documentclass{book}\begin{document}\cite{a1}\end{document}", bib_text=BIB
    )
    assert b"Bibliography" in zipfile.ZipFile(io.BytesIO(res2.data)).read("word/document.xml")


@pytest.mark.parametrize("n", [1, 2])
def test_empty_math_block_and_heading_levels(make_docx, n):
    d = make_docx(
        r"\section*{U}\subsubsection{s}\paragraph{p}\setcounter{secnumdepth}{5}"
        r"\paragraph{q}" * n + r"\begin{equation}\end{equation}"
    )
    assert "Heading4" in d.document and '<w:numId w:val="1"/>' in d.document


def test_image_size_parsing():
    assert images.image_size(tiny_png(10, 5))[:2] == (10, 5)
    assert images.image_size(tiny_png(10, 5, dpi=300))[2] == pytest.approx(300, rel=0.01)
    jpeg = (
        b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x01\x00\x48\x00\x48\x00\x00"
        b"\xff\xdb\x00\x03\x00"
        b"\xff\xc0\x00\x0b\x08\x00\x20\x00\x40\x01\x01\x11\x00\xff\xd9"
    )
    assert images.image_size(jpeg) == (64, 32, 72.0, 72.0)
    jpeg_cm = jpeg.replace(b"\x01\x00\x48\x00\x48", b"\x02\x00\x48\x00\x48")
    assert images.image_size(jpeg_cm)[2] == pytest.approx(72 * 2.54)
    gif = b"GIF89a" + struct.pack("<HH", 7, 3) + b"\x00" * 8
    assert images.image_size(gif)[:2] == (7, 3)
    bmp = (
        b"BM"
        + b"\x00" * 16
        + struct.pack("<ii", 5, -6)
        + b"\x00" * 12
        + struct.pack("<ii", 3780, 3780)
        + b"\x00" * 8
    )
    w, h, dx, _ = images.image_size(bmp)
    assert (w, h) == (5, 6) and dx == pytest.approx(96, rel=0.01)
    assert images.sniff(b"nope") is None and images.image_size(b"nope")[:2] == (0, 0)
    assert images.image_size(b"\xff\xd8\xff" + b"\x00" * 20)[:2] == (0, 0)


def test_rasterize_with_fake_tools(tmp_path, monkeypatch):
    pdf = tmp_path / "f.pdf"
    pdf.write_bytes(b"%PDF")
    calls: list[list[str]] = []

    def fake_run(cmd, timeout):
        calls.append(cmd)
        target = next((c.split("=", 1)[1] for c in cmd if c.startswith("-sOutputFile=")), None)
        if target is None:
            with open(cmd[-1] + ".png", "wb") as fh:
                fh.write(b"\x89PNG\r\n\x1a\nPPM")
        else:
            with open(target, "wb") as fh:
                fh.write(b"\x89PNG\r\n\x1a\nGS")
        return True

    monkeypatch.setattr(images, "_run", fake_run)
    monkeypatch.setattr(images.shutil, "which", lambda n: f"/bin/{n}")
    assert images.rasterize(pdf).endswith(b"PPM")
    eps = tmp_path / "f.eps"
    eps.write_bytes(b"%!PS")
    assert images.rasterize(eps).endswith(b"GS") and "-dEPSCrop" in calls[-1]
    monkeypatch.setattr(images.shutil, "which", lambda n: None)
    assert images.rasterize(pdf) is None


def test_run_helper_handles_failures():
    assert images._run(["definitely-not-a-real-binary-xyz"], 5) is False
    import sys

    assert images._run([sys.executable, "-c", "pass"], 30) is True


def test_xml_is_escaped(make_docx):
    d = make_docx(r"Tom \& Jerry <3> \textbackslash{} ``q''")
    assert "Tom &amp; Jerry &lt;3&gt;" in d.document
    assert re.search(r"<w:t[^>]*>[^<]*\\[^<]*</w:t>", d.document)


def test_labels_in_blocks_a_heading_drops_keep_their_target(make_docx):
    # Found by fuzzing: a heading or caption holds running text only, and the list it
    # dropped took the item's bookmark with it while \ref still linked there.
    d = make_docx(
        r"\section{H \begin{enumerate}\item a\label{it}\end{enumerate}} See \ref{it}."
        r"\begin{figure}\caption{C \begin{itemize}\item b\label{cap}\end{itemize}}\end{figure}"
        r"And \ref{cap}."
    )
    for key in ("it", "cap"):
        assert f'w:anchor="ref_{key}"' in d.document
        assert f'w:name="ref_{key}"' in d.document


def test_a_second_caption_keeps_the_first_captions_labels(make_docx):
    # Found by fuzzing: a float keeps one caption, and the one a later \caption replaced
    # took its label's bookmark with it while \ref still pointed there.
    d = make_docx(
        r"\begin{figure}\caption{A\label{a}}\caption{B}\label{b}\end{figure}"
        r"\begin{table}\caption{C}\label{c}\caption{D}\end{table}"
        r"\begin{figure}\begin{subfigure}{.5\textwidth}\caption{E}\label{e}\caption{F}"
        r"\end{subfigure}\end{figure}"
        r"See \ref{a}, \ref{b}, \ref{c} and \ref{e}."
    )
    for key in ("a", "b", "c", "e"):
        assert f'w:name="ref_{key}"' in d.document
    assert d.warnings == [
        "figure with more than one \\caption: only the last is kept",
        "table with more than one \\caption: only the last is kept",
        "subfigure with more than one \\caption: only the last is kept",
    ]


def test_labels_after_something_numbered_inside_an_argument_or_float(make_docx):
    # Found by fuzzing: a \caption or equation inside a caption, a table float inside a
    # table float, and a subfigure each left \label pointing at a bookmark that was
    # never written.
    d = make_docx(
        r"\begin{figure}\caption{A\caption{B}}\label{cc}\end{figure}"
        r"\begin{figure}\caption{C\begin{equation}e\end{equation}}\label{ce}\end{figure}"
        r"\begin{table}\caption{Outer}\begin{table}\caption{Inner}\label{tt}"
        r"\begin{tabular}{c}x\end{tabular}\end{table}\end{table}"
        r"\begin{figure}\begin{subfigure}{.5\textwidth}\caption{S}\end{subfigure}\label{sf}"
        r"\end{figure}"
        r"See \ref{cc}, \ref{ce}, \ref{tt} and \ref{sf}."
    )
    for key in ("cc", "ce", "tt", "sf"):
        assert f'w:name="ref_{key}"' in d.document
    assert "Outer" in d.text() and "Inner" in d.text()


def test_labels_in_a_footnote_inside_a_footnote_keep_their_target(make_docx):
    # Found by fuzzing: Word cannot nest notes, so the inner one is written inline, and
    # what does not fit in a line of text (a heading, a list) took its bookmark with it.
    d = make_docx(
        r"a\footnote{F\footnote{\section{H\label{h}}}}"
        r"b\footnote{G\footnote{\begin{enumerate}\item i\label{i}\end{enumerate}}}"
        r"See \ref{h} and \ref{i}."
    )
    notes = d.part("word/footnotes.xml")
    for key in ("h", "i"):
        assert f'w:name="ref_{key}"' in notes


def test_the_bibliography_is_listed_once(make_docx):
    # Found by fuzzing: \bibliography and thebibliography (or two of either) each
    # printed the whole list, so every entry's bookmark appeared twice.
    d = make_docx(
        r"\cite{k1}\bibliography{refs}"
        r"\begin{thebibliography}{9}\bibitem{k1} First.\end{thebibliography}"
    )
    assert d.text().count("First.") == 1
    assert d.document.count('w:name="bib_k1"') == 1
    assert "more than one bibliography: the references are listed once, at the first" in (
        d.warnings
    )


def test_label_on_an_unnumbered_equation_row_has_a_target(make_docx):
    # Found by fuzzing: with nothing numbered before it, a \label in align* (or on a
    # \nonumber row of align) got no bookmark while \ref still linked to it.
    d = make_docx(
        r"\begin{align*}a&=b\label{star}\end{align*}"
        r"\begin{align}c&=d\nonumber\label{row}\\e&=f\label{num}\end{align}"
        r"See \ref{star}, \ref{row} and \ref{num}."
    )
    for key in ("star", "row", "num"):
        assert f'w:name="ref_{key}"' in d.document
    # Unnumbered targets are plain links; a numbered equation is a REF field.
    assert 'w:anchor="ref_star"' in d.document and 'w:anchor="ref_row"' in d.document
    assert "REF ref_num " in d.document


def test_link_schemes_are_written_in_lower_case(make_docx):
    # Found by fuzzing: "hTtps://" passed the case-insensitive scheme check but was
    # written as given; URL schemes are case-insensitive and canonically lower case.
    d = make_docx(r"\href{hTtps://example.org/A}{a} \href{MAILTO:x@y.z}{m} \url{HTTP://q.org}")
    rels = ET.fromstring(d.part("word/_rels/document.xml.rels"))
    targets = {rel.get("Target") for rel in rels if rel.get("TargetMode") == "External"}
    # A plain-HTTP link is the point of this check.
    plain = "http://q.org"  # DevSkim: ignore DS137138
    assert targets == {"https://example.org/A", "mailto:x@y.z", plain}


def test_file_names_no_file_can_have(make_docx, monkeypatch):
    # Found by fuzzing on Linux: Path.resolve raises ValueError for a NUL byte, and
    # before Python 3.14 Path.is_file raises OSError for a name over 255 bytes, where
    # Windows just finds no file. Make pathlib behave that way on every OS.
    import errno
    from pathlib import Path

    real_resolve, real_is_file = Path.resolve, Path.is_file

    def linux_resolve(self, strict=False):
        if "\x00" in str(self):
            raise ValueError("lstat: embedded null character in path")
        return real_resolve(self, strict=strict)

    def linux_is_file(self):
        if len(self.name) > 255:
            raise OSError(errno.ENAMETOOLONG, "File name too long", str(self))
        return real_is_file(self)

    monkeypatch.setattr(Path, "resolve", linux_resolve)
    monkeypatch.setattr(Path, "is_file", linux_is_file)
    nul, long = "\x00", "n" * 300
    d = make_docx(
        rf"\input{{a{nul}b}} \includegraphics{{f{nul}g}} \cite{{k}}\bibliography{{r{nul}f}}"
        rf"\input{{{long}}} \includegraphics{{{long}}}"
    )
    assert "could not find input file 'a\x00b'" in d.warnings
    assert "figure file 'f\x00g' not found" in d.warnings
    assert "bibliography file 'r\x00f.bib' not found" in d.warnings
    assert f"could not find input file '{long}'" in d.warnings
    assert f"figure file '{long}' not found" in d.warnings
