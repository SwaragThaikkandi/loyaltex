"""Input that TeX rejects, or that would take for ever, must not hang or break a .docx.

Every case here was found by fuzzing or by looking for its relatives.
"""

from __future__ import annotations

import time

import pytest

from loyaltex.api import ConversionError


@pytest.mark.parametrize(
    "source",
    [
        r"\newcommand{\a}{x\a\a}\a",  # calls itself twice
        r"\newcommand{\a}[1]{#1#1\a{#1#1}}\a{x}",  # and doubles its argument
        r"\def\a{\b\b}\def\b{\a y\a}\a",
        "".join(
            rf"\newcommand{{\{c}}}{{\{d}\{d}\{d}\{d}\{d}\{d}\{d}\{d}}}"
            for c, d in zip("abcdefghi", "bcdefghij", strict=True)
        )
        + r"\newcommand{\j}{ha }\a",  # a billion laughs
        r"\newenvironment{e}{x\begin{e}\begin{e}}{}\begin{e}",
        r"\DeclareRobustCommand{\a}{$x$\a}\section{\a}\a",
    ],
)
def test_runaway_macros_stop(make_docx, source):
    start = time.perf_counter()
    try:
        d = make_docx(source)
    except ConversionError:
        pass
    else:
        assert any("macro expansion limit" in w for w in d.warnings), d.warnings
    assert time.perf_counter() - start < 10


def test_repeated_input_is_limited(make_docx, tmp_path):
    (tmp_path / "part.tex").write_text("word " * 2000, encoding="utf-8")
    d = make_docx(r"\input{part}" * 400, base_dir=tmp_path)
    assert any("limit" in w for w in d.warnings)
    twice = make_docx(r"\input{part}\input{part}", base_dir=tmp_path)
    assert not twice.warnings and twice.text().count("word") == 4000


def test_a_long_document_with_many_macros_is_not_cut(make_docx):
    d = make_docx(r"\newcommand{\R}{the real numbers}" + r"Over \R{} it holds. " * 5000)
    assert not d.warnings and d.text().count("the real numbers") == 5000


HUGE = "9" * 6000


@pytest.mark.parametrize(
    "source",
    [
        r"\begin{tabular}{*{999999999}{c}}a&b\end{tabular}",
        r"\begin{tabular}{*{99}{*{99}{*{99}{c}}}}a&b\end{tabular}",
        r"\begin{tabular}{cc}\multicolumn{999999999}{c}{a}\\ \cline{1-999999999} b\end{tabular}",
        r"\begin{tabular}{cc}\multirow{999999999}{*}{a}&b\\ c&d\end{tabular}",
        rf"\begin{{tabular}}{{*{{{HUGE}}}{{c}}}}a\end{{tabular}}",
        rf"\newcommand{{\a}}[{HUGE}]{{x}}\a{{y}}",
        r"\newenvironment{e}[999999999]{x}{}\begin{e}a\end{e}",
        rf"\setcounter{{section}}{{{HUGE}}}\section{{A}}\addtocounter{{section}}{{{HUGE}}}\section{{B}}",
        rf"\begin{{enumerate}}[start={HUGE}]\item a\end{{enumerate}}",
        r"\setcounter{part}{99999999}\part{A}",
        rf"$\lxtikz{{{HUGE}}}$",
        r"\definecolor{c}{rgb}{1e999,-5,nan}\textcolor{c}{x}\definecolor{d}{rgb}{1}\textcolor{d}{y}",
        r"\newcommand{\a}[1]{#²#0#1}\a{x}",
        r"\iffalse" * 20_000,
        r"\iffalse a \fi" * 5000 + r"\iffalse",
    ],
)
def test_huge_numbers(make_docx, source):
    start = time.perf_counter()
    make_docx(source + " end")
    assert time.perf_counter() - start < 10


def test_deep_groups_keep_their_text(make_docx):
    start = time.perf_counter()
    for depth in (100, 20_000):  # TeX stops at 255; loyaltex then ignores the braces
        d = make_docx("{" * depth + "x" * 20_000 + "}" * depth + r"\section{" + "{" * depth + "y")
        assert "x" * 20_000 in d.text()
    assert time.perf_counter() - start < 10


# -- labels -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "source",
    [
        r"\ref{e}\begin{figure}\caption*{\caption{\label{e}}}\end{figure}",
        r"\ref{e}\begin{figure}\caption*{A\label{e}}\end{figure}",
        r"\ref{e}\pageref{e}\begin{table}\caption*{\caption{\label{e}",
    ],
)
def test_label_in_an_unnumbered_caption(make_docx, source):
    d = make_docx(source)
    assert 'w:name="ref_e"' in d.document and not any("no place" in w for w in d.warnings)


def test_a_label_without_a_place_still_gets_a_target():
    """The writer never leaves a link dead, whatever the reader made of the document."""
    from loyaltex.docx.writer import DocxWriter
    from loyaltex.model import Document, LabelInfo, Meta, Paragraph, Ref, Table, Text

    from .docx_lint import lint_docx

    for last in (Paragraph([Text("x")]), Table([], [], [])):
        first = Paragraph([Ref("k", "ref"), Ref("k", "pageref")])
        labels = {"k": LabelInfo("figure", "1", "ref_k")}
        doc = Document([first, last], Meta(), labels, [], None, [])
        lint_docx(DocxWriter(doc).to_bytes())
        assert doc.warnings == [
            "label 'k' has no place in the Word document; its links go to the end"
        ]
