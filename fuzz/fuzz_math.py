"""Fuzz the LaTeX math to Word equation (OMML) translator with Atheris.

Every input, inline and displayed, must translate to well-formed OMML: an equation
nested too deeply falls back to plain text instead of failing. Linux, Python 3.12+:

    python -m pip install --require-hashes -r requirements/fuzz.txt
    python fuzz/make_seeds.py corpus
    python fuzz/fuzz_math.py -dict=fuzz/latex.dict corpus/math
"""

from __future__ import annotations

import sys
import xml.etree.ElementTree as ET

import atheris
from _harness import M_NS, W_NS, decode

with atheris.instrument_imports(include=["loyaltex"]):
    from loyaltex.math import latex_to_omml


def TestOneInput(data: bytes) -> None:
    latex = decode(data)
    for display in (False, True):
        omml = latex_to_omml(latex, display=display)
        # Parses our own output only; a malformed fragment raises and is reported.
        ET.fromstring(f'<r xmlns:m="{M_NS}" xmlns:w="{W_NS}">{omml}</r>')  # nosec B314


def main() -> None:
    atheris.Setup(sys.argv, TestOneInput)
    atheris.Fuzz()


if __name__ == "__main__":
    main()
