"""Command-line interface.

loyaltex paper.tex                      # -> paper.docx
loyaltex convert paper.tex -o out.docx --bib refs.bib --latex-look
loyaltex audit                          # check Python & tools against the NIST NVD
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import sys
from collections.abc import Sequence
from pathlib import Path

from ._version import __version__
from .api import ConversionError, ConvertOptions, convert

_SUBCOMMANDS = {"convert", "audit"}
_LEVELS = ("none", "low", "medium", "high", "critical")


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="loyaltex",
        description="Convert LaTeX to Word with native equations and linked citations "
        "- fully offline.",
    )
    p.add_argument("--version", action="version", version=f"loyaltex {__version__}")
    sub = p.add_subparsers(dest="command")

    c = sub.add_parser("convert", help="convert a .tex file to .docx (default command)")
    c.add_argument("input", help="main LaTeX file")
    c.add_argument("-o", "--output", help="output .docx (default: input name + .docx)")
    c.add_argument(
        "--bib",
        action="append",
        default=[],
        metavar="FILE",
        help="extra BibTeX file(s) to use (repeatable)",
    )
    c.add_argument(
        "--cite-style",
        choices=["numeric", "authoryear", "alpha"],
        help="override the citation style detected from the document",
    )
    c.add_argument(
        "--font",
        default=None,
        help="body font (default: Cambria; Times New Roman for an APA manuscript)",
    )
    c.add_argument(
        "--math-font", default=None, help="OpenType math font for equations (default: Cambria Math)"
    )
    c.add_argument(
        "--latex-look",
        action="store_true",
        help="use Latin Modern Roman + Latin Modern Math (install the free GUST fonts)",
    )
    c.add_argument(
        "--font-size",
        type=float,
        default=None,
        help="body size in pt (default 11; 12 for an APA manuscript)",
    )
    c.add_argument("--paper", choices=["letter", "a4", "a5", "legal", "b5"], default=None)
    c.add_argument("--margin", type=float, default=1.0, help="page margin in inches")
    c.add_argument(
        "--link-color",
        metavar="RRGGBB",
        default=None,
        help="colour for citation and cross-reference links (default: text colour)",
    )
    c.add_argument(
        "--update-fields-on-open",
        action="store_true",
        help="ask Word to refresh numbers/page references when the file is opened",
    )
    c.add_argument(
        "--no-word-sources",
        action="store_true",
        help="do not add the references to Word's Source Manager",
    )
    c.add_argument(
        "--no-tooltips",
        action="store_true",
        help="do not show the full reference when hovering over a citation",
    )
    c.add_argument(
        "--no-rasterize",
        action="store_true",
        help="never call local pdftoppm/Ghostscript for PDF/EPS figures",
    )
    c.add_argument("--no-page-numbers", action="store_true", help="omit the page-number footer")
    c.add_argument(
        "--allow-outside-files",
        action="store_true",
        help="allow \\input/\\includegraphics/bib files outside the document folder",
    )
    c.add_argument(
        "--no-tikz",
        action="store_true",
        help="do not compile TikZ pictures with the local TeX installation "
        "(recommended for documents you do not trust)",
    )
    c.add_argument(
        "--tikz-engine",
        choices=["pdflatex", "lualatex", "xelatex"],
        default=None,
        help="LaTeX engine for TikZ pictures (default: the first one found, pdflatex first)",
    )
    c.add_argument("--no-tikz-cache", action="store_true", help="always recompile TikZ pictures")
    c.add_argument(
        "--timestamp",
        action="store_true",
        help="write created/modified dates into the file (off for privacy)",
    )
    c.add_argument("-q", "--quiet", action="store_true", help="only print errors")
    c.add_argument("--strict", action="store_true", help="exit with status 3 if any warnings")

    a = sub.add_parser("audit", help="check the runtime against the NIST NVD for known CVEs")
    a.add_argument(
        "--scope",
        choices=["self", "env"],
        default="self",
        help="self: Python + loyaltex + helper tools; env: every installed package "
        "with a known NVD identifier",
    )
    a.add_argument(
        "-r",
        "--requirements",
        metavar="FILE",
        help="also audit 'name==version' lines from a requirements file",
    )
    a.add_argument(
        "--cpe",
        action="append",
        default=[],
        metavar="NAME=VENDOR:PRODUCT",
        help="add or override a package -> NVD product mapping",
    )
    a.add_argument("--no-tools", action="store_true", help="skip pdftoppm/Ghostscript")
    a.add_argument("--json", action="store_true", help="machine-readable output")
    a.add_argument("--output", metavar="FILE", help="write the report to FILE")
    a.add_argument(
        "--fail-on",
        choices=_LEVELS,
        default="high",
        help="exit 1 when a finding at or above this severity exists (default high)",
    )
    a.add_argument(
        "--api-key-env",
        default="NVD_API_KEY",
        help="environment variable holding an optional NVD API key",
    )
    a.add_argument(
        "--include-disputed",
        action="store_true",
        help="let CVEs the vendor disputes count towards --fail-on (ignored by default)",
    )
    a.add_argument("--no-cache", action="store_true", help="always query the NVD")
    a.add_argument("--offline", action="store_true", help="use only cached NVD data (no network)")
    return p


def _safe_streams() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconf = getattr(stream, "reconfigure", None)
        if reconf is not None:
            with contextlib.suppress(ValueError, OSError):
                reconf(errors="backslashreplace")


def main(argv: Sequence[str] | None = None) -> int:
    _safe_streams()
    args_list = list(sys.argv[1:] if argv is None else argv)
    if args_list and args_list[0] not in _SUBCOMMANDS and not args_list[0].startswith("-"):
        args_list.insert(0, "convert")
    parser = _parser()
    args = parser.parse_args(args_list)
    if args.command is None:
        parser.print_help()
        return 0
    if args.command == "audit":
        return _audit(args)
    return _convert(args)


def _convert(args: argparse.Namespace) -> int:
    font = args.font or ("Latin Modern Roman" if args.latex_look else None)
    math_font = args.math_font or ("Latin Modern Math" if args.latex_look else "Cambria Math")
    opts = ConvertOptions(
        bib=list(args.bib),
        cite_style=args.cite_style,
        font=font,
        math_font=math_font,
        font_size=args.font_size,
        paper=args.paper,
        margin_in=args.margin,
        link_color=args.link_color,
        update_fields=args.update_fields_on_open,
        embed_sources=not args.no_word_sources,
        tooltips=not args.no_tooltips,
        rasterize=not args.no_rasterize,
        page_numbers=not args.no_page_numbers,
        allow_outside_files=args.allow_outside_files,
        timestamp=args.timestamp,
        tikz=not args.no_tikz,
        tikz_engine=args.tikz_engine,
        tikz_cache=not args.no_tikz_cache,
    )
    try:
        result = convert(args.input, args.output, opts)
    except (ConversionError, OSError) as exc:
        print(f"loyaltex: error: {exc}", file=sys.stderr)
        return 1
    if not args.quiet:
        s = result.stats
        print(
            f"Wrote {result.output} in {result.seconds:.2f} s - "
            f"{s['equations']} equations, {s['citations']} citations, {s['figures']} figures"
            + (f" ({s['tikz']} TikZ)" if s.get("tikz") else "")
            + ", "
            f"{s['tables']} tables, {s['footnotes']} footnotes."
        )
        if result.warnings:
            print(f"{len(result.warnings)} warning(s):", file=sys.stderr)
            for w in result.warnings:
                print(f"  - {w}", file=sys.stderr)
    if args.strict and result.warnings:
        return 3
    return 0


def _audit(args: argparse.Namespace) -> int:
    from .security.nvd import audit, discover_components, format_report

    extra: dict[str, tuple[str, str]] = {}
    for spec in args.cpe:
        name, _, cpe = spec.partition("=")
        vendor, _, product = cpe.partition(":")
        if not (name and vendor and product):
            print(f"loyaltex: error: bad --cpe value {spec!r}", file=sys.stderr)
            return 2
        extra[name] = (vendor, product)
    reqs: list[str] = []
    if args.requirements:
        try:
            reqs = Path(args.requirements).read_text(encoding="utf-8").splitlines()
        except OSError as exc:
            print(f"loyaltex: error: {exc}", file=sys.stderr)
            return 1
    comps, skipped = discover_components(
        args.scope, reqs, include_tools=not args.no_tools, extra_cpes=extra
    )
    api_key = os.environ.get(args.api_key_env) or None
    quiet = args.json and not args.output
    report = audit(
        comps,
        api_key=api_key,
        use_cache=not args.no_cache,
        offline=args.offline,
        skipped=skipped,
        progress=None if quiet else (lambda m: print(m, file=sys.stderr)),
    )
    text = json.dumps(report.to_dict(), indent=2) if args.json else format_report(report)
    if args.output:
        Path(args.output).write_text(text + "\n", encoding="utf-8")
    else:
        print(text)
    threshold = args.fail_on.upper()
    if threshold != "NONE":
        order = ("NONE", "LOW", "MEDIUM", "HIGH", "CRITICAL")
        level = order.index(threshold)
        counted = [f for f in report.findings if args.include_disputed or not f.disputed]
        if any(f.severity in order and order.index(f.severity) >= level for f in counted):
            return 1
    if report.errors and not report.findings:
        return 3
    return 0
