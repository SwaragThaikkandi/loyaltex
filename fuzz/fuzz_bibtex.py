"""Fuzz BibTeX parsing and reference formatting with Atheris (coverage-guided libFuzzer).

Each input is a .bib file cited in full (\\nocite{*}) in all three citation styles; the
Word document, with its reference list and embedded Word sources, must pass the test
suite's structural checks. Linux, Python 3.12+:

    python -m pip install --require-hashes -r requirements/fuzz.txt
    python fuzz/make_seeds.py corpus
    python fuzz/fuzz_bibtex.py -dict=fuzz/latex.dict corpus/bibtex
"""

from __future__ import annotations

import sys

import atheris
from _harness import EMPTY_DIR, decode, lint_docx

with atheris.instrument_imports(include=["loyaltex"]):
    import loyaltex
    from loyaltex.api import ConversionError

DOCUMENT = r"\documentclass{article}\begin{document}\nocite{*}\bibliography{refs}\end{document}"
STYLES = [
    loyaltex.ConvertOptions(tikz=False, rasterize=False, cite_style=style)
    for style in ("numeric", "authoryear", "alpha")
]


def TestOneInput(data: bytes) -> None:
    bib = decode(data)
    for options in STYLES:
        try:
            result = loyaltex.convert_string(
                DOCUMENT, base_dir=EMPTY_DIR, bib_text=bib, options=options
            )
        except ConversionError:
            return
        assert result.data is not None
        lint_docx(result.data)


def main() -> None:
    atheris.Setup(sys.argv, TestOneInput)
    atheris.Fuzz()


if __name__ == "__main__":
    main()
