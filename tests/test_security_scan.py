from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

import pytest

path = Path(__file__).parents[1] / ".claude" / "skills" / "security" / "scan.py"
spec = spec_from_file_location("security_scan", path)
scan = module_from_spec(spec)
spec.loader.exec_module(scan)


def test_python_findings_mark_dev_only_packages():
    vuln = {"id": "PYSEC-1", "aliases": ["CVE-1"], "fix_versions": ["2.0"]}
    audit = {
        "dependencies": [
            {"name": "web", "version": "1.0", "vulns": [vuln]},
            {"name": "linter", "version": "1.0", "vulns": [vuln]},
            {"name": "safe", "version": "1.0", "vulns": []},
        ]
    }

    findings = scan.python_findings(audit, shipped={"web"})

    assert [(f["package"], f["shipped"]) for f in findings] == [("web", True), ("linter", False)]


def test_a_package_that_pip_audit_skips_is_an_error():
    audit = {"dependencies": [{"name": "private", "skip_reason": "not on PyPI"}]}

    with pytest.raises(SystemExit, match="private"):
        scan.python_findings(audit, shipped=set())


def test_npm_findings_skip_packages_that_only_depend_on_a_vulnerable_one():
    advisory = {
        "url": "https://github.com/advisories/GHSA-aaaa-bbbb-cccc",
        "title": "Request forgery",
        "range": "<1.2.0",
        "severity": "high",
    }
    audit = {
        "vulnerabilities": {
            "http": {"via": [advisory], "fixAvailable": True},
            "client": {"via": ["http"], "fixAvailable": True},
        }
    }

    findings = scan.npm_findings(audit, shipped={"http"})

    assert [(f["package"], f["id"]) for f in findings] == [("http", "GHSA-aaaa-bbbb-cccc")]
    assert not findings[0]["major_upgrade"]


def test_npm_findings_tell_when_the_fix_is_a_major_upgrade():
    advisory = {"url": "https://x/GHSA-1", "title": "t", "range": "<2", "severity": "high"}
    fix = {"name": "cli", "version": "6.0.0", "isSemVerMajor": True}
    audit = {"vulnerabilities": {"glob": {"via": [advisory], "fixAvailable": fix}}}

    packages = scan.by_package(scan.npm_findings(audit, shipped=set()))

    assert [(p["no_fix"], p["major_upgrade"]) for p in packages] == [([], ["GHSA-1"])]


def test_accepted_findings_are_left_out_by_id_or_alias():
    def finding(package, identifier, *aliases):
        return {
            "source": "python",
            "package": package,
            "version": "1.0",
            "id": identifier,
            "aliases": list(aliases),
        }

    findings = [
        finding("a", "PYSEC-1", "CVE-1"),
        finding("b", "PYSEC-2"),
        finding("b", "PYSEC-2"),
        finding("c", "PYSEC-2"),
    ]
    accepted = scan.parse_accepted("# comment\n\nCVE-1 a not used\nPYSEC-2 c not used\n")

    assert [f["package"] for f in scan.not_accepted(findings, accepted)] == ["b"]


def test_accepting_without_a_reason_is_an_error():
    with pytest.raises(SystemExit):
        scan.parse_accepted("CVE-1 a\n")


def test_packages_are_listed_once_with_shipped_ones_first():
    base = {"source": "python", "version": "1.0", "aliases": []}
    findings = [
        {**base, "package": "linter", "id": "A", "shipped": False, "fixed_in": ["2.0"]},
        {**base, "package": "web", "id": "B", "shipped": True, "fixed_in": []},
        {**base, "package": "web", "id": "C", "shipped": True, "fixed_in": ["2.0"]},
    ]

    packages = scan.by_package(findings)

    assert [(p["package"], p["ids"], p["no_fix"]) for p in packages] == [
        ("web", ["B", "C"], ["B"]),
        ("linter", ["A"], []),
    ]
