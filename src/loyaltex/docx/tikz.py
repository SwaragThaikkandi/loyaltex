"""Render TikZ/PGF pictures with the TeX installation already on this computer.

Python cannot typeset TikZ, so each picture is compiled by the user's own LaTeX
(TeX Live or MiKTeX) into a tight PDF with the ``standalone`` class, then turned
into SVG (crisp at any zoom in Word) plus a PNG fallback for older Word.
Everything happens locally; nothing is uploaded.

Safety, because TeX is a programming language and documents may come from others:

* sources are checked first: shell commands, file writes, Lua, and reading files
  outside the document folder are refused before TeX ever runs;
* TeX runs with shell escape disabled, paranoid file access (``openin_any`` /
  ``openout_any`` = ``p`` on TeX Live), MiKTeX's package installer disabled, in a
  fresh temporary folder, with a timeout.

Speed: pictures compile in parallel, and results are cached on disk keyed by
the picture, the preamble and the engine, so converting again is instant.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil

# Bandit B404 reviewed: only fixed local tools, argv lists, never a shell
import subprocess  # nosec B404
import tempfile
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from .images import image_size, rasterize

RENDERER_VERSION = "2"  # bump to invalidate cached renders
RASTER_DPI = 300
ENGINES = ("pdflatex", "lualatex", "xelatex")
# Name of the generated source: unusual on purpose, because the document folder is
# on TeX's search path and a file there must never stand in for the figure.
JOB_NAME = "loyaltex-tikz-figure"

_DANGEROUS = re.compile(
    r"\\(?:write18|immediate\s*\\write|openout|newwrite|directlua|luaexec|luadirect|"
    r"latelua|ShellEscape|pdfshellescape|input\s*\|)"
)
_FILE_ARGS = re.compile(
    r"(?:\\input|\\include|\\InputIfFileExists|\\includegraphics|\\openin|"
    r"\\pgfplotstableread|\\addplot[^{;]*?table|\\lstinputlisting)\s*(?:\[[^\]]*\])?\s*\{([^}]*)\}"
)
_MEDIABOX = re.compile(rb"/MediaBox\s*\[\s*([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)\s*\]")

# Preamble packages and commands that are about the *document*, not the picture,
# and that commonly break or slow down a standalone compile.
_DROP_PACKAGES = frozenset(
    "geometry hyperref bookmark hyperxmp fancyhdr titlesec titling natbib biblatex apacite "
    "chapterbib multibib cleveref lineno setspace authblk fullpage showframe layout "
    "draftwatermark background eso-pic everypage tocloft nomencl glossaries acro acronym "
    "imakeidx makeidx appendix abstract".split()
)
_DROP_COMMANDS = (
    "title author date affil affiliation address email keywords thanks maketitle "
    "bibliographystyle bibliography addbibresource makeindex makeglossaries journal "
    "pagestyle thispagestyle geometry hypersetup linenumbers doublespacing onehalfspacing"
).split()
# Statements worth keeping in the *minimal* fallback preamble.
_KEEP_PACKAGES = frozenset(
    "tikz pgf pgfplots pgfplotstable tikz-cd circuitikz xcolor color amsmath amssymb amsfonts "
    "mathtools bm siunitx graphicx forest tikz-3dplot tkz-euclide".split()
)
_KEEP_COMMANDS = (
    "usetikzlibrary usepgfplotslibrary pgfplotsset tikzset tikzstyle definecolor colorlet "
    "pgfdeclarelayer pgfsetlayers newcommand renewcommand providecommand DeclareMathOperator "
    "newlength setlength"
).split()


@dataclass(frozen=True, slots=True)
class Rendered:
    png: bytes
    svg: bytes | None
    width_pt: float
    height_pt: float


# ---------------------------------------------------------------------------
# preamble handling
# ---------------------------------------------------------------------------


def _skip_args(text: str, i: int) -> int:
    """Index after the optional ``[...]`` and brace ``{...}`` arguments starting at *i*."""
    n = len(text)
    while i < n:
        j = i
        while j < n and text[j] in " \t":
            j += 1
        if j < n and text[j] in "[{":
            close = "]" if text[j] == "[" else "}"
            depth = 0
            k = j
            while k < n:
                c = text[k]
                if c == "\\":
                    k += 2
                    continue
                if c == text[j]:
                    depth += 1
                elif c == close:
                    depth -= 1
                    if depth == 0:
                        break
                k += 1
            i = k + 1
        else:
            return i
    return i


def _statements(preamble: str, names: Iterable[str]) -> list[tuple[int, int, str]]:
    """(start, end, name) of every ``\\name[..]{..}...`` in *preamble*, comments ignored."""
    pattern = re.compile(r"\\(" + "|".join(map(re.escape, names)) + r")(?![A-Za-z@])\*?")
    out = []
    for m in pattern.finditer(preamble):
        line = preamble[preamble.rfind("\n", 0, m.start()) + 1 : m.start()]
        if re.search(r"(?<!\\)%", line):
            continue
        out.append((m.start(), _skip_args(preamble, m.end()), m.group(1)))
    return out


def _packages(stmt: str) -> list[str]:
    m = re.search(r"\{([^}]*)\}\s*(?:\[[^\]]*\])?\s*$", stmt)
    return [p.strip() for p in m.group(1).split(",") if p.strip()] if m else []


def filter_preamble(preamble: str) -> str:
    """The document preamble minus ``\\documentclass`` and document-level setup."""
    text = preamble
    cuts = _statements(text, ["documentclass", *_DROP_COMMANDS])
    for start, end, name in _statements(text, ["usepackage", "RequirePackage"]):
        pkgs = _packages(text[start:end])
        if pkgs and all(p in _DROP_PACKAGES for p in pkgs):
            cuts.append((start, end, name))
    for start, end, _ in sorted(cuts, reverse=True):
        text = text[:start] + text[end:]
    return text.strip() + "\n" if text.strip() else ""


def minimal_preamble(preamble: str) -> str:
    """Only the statements a picture is likely to need (fallback when the full one fails)."""
    keep = []
    for start, end, name in sorted(_statements(preamble, ["usepackage", *_KEEP_COMMANDS])):
        stmt = preamble[start:end]
        if name == "usepackage":
            pkgs = [p for p in _packages(stmt) if p in _KEEP_PACKAGES]
            if not pkgs:
                continue
            opts = re.match(r"\\usepackage\s*(\[[^\]]*\])?", stmt)
            stmt = f"\\usepackage{(opts.group(1) or '') if opts else ''}{{{','.join(pkgs)}}}"
        keep.append(stmt)
    return "\n".join(keep) + ("\n" if keep else "")


def standalone_document(preamble: str, source: str) -> str:
    extra = ""
    if "\\begin{tikzcd}" in source and "tikz-cd" not in preamble:
        extra += "\\usepackage{tikz-cd}\n"
    if "\\begin{circuitikz}" in source and "circuitikz" not in preamble:
        extra += "\\usepackage{circuitikz}\n"
    return (
        "\\documentclass[border=1pt]{standalone}\n\\usepackage{tikz}\n"
        f"{extra}{preamble}\\begin{{document}}\n{source}\n\\end{{document}}\n"
    )


# ---------------------------------------------------------------------------
# safety
# ---------------------------------------------------------------------------


def unsafe_reason(text: str, allow_outside: bool = False) -> str | None:
    """Why *text* must not be given to TeX, or None if it looks safe."""
    m = _DANGEROUS.search(text)
    if m:
        return f"uses {m.group(0).strip()} (shell, Lua or file writes are not allowed)"
    if not allow_outside:
        for fm in _FILE_ARGS.finditer(text):
            path = fm.group(1).strip()
            if (
                path.startswith(("/", "\\", "~"))
                or re.match(r"^[A-Za-z]:", path)
                or ".." in re.split(r"[\\/]", path)
            ):
                return f"reads '{path}' outside the document folder"
    return None


def pdf_size(pdf: bytes) -> tuple[float, float] | None:
    """Width and height in points of the first page of a (standalone) PDF.

    None when the MediaBox is not readable: TeX Live's pdfTeX keeps page objects in
    compressed object streams by default, so callers measure the rendered PNG then.
    """
    m = _MEDIABOX.search(pdf)
    if not m:
        return None
    x0, y0, x1, y1 = (float(v) for v in m.groups())
    return (abs(x1 - x0), abs(y1 - y0))


def png_points(png: bytes, dpi: float = RASTER_DPI) -> tuple[float, float] | None:
    """Size in points of a PNG rendered at *dpi*, or None if it cannot be read."""
    w, h, _, _ = image_size(png)
    return (w * 72 / dpi, h * 72 / dpi) if w > 0 and h > 0 else None


# ---------------------------------------------------------------------------
# renderer
# ---------------------------------------------------------------------------

Runner = Callable[[list[str], str, dict[str, str], float], bool]


def _run(cmd: list[str], cwd: str, env: dict[str, str], timeout: float) -> bool:
    try:
        # Bandit B603 reviewed: argv list, no shell, local TeX/poppler binaries only
        proc = subprocess.run(  # noqa: S603  # nosec B603
            cmd, cwd=cwd, env=env, capture_output=True, timeout=timeout, check=False
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return proc.returncode == 0


class TikzRenderer:
    """Compile TikZ sources to :class:`Rendered` figures with local tools."""

    def __init__(
        self,
        base_dir: str | os.PathLike[str],
        preamble: str = "",
        *,
        engine: str | None = None,
        cache_dir: Path | None = None,
        allow_outside: bool = False,
        timeout: float = 120.0,
        jobs: int | None = None,
        warn: Callable[[str], None] | None = None,
        runner: Runner | None = None,
    ) -> None:
        self.base_dir = str(Path(base_dir).resolve())
        self.preamble = preamble
        self.engine = (
            shutil.which(engine)
            if engine
            else next((p for p in (shutil.which(e) for e in ENGINES) if p), None)
        )
        self.svg_tool = shutil.which("pdftocairo")
        self.can_rasterize = bool(
            shutil.which("pdftoppm") or shutil.which("gswin64c") or shutil.which("gs")
        )
        self.cache_dir = cache_dir
        self.allow_outside = allow_outside
        self.timeout = timeout
        self.jobs = jobs or min(4, os.cpu_count() or 2)
        self._warn = warn or (lambda _m: None)
        self._run = runner or _run
        self._miktex: bool | None = None
        self._full = filter_preamble(preamble)
        self._minimal = minimal_preamble(preamble)

    # -- availability ------------------------------------------------------
    @property
    def available(self) -> bool:
        return bool(self.engine and self.can_rasterize)

    def why_unavailable(self) -> str:
        if not self.engine:
            return "no LaTeX engine found (install TeX Live or MiKTeX)"
        return "no PDF rasteriser found (install poppler's pdftoppm or Ghostscript)"

    def _is_miktex(self) -> bool:
        if self._miktex is None:
            try:
                # Bandit B603 reviewed: fixed argv, version query only
                out = subprocess.run(  # noqa: S603  # nosec B603
                    [str(self.engine), "--version"],
                    capture_output=True,
                    text=True,
                    timeout=30,
                    check=False,
                ).stdout
            except (OSError, subprocess.SubprocessError):
                out = ""
            self._miktex = "MiKTeX" in out
        return self._miktex

    def command(self, tex_file: str) -> list[str]:
        engine = str(self.engine)
        if self._is_miktex():
            return [
                engine,
                "--disable-write18",
                "--disable-installer",
                "-interaction=nonstopmode",
                "-halt-on-error",
                f"--include-directory={self.base_dir}",
                tex_file,
            ]
        return [engine, "-no-shell-escape", "-interaction=nonstopmode", "-halt-on-error", tex_file]

    def environment(self) -> dict[str, str]:
        env = dict(os.environ)
        env["openout_any"] = "p"  # TeX Live: writes only below the working folder
        env["openin_any"] = "p"  # TeX Live: no absolute paths or ".." when reading
        # The working folder comes first, so a file of the same name in the document
        # folder can never stand in for the generated figure source.
        env["TEXINPUTS"] = os.pathsep.join((".", self.base_dir, env.get("TEXINPUTS", "")))
        return env

    # -- rendering ----------------------------------------------------------
    def _key(self, source: str) -> str:
        h = hashlib.sha256()
        for part in (RENDERER_VERSION, os.path.basename(str(self.engine)), self.preamble, source):
            h.update(part.encode("utf-8", "replace") + b"\0")
        return h.hexdigest()

    def _cached(self, key: str) -> Rendered | None:
        if self.cache_dir is None:
            return None
        meta = self.cache_dir / f"{key}.json"
        png = self.cache_dir / f"{key}.png"
        if not (meta.is_file() and png.is_file()):
            return None
        try:
            info = json.loads(meta.read_text(encoding="utf-8"))
            svg = self.cache_dir / f"{key}.svg"
            return Rendered(
                png.read_bytes(),
                svg.read_bytes() if svg.is_file() else None,
                float(info["w"]),
                float(info["h"]),
            )
        except (OSError, ValueError, KeyError):
            return None

    def _store(self, key: str, r: Rendered) -> None:
        if self.cache_dir is None:
            return
        try:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            (self.cache_dir / f"{key}.png").write_bytes(r.png)
            if r.svg is not None:
                (self.cache_dir / f"{key}.svg").write_bytes(r.svg)
            (self.cache_dir / f"{key}.json").write_text(
                json.dumps({"w": r.width_pt, "h": r.height_pt}), encoding="utf-8"
            )
        except OSError:
            pass  # the cache only saves time; a read-only cache folder must not lose the figure

    def render(self, source: str) -> Rendered | None:
        reason = unsafe_reason(source, self.allow_outside) or unsafe_reason(
            self._full, self.allow_outside
        )
        if reason:
            self._warn(f"TikZ figure not compiled: it {reason}")
            return None
        key = self._key(source)
        cached = self._cached(key)
        if cached is not None:
            return cached
        error = ""
        preambles = [self._full] if self._full == self._minimal else [self._full, self._minimal]
        for pre in preambles:
            with tempfile.TemporaryDirectory(prefix="loyaltex-tikz-") as tmp:
                tex = Path(tmp) / f"{JOB_NAME}.tex"
                tex.write_text(standalone_document(pre, source), encoding="utf-8")
                ok = self._run(self.command(tex.name), tmp, self.environment(), self.timeout)
                pdf = tex.with_suffix(".pdf")
                if not (ok and pdf.is_file()):
                    error = error or _tex_error(tex.with_suffix(".log"))
                    continue
                png = rasterize(pdf, dpi=RASTER_DPI, timeout=self.timeout)
                if png is None:
                    error = "the compiled PDF could not be rasterised"
                    continue
                svg = None
                if self.svg_tool:
                    svg_path = tex.with_suffix(".svg")
                    cmd = [self.svg_tool, "-svg", pdf.name, svg_path.name]
                    if self._run(cmd, tmp, dict(os.environ), self.timeout) and svg_path.is_file():
                        svg = svg_path.read_bytes()
                w, h = pdf_size(pdf.read_bytes()) or png_points(png) or (200.0, 100.0)
                result = Rendered(png, svg, w, h)
                self._store(key, result)
                return result
        first_line = source.strip().splitlines()[0][:60] if source.strip() else "?"
        self._warn(f"TikZ figure failed to compile ({error or 'unknown error'}): {first_line}")
        return None

    def render_many(self, sources: Iterable[str]) -> dict[str, Rendered | None]:
        unique = list(dict.fromkeys(sources))
        if not unique:
            return {}
        if len(unique) == 1 or self.jobs <= 1:
            return {s: self.render(s) for s in unique}
        with ThreadPoolExecutor(max_workers=self.jobs) as pool:
            return dict(zip(unique, pool.map(self.render, unique), strict=True))


def _tex_error(log: Path) -> str:
    """First TeX error message (lines starting with ``!``) from a log file."""
    try:
        lines = log.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return "LaTeX did not run"
    for i, line in enumerate(lines):
        if line.startswith("!"):
            detail = lines[i + 1].strip() if i + 1 < len(lines) else ""
            return (line[1:].strip() + (f" ({detail})" if detail else ""))[:200]
    return "LaTeX produced no PDF"
