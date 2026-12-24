# loyaltex

**Write in LaTeX. Deliver in Word. Keep your equations beautiful.**

loyaltex converts LaTeX manuscripts into Microsoft Word documents whose equations are
*native, editable Word equations*, whose citations are *clickable links to the reference
list*, and whose numbering is *maintained by Word itself*. It runs entirely on your
computer, uses only the Python standard library, and never touches the network while
converting.

### Build & quality

[![CI](https://github.com/SwaragThaikkandi/loyaltex/actions/workflows/ci.yml/badge.svg)](https://github.com/SwaragThaikkandi/loyaltex/actions/workflows/ci.yml)
[![codecov](https://codecov.io/gh/SwaragThaikkandi/loyaltex/graph/badge.svg)](https://codecov.io/gh/SwaragThaikkandi/loyaltex)
[![Package health](https://github.com/SwaragThaikkandi/loyaltex/actions/workflows/health.yml/badge.svg)](https://github.com/SwaragThaikkandi/loyaltex/actions/workflows/health.yml)
[![Documentation](https://github.com/SwaragThaikkandi/loyaltex/actions/workflows/docs.yml/badge.svg)](https://swaragthaikkandi.github.io/loyaltex/)
[![Version](https://img.shields.io/badge/dynamic/toml?url=https%3A%2F%2Fraw.githubusercontent.com%2FSwaragThaikkandi%2Floyaltex%2Fmain%2Fpyproject.toml&query=%24.project.version&label=version)](pyproject.toml)
[![Python](https://img.shields.io/python/required-version-toml?tomlFilePath=https%3A%2F%2Fraw.githubusercontent.com%2FSwaragThaikkandi%2Floyaltex%2Fmain%2Fpyproject.toml&logo=python&logoColor=FFE873)](pyproject.toml)
[![Runtime dependencies: 0](https://img.shields.io/badge/runtime%20dependencies-0-brightgreen)](pyproject.toml)
[![Performance](https://img.shields.io/github/actions/workflow/status/SwaragThaikkandi/loyaltex/performance.yml?branch=main&label=Performance)](https://github.com/SwaragThaikkandi/loyaltex/actions/workflows/performance.yml)

### PyPI package information

<!-- These read from pypi.org and go live with the first release (v0.1.0). -->
[![Upload to PyPI](https://github.com/SwaragThaikkandi/loyaltex/actions/workflows/release.yml/badge.svg)](https://github.com/SwaragThaikkandi/loyaltex/actions/workflows/release.yml)
[![PyPI](https://img.shields.io/pypi/v/loyaltex?cacheSeconds=3600)](https://pypi.org/project/loyaltex/)
[![Python versions](https://img.shields.io/pypi/pyversions/loyaltex.svg?logo=python&logoColor=FFE873&cacheSeconds=3600)](https://pypi.org/project/loyaltex/)
[![Format](https://img.shields.io/pypi/format/loyaltex?cacheSeconds=3600)](https://pypi.org/project/loyaltex/)
[![Status](https://img.shields.io/pypi/status/loyaltex?cacheSeconds=3600)](https://pypi.org/project/loyaltex/)
[![Implementation](https://img.shields.io/pypi/implementation/loyaltex?cacheSeconds=3600)](https://pypi.org/project/loyaltex/)
[![Wheel](https://img.shields.io/pypi/wheel/loyaltex?cacheSeconds=3600)](https://pypi.org/project/loyaltex/)
[![Downloads](https://img.shields.io/pepy/dt/loyaltex?cacheSeconds=3600)](https://pepy.tech/project/loyaltex)

### Security
[![ActionRank](https://actionrank.dev/api/badge/YOUR-SLUG)](https://actionrank.dev/actions/YOUR-SLUG)
[![Security Posture](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/SwaragThaikkandi/loyaltex/main/sec-posture.json)](https://github.com/SwaragThaikkandi/loyaltex)
[![Harden-Runner Monitored](https://img.shields.io/badge/Harden--Runner-Monitored-blue)](https://app.stepsecurity.io/github/SwaragThaikkandi/loyaltex/actions/runs)
[![OpenSSF Scorecard](https://api.securityscorecards.dev/projects/github.com/SwaragThaikkandi/loyaltex/badge)](https://securityscorecards.dev/viewer/?uri=github.com/SwaragThaikkandi/loyaltex)
[![Scorecard supply-chain security](https://github.com/SwaragThaikkandi/loyaltex/actions/workflows/scorecard.yml/badge.svg)](https://github.com/SwaragThaikkandi/loyaltex/actions/workflows/scorecard.yml)
[![NVD vulnerability audit](https://github.com/SwaragThaikkandi/loyaltex/actions/workflows/nvd-audit.yml/badge.svg)](https://github.com/SwaragThaikkandi/loyaltex/actions/workflows/nvd-audit.yml)
[![CodeQL](https://github.com/SwaragThaikkandi/loyaltex/actions/workflows/codeql.yml/badge.svg)](https://github.com/SwaragThaikkandi/loyaltex/actions/workflows/codeql.yml)
[![Bandit](https://github.com/SwaragThaikkandi/loyaltex/actions/workflows/bandit.yml/badge.svg)](https://github.com/SwaragThaikkandi/loyaltex/actions/workflows/bandit.yml)
[![DevSkim](https://github.com/SwaragThaikkandi/loyaltex/actions/workflows/devskim.yml/badge.svg)](https://github.com/SwaragThaikkandi/loyaltex/actions/workflows/devskim.yml)
[![OSSAR](https://github.com/SwaragThaikkandi/loyaltex/actions/workflows/ossar.yml/badge.svg)](https://github.com/SwaragThaikkandi/loyaltex/actions/workflows/ossar.yml)
[![Fuzzing](https://github.com/SwaragThaikkandi/loyaltex/actions/workflows/fuzz.yml/badge.svg)](https://github.com/SwaragThaikkandi/loyaltex/actions/workflows/fuzz.yml)
[![Dependency review](https://github.com/SwaragThaikkandi/loyaltex/actions/workflows/dependency-review.yml/badge.svg)](https://github.com/SwaragThaikkandi/loyaltex/actions/workflows/dependency-review.yml)
[![Secret scanning](https://github.com/SwaragThaikkandi/loyaltex/actions/workflows/secrets-scan.yml/badge.svg)](https://github.com/SwaragThaikkandi/loyaltex/actions/workflows/secrets-scan.yml)
[![OpenSSF Best Practices](https://www.bestpractices.dev/projects/17442/badge)](https://www.bestpractices.dev/projects/17442)
[![OpenSSF Baseline](https://www.bestpractices.dev/projects/17442/baseline)](https://www.bestpractices.dev/projects/17442)
[![Workflow Security](https://img.shields.io/github/actions/workflow/status/SwaragThaikkandi/loyaltex/workflow-security.yml?branch=main&label=Workflow%20Security)](https://github.com/SwaragThaikkandi/loyaltex/actions/workflows/workflow-security.yml)
<!-- After registering the project at https://www.bestpractices.dev, add:
[![OpenSSF Best Practices](https://www.bestpractices.dev/projects/<ID>/badge)](https://www.bestpractices.dev/projects/<ID>) -->

### GitHub

[![Build Provenance](https://img.shields.io/github/actions/workflow/status/SwaragThaikkandi/loyaltex/provenance-verification.yml?branch=main&label=Build%20Provenance)](https://github.com/SwaragThaikkandi/loyaltex/actions/workflows/provenance-verification.yml)
[![Release](https://img.shields.io/github/v/release/SwaragThaikkandi/loyaltex)](https://github.com/SwaragThaikkandi/loyaltex/releases)
[![Release downloads](https://img.shields.io/github/downloads/SwaragThaikkandi/loyaltex/total)](https://github.com/SwaragThaikkandi/loyaltex/releases)
[![Pull requests](https://img.shields.io/github/issues-pr/SwaragThaikkandi/loyaltex)](https://github.com/SwaragThaikkandi/loyaltex/pulls)
[![Issues](https://img.shields.io/github/issues/SwaragThaikkandi/loyaltex)](https://github.com/SwaragThaikkandi/loyaltex/issues)
[![Stars](https://img.shields.io/github/stars/SwaragThaikkandi/loyaltex?style=social)](https://github.com/SwaragThaikkandi/loyaltex/stargazers)
[![Languages](https://img.shields.io/github/languages/count/SwaragThaikkandi/loyaltex)](https://github.com/SwaragThaikkandi/loyaltex)
[![Top language](https://img.shields.io/github/languages/top/SwaragThaikkandi/loyaltex)](https://github.com/SwaragThaikkandi/loyaltex)
[![Code size](https://img.shields.io/github/languages/code-size/SwaragThaikkandi/loyaltex)](https://github.com/SwaragThaikkandi/loyaltex)
[![Files](https://img.shields.io/github/directory-file-count/SwaragThaikkandi/loyaltex)](https://github.com/SwaragThaikkandi/loyaltex)
[![Repo size](https://img.shields.io/github/repo-size/SwaragThaikkandi/loyaltex)](https://github.com/SwaragThaikkandi/loyaltex)
[![Last commit](https://img.shields.io/github/last-commit/SwaragThaikkandi/loyaltex)](https://github.com/SwaragThaikkandi/loyaltex/commits/main)
[![Contributors](https://img.shields.io/github/contributors/SwaragThaikkandi/loyaltex?color=blue)](https://github.com/SwaragThaikkandi/loyaltex/graphs/contributors)
[![Discussions](https://img.shields.io/github/discussions/SwaragThaikkandi/loyaltex)](https://github.com/SwaragThaikkandi/loyaltex/discussions)
[![Created](https://img.shields.io/github/created-at/SwaragThaikkandi/loyaltex?color=blue)](https://github.com/SwaragThaikkandi/loyaltex)
[![Stale Management](https://img.shields.io/github/actions/workflow/status/SwaragThaikkandi/loyaltex/stale.yml?branch=main&label=Stale%20Management)](https://github.com/SwaragThaikkandi/loyaltex/actions/workflows/stale.yml)
[![SBOM Generation](https://img.shields.io/github/actions/workflow/status/SwaragThaikkandi/loyaltex/sbom.yml?branch=main&label=SBOM%20Generation)](https://github.com/SwaragThaikkandi/loyaltex/actions/workflows/sbom.yml)

### Github Actions


[![Action Validation](https://img.shields.io/github/actions/workflow/status/SwaragThaikkandi/loyaltex/action-validation.yml?branch=main&label=Action%20Validation)](https://github.com/SwaragThaikkandi/loyaltex/actions/workflows/action-validation.yml)


### Community

[![License: GPL-3.0](https://img.shields.io/github/license/SwaragThaikkandi/loyaltex)](LICENSE)
[![Contributor Covenant](https://img.shields.io/badge/Contributor%20Covenant-2.1-4baaaa.svg)](CODE_OF_CONDUCT.md)
[![Documentation site](https://img.shields.io/badge/docs-API%20reference-blue)](https://swaragthaikkandi.github.io/loyaltex/)

---

## Why loyaltex?

> Academicians are sometimes split between Word and LaTeX. For some people it is too hard
> to compromise their love and loyalty towards LaTeX and the beautiful way in which it
> depicts equations.

Journals, co-authors, supervisors and grant offices still ask for `.docx`. Existing
routes force a bad trade: equations pasted as pictures, citations as dead text, numbers
typed by hand, or a cloud service that uploads an unpublished manuscript to somebody
else's server. loyaltex exists so you never have to choose between the tool you love and
the format you are asked for: you keep writing LaTeX, and your readers get a Word
document that behaves as if it had been written in Word.

## What you get in Word

| In your LaTeX | In the Word document |
|---|---|
| `$…$`, `equation`, `align`, `gather`, `multline`, `cases`, matrices… | **Native Word equations (OMML)**: editable in Word's equation editor, not images |
| `\label` / `\ref` / `\eqref` / `\autoref` / `\cref` | Word **cross-reference fields** (`REF`) that renumber when you press F9 |
| Numbered equations, figures, tables | Word `SEQ` caption fields, so *Insert ▸ Table of Figures* works |
| `\section`… `\appendix` | Word **Heading 1-6 styles** with Word's own multilevel numbering (1, 1.1, A, A.1) |
| `\cite`, `\citep`, `\citet`, `\parencite`, `\textcite`… | **Hyperlinks to the reference entry**, with the full reference as a hover tooltip |
| `.bib` files | A formatted reference list **plus** every entry in Word's *References ▸ Manage Sources* |
| `\footnote`, `\thanks` | Real Word footnotes |
| `\tableofcontents` | A Word TOC field, pre-filled with clickable entries |
| `figure` + `\includegraphics` | Embedded images (PNG/JPEG/GIF/BMP; PDF/EPS via local poppler/Ghostscript if installed) |
| `tikzpicture`, `pgfplots`, `tikzcd`, `circuitikz`, `\tikz` | **Compiled by your own LaTeX** (TeX Live or MiKTeX) and embedded as crisp **SVG** with a PNG fallback; your preamble, libraries and colours apply; parallel and cached |
| `tabular` with `booktabs`, `\multicolumn`, `\multirow`, `\hline`, `\cline` | Word tables with matching rules and merged cells |
| `theorem`/`lemma`/`definition`/`proof` (`amsthm`) | Numbered theorem blocks, ∎ at the end of proofs |
| `\newcommand`, `\def`, `\DeclareMathOperator`, `\newenvironment` | Expanded, in text and in math |
| `itemize`, `enumerate` (incl. `enumitem` labels), `description` | Word lists with real numbering |
| `verbatim`, `lstlisting`, `minted`, `\verb` | Monospaced code blocks |

## Install

```bash
pip install loyaltex
```

or, for the latest development version:

```bash
pip install git+https://github.com/SwaragThaikkandi/loyaltex.git
```

loyaltex needs Python ≥ 3.11 and **no other packages**.

## Quick start

```bash
loyaltex paper.tex                 # writes paper.docx next to it
loyaltex paper.tex -o submission.docx --bib extra.bib --paper a4
loyaltex paper.tex --latex-look    # Latin Modern text and math fonts in Word
```

```python
from loyaltex import convert

result = convert("paper.tex", "paper.docx")
print(result.stats)  # {'equations': 34, 'citations': 11, 'figures': 1, ...}
print(result.warnings)  # anything that could not be converted faithfully
```

A complete example lives in [`examples/paper.tex`](examples/paper.tex); CI converts it on
every commit and publishes the resulting `.docx` as a build artifact.

### TikZ figures

TikZ is a programming language, so loyaltex lets **your own TeX installation** draw the
pictures: each `tikzpicture` (also pgfplots, `tikzcd`, `circuitikz` and inline `\tikz`) is
compiled locally with your document's preamble, then embedded as SVG, which stays sharp at
any zoom in Word 2016+, with a PNG fallback for older Word. Pictures compile in parallel
and are cached, so converting again is instant. Without TeX installed you get a placeholder
and a warning; `--tikz-engine lualatex` picks the engine and `--no-tikz` turns this off.

Because TeX runs code, loyaltex refuses pictures that try to run commands, write files,
use Lua or read files outside the document folder, and runs TeX with shell escape
disabled. For documents you did not write, `--no-tikz` is the safest choice.

### Getting the LaTeX look

Word can typeset equations with any OpenType math font. Install the free
[Latin Modern](https://www.gust.org.pl/projects/e-foundry/latin-modern) fonts
(*Latin Modern Roman* and *Latin Modern Math*) and run with `--latex-look`. Your
co-authors' Word will then render text and equations in the Computer Modern style you
know. Without those fonts, Word falls back to Cambria / Cambria Math.

### After opening in Word

All numbers are already correct when the file opens. If you **edit** the document in
Word (add a section, move a figure), select all (Ctrl+A) and press **F9** to let Word
renumber cross-references, captions and the table of contents. Page references
(`\pageref`) and TOC page numbers are filled in on that first F9.

### In GitHub Actions

The repository is also a GitHub Action, so a paper kept in Git can be turned into a Word
file on every push:

```yaml
- uses: actions/checkout@v4
- id: docx
  uses: SwaragThaikkandi/loyaltex@LoyalTeX-v1  # or pin the commit SHA
  with:
    input-path: paper/main.tex
    output-path: main.docx          # optional: default is paper/main.docx
    args: --strict --paper a4       # optional: any loyaltex convert options
- uses: actions/upload-artifact@v4
  with:
    name: manuscript
    path: ${{ steps.docx.outputs.docx }}
```

| Input | Default | Meaning |
|---|---|---|
| `input-path` | | The main `.tex` file (needed unless you give `command`) |
| `output-path` | input name + `.docx` | Where to write the Word document |
| `args` | | Extra `loyaltex convert` options, split on spaces (no shell) |
| `working-directory` | `.` | Folder the paths are relative to |
| `loyaltex-version` | `0.1.0` | A PyPI version, `latest`, or `action` to build from the action's own source |
| `python-version` | `3.11` | Python used to run loyaltex |
| `command` | | Your own shell command instead of the built-in conversion |

Outputs: `docx` (the path written by the built-in conversion) and `installed-version`.
A custom `command` runs in bash with `LOYALTEX_INPUT_PATH`, `LOYALTEX_OUTPUT_PATH` and
`LOYALTEX_VERSION` set. The runner has no TeX, so for TikZ figures install it first (on
Ubuntu: `sudo apt-get install texlive-pictures texlive-latex-extra poppler-utils`).

## Citations and references

* The citation style is detected from `\bibliographystyle`, `natbib` options or the
  `biblatex` style: **numeric** (`[1]`, IEEE-like list), **alpha** (`[Smi20]`) or
  **author-year** (`(Smith et al., 2020)`, APA-like list with `2020a`/`2020b`
  disambiguation). Override with `--cite-style`.
* Every citation is a Word hyperlink to a bookmark on its reference entry; hovering shows
  the full reference. Clicking it jumps to the entry, and the links survive *Save as PDF*.
* All entries are also written to Word's bibliography store, so co-authors can keep
  citing them with *References ▸ Insert Citation*.
* `thebibliography` environments work too (labels and `natbib`-style
  `Author(Year)` items included).

### APA papers

Manuscripts written with the `apa7` or `apa6` class become Word documents laid out the way
the class prints them:

* **Title page** with the author line and numbered affiliations (`\authorsnames`,
  `\authorsaffiliations`, `\twoauthors`…), the author note, and course, professor and due
  date in `stu` mode; then the abstract with keywords, the text, the references and each
  appendix, every one on a new page in `man` and `stu` mode.
* **Running head and page number** in the page header, double spacing, Times New Roman
  12 pt (change it with `--font` and `--font-size`). `jou` mode gives two columns.
* **The five APA heading levels**, unnumbered, with the lower ones starting the line of
  their paragraph, as real Word headings.
* **Table 1** / *Title* captions, figure and table notes, `Table A1` in appendices,
  `seriate` lists, `\fitfigure`, and the `mask` option, which also keeps the authors out of
  the file's properties.

Citations follow the package you use: `biblatex-apa` (`\parencite`, `\textcite`,
`\parencites`, `\nptextcite`…), `apacite` (`\cite<see>[p. 3]{key}`, `\citeA`, `\citeNP`…)
or `natbib`. Manuscripts knitted from R Markdown with `papaja` convert as well: keep the
`.tex` file (`keep_tex: true`). The reference list follows the seventh edition:
sentence-case titles, *&*, issue numbers, DOIs as links. `csquotes` commands such as
`\enquote` and `\textcquote` work in every document.

## Privacy and security

loyaltex was designed for unpublished work:

* **No network during conversion.** The converter has no networking code path; the only
  module that talks to the internet is the opt-in `loyaltex audit` command below.
* **Zero runtime dependencies.** Nothing third-party runs when you convert, so there is
  no supply chain that could exfiltrate a manuscript.
* **Sandboxed file access.** `\input`, `\include`, `\includegraphics` and `.bib` files
  may only come from the document's own folder tree unless you pass
  `--allow-outside-files`, so a hostile `.tex` file cannot pull `~/.ssh/id_rsa` into the
  `.docx`.
* **Safe links.** Only `http(s)`, `mailto`, `ftp` and `doi:` links are created;
  `file:` or `javascript:` targets are kept as plain text.
* **No hidden metadata.** No user name, machine name or timestamps are written
  (opt in with `--timestamp`; `SOURCE_DATE_EPOCH` is respected). Output is
  byte-for-byte reproducible.
* **Local tools only, safely.** PDF/EPS figures are rasterised only with programs already
  installed on your machine, called without a shell, and Ghostscript runs with `-dSAFER`.
  TikZ pictures are compiled by your own TeX with shell escape off, paranoid file access,
  a timeout and a pre-check that rejects shell, Lua, file writes and outside-folder reads.

See [SECURITY.md](SECURITY.md) for how to report a vulnerability.

## Vulnerability warnings from the NIST NVD

loyaltex is linked to the [NIST National Vulnerability Database](https://nvd.nist.gov) so
that you are warned when something it runs on has a known vulnerability.

```bash
loyaltex audit                      # Python interpreter + helper tools (pdftoppm, Ghostscript)
loyaltex audit --scope env          # ... plus every installed package with an NVD identifier
loyaltex audit -r requirements.txt  # ... plus pinned requirements
loyaltex audit --json --output nvd.json --fail-on high   # for CI pipelines
loyaltex audit --offline            # re-read the last results without any network access
```

* **What is sent:** only public product identifiers such as `cpe:2.3:a:python:python`.
  Your versions are compared **locally**, so not even the version you run leaves your
  machine. Nothing about your documents is ever sent.
* Results are cached for 12 hours. Set `NVD_API_KEY`
  ([free key](https://nvd.nist.gov/developers/request-an-api-key)) for faster queries.
* Exit status: `0` clean, `1` findings at/above `--fail-on` (default `high`),
  `3` the NVD could not be reached.
* Known-exploited vulnerabilities (CISA KEV) are highlighted.
* CVEs that the vendor *disputes* (for example pip's CVE-2018-20225) are listed but not
  counted towards `--fail-on`; add `--include-disputed` to count them.
* End-of-life Python versions are flagged, because their CVEs will never be fixed: the
  only remedy is upgrading Python.

The [NVD audit workflow](.github/workflows/nvd-audit.yml) runs the same check **every
day** for every supported Python version. It keeps one GitHub issue (label `nvd-audit`)
up to date with the findings, closes it automatically when everything is clean, and turns
the badge above red on critical findings, so users are warned on the project page too.
A **remediation bot** then acts on the findings: for every vulnerable package with a fixed
release it pins that release in `constraints/security.txt` (which every workflow installs
with), records the minimum safe Python patch release per branch, and opens or updates a
single pull request listing each CVE, its severity, the fixed version and the action
taken. CI runs on that pull request, and it is closed automatically once `main` contains
everything. Findings without a fixed release are listed as waiting on upstream.
Closing the issue yourself marks its findings as acknowledged: it stays closed until a
vulnerability appears that it did not already list, and is then reopened with a comment
naming the new CVEs.

## Automations that keep the package healthy

A converter that people trust with their manuscripts has to stay trustworthy long after
release, so maintenance is automated:

| Automation | When | What it guards |
|---|---|---|
| [CI](.github/workflows/ci.yml) | every push / PR | ruff, ruff-format, **mypy --strict**, Bandit; tests on Linux and Windows × Python 3.11-3.14 and on macOS with 3.11 and 3.14 (end-of-life Pythons are dropped); example paper must convert with zero warnings; wheel must install with **zero dependencies** |
| [Retry runner shortages](.github/workflows/ci-retry.yml) | when CI fails | re-runs jobs that GitHub cancelled for lack of a (macOS) runner, never real failures, at most twice |
| [Codecov](codecov.yml) | every CI run | branch coverage ≥ 90 % for the project *and* for every patch, per-component reports |
| [NVD audit](.github/workflows/nvd-audit.yml) | daily | known CVEs in the runtime and the development tools (NIST NVD), tracked in an auto-managed issue |
| [NVD remediation bot](.github/workflows/nvd-audit.yml) | daily, after the audit | opens or updates one pull request that pins the first fixed release of every vulnerable package in [`constraints/security.txt`](constraints/security.txt) (enforced in all workflows as `PIP_CONSTRAINT`), records minimum safe Python patch releases in [`SECURITY-ADVISORIES.md`](SECURITY-ADVISORIES.md), and runs CI on the result |
| [CodeQL](.github/workflows/codeql.yml) | push / PR / weekly | static security analysis |
| [Bandit](.github/workflows/bandit.yml), [DevSkim](.github/workflows/devskim.yml), [OSSAR](.github/workflows/ossar.yml) | push / PR / weekly | Python security lint, insecure-pattern scan and Microsoft's open-source analyzers, all reported to the Security tab |
| [Fuzzing](.github/workflows/fuzz.yml) | push / PR / weekly | coverage-guided fuzzing with [Atheris](https://github.com/google/atheris) of the whole conversion, the BibTeX reader and the math translator, seeded from the test suite: any input must give a valid `.docx` or a clean error, never a crash or hang ([`fuzz/`](fuzz/)) |
| [Documentation](.github/workflows/docs.yml) | push / PR | API reference built with pdoc (any warning fails) and published to [GitHub Pages](https://swaragthaikkandi.github.io/loyaltex/) |
| [OpenSSF Scorecard](.github/workflows/scorecard.yml) | weekly | supply-chain security posture, published publicly |
| [Secret scanning](.github/workflows/secrets-scan.yml) | push / PR | leaked credentials (TruffleHog) |
| [Dependency review](.github/workflows/dependency-review.yml) | PR | vulnerable or incompatibly licensed new dependencies |
| [Dependabot](.github/dependabot.yml) | weekly | updates for SHA-pinned Actions and dev tooling |
| [Package health](.github/workflows/health.yml) | weekly | next Python pre-release, newest tooling, pip-audit, coverage floor, **performance budget** |
| [Release](.github/workflows/release.yml) | on GitHub release | PyPI Trusted Publishing (no tokens), signed build provenance, wheel + sdist + provenance attached to the GitHub release |
| [Stale bot](.github/workflows/stale.yml) | daily | tidy tracker; security issues are exempt |
| [pre-commit](.pre-commit-config.yaml) | every commit | formatting, linting, secret detection locally |

Every third-party Action is pinned to a full commit SHA, all workflows default to
read-only permissions, and runners are hardened with `harden-runner`.

## Performance

loyaltex is a single-pass, regex-driven converter that writes XML by string building.
On a laptop, a 166 KiB LaTeX file with 1 280 equations, 440 citations and 40 figures
converts in about 0.3 s. The weekly health check enforces a time budget so it stays fast.

## Limitations

* Package-specific macros that are not listed above and
  user-defined commands with optional xparse arguments are not interpreted; unknown
  commands keep their text and are reported as warnings.
* `biblatex` data files are read as BibTeX; exotic `biblatex` entry types fall back to
  a generic format.
* Word cannot natively number a single row inside an aligned equation group, so numbered
  `align` environments are laid out as an invisible table that keeps the `=` signs aligned.

* Tables and figures of an APA manuscript stay where they are in the source, as with the
  class option `floatsintext`; they are not moved to the end.

Issues with a minimal LaTeX example are very welcome. Please don't attach unpublished
manuscripts.

## Development

```bash
git clone https://github.com/SwaragThaikkandi/loyaltex.git
cd loyaltex
python -m venv .venv && . .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
pre-commit install
pytest --cov=loyaltex --cov-branch                # >= 90 % branch coverage required
ruff check . && ruff format --check . && mypy && bandit -c pyproject.toml -r src
```

See [CONTRIBUTING.md](CONTRIBUTING.md) for the architecture and how to check output in
Word.


## License

loyaltex is free software under the [GNU General Public License v3.0](LICENSE): you may
use, study, share and modify it, and versions you distribute must remain under the same
license. Documents you convert with loyaltex are yours. The license covers the
software, not its output.
