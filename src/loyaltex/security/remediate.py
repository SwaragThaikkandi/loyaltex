"""Turn NVD audit reports into remediation a maintainer can merge.

Input: the JSON reports written by ``loyaltex audit --json`` (one per audited
environment).  Output, all deterministic so a pull request only changes when the
findings change:

* ``constraints/security.txt`` - a pip constraints file that pins the first fixed
  release of every vulnerable *pip-installable* package.  CI exports it as
  ``PIP_CONSTRAINT``, so no workflow can install a known-vulnerable version again.
  Pins are only ever raised, never lowered.
* ``SECURITY-ADVISORIES.md`` - every current finding with the action it needs:
  pinned, upgrade Python to a given patch release, upgrade a helper tool, or wait
  for upstream because no fixed release exists yet.
* the body of the pull request, with the same details.

Run as ``python -m loyaltex.security.remediate --reports DIR ...``; the
``nvd-audit`` workflow does this daily and opens or updates the PR.
"""

from __future__ import annotations

import argparse
import json
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .nvd import SEVERITIES, version_key

CONSTRAINTS_HEADER = """\
# Security constraints maintained by the NVD remediation bot (loyaltex.security.remediate).
#
# Every line pins the first release that fixes a known vulnerability reported by the
# NIST National Vulnerability Database. CI exports this file as PIP_CONSTRAINT, so no
# workflow installs a vulnerable version. Pins are raised by the bot and never lowered;
# delete a line only when the package is no longer used anywhere.
"""
_LINE = re.compile(r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)\s*>=\s*([^\s#;]+)\s*(?:#\s*(.*))?$")
_CVE = re.compile(r"CVE-\d{4}-\d+")


@dataclass(frozen=True, slots=True)
class Item:
    """One finding as seen by the bot."""

    cve: str
    severity: str
    score: float | None
    component: str
    version: str
    kind: str  # runtime | python-package | external-tool
    fixed_in: str | None
    url: str
    known_exploited: bool = False

    @property
    def branch(self) -> str:
        return _branch(self.version)

    @property
    def fix_on_branch(self) -> bool:
        """True if the fixed release is on this component's own branch (e.g. 3.12.x)."""
        return bool(self.fixed_in) and _branch(self.fixed_in or "") == self.branch


def _branch(version: str) -> str:
    return ".".join(version.split(".")[:2])


@dataclass(slots=True)
class Plan:
    items: list[Item] = field(default_factory=list)
    disputed: list[Item] = field(default_factory=list)
    end_of_life: dict[str, str] = field(default_factory=dict)  # "python 3.10.22" -> "2026-10"

    @property
    def pins(self) -> dict[str, tuple[str, list[str]]]:
        """Package -> (minimum fixed version, CVEs) for pip-installable packages."""
        out: dict[str, tuple[str, list[str]]] = {}
        for it in self.items:
            if it.kind != "python-package" or not it.fixed_in:
                continue
            ver, cves = out.get(it.component, (it.fixed_in, []))
            if version_key(it.fixed_in) > version_key(ver):
                ver = it.fixed_in
            out[it.component] = (ver, sorted({*cves, it.cve}))
        return out

    @property
    def python_minimums(self) -> dict[str, tuple[str, list[str]]]:
        """Python branch (``"3.12"``) -> (minimum safe patch release, CVEs).

        Only fixes released on the same branch count: when NVD lists a CVE as fixed in,
        say, 3.13.14 for a 3.11 interpreter, no 3.11 release has the fix (see
        :attr:`python_newer_only`).
        """
        out: dict[str, tuple[str, list[str]]] = {}
        for it in self.items:
            if it.kind != "runtime" or not it.fixed_in or not it.fix_on_branch:
                continue
            ver, cves = out.get(it.branch, (it.fixed_in, []))
            if version_key(it.fixed_in) > version_key(ver):
                ver = it.fixed_in
            out[it.branch] = (ver, sorted({*cves, it.cve}))
        return out

    @property
    def python_newer_only(self) -> list[Item]:
        """Python findings fixed only in a newer branch (no backport to this one yet)."""
        return [
            it for it in self.items if it.kind == "runtime" and it.fixed_in and not it.fix_on_branch
        ]

    @property
    def tool_upgrades(self) -> list[Item]:
        return [it for it in self.items if it.kind == "external-tool" and it.fixed_in]

    @property
    def unfixed(self) -> list[Item]:
        return [it for it in self.items if not it.fixed_in]

    def worst(self) -> str:
        worst = "NONE"
        for it in self.items:
            if it.severity in SEVERITIES and SEVERITIES.index(it.severity) > SEVERITIES.index(
                worst
            ):
                worst = it.severity
        return worst


def _sort_key(it: Item) -> tuple[str, tuple[tuple[int, ...], int, int, int], str]:
    return (it.component, version_key(it.version), it.cve)


def build_plan(reports: Iterable[dict[str, Any]]) -> Plan:
    """Merge several ``loyaltex audit --json`` reports into one remediation plan."""
    plan = Plan()
    seen: set[tuple[str, str, str]] = set()
    for rep in reports:
        kinds = {c.get("name"): c.get("kind", "python-package") for c in rep.get("components", [])}
        for c in rep.get("components", []):
            if c.get("end_of_life"):
                plan.end_of_life[f"{c.get('name')} {c.get('version')}"] = str(c["end_of_life"])
        for f in rep.get("findings", []):
            key = (str(f.get("cve")), str(f.get("component")), str(f.get("version")))
            if key in seen:
                continue
            seen.add(key)
            item = Item(
                cve=key[0],
                severity=str(f.get("severity", "UNKNOWN")),
                score=f.get("score"),
                component=key[1],
                version=key[2],
                kind=str(kinds.get(f.get("component"), "python-package")),
                fixed_in=f.get("fixed_in") or None,
                url=str(f.get("url", "")),
                known_exploited=bool(f.get("known_exploited")),
            )
            (plan.disputed if f.get("disputed") else plan.items).append(item)
    plan.items.sort(key=_sort_key)
    plan.disputed.sort(key=_sort_key)
    return plan


# ---------------------------------------------------------------------------
# constraints file
# ---------------------------------------------------------------------------


def read_constraints(text: str) -> dict[str, tuple[str, list[str]]]:
    """Parse ``name>=version  # CVE-...`` lines (other lines are ignored)."""
    out: dict[str, tuple[str, list[str]]] = {}
    for line in text.splitlines():
        m = _LINE.match(line)
        if m:
            out[m.group(1).lower()] = (m.group(2), sorted(set(_CVE.findall(m.group(3) or ""))))
    return out


def merge_constraints(
    existing: dict[str, tuple[str, list[str]]], pins: dict[str, tuple[str, list[str]]]
) -> dict[str, tuple[str, list[str]]]:
    """Raise pins to the newest fixed versions; never lower or drop an existing pin."""
    merged = dict(existing)
    for name, (ver, cves) in pins.items():
        name = name.lower()
        old_ver, old_cves = merged.get(name, (ver, []))
        best = ver if version_key(ver) >= version_key(old_ver) else old_ver
        merged[name] = (best, sorted({*old_cves, *cves}))
    return merged


def render_constraints(entries: dict[str, tuple[str, list[str]]]) -> str:
    lines = [CONSTRAINTS_HEADER]
    for name in sorted(entries):
        ver, cves = entries[name]
        note = f"  # {', '.join(cves)}" if cves else ""
        lines.append(f"{name}>={ver}{note}\n")
    return "".join(lines)


# ---------------------------------------------------------------------------
# markdown
# ---------------------------------------------------------------------------


def _score(it: Item) -> str:
    return f"{it.score:g}" if isinstance(it.score, (int, float)) else "n/a"


def _table(items: Sequence[Item], action: dict[Item, str] | None = None) -> str:
    head = "| CVE | Severity | CVSS | Component | Version | Fixed in | Action |\n"
    head += "|---|---|---|---|---|---|---|\n"
    rows = []
    for it in sorted(items, key=lambda i: (-(i.score or 0.0), i.component, i.cve)):
        kev = " (known exploited)" if it.known_exploited else ""
        rows.append(
            f"| [{it.cve}]({it.url}){kev} | {it.severity} | {_score(it)} | {it.component} | "
            f"{it.version} | {it.fixed_in or 'not yet'} | {(action or {}).get(it, '')} |\n"
        )
    return head + "".join(rows)


def _actions(plan: Plan) -> dict[Item, str]:
    pins = plan.pins
    minimums = plan.python_minimums
    out: dict[Item, str] = {}
    for it in plan.items:
        if not it.fixed_in:
            out[it] = "wait for upstream"
        elif it.kind == "python-package":
            out[it] = f"pinned `{it.component}>={pins[it.component][0]}`"
        elif it.kind == "runtime" and it.fix_on_branch:
            out[it] = f"use Python {minimums[it.branch][0]} or newer"
        elif it.kind == "runtime":
            out[it] = f"no {it.branch} fix yet; fixed in Python {it.fixed_in}"
        else:
            out[it] = f"upgrade {it.component} to {it.fixed_in}+"
    return out


def render_advisories(plan: Plan) -> str:
    """The ``SECURITY-ADVISORIES.md`` page (deterministic: no timestamps)."""
    out = [
        "# Security advisories\n\n",
        "Generated by the [NVD remediation bot](.github/workflows/nvd-audit.yml) from the\n",
        "[NIST National Vulnerability Database](https://nvd.nist.gov). loyaltex itself has no\n",
        "runtime dependencies; these entries concern the Python interpreter, the packaging\n",
        "and development tools around it, and optional helper programs.\n\n",
    ]
    if not plan.items:
        out.append("**No known vulnerabilities.**\n")
    else:
        out.append(
            f"**{len(plan.items)} known vulnerabilities** (worst: **{plan.worst()}**).\n\n"
            "## All findings\n\n" + _table(plan.items, _actions(plan)) + "\n"
        )
    if plan.pins:
        out.append("## Pinned fixes\n\nEnforced through `constraints/security.txt`:\n\n")
        out.append("| Package | Minimum version | Fixes |\n|---|---|---|\n")
        for name, (ver, cves) in sorted(plan.pins.items()):
            out.append(f"| {name} | {ver} | {', '.join(cves)} |\n")
        out.append("\n")
    if plan.python_minimums:
        out.append("## Minimum safe Python patch releases\n\n")
        out.append("| Python | Use at least | Fixes |\n|---|---|---|\n")
        for branch, (ver, cves) in sorted(
            plan.python_minimums.items(), key=lambda kv: version_key(kv[0])
        ):
            out.append(f"| {branch} | {ver} | {', '.join(cves)} |\n")
        out.append("\n")
    if plan.python_newer_only:
        out.append(
            "## Fixed only in a newer Python\n\nNo release of the affected branch contains "
            "the fix yet; moving to the listed Python version removes it.\n\n"
        )
        out.append("| Python | CVE | Fixed in |\n|---|---|---|\n")
        for it in sorted(plan.python_newer_only, key=lambda i: (version_key(i.version), i.cve)):
            out.append(f"| {it.version} | [{it.cve}]({it.url}) | {it.fixed_in} |\n")
        out.append("\n")
    if plan.end_of_life:
        out.append("## End-of-life Python\n\nNo more security fixes; upgrade Python:\n\n")
        out.extend(f"* {k} (end of life {v})\n" for k, v in sorted(plan.end_of_life.items()))
        out.append("\n")
    if plan.disputed:
        out.append("## Disputed by the vendor\n\nListed for transparency; not counted.\n\n")
        out.append(_table(plan.disputed) + "\n")
    out.append("Check your own installation with `loyaltex audit`.\n")
    return "".join(out)


def render_pr_body(plan: Plan, constraints_changed: bool, run_url: str = "") -> str:
    source = f"the [NVD audit]({run_url})" if run_url else "the NVD audit"
    lines = [
        f"Automated remediation from {source} "
        "([NIST National Vulnerability Database](https://nvd.nist.gov)).\n\n",
        "### What this pull request does\n\n",
    ]
    if constraints_changed and plan.pins:
        lines.append(
            "* **Pins fixed releases** in `constraints/security.txt`; every workflow installs "
            "with it as `PIP_CONSTRAINT`, so CI, docs and releases stop using the vulnerable "
            "versions once this is merged:\n"
        )
        lines.extend(
            f"  * `{name}>={ver}` ({', '.join(cves)})\n"
            for name, (ver, cves) in sorted(plan.pins.items())
        )
    if plan.python_minimums:
        lines.append(
            "* **Records the minimum safe Python patch releases** (Python cannot be pinned by "
            "pip; users are told by `loyaltex audit`):\n"
        )
        lines.extend(
            f"  * Python {branch}: use {ver} or newer ({', '.join(cves)})\n"
            for branch, (ver, cves) in sorted(
                plan.python_minimums.items(), key=lambda kv: version_key(kv[0])
            )
        )
    if plan.python_newer_only:
        branches = sorted({it.branch for it in plan.python_newer_only}, key=version_key)
        lines.append(
            f"* Lists **{len(plan.python_newer_only)} finding(s) fixed only in a newer Python** "
            f"(no backport to {', '.join(branches)} yet); moving to a newer Python is the remedy.\n"
        )
    for it in plan.tool_upgrades:
        lines.append(f"* Recommends upgrading {it.component} to {it.fixed_in} ({it.cve}).\n")
    if plan.unfixed:
        lines.append(
            f"* Lists **{len(plan.unfixed)} finding(s) with no fixed release yet**; nothing can "
            "be done in this repository until upstream ships a fix.\n"
        )
    lines.append("* Regenerates `SECURITY-ADVISORIES.md` with every finding.\n\n")
    lines.append("### Findings\n\n" + _table(plan.items, _actions(plan)) + "\n")
    if plan.disputed:
        lines.append(
            f"<details><summary>{len(plan.disputed)} disputed CVE(s), not counted</summary>\n\n"
            + _table(plan.disputed)
            + "\n</details>\n\n"
        )
    lines.append(
        "Review the pinned versions against the CI results on this pull request before merging. "
        "This PR is updated in place by every audit run."
    )
    return "".join(lines)


# ---------------------------------------------------------------------------
# command line
# ---------------------------------------------------------------------------


def load_reports(directory: Path) -> list[dict[str, Any]]:
    return [
        json.loads(p.read_text(encoding="utf-8")) for p in sorted(Path(directory).glob("*.json"))
    ]


def main(argv: Sequence[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        prog="python -m loyaltex.security.remediate",
        description="Write remediation files from loyaltex audit --json reports.",
    )
    p.add_argument("--reports", required=True, type=Path, help="directory of JSON reports")
    p.add_argument("--constraints", default=Path("constraints/security.txt"), type=Path)
    p.add_argument("--advisories", default=Path("SECURITY-ADVISORIES.md"), type=Path)
    p.add_argument("--pr-body", default=Path("nvd-pr-body.md"), type=Path)
    p.add_argument("--run-url", default="")
    args = p.parse_args(argv)

    reports = load_reports(args.reports)
    if not reports:
        print(f"no reports found in {args.reports}")
        return 2
    plan = build_plan(reports)
    old_text = args.constraints.read_text(encoding="utf-8") if args.constraints.is_file() else ""
    merged = merge_constraints(read_constraints(old_text), plan.pins)
    new_text = render_constraints(merged)
    changed = new_text != old_text
    args.constraints.parent.mkdir(parents=True, exist_ok=True)
    args.constraints.write_text(new_text, encoding="utf-8")
    args.advisories.write_text(render_advisories(plan), encoding="utf-8")
    args.pr_body.write_text(render_pr_body(plan, changed, args.run_url), encoding="utf-8")
    print(
        f"{len(plan.items)} finding(s): {len(plan.pins)} pinned package(s), "
        f"{len(plan.python_minimums)} Python branch(es) with a fix, {len(plan.unfixed)} unfixed"
    )
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
