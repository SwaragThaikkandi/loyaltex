"""Check the software loyaltex runs on against the NIST National Vulnerability Database.

Privacy model
-------------
Conversion never touches the network.  Only ``loyaltex audit`` (or calling
:func:`audit` yourself) contacts ``services.nvd.nist.gov``, and the only data it
sends are public product identifiers such as ``cpe:2.3:a:python:python``.
Versions are matched locally, so even *which* version you run is never sent.
Responses are cached on disk (default 12 hours) to keep requests rare.

What is audited
---------------
* the Python interpreter running loyaltex,
* loyaltex's runtime dependencies (there are none - by design),
* the optional local tools loyaltex may execute to rasterise PDF/EPS figures
  (poppler/xpdf ``pdftoppm`` and Ghostscript),
* with ``--scope env``: every installed Python distribution that has a known
  NVD product identifier (CPE).
"""

from __future__ import annotations

import json
import os
import platform
import re
import shutil

# Bandit B404 reviewed: only fixed local tools, argv lists, never a shell
import subprocess  # nosec B404
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass, field
from importlib import metadata
from pathlib import Path
from typing import Any

from .._version import __version__

NVD_CVE_API = "https://services.nvd.nist.gov/rest/json/cves/2.0"
NVD_DETAIL = "https://nvd.nist.gov/vuln/detail/"
USER_AGENT = f"loyaltex-audit/{__version__} (+https://github.com/SwaragThaikkandi/loyaltex)"
SEVERITIES = ("NONE", "LOW", "MEDIUM", "HIGH", "CRITICAL")

# PyPI distribution name (normalised) -> (CPE vendor, CPE product).
# Only identifiers verified against the NVD CPE dictionary are listed.
KNOWN_CPES: dict[str, tuple[str, str]] = {
    "pip": ("pypa", "pip"),
    "setuptools": ("python", "setuptools"),
    "wheel": ("wheel_project", "wheel"),
    "lxml": ("lxml", "lxml"),
    "pillow": ("python", "pillow"),
    "requests": ("python", "requests"),
    "urllib3": ("python", "urllib3"),
    "jinja2": ("palletsprojects", "jinja"),
    "werkzeug": ("palletsprojects", "werkzeug"),
    "flask": ("palletsprojects", "flask"),
    "certifi": ("certifi", "certifi"),
    "idna": ("kjd", "internationalized_domain_names_in_applications"),
    "pyyaml": ("pyyaml", "pyyaml"),
    "cryptography": ("cryptography_project", "cryptography"),
    "numpy": ("numpy", "numpy"),
    "pygments": ("pygments", "pygments"),
    "black": ("psf", "black"),
    "tornado": ("tornadoweb", "tornado"),
    "aiohttp": ("aiohttp", "aiohttp"),
    "django": ("djangoproject", "django"),
    "paramiko": ("paramiko", "paramiko"),
    "zipp": ("jaraco", "zipp"),
}


@dataclass(frozen=True, slots=True)
class Component:
    name: str
    version: str
    vendor: str
    product: str
    kind: str = "python-package"  # runtime | python-package | external-tool

    @property
    def cpe(self) -> str:
        return f"cpe:2.3:a:{self.vendor}:{self.product}"


@dataclass(slots=True)
class Finding:
    component: Component
    cve: str
    severity: str
    score: float | None
    summary: str
    url: str
    published: str = ""
    known_exploited: bool = False
    disputed: bool = False  # the vendor disputes that this is a vulnerability
    fixed_in: str | None = None  # first release of this component's branch without the CVE


# Python feature releases past end-of-life (no more security fixes), per PEP 602 / the
# release schedules. A finding on these can only be fixed by upgrading Python.
PYTHON_EOL: dict[str, str] = {
    "3.6": "2021-12",
    "3.7": "2023-06",
    "3.8": "2024-10",
    "3.9": "2025-10",
    "3.10": "2026-10",
}


def python_eol(comp: Component) -> str | None:
    """End-of-life month of the Python feature release *comp* runs on, if it is EOL."""
    if comp.vendor != "python" or comp.product != "python":
        return None
    return PYTHON_EOL.get(".".join(comp.version.split(".")[:2]))


@dataclass(slots=True)
class AuditReport:
    components: list[Component]
    findings: list[Finding] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    checked_at: str = ""

    def worst(self, include_disputed: bool = False) -> str:
        """Highest severity found; disputed CVEs are ignored unless asked for."""
        worst = "NONE"
        for f in self.findings:
            if f.disputed and not include_disputed:
                continue
            if f.severity in SEVERITIES and SEVERITIES.index(f.severity) > SEVERITIES.index(worst):
                worst = f.severity
        return worst

    def to_dict(self) -> dict[str, Any]:
        return {
            "tool": f"loyaltex {__version__}",
            "source": "https://nvd.nist.gov",
            "checked_at": self.checked_at,
            "components": [
                asdict(c) | {"cpe": c.cpe, "end_of_life": python_eol(c)} for c in self.components
            ],
            "findings": [
                {
                    **{k: v for k, v in asdict(f).items() if k != "component"},
                    "component": f.component.name,
                    "version": f.component.version,
                }
                for f in self.findings
            ],
            "errors": self.errors,
            "skipped": self.skipped,
            "worst_severity": self.worst(),
        }


# ---------------------------------------------------------------------------
# Version comparison (PEP 440-ish, no third-party 'packaging' needed)
# ---------------------------------------------------------------------------

_VER = re.compile(
    r"^\s*v?(\d+(?:\.\d+)*)"
    r"(?:[-_.]?(a|alpha|b|beta|rc|c|pre|preview)[-_.]?(\d*))?"
    r"(?:[-_.]?(post|rev|r|p)[-_.]?(\d*))?"
    r"(?:[-_.]?(dev)[-_.]?(\d*))?",
    re.I,
)
_PRE_RANK = {"a": 0, "alpha": 0, "b": 1, "beta": 1, "c": 2, "rc": 2, "pre": 2, "preview": 2}


def version_key(v: str) -> tuple[tuple[int, ...], int, int, int]:
    """Sortable key: release tuple, pre-release rank, pre-release number, post number."""
    m = _VER.match(v or "")
    if not m:
        return ((0,), 3, 0, 0)
    rel = tuple(int(x) for x in m.group(1).split("."))
    while len(rel) > 1 and rel[-1] == 0:
        rel = rel[:-1]
    if m.group(2):
        rank = _PRE_RANK[m.group(2).lower()]
        pre_n = int(m.group(3) or 0)
    elif m.group(6):
        rank, pre_n = -1, int(m.group(7) or 0)
    else:
        rank, pre_n = 3, 0
    post = int(m.group(5) or 0) if m.group(4) else 0
    return (rel, rank, pre_n, post)


def _cmp(a: str, b: str) -> int:
    ka, kb = version_key(a), version_key(b)
    return (ka > kb) - (ka < kb)


def _in_range(version: str, match: dict[str, Any], crit_version: str, crit_update: str) -> bool:
    vs = match.get("versionStartIncluding")
    vse = match.get("versionStartExcluding")
    ve = match.get("versionEndIncluding")
    vee = match.get("versionEndExcluding")
    has_range = bool(vs or vse or ve or vee)
    if crit_version == "-":
        return False
    if crit_version != "*" and not has_range:
        if crit_update not in ("*", "-", ""):
            # CPE pins a pre-release (e.g. 'rc1'): only that exact pre-release is affected
            return version_key(version) == version_key(crit_version + crit_update)
        return _cmp(version, crit_version) == 0
    if vs and _cmp(version, vs) < 0:
        return False
    if vse and _cmp(version, vse) <= 0:
        return False
    if ve and _cmp(version, ve) > 0:
        return False
    return not (vee and _cmp(version, vee) >= 0)


def _covering_matches(cve: dict[str, Any], comp: Component) -> Iterable[dict[str, Any]]:
    """The *vulnerable* CPE matches of *cve* whose range covers ``comp.version``."""
    for config in cve.get("configurations", []) or []:
        for node in config.get("nodes", []) or []:
            for m in node.get("cpeMatch", []) or []:
                if not m.get("vulnerable"):
                    continue
                crit = str(m.get("criteria", "")).split(":")
                if len(crit) < 6 or crit[3] != comp.vendor or crit[4] != comp.product:
                    continue
                update = crit[6] if len(crit) > 6 else "*"
                if _in_range(comp.version, m, crit[5], update):
                    yield m


def affects(cve: dict[str, Any], comp: Component) -> bool:
    """True if any *vulnerable* CPE match in *cve* covers ``comp.version``."""
    return any(True for _ in _covering_matches(cve, comp))


def fixed_version(cve: dict[str, Any], comp: Component) -> str | None:
    """First release that fixes *cve* on ``comp``'s branch, or None if NVD names none.

    NVD records the fix as ``versionEndExcluding`` of the range that contains the
    affected version (e.g. ``3.12.0 <= v < 3.12.17`` means 3.12.17 is fixed). If any
    covering range is open-ended or pinned to a single version, no fix is known.
    """
    bounds = [m.get("versionEndExcluding") for m in _covering_matches(cve, comp)]
    if not bounds or not all(bounds):
        return None
    return max((str(b) for b in bounds), key=version_key)


def _severity(cve: dict[str, Any]) -> tuple[str, float | None]:
    metrics = cve.get("metrics", {}) or {}
    for key in ("cvssMetricV40", "cvssMetricV31", "cvssMetricV30"):
        items = metrics.get(key) or []
        if items:
            items = sorted(items, key=lambda x: x.get("type") != "Primary")
            data = items[0].get("cvssData", {})
            return str(data.get("baseSeverity", "UNKNOWN")).upper(), data.get("baseScore")
    v2 = metrics.get("cvssMetricV2") or []
    if v2:
        m = v2[0]
        return str(m.get("baseSeverity", "UNKNOWN")).upper(), m.get("cvssData", {}).get("baseScore")
    return "UNKNOWN", None


def _summary(cve: dict[str, Any]) -> str:
    for d in cve.get("descriptions", []) or []:
        if d.get("lang") == "en":
            # some NVD descriptions contain literal "\r\n" escape sequences
            raw = str(d.get("value", "")).replace("\\r", " ").replace("\\n", " ")
            text = re.sub(r"\s+", " ", raw).strip()
            return text if len(text) <= 300 else text[:297] + "..."
    return ""


# ---------------------------------------------------------------------------
# Component discovery
# ---------------------------------------------------------------------------


def _norm(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def _tool_version(cmd: list[str]) -> str:
    try:
        # Bandit B603 reviewed: fixed argv, no shell
        proc = subprocess.run(  # noqa: S603  # nosec B603
            cmd, capture_output=True, text=True, timeout=15, check=False
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    text = (proc.stdout or "") + (proc.stderr or "")
    m = re.search(r"(\d+\.\d+(?:\.\d+)?)", text)
    return m.group(1) if m else ""


def external_tools() -> list[Component]:
    """Local tools loyaltex may execute (for PDF/EPS figures)."""
    out: list[Component] = []
    pdftoppm = shutil.which("pdftoppm")
    if pdftoppm:
        try:
            # Bandit B603 reviewed: fixed argv
            proc = subprocess.run(  # noqa: S603  # nosec B603
                [pdftoppm, "-v"], capture_output=True, text=True, timeout=15, check=False
            )
            text = (proc.stdout or "") + (proc.stderr or "")
        except (OSError, subprocess.SubprocessError):
            text = ""
        m = re.search(r"version\s+(\d+\.\d+(?:\.\d+)?)", text)
        if m:
            low = text.lower()
            # poppler's banner also credits "Glyph & Cog", so test for poppler first
            if "poppler" in low or not ("xpdf" in low or "glyph" in low):
                out.append(
                    Component(
                        "poppler (pdftoppm)", m.group(1), "freedesktop", "poppler", "external-tool"
                    )
                )
            else:
                out.append(
                    Component("xpdf (pdftoppm)", m.group(1), "xpdfreader", "xpdf", "external-tool")
                )
    for name in ("gswin64c", "gswin32c", "gs"):
        gs = shutil.which(name)
        if gs:
            ver = _tool_version([gs, "--version"])
            if ver:
                out.append(Component("ghostscript", ver, "artifex", "ghostscript", "external-tool"))
            break
    return out


def discover_components(
    scope: str = "self",
    requirements: Iterable[str] | None = None,
    include_tools: bool = True,
    extra_cpes: dict[str, tuple[str, str]] | None = None,
) -> tuple[list[Component], list[str]]:
    """Return ``(components, skipped_names)`` to audit."""
    mapping = dict(KNOWN_CPES)
    if extra_cpes:
        mapping.update({_norm(k): v for k, v in extra_cpes.items()})
    comps: list[Component] = []
    skipped: list[str] = []
    if platform.python_implementation() == "CPython":
        comps.append(Component("python", platform.python_version(), "python", "python", "runtime"))
    else:
        skipped.append(f"{platform.python_implementation()} interpreter (no CPE mapping)")
    wanted: dict[str, str] = {}
    try:
        reqs = metadata.requires("loyaltex") or []
    except metadata.PackageNotFoundError:
        reqs = []
    for req in reqs:
        if "extra ==" in req:
            continue
        name = _norm(re.split(r"[\s<>=!~;\[]", req, maxsplit=1)[0])
        try:
            wanted[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            continue
    if scope == "env":
        for dist in metadata.distributions():
            name = _norm(getattr(dist, "name", None) or "")
            if name:
                wanted.setdefault(name, dist.version)
    for line in requirements or []:
        line = line.split("#", 1)[0].strip()
        m = re.match(r"^([A-Za-z0-9][A-Za-z0-9._-]*)\s*(?:\[[^\]]*\])?\s*==\s*([^\s;]+)", line)
        if m:
            wanted[_norm(m.group(1))] = m.group(2)
        elif line and not line.startswith("-"):
            skipped.append(f"{line} (not pinned with ==)")
    for name, ver in sorted(wanted.items()):
        if name in mapping:
            vendor, product = mapping[name]
            comps.append(Component(name, ver, vendor, product))
        elif scope != "env" or requirements:
            skipped.append(f"{name} (no known NVD product identifier)")
    if include_tools:
        comps.extend(external_tools())
    return comps, skipped


# ---------------------------------------------------------------------------
# Fetching
# ---------------------------------------------------------------------------


def default_cache_dir() -> Path:
    env = os.environ.get("LOYALTEX_CACHE_DIR")
    if env:
        return Path(env)
    plat: str = sys.platform  # a plain str: keep every branch type-checked on every OS
    if plat == "win32":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / "loyaltex" / "cache"
    if plat == "darwin":
        return Path.home() / "Library" / "Caches" / "loyaltex"
    return Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "loyaltex"


Opener = Callable[..., Any]


def fetch_cves(
    vendor: str,
    product: str,
    *,
    api_key: str | None = None,
    cache_dir: Path | None = None,
    ttl: float = 12 * 3600,
    offline: bool = False,
    opener: Opener | None = None,
    sleep: Callable[[float], None] = time.sleep,
    now: Callable[[], float] = time.time,
    info: dict[str, bool] | None = None,
) -> list[dict[str, Any]]:
    """All CVE records whose configurations mention ``vendor:product``."""
    safe = re.sub(r"[^A-Za-z0-9_.-]", "_", f"{vendor}__{product}")
    cache_file = (cache_dir / f"{safe}.json") if cache_dir else None
    if cache_file is not None and cache_file.is_file():
        try:
            cached = json.loads(cache_file.read_text(encoding="utf-8"))
            if offline or now() - float(cached.get("fetched", 0)) < ttl:
                return list(cached.get("vulnerabilities", []))
        except (ValueError, OSError):
            pass  # unreadable or corrupt cache entry: fetch again below
    if offline:
        raise LookupError(f"no cached NVD data for {vendor}:{product} (run without --offline)")
    if info is not None:
        info["network"] = True
    open_url = opener or urllib.request.urlopen
    headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    if api_key:
        headers["apiKey"] = api_key
    delay = 0.7 if api_key else 6.0
    start = 0
    results: list[dict[str, Any]] = []
    while True:
        query = urllib.parse.urlencode(
            {
                "virtualMatchString": f"cpe:2.3:a:{vendor}:{product}",
                "resultsPerPage": 2000,
                "startIndex": start,
            }
        )
        req = urllib.request.Request(f"{NVD_CVE_API}?{query}", headers=headers)  # noqa: S310
        with open_url(req, timeout=60) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        vulns = data.get("vulnerabilities", []) or []
        results.extend(vulns)
        total = int(data.get("totalResults", 0))
        start += int(data.get("resultsPerPage", len(vulns)) or len(vulns))
        if not vulns or start >= total:
            break
        sleep(delay)
    if cache_file is not None:
        try:
            cache_file.parent.mkdir(parents=True, exist_ok=True)
            cache_file.write_text(
                json.dumps({"fetched": now(), "vulnerabilities": results}), encoding="utf-8"
            )
        except OSError:
            pass  # caching is optional; the fresh results are still returned
    return results


def audit(
    components: list[Component],
    *,
    api_key: str | None = None,
    use_cache: bool = True,
    cache_dir: Path | None = None,
    offline: bool = False,
    opener: Opener | None = None,
    sleep: Callable[[float], None] = time.sleep,
    progress: Callable[[str], None] | None = None,
    skipped: list[str] | None = None,
) -> AuditReport:
    """Query the NVD for every distinct product in *components* and match versions locally."""
    report = AuditReport(
        list(components),
        skipped=list(skipped or []),
        checked_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    )
    cdir = (cache_dir or default_cache_dir()) if use_cache else None
    by_cpe: dict[tuple[str, str], list[Component]] = {}
    for c in components:
        by_cpe.setdefault((c.vendor, c.product), []).append(c)
    used_network = False
    for (vendor, product), comps in by_cpe.items():
        if progress:
            progress(f"checking {vendor}:{product} ...")
        if used_network:  # respect NVD rate limits between live requests
            sleep(0.7 if api_key else 6.0)
        info: dict[str, bool] = {}
        try:
            vulns = fetch_cves(
                vendor,
                product,
                api_key=api_key,
                cache_dir=cdir,
                offline=offline,
                opener=opener,
                sleep=sleep,
                info=info,
            )
        except (urllib.error.URLError, TimeoutError, OSError, ValueError, LookupError) as exc:
            used_network = bool(info.get("network"))
            report.errors.append(f"{vendor}:{product}: {exc}")
            continue
        used_network = bool(info.get("network"))
        for item in vulns:
            cve = item.get("cve", item)
            if str(cve.get("vulnStatus", "")).lower() == "rejected":
                continue
            for comp in comps:
                if affects(cve, comp):
                    sev, score = _severity(cve)
                    cid = str(cve.get("id", "?"))
                    report.findings.append(
                        Finding(
                            comp,
                            cid,
                            sev,
                            score,
                            _summary(cve),
                            NVD_DETAIL + cid,
                            str(cve.get("published", ""))[:10],
                            "cisaExploitAdd" in cve,
                            _is_disputed(cve),
                            fixed_version(cve, comp),
                        )
                    )
    report.findings.sort(key=lambda f: (-(f.score or 0.0), f.cve))
    return report


def _is_disputed(cve: dict[str, Any]) -> bool:
    for tag in cve.get("cveTags", []) or []:
        if "disputed" in (tag.get("tags") or []):
            return True
    return any(
        str(d.get("value", "")).lstrip().startswith("** DISPUTED **")
        for d in cve.get("descriptions", []) or []
    )


def format_report(report: AuditReport) -> str:
    lines = [f"NVD vulnerability audit - source: https://nvd.nist.gov ({report.checked_at})", ""]
    per: dict[Component, list[Finding]] = {}
    for f in report.findings:
        per.setdefault(f.component, []).append(f)
    for c in report.components:
        found = per.get(c, [])
        real = [f for f in found if not f.disputed]
        n_disp = len(found) - len(real)
        status = (
            f"{len(real)} known vulnerabilit{'y' if len(real) == 1 else 'ies'}"
            if real
            else "no known vulnerabilities"
        ) + (f" (+{n_disp} disputed)" if n_disp else "")
        mark = "[!!]" if real else "[ok]"
        lines.append(f"{mark} {c.name} {c.version} ({c.cpe}) - {status}")
        eol = python_eol(c)
        if eol:
            lines.append(
                f"     ! Python {'.'.join(c.version.split('.')[:2])} reached end-of-life in {eol} "
                "and gets no more security fixes: upgrade Python."
            )
        for f in found:
            score = f"{f.score:.1f}" if isinstance(f.score, (int, float)) else "n/a"
            kev = "  ** known exploited (CISA KEV) **" if f.known_exploited else ""
            disp = "  (disputed by the vendor)" if f.disputed else ""
            fix = f"fixed in {f.fixed_in}" if f.fixed_in else "no fixed release yet"
            lines.append(
                f"     {f.cve:<16} {f.severity:<8} {score:>4}  {fix:<22} {f.url}{kev}{disp}"
            )
            if f.summary:
                lines.append(f"       {f.summary}")
    if report.skipped:
        lines += ["", "Not checked (no NVD product identifier known):"]
        lines += [f"  - {s}" for s in report.skipped]
    if report.errors:
        lines += ["", "Errors:"] + [f"  - {e}" for e in report.errors]
    lines += ["", f"Worst severity: {report.worst()} (disputed CVEs not counted)"]
    return "\n".join(lines)
