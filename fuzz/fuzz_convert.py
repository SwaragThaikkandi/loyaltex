"""Fuzz the whole LaTeX to Word conversion with Atheris (coverage-guided libFuzzer).

Contract: every input converts or raises ConversionError, and every .docx produced
passes the test suite's structural checks (tests/docx_lint.py). TikZ and image
rasterising are off, so nothing outside Python runs. Linux, Python 3.12+:

    python -m pip install --require-hashes -r requirements/fuzz.txt
    python fuzz/make_seeds.py corpus
    python fuzz/fuzz_convert.py -dict=fuzz/latex.dict corpus/convert
    python fuzz/fuzz_convert.py crashes/crash-...  # replay a saved input
"""

from __future__ import annotations

import sys

import atheris
from _harness import EMPTY_DIR, decode, lint_docx

with atheris.instrument_imports(include=["loyaltex"]):
    import loyaltex
    from loyaltex.api import ConversionError

OPTIONS = loyaltex.ConvertOptions(tikz=False, rasterize=False)


def TestOneInput(data: bytes) -> None:
    try:
        result = loyaltex.convert_string(decode(data), base_dir=EMPTY_DIR, options=OPTIONS)
    except ConversionError:
        return
    assert result.data is not None
    lint_docx(result.data)


def main() -> None:
    atheris.Setup(sys.argv, TestOneInput)
    atheris.Fuzz()


if __name__ == "__main__":
    main()
