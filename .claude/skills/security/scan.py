#!/usr/bin/env python3
"""Print the open security findings of the project.

    scan.py             one JSON line per vulnerable package, or [] when nothing is open
    scan.py <package>   the findings of one package in full

Sources: pip-audit on uv.lock, npm audit on frontend/package-lock.json and GitHub secret scanning.
Findings listed in scripts/security_accepted.txt are left out. Any scanner that fails stops the
run with an error, so an empty list always means that every source was checked.
"""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
ACCEPTED = ROOT / "scripts" / "security_accepted.txt"
# Pinned: a timer runs it with a developer's access.
PIP_AUDIT = "pip-audit@2.10.1"
SECRET_ALERTS = "repos/{owner}/{repo}/secret-scanning/alerts?state=open&per_page=100"


def run(command: list[str], cwd: Path = ROOT, ok: tuple[int, ...] = (0,)) -> str:
    result = subprocess.run(command, cwd=cwd, capture_output=True, text=True, timeout=600)
    if result.returncode not in ok:
        sys.exit(f"{' '.join(command)} failed: {result.stderr.strip() or result.stdout.strip()}")
    return result.stdout


def python_findings(audit: dict, shipped: set[str]) -> list[dict]:
    """Findings in `pip-audit -f json` output. `shipped`: names installed without dev tools."""
    skipped = [p["name"] for p in audit["dependencies"] if "skip_reason" in p]
    if skipped:
        sys.exit(f"pip-audit could not check: {', '.join(skipped)}")
    return [
        {
            "source": "python",
            "package": package["name"],
            "version": package["version"],
            "id": vuln["id"],
            "aliases": vuln.get("aliases", []),
            "fixed_in": vuln.get("fix_versions", []),
            "shipped": package["name"] in shipped,
            "about": vuln.get("description", "")[:600],
        }
        for package in audit["dependencies"]
        for vuln in package.get("vulns", [])
    ]


def npm_findings(audit: dict, shipped: set[str]) -> list[dict]:
    """Findings in `npm audit --json` output.

    A package is listed there also when only something it depends on is vulnerable: its `via`
    then holds names instead of advisories, and it needs no finding of its own.
    """
    return [
        {
            "source": "npm",
            "package": name,
            "version": advisory["range"],
            "id": advisory["url"].rstrip("/").rsplit("/", 1)[-1],
            "aliases": [],
            "fix_available": bool(package["fixAvailable"]),
            # npm gives an object instead of `true` when the fix is in another package.
            "major_upgrade": isinstance(package["fixAvailable"], dict)
            and package["fixAvailable"].get("isSemVerMajor", False),
            "severity": advisory["severity"],
            "shipped": name in shipped,
            "about": advisory["title"],
        }
        for name, package in audit["vulnerabilities"].items()
        for advisory in package["via"]
        if isinstance(advisory, dict)
    ]


def parse_accepted(text: str) -> set[tuple[str, str]]:
    """(id, package) pairs from lines of `<advisory id> <package> <reason>`."""
    accepted = set()
    for line in text.splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        parts = line.split(maxsplit=2)
        if len(parts) < 3:
            sys.exit(f"{ACCEPTED.name}: expected '<id> <package> <reason>', got: {line}")
        accepted.add((parts[0], parts[1]))
    return accepted


def not_accepted(findings: list[dict], accepted: set[tuple[str, str]]) -> list[dict]:
    """Findings that are not accepted, each one once."""
    unique = {
        (finding["source"], finding["package"], finding["version"], finding["id"]): finding
        for finding in findings
        if not any(
            (i, finding["package"]) in accepted for i in [finding["id"], *finding["aliases"]]
        )
    }
    return list(unique.values())


def by_package(findings: list[dict]) -> list[dict]:
    """One entry per package, shipped ones first.

    `no_fix`: ids that no newer version solves. `major_upgrade`: ids solved only by one.
    """
    packages: dict[tuple[str, str], dict] = {}
    for finding in findings:
        entry = packages.setdefault(
            (finding["source"], finding["package"]),
            {
                "source": finding["source"],
                "package": finding["package"],
                "shipped": finding.get("shipped", True),
                "ids": [],
                "no_fix": [],
                "major_upgrade": [],
            },
        )
        if finding["id"] not in entry["ids"]:
            entry["ids"].append(finding["id"])
            if not (finding.get("fixed_in") or finding.get("fix_available")):
                entry["no_fix"].append(finding["id"])
            if finding.get("major_upgrade"):
                entry["major_upgrade"].append(finding["id"])
    return sorted(packages.values(), key=lambda p: (not p["shipped"], p["source"], p["package"]))


def scan_python() -> list[dict]:
    export = ["uv", "export", "--frozen", "--no-hashes", "--no-emit-project"]
    runtime = run([*export, "--no-dev"]).splitlines()
    shipped = {line.split("==")[0].split("[")[0] for line in runtime if "==" in line}
    with tempfile.TemporaryDirectory() as folder:
        requirements = Path(folder) / "requirements.txt"
        requirements.write_text(run(export))
        output = run(
            ["uvx", PIP_AUDIT, "-r", str(requirements), "--no-deps", "--disable-pip"]
            + ["-f", "json"],
            ok=(0, 1),  # 1: something was found
        )
    return python_findings(json.loads(output), shipped)


def scan_npm() -> list[dict]:
    def audit(*options: str) -> dict:
        output = run(["npm", "audit", "--json", *options], cwd=ROOT / "frontend", ok=(0, 1))
        report = json.loads(output)
        if "vulnerabilities" not in report:
            sys.exit(f"npm audit failed: {output[:600]}")
        return report

    return npm_findings(audit(), set(audit("--omit=dev")["vulnerabilities"]))


def scan_secrets() -> list[dict]:
    """Open alerts, without the secret itself, which GitHub includes in its answer."""
    alerts = json.loads(run(["gh", "api", SECRET_ALERTS]))
    return [
        {
            "source": "secret",
            "package": "-",
            "version": "-",
            "id": f"secret-{alert['number']}",
            "aliases": [],
            "about": alert["secret_type_display_name"],
            "url": alert["html_url"],
        }
        for alert in alerts
    ]


def main(package: str | None = None) -> None:
    findings = scan_python() + scan_npm() + scan_secrets()
    findings = not_accepted(findings, parse_accepted(ACCEPTED.read_text()))
    if package:
        print(json.dumps([f for f in findings if f["package"] == package], indent=1))
    else:
        lines = ",\n".join(json.dumps(entry) for entry in by_package(findings))
        print(f"[\n{lines}\n]" if lines else "[]")


if __name__ == "__main__":
    main(*sys.argv[1:2])
