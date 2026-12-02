import json

from loyaltex.security import remediate as rm


def report(findings, components):
    return {"findings": findings, "components": components}


def finding(cve, comp, ver, sev="HIGH", score=7.5, fixed=None, disputed=False, kev=False):
    return {
        "cve": cve,
        "component": comp,
        "version": ver,
        "severity": sev,
        "score": score,
        "fixed_in": fixed,
        "disputed": disputed,
        "known_exploited": kev,
        "url": f"https://nvd.nist.gov/vuln/detail/{cve}",
    }


COMPONENTS = [
    {"name": "python", "version": "3.12.16", "kind": "runtime", "end_of_life": None},
    {"name": "urllib3", "version": "2.0.0", "kind": "python-package"},
    {"name": "poppler (pdftoppm)", "version": "24.0", "kind": "external-tool"},
]
REPORTS = [
    report(
        [
            finding("CVE-2026-1", "urllib3", "2.0.0", fixed="2.5.0", kev=True),
            finding("CVE-2026-2", "urllib3", "2.0.0", sev="MEDIUM", score=5.0, fixed="2.6.1"),
            finding("CVE-2026-3", "python", "3.12.16", fixed="3.12.17"),
            finding("CVE-2026-4", "python", "3.12.16", sev="LOW", score=2.0),
            finding("CVE-2026-5", "poppler (pdftoppm)", "24.0", fixed="25.1"),
            finding("CVE-2018-20225", "pip", "26.3", disputed=True),
        ],
        COMPONENTS,
    ),
    report(
        [  # second environment: duplicates are merged, EOL recorded
            finding("CVE-2026-1", "urllib3", "2.0.0", fixed="2.5.0"),
            finding("CVE-2026-6", "python", "3.11.18", sev="CRITICAL", score=9.1, fixed="3.11.20"),
            finding("CVE-2026-7", "python", "3.11.18", fixed="3.11.19"),
            # NVD says "affected before 3.13.14": no 3.11 release carries this fix
            finding("CVE-2026-8", "python", "3.11.18", sev="MEDIUM", score=6.3, fixed="3.13.14"),
        ],
        [{"name": "python", "version": "3.11.18", "kind": "runtime", "end_of_life": "2027-10"}],
    ),
]


def test_build_plan_classifies_findings():
    plan = rm.build_plan(REPORTS)
    assert len(plan.items) == 8 and [d.cve for d in plan.disputed] == ["CVE-2018-20225"]
    assert plan.pins == {"urllib3": ("2.6.1", ["CVE-2026-1", "CVE-2026-2"])}
    assert plan.python_minimums == {
        "3.11": ("3.11.20", ["CVE-2026-6", "CVE-2026-7"]),
        "3.12": ("3.12.17", ["CVE-2026-3"]),
    }
    assert [t.cve for t in plan.tool_upgrades] == ["CVE-2026-5"]
    assert [u.cve for u in plan.unfixed] == ["CVE-2026-4"]
    # a newer-branch fix must not become the 3.11 "minimum patch" (the PR #2 bug)
    assert [(i.cve, i.fixed_in) for i in plan.python_newer_only] == [("CVE-2026-8", "3.13.14")]
    assert all(not v[0].startswith("3.13") for k, v in plan.python_minimums.items() if k == "3.11")
    assert plan.worst() == "CRITICAL" and plan.end_of_life == {"python 3.11.18": "2027-10"}
    assert rm.build_plan([]).worst() == "NONE"


def test_constraints_are_raised_never_lowered():
    old = rm.read_constraints(
        "# header\nurllib3>=2.7.0  # CVE-2025-9\nrequests>=2.32.4\nnot a pin\n"
    )
    assert old == {"urllib3": ("2.7.0", ["CVE-2025-9"]), "requests": ("2.32.4", [])}
    merged = rm.merge_constraints(
        old, {"urllib3": ("2.6.1", ["CVE-2026-1"]), "Jinja2": ("3.1.6", ["CVE-2025-1"])}
    )
    assert merged["urllib3"] == ("2.7.0", ["CVE-2025-9", "CVE-2026-1"])  # not lowered
    assert merged["jinja2"] == ("3.1.6", ["CVE-2025-1"]) and merged["requests"][0] == "2.32.4"
    text = rm.render_constraints(merged)
    assert text.startswith(rm.CONSTRAINTS_HEADER)
    assert (
        "jinja2>=3.1.6  # CVE-2025-1\nrequests>=2.32.4\nurllib3>=2.7.0  # CVE-2025-9, CVE-2026-1\n"
        in text
    )
    assert rm.read_constraints(text) == merged  # round-trips


def test_rendered_advisories_and_pr_body():
    plan = rm.build_plan(REPORTS)
    adv = rm.render_advisories(plan)
    assert "**8 known vulnerabilities** (worst: **CRITICAL**)" in adv
    assert "## Fixed only in a newer Python" in adv and "| 3.11.18 | [CVE-2026-8]" in adv
    assert "no 3.11 fix yet; fixed in Python 3.13.14" in adv
    assert "pinned `urllib3>=2.6.1`" in adv and "use Python 3.11.20 or newer" in adv
    assert "upgrade poppler (pdftoppm) to 25.1+" in adv and "wait for upstream" in adv
    assert "| 3.11 | 3.11.20 | CVE-2026-6, CVE-2026-7 |" in adv
    assert "python 3.11.18 (end of life 2027-10)" in adv and "CVE-2018-20225" in adv
    assert "(known exploited)" in adv and "| 3.12 | 3.12.17 |" in adv
    assert adv == rm.render_advisories(rm.build_plan(REPORTS))  # deterministic
    body = rm.render_pr_body(plan, constraints_changed=True, run_url="https://run")
    assert (
        "[NVD audit](https://run)" in body and "`urllib3>=2.6.1` (CVE-2026-1, CVE-2026-2)" in body
    )
    assert "Python 3.12: use 3.12.17 or newer" in body and "upgrading poppler" in body
    assert "1 finding(s) fixed only in a newer Python** (no backport to 3.11 yet)" in body
    assert "Python 3.11: use 3.13" not in body
    assert "1 finding(s) with no fixed release yet" in body and "1 disputed CVE(s)" in body
    quiet = rm.render_pr_body(rm.build_plan([report([], [])]), constraints_changed=False)
    assert "Pins fixed releases" not in quiet and "the NVD audit" in quiet
    assert "**No known vulnerabilities.**" in rm.render_advisories(rm.build_plan([]))


def test_command_line_writes_files(tmp_path, capsys):
    reports = tmp_path / "reports"
    reports.mkdir()
    for i, rep in enumerate(REPORTS):
        (reports / f"r{i}.json").write_text(json.dumps(rep), encoding="utf-8")
    cons = tmp_path / "constraints" / "security.txt"
    adv, body = tmp_path / "ADV.md", tmp_path / "body.md"
    args = [
        "--reports",
        str(reports),
        "--constraints",
        str(cons),
        "--advisories",
        str(adv),
        "--pr-body",
        str(body),
        "--run-url",
        "https://run",
    ]
    assert rm.main(args) == 0
    assert "urllib3>=2.6.1" in cons.read_text() and "Pins fixed releases" in body.read_text()
    assert adv.read_text().startswith("# Security advisories")
    assert "8 finding(s): 1 pinned package(s), 2 Python branch(es) with a fix, 1 unfixed" in (
        capsys.readouterr().out
    )
    first = cons.read_text()
    assert rm.main(args) == 0 and cons.read_text() == first  # idempotent
    assert "Pins fixed releases" not in body.read_text()  # unchanged constraints on 2nd run
    empty = tmp_path / "none"
    empty.mkdir()
    assert rm.main(["--reports", str(empty)]) == 2
