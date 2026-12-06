import json
import os
import shutil
import types
from pathlib import Path

import pytest

from loyaltex import ConvertOptions, convert_string
from loyaltex.cli import main
from loyaltex.docx import tikz as tz
from loyaltex.docx import writer as wr
from loyaltex.latex.reader import LatexReader, extract_tikz
from loyaltex.model import MathBlock, Paragraph, Tikz

from .conftest import lint_docx

FAKE_PDF = b"%PDF-1.5\n1 0 obj << /Type /Page /MediaBox [0 0 144.5 72.25] >> endobj\n"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16
SVG = b'<?xml version="1.0"?><svg xmlns="http://www.w3.org/2000/svg"/>'


def tikz_nodes(blocks):
    for b in blocks:
        for x in getattr(b, "inlines", None) or []:
            if isinstance(x, Tikz):
                yield x
        yield from tikz_nodes(getattr(b, "blocks", None) or [])


# ---------------------------------------------------------------------------
# extraction in the reader
# ---------------------------------------------------------------------------


def test_extract_tikz_forms():
    src = (
        "a \\tikz\\draw (0,0) -- (1,0); b \\tikz[baseline]{\\fill (0,0) circle (1pt);} c\n"
        "% \\begin{tikzpicture} commented \\end{tikzpicture}\n"
        "\\begin{tikzpicture}\\node {\\begin{tikzpicture}\\end{tikzpicture}};\\end{tikzpicture}\n"
        "\\begin{circuitikz}\\draw (0,0) to[R] (2,0);\\end{circuitikz}\n"
        "\\begin{pgfpicture}\\end{pgfpicture} \\tikzset{x=1} \\begin{tikzcd}A\\end{tikzcd}\n"
        "\\tikz unterminated"
    )
    seen = []
    out = extract_tikz(src, lambda raw: seen.append(raw) or f"<{len(seen)}>")
    assert seen[0] == "\\tikz\\draw (0,0) -- (1,0);"
    assert seen[1] == "\\tikz[baseline]{\\fill (0,0) circle (1pt);}"
    assert seen[2].count("\\begin{tikzpicture}") == 2  # nested, captured whole
    assert seen[3].startswith("\\begin{circuitikz}") and seen[4].startswith("\\begin{pgfpicture}")
    assert seen[5] == "\\begin{tikzcd}A\\end{tikzcd}" and len(seen) == 6
    assert "% \\begin{tikzpicture} commented" in out and "\\tikzset{x=1}" in out
    assert out.endswith("\\tikz unterminated")
    assert extract_tikz("no pictures", lambda r: "X") == "no pictures"
    unterminated = "\\begin{tikzpicture} never closed"
    assert extract_tikz(unterminated, lambda r: "X") == unterminated


def test_reader_tikz_in_text_figures_and_math():
    src = r"""\documentclass{article}
\usepackage{tikz-cd} % pictures need this
\begin{document}
Inline \tikz\fill (0,0) circle (1pt); dot and $\tikz\draw (0,0)--(1,0); + x$.
\begin{figure}\centering\begin{tikzpicture}\draw (0,0) rectangle (1,1);\end{tikzpicture}
\caption{Box}\end{figure}
\[ \begin{tikzcd} A \arrow[r] & B \end{tikzcd} \]
$$\begin{tikzcd} C \end{tikzcd} = y$$
\begin{equation*}\begin{tikzcd} D \end{tikzcd}\end{equation*}
\begin{equation}\begin{tikzcd} E \end{tikzcd} \qquad z\end{equation}
\begin{math}\tikz\fill (0,0) circle (1pt);\end{math} \ensuremath{\tikz\draw (0,0);}
\(\tikz\draw (0,0);\)
\end{document}"""
    doc = LatexReader(src).read()
    found = [t.source for t in tikz_nodes(doc.blocks)]
    assert len(found) == 10
    assert any(s.startswith("\\begin{tikzcd} A") for s in found)
    assert doc.tikz_preamble.startswith("\\documentclass{article}")
    assert "% pictures need this" in doc.tikz_preamble
    centred = [
        b
        for b in doc.blocks
        if isinstance(b, Paragraph)
        and b.align == "center"
        and any(isinstance(x, Tikz) for x in b.inlines)
    ]
    assert len(centred) >= 4  # display-math pictures became centred figure paragraphs
    maths = [b for b in doc.blocks if isinstance(b, MathBlock)]
    assert [r.cells[0] for b in maths for r in b.rows] == ["= y", "\\qquad z"]
    assert not doc.warnings
    assert LatexReader("fragment").read().tikz_preamble == ""


# ---------------------------------------------------------------------------
# preamble, safety and helpers
# ---------------------------------------------------------------------------

PREAMBLE = r"""\documentclass[twocolumn]{article}
\usepackage[margin=1in]{geometry}
\usepackage{hyperref,xcolor}
\usepackage[numbers]{natbib}
\usepackage{pgfplots}\pgfplotsset{compat=1.18}
\usetikzlibrary{arrows.meta}
\definecolor{loyal}{RGB}{31,56,100}
\newcommand{\R}{\mathbb{R}}
% \usepackage{commented}
\title{A {nested} title}\author{Me}
\bibliographystyle{plain}
\usepackage{lipsum}
"""


def test_filter_and_minimal_preamble():
    full = tz.filter_preamble(PREAMBLE)
    for gone in ("documentclass", "geometry", "natbib", "\\title", "\\author", "bibliographystyle"):
        assert gone not in full
    for kept in ("hyperref,xcolor", "pgfplots", "\\usetikzlibrary{arrows.meta}", "loyal", "lipsum"):
        assert kept in full
    mini = tz.minimal_preamble(PREAMBLE)
    assert "\\usepackage{xcolor}" in mini and "\\usepackage{pgfplots}" in mini
    assert "\\pgfplotsset{compat=1.18}" in mini and "\\newcommand{\\R}" in mini
    assert "lipsum" not in mini and "hyperref" not in mini and "commented" not in mini
    assert tz.filter_preamble("") == "" and tz.minimal_preamble("") == ""
    assert tz._skip_args("\\x[a]{b{c}}tail", 2) == len("\\x[a]{b{c}}")
    assert tz._skip_args("{\\}}", 0) == 4 and tz._skip_args("{open", 0) == 6


def test_standalone_document_adds_packages():
    doc = tz.standalone_document("% pre\n", "\\begin{tikzcd}A\\end{tikzcd}")
    assert doc.startswith("\\documentclass[border=1pt]{standalone}\n\\usepackage{tikz}\n")
    assert "\\usepackage{tikz-cd}" in doc and doc.rstrip().endswith("\\end{document}")
    circ = tz.standalone_document("", "\\begin{circuitikz}\\end{circuitikz}")
    assert "\\usepackage{circuitikz}" in circ
    assert (
        "circuitikz"
        not in tz.standalone_document("\\usepackage{circuitikz}", "\\draw;")
        .split("\\usepackage{circuitikz}", 1)[1]
        .split("\\begin{document}")[0]
    )


@pytest.mark.parametrize(
    ("text", "outside", "bad"),
    [
        ("\\draw (0,0);", False, None),
        ("\\immediate\\write18{rm -rf}", False, "uses"),
        ("\\directlua{os.exit()}", False, "uses"),
        ("\\input{/etc/passwd}", False, "outside"),
        ("\\input{C:/secrets.tex}", False, "outside"),
        ("\\addplot table[x=a]{../data.csv};", False, "outside"),
        ("\\includegraphics[width=1cm]{~/me.png}", False, "outside"),
        ("\\input{/etc/passwd}", True, None),
        ("\\addplot table {data/run.csv};", False, None),
    ],
)
def test_unsafe_reason(text, outside, bad):
    reason = tz.unsafe_reason(text, outside)
    assert (reason is None) if bad is None else (bad in reason)


def test_pdf_size_and_tex_error(tmp_path):
    assert tz.pdf_size(FAKE_PDF) == (144.5, 72.25)
    assert tz.pdf_size(b"%PDF no box") is None  # e.g. page objects in object streams
    png_625px = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR" + (625).to_bytes(4, "big") * 2
    assert tz.png_points(png_625px) == (150.0, 150.0)
    assert tz.png_points(PNG) is None
    log = tmp_path / "figure.log"
    log.write_text("This is TeX\n! Undefined control sequence.\nl.3 \\foo\n", encoding="utf-8")
    assert tz._tex_error(log) == "Undefined control sequence. (l.3 \\foo)"
    log.write_text("! Emergency stop.", encoding="utf-8")
    assert tz._tex_error(log) == "Emergency stop."
    log.write_text("all fine", encoding="utf-8")
    assert tz._tex_error(log) == "LaTeX produced no PDF"
    assert tz._tex_error(tmp_path / "missing.log") == "LaTeX did not run"


# ---------------------------------------------------------------------------
# renderer with a fake toolchain
# ---------------------------------------------------------------------------


class FakeTeX:
    """Pretends to be pdflatex and pdftocairo by writing their output files."""

    def __init__(self, fail_engine=0, write_svg=True):
        self.calls = []
        self.fail_engine = fail_engine
        self.write_svg = write_svg

    def __call__(self, cmd, cwd, env, timeout):
        self.calls.append(cmd)
        out = Path(cwd)
        job = Path(cmd[-1]).stem
        if "-svg" in cmd:
            if self.write_svg:
                (out / cmd[-1]).write_bytes(SVG)
            return self.write_svg
        if self.fail_engine:
            self.fail_engine -= 1
            (out / f"{job}.log").write_text(
                "! LaTeX Error: File `x.sty' not found.\n", encoding="utf-8"
            )
            return False
        (out / f"{job}.pdf").write_bytes(FAKE_PDF)
        return True


@pytest.fixture
def toolchain(monkeypatch):
    tools = {
        "pdflatex": "/tex/pdflatex",
        "lualatex": "/tex/lualatex",
        "pdftocairo": "/p/pdftocairo",
        "pdftoppm": "/p/pdftoppm",
    }
    monkeypatch.setattr(tz.shutil, "which", lambda name: tools.get(name))
    monkeypatch.setattr(tz, "rasterize", lambda pdf, dpi=300, timeout=60: PNG)
    monkeypatch.setattr(
        tz.subprocess,
        "run",
        lambda *a, **k: types.SimpleNamespace(stdout="pdfTeX 3.14 (TeX Live 2026)"),
    )
    return tools


def test_renderer_compiles_caches_and_runs_in_parallel(toolchain, tmp_path):
    fake = FakeTeX()
    warns = []
    r = tz.TikzRenderer(
        tmp_path, PREAMBLE, cache_dir=tmp_path / "cache", runner=fake, warn=warns.append, jobs=3
    )
    assert r.available and r.engine == "/tex/pdflatex"
    out = r.render_many(["\\tikz\\draw (0,0);", "\\tikz\\fill (0,0);", "\\tikz\\draw (0,0);"])
    assert len(out) == 2 and all(v is not None for v in out.values())
    res = out["\\tikz\\draw (0,0);"]
    assert res.png == PNG and res.svg == SVG and (res.width_pt, res.height_pt) == (144.5, 72.25)
    engine_cmds = [c for c in fake.calls if "-svg" not in c]
    assert engine_cmds[0][:3] == ["/tex/pdflatex", "-no-shell-escape", "-interaction=nonstopmode"]
    before = len(fake.calls)
    again = tz.TikzRenderer(tmp_path, PREAMBLE, cache_dir=tmp_path / "cache", runner=fake)
    assert again.render("\\tikz\\draw (0,0);") == res and len(fake.calls) == before  # cached
    env = r.environment()
    assert env["openin_any"] == "p" and env["openout_any"] == "p"
    assert env["TEXINPUTS"].split(os.pathsep)[:2] == [".", str(tmp_path.resolve())]
    assert engine_cmds[0][-1] == tz.JOB_NAME + ".tex"
    assert not warns and r.render_many([]) == {}
    single = tz.TikzRenderer(tmp_path, "", runner=FakeTeX(), jobs=1)
    assert single.render_many(["\\tikz\\x;", "\\tikz\\y;"]).keys() == {"\\tikz\\x;", "\\tikz\\y;"}


class ObjectStreamTeX(FakeTeX):
    """Like TeX Live's pdfTeX: the page dictionary (and its MediaBox) is compressed."""

    def __call__(self, cmd, cwd, env, timeout):
        ok = super().__call__(cmd, cwd, env, timeout)
        pdf = Path(cwd) / (Path(cmd[-1]).stem + ".pdf")
        if "-svg" not in cmd and pdf.is_file():
            pdf.write_bytes(b"%PDF-1.5\n1 0 obj << /Type /ObjStm /N 3 >> stream ... endstream\n")
        return ok


def test_renderer_sizes_from_png_when_mediabox_is_hidden(toolchain, monkeypatch, tmp_path):
    png = (
        b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR" + (625).to_bytes(4, "big") + (125).to_bytes(4, "big")
    )
    monkeypatch.setattr(tz, "rasterize", lambda pdf, dpi=300, timeout=60: png)
    res = tz.TikzRenderer(tmp_path, runner=ObjectStreamTeX()).render("\\tikz\\draw (0,0);")
    assert res is not None and (res.width_pt, res.height_pt) == (150.0, 30.0)
    monkeypatch.setattr(tz, "rasterize", lambda pdf, dpi=300, timeout=60: PNG)  # unreadable
    res = tz.TikzRenderer(tmp_path, runner=ObjectStreamTeX()).render("\\tikz\\fill (0,0);")
    assert res is not None and (res.width_pt, res.height_pt) == (200.0, 100.0)


def test_renderer_falls_back_to_minimal_preamble_and_reports_errors(toolchain, tmp_path):
    fake = FakeTeX(fail_engine=1)
    warns = []
    r = tz.TikzRenderer(tmp_path, PREAMBLE, runner=fake, warn=warns.append)
    assert r.render("\\tikz\\draw (0,0);") is not None
    assert sum("-svg" not in c for c in fake.calls) == 2 and not warns
    broken = tz.TikzRenderer(tmp_path, PREAMBLE, runner=FakeTeX(fail_engine=5), warn=warns.append)
    assert broken.render("\\begin{tikzpicture}\\oops\\end{tikzpicture}") is None
    assert "File `x.sty' not found" in warns[-1] and "\\begin{tikzpicture}" in warns[-1]
    blank = tz.TikzRenderer(tmp_path, "", runner=FakeTeX(fail_engine=5), warn=warns.append)
    assert blank.render("   ") is None and warns[-1].endswith(": ?")
    no_svg = tz.TikzRenderer(tmp_path, "", runner=FakeTeX(write_svg=False))
    assert no_svg.render("\\tikz\\x;").svg is None


def test_renderer_refuses_unsafe_and_handles_missing_tools(toolchain, tmp_path, monkeypatch):
    warns = []
    fake = FakeTeX()
    r = tz.TikzRenderer(tmp_path, "", runner=fake, warn=warns.append)
    assert r.render("\\tikz\\node {\\input{/etc/passwd}};") is None and not fake.calls
    assert "outside the document folder" in warns[-1]
    bad_pre = tz.TikzRenderer(tmp_path, "\\immediate\\write18{x}", runner=fake, warn=warns.append)
    assert bad_pre.render("\\tikz\\x;") is None and "immediate" in warns[-1]
    monkeypatch.setattr(tz, "rasterize", lambda pdf, dpi=300, timeout=60: None)
    assert (
        tz.TikzRenderer(tmp_path, "", runner=FakeTeX(), warn=warns.append).render("\\tikz\\x;")
        is None
    )
    assert "could not be rasterised" in warns[-1]
    monkeypatch.setattr(tz.shutil, "which", lambda name: None)
    none = tz.TikzRenderer(tmp_path)
    assert not none.available and "no LaTeX engine" in none.why_unavailable()
    monkeypatch.setattr(
        tz.shutil, "which", lambda name: "/tex/pdflatex" if name == "pdflatex" else None
    )
    no_raster = tz.TikzRenderer(tmp_path)
    assert not no_raster.available and "rasteriser" in no_raster.why_unavailable()
    assert tz.TikzRenderer(tmp_path, engine="xelatex").engine is None


def test_miktex_command_and_cache_errors(toolchain, tmp_path, monkeypatch):
    monkeypatch.setattr(
        tz.subprocess,
        "run",
        lambda *a, **k: types.SimpleNamespace(stdout="MiKTeX-pdfTeX 4.21 (MiKTeX 25.4)"),
    )
    r = tz.TikzRenderer(tmp_path, engine="lualatex", runner=FakeTeX())
    cmd = r.command("figure.tex")
    assert cmd[0] == "/tex/lualatex" and "--disable-write18" in cmd and "--disable-installer" in cmd
    assert any(c.startswith("--include-directory=") for c in cmd)
    assert r.command("x.tex") == r.command("x.tex")  # version probed once

    def boom(*a, **k):
        raise OSError("gone")

    monkeypatch.setattr(tz.subprocess, "run", boom)
    assert "-no-shell-escape" in tz.TikzRenderer(tmp_path, runner=FakeTeX()).command("f.tex")
    cache = tmp_path / "c"
    cache.mkdir()
    r2 = tz.TikzRenderer(tmp_path, cache_dir=cache, runner=FakeTeX())
    key = r2._key("\\tikz\\x;")
    (cache / f"{key}.json").write_text("{broken", encoding="utf-8")
    (cache / f"{key}.png").write_bytes(PNG)
    assert r2._cached(key) is None and r2.render("\\tikz\\x;") is not None
    assert json.loads((cache / f"{key}.json").read_text())["w"] == 144.5
    blocker = tmp_path / "file"
    blocker.write_text("x")
    r3 = tz.TikzRenderer(tmp_path, cache_dir=blocker / "sub", runner=FakeTeX())
    assert r3.render("\\tikz\\y;") is not None  # cache write failure is not fatal


def test_run_helper(tmp_path):
    import sys

    assert tz._run([sys.executable, "-c", "pass"], str(tmp_path), {}, 30) is True
    assert tz._run(["no-such-binary-loyaltex"], str(tmp_path), {}, 5) is False


# ---------------------------------------------------------------------------
# writer integration (fake renderer)
# ---------------------------------------------------------------------------


class FakeRenderer:
    available = True

    def __init__(self, base_dir, preamble="", **kw):
        self.kw = kw

    def why_unavailable(self):
        return "nope"

    def render_many(self, sources):
        return {
            s: (
                None
                if "fail" in s
                else tz.Rendered(
                    PNG, SVG if "vec" in s else None, 1000.0 if "wide" in s else 100, 50
                )
            )
            for s in sources
        }


DOC = r"""\begin{document}
\begin{figure}\centering\tikz\draw (0,0) -- (1,0) node {vec};\caption{Picture \tikz\fill (0,0);}
\end{figure}
\begin{itemize}\item[\tikz\fill (0,0);] x \tikz{\draw (0,0) node {wide};}\end{itemize}
\begin{tabular}{l}\tikz{\draw (1,1) node {fail};}\\\end{tabular}
Note\footnote{in a note \tikz\draw (2,2);} \href{https://example.org}{\tikz\draw (3,3);}
\newtheorem{thm}{Theorem}\begin{thm}\tikz\draw (4,4);\end{thm}
\begin{abstract}\tikz\draw (5,5);\end{abstract}
\end{document}"""


def test_writer_embeds_svg_with_png_fallback(make_docx, monkeypatch):
    monkeypatch.setattr(wr, "TikzRenderer", FakeRenderer)
    d = make_docx(DOC)
    xml = d.document
    assert xml.count("asvg:svgBlip") == 1 and "{96DAC541-7B7A-43D3-8B79-37D633B846F1}" in xml
    names = d.zip.namelist()
    assert any(n.endswith(".svg") for n in names) and "image/svg+xml" in d.part(
        "[Content_Types].xml"
    )
    assert d.stats["tikz"] >= 8 and "[TikZ figure not rendered]" in d.text()
    assert 'cx="5943600"' in xml  # 1000pt wide picture capped at the 6.5in text width
    assert "<w:footnoteReference" in xml and "TikZ figure" in xml


def test_writer_without_tex_or_with_tikz_off(make_docx, monkeypatch):
    class Unavailable(FakeRenderer):
        available = False

    monkeypatch.setattr(wr, "TikzRenderer", Unavailable)
    d = make_docx("\\tikz\\draw (0,0); and \\tikz\\draw (0,0); again")
    assert d.warnings == ["1 TikZ figure(s) not rendered: nope"]
    assert d.text().count("[TikZ figure not rendered]") == 2
    off = make_docx("\\tikz\\draw (0,0);", tikz=False)
    assert off.warnings == ["1 TikZ figure(s) left out (TikZ rendering is turned off)"]
    seen = {}

    class Spy(FakeRenderer):
        def __init__(self, base_dir, preamble="", **kw):
            super().__init__(base_dir, preamble, **kw)
            seen.update(kw, preamble=preamble)

    monkeypatch.setattr(wr, "TikzRenderer", Spy)
    make_docx(
        "\\usepackage{x}\\begin{document}\\tikz\\draw;\\end{document}",
        tikz_engine="lualatex",
        tikz_cache=False,
        allow_outside_files=True,
    )
    assert seen["engine"] == "lualatex" and seen["cache_dir"] is None
    assert seen["allow_outside"] is True and seen["preamble"] == "\\usepackage{x}"
    make_docx("\\tikz\\draw;")
    assert str(seen["cache_dir"]).endswith("tikz")


def test_cli_tikz_flags(tmp_path, monkeypatch, capsys):
    captured = {}

    def fake_convert(src, out, opts):
        captured["opts"] = opts
        return types.SimpleNamespace(
            output=out,
            seconds=0.1,
            warnings=[],
            stats={
                "equations": 0,
                "citations": 0,
                "figures": 2,
                "tables": 0,
                "footnotes": 0,
                "tikz": 2,
            },
        )

    monkeypatch.setattr("loyaltex.cli.convert", fake_convert)
    assert main(["x.tex", "--no-tikz", "--tikz-engine", "xelatex", "--no-tikz-cache"]) == 0
    o = captured["opts"]
    assert (o.tikz, o.tikz_engine, o.tikz_cache) == (False, "xelatex", False)
    assert "2 figures (2 TikZ)" in capsys.readouterr().out
    assert ConvertOptions().writer_options().tikz is True


# ---------------------------------------------------------------------------
# real toolchain (runs only where LaTeX + poppler are installed)
# ---------------------------------------------------------------------------

HAVE_TEX = bool(shutil.which("pdflatex") and shutil.which("pdftoppm"))


@pytest.mark.tex
@pytest.mark.skipif(not HAVE_TEX, reason="needs pdflatex and pdftoppm")
def test_real_tikz_compile(tmp_path):
    warns = []
    r = tz.TikzRenderer(tmp_path, "\\usetikzlibrary{arrows.meta}\n", warn=warns.append)
    res = r.render(
        "\\begin{tikzpicture}\\draw[-Stealth] (0,0) -- node[above]{$x^2$} (3,0);\\end{tikzpicture}"
    )
    assert res is not None, warns
    assert res.png.startswith(b"\x89PNG") and 80 < res.width_pt < 110 and res.height_pt > 5
    if shutil.which("pdftocairo"):
        assert res.svg is not None and b"<svg" in res.svg


@pytest.mark.tex
@pytest.mark.skipif(not HAVE_TEX, reason="needs pdflatex and pdftoppm")
def test_real_tikz_document(tmp_path):
    src = r"""\documentclass{article}\usepackage{tikz-cd}
\begin{document}
\[ \begin{tikzcd} A \arrow[r] & B \end{tikzcd} \]
\begin{figure}\centering\begin{tikzpicture}\draw (0,0) circle (1);\end{tikzpicture}
\caption{Circle}\end{figure}
\end{document}"""
    res = convert_string(src, base_dir=tmp_path, options=ConvertOptions(tikz_cache=False))
    lint_docx(res.data)
    assert res.stats["tikz"] == 2 and not res.warnings, res.warnings
