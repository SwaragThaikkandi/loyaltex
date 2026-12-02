# Contributing to loyaltex

Thank you for helping LaTeX lovers deliver in Word! Bug reports with a *minimal* LaTeX
snippet, new LaTeX package support and documentation improvements are all welcome.

## Ground rules

* **No runtime dependencies.** loyaltex uses only the Python standard library. This is a
  privacy and supply-chain guarantee, not an accident. Test and lint tools are fine.
* **No network access in the conversion path.** Only `loyaltex.security` may use the
  network, and only when the user runs `loyaltex audit`.
* **Coverage stays ≥ 90 % (branch).** CI and Codecov enforce it for the whole project and
  for every patch.
* **Strict typing.** `mypy --strict` must pass.
* Please don't attach unpublished manuscripts to issues or tests.

## Set-up

```bash
python -m venv .venv && . .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
pre-commit install --hook-type pre-commit --hook-type pre-push
```

## Checks

```bash
pytest --cov=loyaltex --cov-branch
ruff check . && ruff format --check .
mypy
bandit -c pyproject.toml -r src
```

## Architecture

```
LaTeX source ──► latex/tokens.py  (regex tokenizer, push-back token stream)
             ──► latex/reader.py  (macro expansion, numbering, labels) ──► model.py
model.py     ──► docx/writer.py   (WordprocessingML by string building)
                  ├─ math/omml.py        LaTeX math → OMML (native Word equations)
                  ├─ bib/bibtex.py       BibTeX parser
                  ├─ bib/style.py        numeric / alpha / author-year formatting
                  ├─ bib/word_sources.py Word "Manage Sources" custom XML part
                  └─ docx/parts.py       styles, numbering, settings, content types
security/nvd.py  opt-in NIST NVD audit (the only networked module)
```

* **Adding a LaTeX command:** register a handler with `@_h("name")` in
  `latex/reader.py` (or a symbol in `math/symbols.py` / `latex/textsym.py`) and add a test.
* **Adding a math construct:** add a node class or handler in `math/omml.py`. OMML
  element *order* matters to Word: follow the ECMA-376 schema sequence.
* **Changing the DOCX output:** the test helper `tests/conftest.py::lint_docx` checks
  every package for well-formed parts, content types, dangling relationships, balanced
  bookmarks and resolvable internal links. Keep it passing.

## Checking output in real Word

XML validity is not enough. Word is strict about element order. On Windows with Word
installed:

```powershell
loyaltex examples/paper.tex -o $env:TEMP\paper.docx
powershell -File scripts/verify-in-word.ps1 -Docx $env:TEMP\paper.docx -Pdf $env:TEMP\paper.pdf
```

The script opens the file invisibly and read-only. It reports how many native equations,
hyperlinks, footnotes and Word sources Word sees, re-computes every field and reports
any number that changed, then exports a PDF for visual inspection.

## Releasing

1. Update `version` in `pyproject.toml` and `src/loyaltex/_version.py`, and `CHANGELOG.md`.
2. Push a tag: `git tag vX.Y.Z && git push origin vX.Y.Z`. The release workflow checks the
   tag matches the version, builds, attests, publishes to PyPI via Trusted Publishing and
   creates the GitHub release (notes from `CHANGELOG.md`) with the wheel, sdist and signed
   provenance attached.

One-time setup (already needed for the first release): on pypi.org add a *pending
publisher* with owner `SwaragThaikkandi`, repository `loyaltex`, workflow `release.yml`,
environment `pypi`.
