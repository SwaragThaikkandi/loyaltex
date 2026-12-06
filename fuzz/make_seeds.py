"""Build the fuzzers' seed corpora from the examples and the LaTeX in the test suite.

    python fuzz/make_seeds.py corpus     # writes corpus/convert, corpus/bibtex, corpus/math

Seeding from the tests means every feature the suite covers is a starting point for the
fuzzer, and new tests widen the fuzzing without any change here.
"""

from __future__ import annotations

import ast
import hashlib
import re
import sys
from collections.abc import Iterator
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BIBTEX_ENTRY = re.compile(r"@\w+\s*[{(]")


def string_literals(path: Path) -> Iterator[str]:
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value.strip():
            yield node.value


def main(argv: list[str]) -> int:
    out = Path(argv[0]) if argv else Path("corpus")
    seeds: dict[str, set[str]] = {
        "convert": {(ROOT / "examples" / "paper.tex").read_text(encoding="utf-8")},
        "bibtex": {(ROOT / "examples" / "references.bib").read_text(encoding="utf-8")},
        "math": set(),
    }
    for test in sorted((ROOT / "tests").glob("test_*.py")):
        for text in string_literals(test):
            if BIBTEX_ENTRY.search(text):
                seeds["bibtex"].add(text)
            elif "\\" in text:
                seeds["math" if test.name == "test_math.py" else "convert"].add(text)
    for target, texts in seeds.items():
        folder = out / target
        folder.mkdir(parents=True, exist_ok=True)
        for text in texts:
            data = text.encode("utf-8")
            (folder / hashlib.sha1(data, usedforsecurity=False).hexdigest()).write_bytes(data)
        print(f"{target}: {len(texts)} seeds")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
