# Security Policy

## Supported versions

| Version | Supported |
|---|---|
| 0.1.x (latest) | ✅ |

Security fixes are released as patch versions of the latest minor release.

## Reporting a vulnerability

Please **do not open a public issue**. Use GitHub's private vulnerability reporting:
<https://github.com/SwaragThaikkandi/loyaltex/security/advisories/new>.

Include a minimal LaTeX/BibTeX input that triggers the problem, the loyaltex and Python
versions, and the impact you observed. You can expect an acknowledgement within 7 days
and a fix or mitigation plan within 30 days for confirmed issues. Credit is given in the
release notes unless you prefer otherwise.

## Threat model

loyaltex is used on unpublished manuscripts, and LaTeX sources are sometimes received
from other people. The design goals are:

1. **Confidentiality of documents.** Conversion performs no network I/O. The package has
   zero runtime dependencies. The only networked feature is the opt-in `loyaltex audit`
   command, which sends public CPE product identifiers (never versions, never document
   content) to `services.nvd.nist.gov` over HTTPS.
2. **No local file disclosure through crafted input.** `\input`, `\include`,
   `\includegraphics` and `\bibliography` resolve only inside the main document's folder
   tree unless `--allow-outside-files` is given. Embedded images must be real
   PNG/JPEG/GIF/BMP data (checked by magic bytes).
3. **No code execution through crafted input.** loyaltex never evaluates TeX code itself;
   TikZ pictures are the one place it asks *your* TeX installation to, and only after a
   check that refuses shell commands (`\write18`), file writes, Lua and reads outside the
   document folder. TeX then runs with shell escape disabled, `openin_any`/`openout_any`
   set to paranoid (TeX Live), MiKTeX's package installer off, in an empty temporary
   folder and with a timeout. Use `--no-tikz` for documents you do not trust. The
   only external programs it can start are `pdftoppm` and Ghostscript (for PDF/EPS
   figures), found on `PATH`, called with an argument list (never a shell), with a
   timeout, and Ghostscript with `-dSAFER`. Use `--no-rasterize` to disable this.
4. **Bounded resource use.** Macro expansion is capped (protects against recursive
   `\newcommand`s); `\input` nesting is capped; deeply nested equations degrade to text
   instead of crashing.
5. **Safe output.** Every string written into the `.docx` is XML-escaped; hyperlinks are
   restricted to `http(s)`, `mailto`, `ftp` and DOI targets.

## Vulnerabilities in what loyaltex runs on

* Run `loyaltex audit` to check your Python interpreter and the helper tools against the
  [NIST NVD](https://nvd.nist.gov).
* A [daily workflow](.github/workflows/nvd-audit.yml) audits every supported Python
  version and keeps a public issue labelled `nvd-audit` up to date.
* The same workflow's remediation bot opens a pull request that pins fixed releases in
  `constraints/security.txt` and keeps [SECURITY-ADVISORIES.md](SECURITY-ADVISORIES.md)
  (the current findings and what to do about each) up to date.
* CodeQL, Bandit, OpenSSF Scorecard, TruffleHog secret scanning, dependency review and
  Dependabot run on the repository (see the README).
