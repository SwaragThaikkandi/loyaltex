import io
import json
import os
import urllib.error

import pytest

from loyaltex.security import nvd
from loyaltex.security.nvd import Component, affects, version_key


def cve(cid, matches, metrics=None, **extra):
    return {
        "cve": {
            "id": cid,
            "published": "2024-05-01T00:00:00.000",
            "descriptions": [
                {"lang": "es", "value": "x"},
                {"lang": "en", "value": "Bad thing.\\r\\nMore " + "x" * 400},
            ],
            "configurations": [{"nodes": [{"cpeMatch": matches}]}],
            "metrics": metrics or {},
            **extra,
        }
    }


PY = Component("python", "3.12.3", "python", "python", "runtime")


def m(criteria="cpe:2.3:a:python:python:*:*:*:*:*:*:*:*", vulnerable=True, **rng):
    return {"criteria": criteria, "vulnerable": vulnerable, **rng}


def test_version_key_ordering():
    order = ["3.9", "3.10.0a1", "3.10.0b2", "3.10.0rc1", "3.10.0", "3.10.0.post1", "3.10.1"]
    keys = [version_key(v) for v in order]
    assert keys == sorted(keys)
    assert version_key("1.0") == version_key("1.0.0")
    assert version_key("2.0.dev1") < version_key("2.0a1")
    assert version_key("garbage") == ((0,), 3, 0, 0)


@pytest.mark.parametrize(
    ("match", "hit"),
    [
        (m(versionEndExcluding="3.12.4"), True),
        (m(versionEndExcluding="3.12.3"), False),
        (m(versionEndIncluding="3.12.3"), True),
        (m(versionEndIncluding="3.12.2"), False),
        (m(versionStartIncluding="3.12.0", versionEndExcluding="3.12.5"), True),
        (m(versionStartIncluding="3.13.0"), False),
        (m(versionStartExcluding="3.12.3"), False),
        (m(versionStartExcluding="3.12.2"), True),
        (m("cpe:2.3:a:python:python:3.12.3:*:*:*:*:*:*:*"), True),
        (m("cpe:2.3:a:python:python:3.12.2:*:*:*:*:*:*:*"), False),
        (m("cpe:2.3:a:python:python:3.12.3:rc1:*:*:*:*:*:*"), False),
        (m("cpe:2.3:a:python:python:-:*:*:*:*:*:*:*"), False),
        (m(), True),
        (m(vulnerable=False), False),
        (m("cpe:2.3:a:other:python:*"), False),
        (m("cpe:2.3:a"), False),
    ],
)
def test_affects(match, hit):
    assert affects(cve("CVE-X", [match])["cve"], PY) is hit


def test_disputed_cves_and_end_of_life_python(tmp_path):
    tagged = cve("CVE-D1", [m()], METRICS)
    tagged["cve"]["cveTags"] = [{"sourceIdentifier": "x", "tags": ["disputed"]}]
    text_marked = cve("CVE-D2", [m()], METRICS)
    text_marked["cve"]["descriptions"] = [{"lang": "en", "value": "** DISPUTED ** not a bug."}]
    real = cve(
        "CVE-R1",
        [m()],
        {"cvssMetricV31": [{"cvssData": {"baseScore": 5.0, "baseSeverity": "MEDIUM"}}]},
    )
    eol_py = Component("python", "3.10.22", "python", "python", "runtime")

    def opener(req, timeout):
        body = {
            "totalResults": 3,
            "resultsPerPage": 2000,
            "vulnerabilities": [tagged, text_marked, real],
        }
        return FakeResp(json.dumps(body).encode())

    rep = nvd.audit([eol_py], cache_dir=tmp_path, opener=opener, sleep=lambda s: None)
    flags = {f.cve: f.disputed for f in rep.findings}
    assert flags == {"CVE-D1": True, "CVE-D2": True, "CVE-R1": False}
    assert rep.worst() == "MEDIUM" and rep.worst(include_disputed=True) == "CRITICAL"
    d = rep.to_dict()
    assert d["worst_severity"] == "MEDIUM" and d["components"][0]["end_of_life"] == "2026-10"
    text = nvd.format_report(rep)
    assert "1 known vulnerability (+2 disputed)" in text
    assert "(disputed by the vendor)" in text and "reached end-of-life in 2026-10" in text
    assert nvd.python_eol(PY) is None
    assert nvd.python_eol(Component("pip", "3.10", "pypa", "pip")) is None


def test_fixed_version_from_nvd_ranges():
    c = cve(
        "C",
        [
            m(versionStartIncluding="3.11.0", versionEndExcluding="3.11.20"),
            m(versionStartIncluding="3.12.0", versionEndExcluding="3.12.17"),
        ],
    )["cve"]
    assert nvd.fixed_version(c, PY) == "3.12.17"  # PY is 3.12.3: the 3.12 branch fix
    assert nvd.fixed_version(cve("C", [m(versionEndIncluding="3.12.9")])["cve"], PY) is None
    assert nvd.fixed_version(cve("C", [m()])["cve"], PY) is None  # all versions, no fix
    assert nvd.fixed_version(cve("C", [m(versionEndExcluding="3.0")])["cve"], PY) is None
    both = cve("C", [m(versionEndExcluding="3.12.5"), m(versionEndExcluding="3.12.8")])["cve"]
    assert nvd.fixed_version(both, PY) == "3.12.8"
    mixed = cve("C", [m(versionEndExcluding="3.12.5"), m()])["cve"]
    assert nvd.fixed_version(mixed, PY) is None


def test_affects_prerelease_pin():
    rc = Component("python", "3.12.0rc1", "python", "python")
    assert affects(cve("C", [m("cpe:2.3:a:python:python:3.12.0:rc1:*")])["cve"], rc)


METRICS = {
    "cvssMetricV31": [
        {"type": "Secondary", "cvssData": {"baseScore": 5.0, "baseSeverity": "MEDIUM"}},
        {"type": "Primary", "cvssData": {"baseScore": 9.8, "baseSeverity": "CRITICAL"}},
    ],
}


class FakeResp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def make_opener(pages, record):
    def opener(req, timeout):
        record.append(req)
        return FakeResp(json.dumps(pages[len(record) - 1]).encode())

    return opener


def test_fetch_paginates_caches_and_offline(tmp_path):
    pages = [
        {
            "totalResults": 3,
            "resultsPerPage": 2,
            "vulnerabilities": [cve("A", [m()]), cve("B", [m()])],
        },
        {"totalResults": 3, "resultsPerPage": 2, "vulnerabilities": [cve("C", [m()])]},
    ]
    record: list = []
    sleeps: list = []
    clock = [1000.0]
    out = nvd.fetch_cves(
        "python",
        "python",
        api_key="KEY",
        cache_dir=tmp_path,
        opener=make_opener(pages, record),
        sleep=sleeps.append,
        now=lambda: clock[0],
    )
    assert [v["cve"]["id"] for v in out] == ["A", "B", "C"]
    assert len(record) == 2 and sleeps == [0.7]
    url = record[0].full_url
    assert (
        url.startswith(nvd.NVD_CVE_API)
        and "virtualMatchString=cpe%3A2.3%3Aa%3Apython%3Apython" in url
    )
    assert record[0].get_header("Apikey") == "KEY" and "loyaltex-audit" in record[0].get_header(
        "User-agent"
    )
    # served from cache, no network
    again = nvd.fetch_cves(
        "python", "python", cache_dir=tmp_path, opener=None, now=lambda: clock[0]
    )
    assert len(again) == 3
    clock[0] += 10 * 24 * 3600
    stale_offline = nvd.fetch_cves(
        "python", "python", cache_dir=tmp_path, offline=True, now=lambda: clock[0]
    )
    assert len(stale_offline) == 3
    with pytest.raises(LookupError):
        nvd.fetch_cves("nope", "nope", cache_dir=tmp_path, offline=True)
    (tmp_path / "bad__bad.json").write_text("{not json", encoding="utf-8")
    rec2: list = []
    nvd.fetch_cves(
        "bad",
        "bad",
        cache_dir=tmp_path,
        opener=make_opener([{"totalResults": 0, "vulnerabilities": []}], rec2),
        info={},
    )
    assert len(rec2) == 1


def test_fetch_cache_write_failure(tmp_path):
    blocker = tmp_path / "file"
    blocker.write_text("x")
    rec: list = []
    out = nvd.fetch_cves(
        "a",
        "b",
        cache_dir=blocker / "sub",
        opener=make_opener([{"totalResults": 0, "vulnerabilities": []}], rec),
    )
    assert out == []


def test_audit_end_to_end(tmp_path):
    vulns = [
        cve("CVE-2024-1", [m(versionEndExcluding="3.12.4")], METRICS, cisaExploitAdd="2024-06-01"),
        cve(
            "CVE-2024-2",
            [m(versionEndExcluding="3.11")],
            {"cvssMetricV2": [{"baseSeverity": "LOW", "cvssData": {"baseScore": 2.0}}]},
        ),
        cve("CVE-2024-3", [m()], vulnStatus="Rejected"),
        cve(
            "CVE-2024-4",
            [m()],
            {"cvssMetricV40": [{"cvssData": {"baseScore": 4.0, "baseSeverity": "MEDIUM"}}]},
        ),
        {
            "cve": {
                "id": "CVE-2024-5",
                "configurations": [{"nodes": [{"cpeMatch": [m()]}]}],
                "descriptions": [],
            }
        },
    ]
    tool = Component("poppler", "1.0", "freedesktop", "poppler", "external-tool")
    calls: list = []

    def opener(req, timeout):
        calls.append(req.full_url)
        if "poppler" in req.full_url:
            raise urllib.error.URLError("offline")
        return FakeResp(
            json.dumps(
                {"totalResults": len(vulns), "resultsPerPage": 2000, "vulnerabilities": vulns}
            ).encode()
        )

    sleeps: list = []
    progress: list = []
    rep = nvd.audit(
        [PY, tool],
        cache_dir=tmp_path,
        opener=opener,
        sleep=sleeps.append,
        progress=progress.append,
        skipped=["thing"],
    )
    ids = [f.cve for f in rep.findings]
    assert ids == ["CVE-2024-1", "CVE-2024-4", "CVE-2024-5"]
    assert rep.findings[0].severity == "CRITICAL" and rep.findings[0].known_exploited
    assert (
        rep.findings[0].summary.startswith("Bad thing. More")
        and len(rep.findings[0].summary) == 300
    )
    assert rep.findings[2].severity == "UNKNOWN" and rep.findings[2].summary == ""
    assert rep.worst() == "CRITICAL" and rep.errors and "poppler" in rep.errors[0]
    assert sleeps == [6.0] and len(progress) == 2
    d = rep.to_dict()
    assert d["findings"][0]["component"] == "python" and d["components"][0]["cpe"].startswith(
        "cpe:2.3"
    )
    text = nvd.format_report(rep)
    assert "[!!] python 3.12.3" in text and "known exploited" in text and "Errors:" in text
    assert "Not checked" in text and "Worst severity: CRITICAL" in text
    # second run comes from cache: no sleeps between products for python
    sleeps.clear()
    nvd.audit([PY], cache_dir=tmp_path, opener=opener, sleep=sleeps.append)
    assert sleeps == []
    empty = nvd.format_report(nvd.AuditReport([PY]))
    assert "[ok] python" in empty and "Worst severity: NONE" in empty


def test_audit_without_cache_uses_network(monkeypatch):
    rec: list = []
    rep = nvd.audit(
        [PY],
        use_cache=False,
        opener=make_opener([{"totalResults": 0, "vulnerabilities": []}], rec),
        sleep=lambda s: None,
    )
    assert rep.findings == [] and len(rec) == 1


def test_discover_components(monkeypatch, tmp_path):
    comps, skipped = nvd.discover_components("self", include_tools=False)
    assert comps[0].name == "python" and comps[0].kind == "runtime"
    comps, skipped = nvd.discover_components(
        "env",
        requirements=[
            "pip==23.0 # pinned",
            "requests[socks]==2.0",
            "unpinned>=1",
            "-r other.txt",
            "",
            "zzzunknown==1.0",
        ],
        include_tools=False,
        extra_cpes={"ZzzUnknown": ("zzz", "unknown")},
    )
    names = {c.name: c for c in comps}
    assert names["pip"].version == "23.0" and names["requests"].vendor == "python"
    assert names["zzzunknown"].product == "unknown"
    assert any("not pinned" in s for s in skipped)
    monkeypatch.setattr(nvd.platform, "python_implementation", lambda: "PyPy")
    comps, skipped = nvd.discover_components("self", include_tools=False)
    assert not any(c.name == "python" for c in comps) and "PyPy" in skipped[0]

    def missing(name):
        raise nvd.metadata.PackageNotFoundError(name)

    monkeypatch.setattr(nvd.metadata, "requires", missing)
    assert nvd.discover_components("self", include_tools=False)


def test_discover_dependency_branches(monkeypatch):
    monkeypatch.setattr(
        nvd.metadata, "requires", lambda n: ["lxml>=4", 'pytest; extra == "test"', "notinstalled"]
    )
    real_version = nvd.metadata.version

    def version(name):
        if name == "lxml":
            return "5.0"
        if name == "notinstalled":
            raise nvd.metadata.PackageNotFoundError(name)
        return real_version(name)

    monkeypatch.setattr(nvd.metadata, "version", version)
    comps, _skipped = nvd.discover_components("self", include_tools=False)
    assert any(c.name == "lxml" and c.version == "5.0" for c in comps)


def test_external_tools(monkeypatch):
    monkeypatch.setattr(nvd.shutil, "which", lambda n: None)
    assert nvd.external_tools() == []

    class P:
        def __init__(self, out):
            self.stdout, self.stderr = "", out

    outputs = {
        "pdftoppm": "pdftoppm version 24.02.0\nCopyright The Poppler Developers\nGlyph & Cog",
        "gs": "10.02.1",
    }
    monkeypatch.setattr(nvd.shutil, "which", lambda n: n if n in ("pdftoppm", "gs") else None)
    monkeypatch.setattr(nvd.subprocess, "run", lambda cmd, **kw: P(outputs[cmd[0]]))
    tools = nvd.external_tools()
    assert [(t.vendor, t.version) for t in tools] == [
        ("freedesktop", "24.02.0"),
        ("artifex", "10.02.1"),
    ]
    outputs["pdftoppm"] = "pdftoppm version 4.04 [www.xpdfreader.com]\nCopyright Glyph & Cog"
    assert nvd.external_tools()[0].vendor == "xpdfreader"

    def boom(cmd, **kw):
        raise OSError("nope")

    monkeypatch.setattr(nvd.subprocess, "run", boom)
    assert nvd.external_tools() == []
    assert nvd._tool_version(["x"]) == ""


def test_default_cache_dir(monkeypatch, tmp_path):
    monkeypatch.setenv("LOYALTEX_CACHE_DIR", str(tmp_path))
    assert nvd.default_cache_dir() == tmp_path
    monkeypatch.delenv("LOYALTEX_CACHE_DIR")
    for plat in ("win32", "darwin", "linux"):
        monkeypatch.setattr(nvd.sys, "platform", plat)
        assert nvd.default_cache_dir().name in ("cache", "loyaltex")


@pytest.mark.network
@pytest.mark.skipif(not os.environ.get("LOYALTEX_NETWORK_TESTS"), reason="live NVD test")
def test_live_nvd(tmp_path):  # pragma: no cover - run in the scheduled NVD workflow
    old = Component("python", "3.6.0", "python", "python", "runtime")
    rep = nvd.audit([old], cache_dir=tmp_path, api_key=os.environ.get("NVD_API_KEY"))
    assert not rep.errors and rep.findings
