import io
import json
import shutil
import time
import zipfile

import pytest

import loyaltex
from loyaltex.api import ConversionError
from loyaltex.cli import main
from loyaltex.security import nvd

from .conftest import EXAMPLES, lint_docx


@pytest.fixture
def example(tmp_path):
    for name in ("paper.tex", "references.bib", "recurrence.png"):
        shutil.copy(EXAMPLES / name, tmp_path / name)
    return tmp_path / "paper.tex"


def test_version_and_exports():
    assert loyaltex.__version__.count(".") == 2
    assert {"convert", "convert_string", "ConvertOptions"} <= set(loyaltex.__all__)
    import loyaltex.math as lmath

    assert callable(lmath.latex_to_omml)
    with pytest.raises(AttributeError):
        _ = lmath.nothing_here


def test_convert_example_paper(example):
    res = loyaltex.convert(example)
    # The speed budget is for loyaltex itself: a cold TikZ compile by TeX alone takes seconds.
    t0 = time.perf_counter()
    loyaltex.convert(example, example.with_name("timed.docx"), tikz=False)
    elapsed = time.perf_counter() - t0
    assert res.output == example.with_suffix(".docx")
    # The example has a TikZ figure; without TeX installed that is the only allowed warning.
    if shutil.which("pdflatex") and shutil.which("pdftoppm"):
        assert res.warnings == [] and res.stats["tikz"] == 1
        assert "warnings=0" in repr(res)
    else:
        assert res.warnings == [
            "1 TikZ figure(s) not rendered: " + res.warnings[0].split(": ", 1)[1]
        ]
    data = res.output.read_bytes()
    lint_docx(data)
    assert res.stats["equations"] >= 20 and res.stats["citations"] >= 10
    assert elapsed < 5, f"conversion too slow: {elapsed:.2f}s"
    doc = zipfile.ZipFile(io.BytesIO(data)).read("word/document.xml").decode()
    for bm in ("bib_eckmann1987", "ref_eq_det", "ref_fig_rp", "ref_sec_intro"):
        assert f'w:name="{bm}"' in doc


def test_convert_kwargs_and_errors(example, tmp_path):
    out = tmp_path / "o" / "x.docx"
    res = loyaltex.convert(example, out, cite_style="authoryear")
    assert res.output == out and out.exists()
    with pytest.raises(TypeError):
        loyaltex.convert(example, out, not_an_option=True)
    with pytest.raises(ConversionError):
        loyaltex.convert(tmp_path / "missing.tex")
    with pytest.raises(ConversionError):
        loyaltex.convert(example, example)
    latin = tmp_path / "latin.tex"
    latin.write_bytes("Caf\xe9".encode("latin-1"))
    assert loyaltex.convert(latin).output.exists()
    opts = loyaltex.ConvertOptions(timestamp=True)
    assert opts.writer_options().created


def test_runaway_nesting_is_a_conversion_error(tmp_path, capsys):
    # Found by fuzzing: nesting deeper than Python's recursion limit used to escape as a
    # bare RecursionError from wherever the parser happened to be.
    deep = r"\documentclass{article}\begin{document}%s\end{document}" % (
        r"\footnote{" * 3000 + "x" + "}" * 3000
    )
    with pytest.raises(ConversionError, match="too deeply"):
        loyaltex.convert_string(deep, options=loyaltex.ConvertOptions(tikz=False))
    src = tmp_path / "deep.tex"
    src.write_text(deep, encoding="utf-8")
    assert main([str(src), "-q"]) == 1
    assert "too deeply" in capsys.readouterr().err
    assert not src.with_suffix(".docx").exists()
    # Ordinary depths are unaffected, and macros that expand into themselves still stop
    # at the expansion limit with a warning rather than an error.
    fine = loyaltex.convert_string(
        r"\newcommand{\x}{\x}\x" + "{" * 100 + "y" + "}" * 100,
        options=loyaltex.ConvertOptions(tikz=False),
    )
    lint_docx(fine.data)
    assert any("expansion limit" in w for w in fine.warnings)


def test_timestamp_respects_source_date_epoch(monkeypatch):
    monkeypatch.setenv("SOURCE_DATE_EPOCH", "0")
    assert (
        loyaltex.ConvertOptions(timestamp=True).writer_options().created == "1970-01-01T00:00:00Z"
    )


def test_cli_convert(example, capsys):
    assert main([str(example), "--latex-look", "--paper", "a4", "--no-word-sources"]) == 0
    out = capsys.readouterr().out
    assert "Wrote" in out and "equations" in out
    assert main(["convert", str(example), "-o", str(example.with_name("q.docx")), "-q"]) == 0
    assert capsys.readouterr().out == ""


def test_cli_warnings_strict_and_errors(tmp_path, capsys):
    bad = tmp_path / "w.tex"
    bad.write_text(r"\unknowncommand x \ref{nope}", encoding="utf-8")
    assert main([str(bad)]) == 0
    assert "warning" in capsys.readouterr().err
    assert main([str(bad), "--strict", "-q"]) == 3
    assert main([str(tmp_path / "none.tex")]) == 1
    assert main([]) == 0
    with pytest.raises(SystemExit):
        main(["--version"])


def _fake_report(findings=True):
    comp = nvd.Component("python", "3.0", "python", "python", "runtime")
    rep = nvd.AuditReport([comp], checked_at="now")
    if findings:
        rep.findings.append(nvd.Finding(comp, "CVE-1", "HIGH", 7.5, "bad", "u"))
    return rep


def test_cli_audit(monkeypatch, tmp_path, capsys):
    calls = {}

    def fake_audit(comps, **kw):
        calls.update(kw)
        return _fake_report()

    monkeypatch.setattr(nvd, "audit", fake_audit)
    monkeypatch.setattr(nvd, "discover_components", lambda *a, **k: ([], []))
    assert main(["audit"]) == 1
    assert "CVE-1" in capsys.readouterr().out
    assert main(["audit", "--fail-on", "critical"]) == 0
    capsys.readouterr()
    assert main(["audit", "--fail-on", "none", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["worst_severity"] == "HIGH"
    out = tmp_path / "r.json"
    monkeypatch.setenv("NVD_API_KEY", "k")
    assert (
        main(
            [
                "audit",
                "--json",
                "--output",
                str(out),
                "--offline",
                "--no-cache",
                "--fail-on",
                "none",
            ]
        )
        == 0
    )
    assert calls["api_key"] == "k" and calls["offline"] and not calls["use_cache"]
    assert json.loads(out.read_text())["findings"][0]["cve"] == "CVE-1"
    req = tmp_path / "req.txt"
    req.write_text("pip==1.0\n", encoding="utf-8")
    assert (
        main(["audit", "-r", str(req), "--cpe", "foo=v:p", "--no-tools", "--fail-on", "none"]) == 0
    )
    assert main(["audit", "--cpe", "broken"]) == 2
    disputed = _fake_report()
    disputed.findings[0].disputed = True
    monkeypatch.setattr(nvd, "audit", lambda comps, **kw: disputed)
    assert main(["audit"]) == 0  # disputed CVEs don't fail the audit by default
    assert main(["audit", "--include-disputed"]) == 1
    assert main(["audit", "-r", str(tmp_path / "nope.txt")]) == 1
    monkeypatch.setattr(nvd, "audit", lambda comps, **kw: nvd.AuditReport([], errors=["x"]))
    assert main(["audit"]) == 3


def test_module_entry_point():
    import runpy

    with pytest.raises(SystemExit) as exc:
        import sys

        old = sys.argv
        sys.argv = ["loyaltex", "--version"]
        try:
            runpy.run_module("loyaltex", run_name="__main__")
        finally:
            sys.argv = old
    assert exc.value.code == 0
