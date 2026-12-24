# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added
- TikZ figures: `tikzpicture`, pgfplots, `tikzcd`, `circuitikz`, `pgfpicture` and inline
  `\tikz` are compiled with the local TeX installation (sandboxed, in parallel, cached)
  and embedded as SVG with a PNG fallback. TikZ inside display math (e.g. `tikzcd` in
  `\[ \]`) becomes a centred figure. New options `--no-tikz`, `--tikz-engine`,
  `--no-tikz-cache` (and `ConvertOptions.tikz*`).
- GitHub Action: `command` is now optional. Without it the action converts `input-path`
  to `output-path` (default: next to the input) with the options in the new `args` input,
  and reports the file in the new `docx` output. `loyaltex-version: action` installs
  loyaltex from the action's own source, and the validation workflow tests both that and
  the PyPI release. The README documents how to use the action.
- Releases attach the signed SLSA build provenance as `loyaltex-<version>.intoto.jsonl`
  as well as `loyaltex-<version>.sigstore.json`, so SLSA tooling and OpenSSF Scorecard
  find it. Verify a download against that file with
  `gh attestation verify <file> --bundle loyaltex-<version>.intoto.jsonl --repo SwaragThaikkandi/loyaltex`;
  the release workflow now does this for every distribution.
- APA papers. The `apa7` and `apa6` classes (and the older `apa` and `apa6e`) are laid out
  as the class prints them: title page with author line, numbered affiliations and author
  note, `stu` lines, abstract, running head and page number in the page header, double
  spacing in Times New Roman 12 pt, unnumbered APA headings with run-in lower levels,
  `Table 1` / *Title* captions, notes, lettered appendices with `Table A1` numbering, two
  columns in `jou` mode, and `mask`. Before, such a paper lost its authors, affiliations,
  abstract, author note and keywords.
- Citation commands of `apacite` (`\cite<see>[p. 3]{key}`, `\citeA`, `\citeNP`,
  `\shortcite`, `\fullcite`…) and more of `biblatex` (`\parencites`, `\textcites`, `\cites`,
  `\nptextcite`, starred forms, page prefixes: `[3]` gives `p. 3`).
- `csquotes`: `\enquote`, `\textquote`, `\textcquote`, `\blockquote`, `\blockcquote` and
  `displaycquote`, with the quotation marks of the `babel` language.
- R Markdown manuscripts: the LaTeX of `papaja` and of pandoc's citeproc, whose citations
  become links to their entry in the reference list.
- `setspace` line spacing, `\abstract{...}` as a command, table notes without `\item`, and
  filler text (`\lipsum`, `\blindtext`), which left templates empty.
- Fuzzing: Atheris fuzz targets for the whole conversion, BibTeX parsing and reference
  formatting, and LaTeX math to OMML (`fuzz/`), seeded from the examples and the test
  suite, run for two minutes per target on every change and half an hour weekly.

### Fixed
- Macros that call themselves and double each time (`\newcommand{\a}{x\a\a}`, and the many
  forms the fuzzer finds by mangling a `\newcommand`), or that build a "billion laughs",
  used up gigabytes of memory and minutes of time. What macros, environments and repeated
  `\input`s may produce is now limited in proportion to the document; past the limit the
  rest is left out with a warning. This is what made the Fuzzing workflow fail.
- Numbers no document can mean, such as `*{999999999}{c}`, a huge `\multicolumn`, `start=` or
  argument count, an integer of thousands of digits, or an `rgb` colour out of range,
  crashed the conversion or exhausted the memory. So did `#²` in a macro (`²` is a digit to
  Python), and unclosed `\iffalse`s or thousands of nested braces took quadratic time.
- A `\label` in an unnumbered caption (`\caption*`) lost its bookmark, so `\ref` to it showed
  "Error! Reference source not found." in Word. The writer now also checks at the end that
  every label has a target, whatever became of the place it was in. Found by fuzzing.
- Author-year citations: `\cite` is `(Knuth, 1986)` unless `natbib` makes it textual; works
  of the same authors share their name (`Smith & Doe, 2019, 2020`); page notes go inside
  the parentheses; `sortcites` is respected.
- APA references: titles in sentence case with subtitles, chapter editors as
  `In M. B. Jones & T. Hall (Eds.)`, edition, volume and pages in one parenthesis, `in press`,
  full dates for web pages, suffixes (`King, M. L., Jr.`), and names with a prefix under
  the prefix (`von Davier` under V).
- `\ref` to an unnumbered section shows its title instead of `?`; centred paragraphs and
  figures no longer have a first-line indent; a space after `\\` is ignored.
- A `longtable` repeated the header meant for its following pages, "Table 1 continued"
  included, between its rows, and lost the number of its caption.
- Text after an `\input` file with its own `\begin{document}…\end{document}` was left out,
  and the `\documentclass` of that file replaced the one of the paper.
- A document nested deeper than Python's recursion limit (around a thousand levels of
  groups, environments or arguments, or a macro that expands into a group containing
  itself) now raises `ConversionError` with a clear message, and the CLI exits with
  status 1, instead of failing with an internal `RecursionError`. Found by fuzzing.
- A `\label` inside a block that a heading or caption cannot hold (a list in
  `\section{...}`) lost its bookmark while `\ref` still linked to it, leaving a dead
  link in Word. The bookmark is now kept, so the link lands on the heading or caption.
  Found by fuzzing; the test suite's .docx checks now also reject duplicate bookmarks.
- A `\label` on an unnumbered equation row (`align*`, or a `\nonumber` row) with
  nothing numbered before it got no bookmark, so `\ref` to it was a dead link; it now
  points at that row. Found by fuzzing.
- A key defined twice in `thebibliography` was listed twice under one Word bookmark, so
  citation links could land on the wrong entry. As with BibTeX, the first `\bibitem`
  wins and the repeat is reported as a warning. Found by fuzzing.
- On Linux and macOS, a file name the system rejects, one containing a NUL byte or
  longer than 255 bytes (`\input`, `\include`, `\bibliography`, `\includegraphics`,
  `\graphicspath`), crashed the conversion with `ValueError` or `OSError`; it is now
  reported as a file that was not found, as on Windows.
- Link targets keep a case-insensitive scheme such as `HTTPS://` but now write it in
  canonical lower case. Both found by fuzzing.
- A figure, table or subfigure with two `\caption`s keeps only the last, and the first
  one's `\label` lost its bookmark, so Word showed "Error! Reference source not found."
  for `\ref` to it. That label now points at the caption that is kept, and the
  converter warns that only the last caption is kept. Found by fuzzing; the test
  suite's .docx checks now also require every `REF` and `PAGEREF` field to have a
  target.
- More `\ref`s that showed "Error! Reference source not found." in Word, all found by
  fuzzing: a `\label` after a `\caption` or equation inside a caption, after
  `\end{subfigure}`, or in a heading or list inside a footnote inside a footnote; and
  the caption of a table float inside another table float, which the outer caption
  replaced.
- A document with both `\bibliography` and `thebibliography`, or two of either, listed
  every reference twice under the same Word bookmarks. The list is now printed once, at
  the first, with a warning. Found by fuzzing.
- Building a long paragraph took quadratic time: one paragraph of 2 MB of plain text
  took minutes to convert and now takes about a second, and so does a macro that
  expands up to the expansion limit. Found by fuzzing.

### Changed
- `ConvertOptions.font` and `font_size` default to `None`: Cambria 11 pt as before, or Times
  New Roman 12 pt for an APA manuscript.
- The release workflow only runs for package version tags (`v1.2.3`, `v1.2.3rc1`), so a
  moving action tag such as `v1` can never start a PyPI release.

## [0.1.0] - 2026-12-02

### Added
- Released under the GNU General Public License v3.0 (`GPL-3.0-only`).
- Requires Python 3.11 or newer (3.10 reached end-of-life in October 2026).
- LaTeX → DOCX conversion using only the Python standard library.
- LaTeX math → native Word equations (OMML): fractions, roots, scripts, n-ary operators,
  limits, functions, `\left…\right` delimiters, accents, matrices, `cases`, `aligned`,
  `\overbrace`/`\underbrace`, `\boxed`, `\cancel`, math alphabets and more.
- Numbered equations (`equation`, `align`, `gather`, `multline`, `eqnarray`, `\tag`,
  `\numberwithin`) with Word `SEQ`/`STYLEREF` fields and bookmarks.
- Cross-references as Word `REF`/`PAGEREF` fields; headings numbered by Word's
  multilevel list, including appendices.
- BibTeX parsing; numeric, alpha and author-year styles detected from the document;
  citations hyperlinked to their reference entry with hover tooltips; references exported
  to Word's Source Manager.
- Footnotes, figures (PNG/JPEG/GIF/BMP, PDF/EPS via local poppler/Ghostscript), tables
  with booktabs rules and merged cells, lists, theorems/proofs, verbatim code, title
  block, abstract, keywords, pre-filled table of contents.
- `loyaltex audit`: opt-in vulnerability audit against the NIST NVD; flags end-of-life
  Pythons and lists vendor-disputed CVEs without counting them (`--include-disputed`).
- Sandboxed file access, link-scheme allowlist, reproducible output with no personal
  metadata.
- CI on Linux/Windows/macOS × Python 3.11-3.14, Codecov, daily NVD audit with an
  auto-managed issue, CodeQL, OpenSSF Scorecard, TruffleHog, dependency review,
  Dependabot, Bandit, DevSkim, OSSAR, weekly health checks, API docs on GitHub Pages
  and Trusted-Publishing releases that attach the wheel, sdist and signed provenance
  to the GitHub release.
