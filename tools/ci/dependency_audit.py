"""Fail-closed pip-audit report validation and evidence shared by both Python jobs."""

import json
import os
import re
import subprocess
from pathlib import Path

from tools.ci.model_requirements import PIN

ROOT = Path(__file__).resolve().parents[2]
ADVISORY = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]*\Z")


def package_name(value: str) -> str:
    return re.sub(r"[-_.]+", "-", value).lower()


def assess(report: dict, baseline: dict, requirements: str, exit_code: int) -> dict:
    """Fail closed on incomplete scans; exceptions apply to exact package/version/ID tuples."""
    expected = {}
    for line in requirements.splitlines():
        match = PIN.fullmatch(line)
        if not match or package_name(match[1]) in expected:
            raise ValueError("Invalid or duplicate audit requirement.")
        expected[package_name(match[1])] = match[2]
    if not expected or baseline.get("schema_version") != 1:
        raise ValueError("Empty requirements or unsupported baseline schema.")
    approved = set()
    for entry in baseline["findings"]:
        key = (package_name(entry["package"]), entry["version"], entry["id"])
        if key in approved or not ADVISORY.fullmatch(key[2]):
            raise ValueError("Duplicate or invalid baseline entry.")
        approved.add(key)
    observed = {}
    findings = {}
    if not isinstance(report.get("dependencies"), list):
        raise ValueError("Audit report has no dependency list.")
    for dependency in report["dependencies"]:
        if "skip_reason" in dependency or not isinstance(dependency.get("vulns"), list):
            raise ValueError("A dependency was skipped or has no audit result.")
        name, version = package_name(dependency["name"]), dependency["version"]
        if name in observed:
            raise ValueError("Duplicate dependency in audit report.")
        observed[name] = version
        for vulnerability in dependency["vulns"]:
            identifier = vulnerability["id"]
            fixes = vulnerability["fix_versions"]
            if not isinstance(identifier, str) or not ADVISORY.fullmatch(identifier):
                raise ValueError("Invalid advisory identifier.")
            if not isinstance(fixes, list) or any(
                not isinstance(fix, str) or not PIN.fullmatch(f"package=={fix}") for fix in fixes
            ):
                raise ValueError("Invalid advisory fix versions.")
            key = (name, version, identifier)
            findings.setdefault(key, set()).update(fixes)
    if observed != expected:
        raise ValueError("Audited dependencies do not exactly match every exported pin.")
    if exit_code != (1 if findings else 0):
        raise ValueError("Scanner failed or its exit code disagrees with its complete report.")
    rows = [
        {
            "package": name,
            "version": version,
            "id": identifier,
            "fix_versions": sorted(fixes),
            "status": "baseline" if (name, version, identifier) in approved else "NEW",
        }
        for (name, version, identifier), fixes in sorted(findings.items())
    ]
    return {
        "dependencies": len(observed),
        "accepted": sum(row["status"] == "baseline" for row in rows),
        "new": sum(row["status"] == "NEW" for row in rows),
        "findings": rows,
        "no_longer_reported": [list(key) for key in sorted(approved - findings.keys())],
    }


def markdown(result: dict, title: str) -> str:
    lines = [f"## {title}", ""]
    if result.get("error"):
        lines += ["**Audit failed. No exceptions granted.**", "", result["error"]]
    if "findings" in result:
        lines += [
            f"Audited {result['dependencies']} exact pins. Existing baseline findings: "
            f"**{result['accepted']}**. New findings: **{result['new']}**.",
            "",
            "Every dependency is scanned. Only explicitly reviewed exact-version exceptions are accepted.",
            "",
            "| Package | Version | Advisory | Reported fixes | Gate |",
            "| --- | --- | --- | --- | --- |",
        ]
        for row in result["findings"]:
            fixes = ", ".join(row["fix_versions"]) or "No fix listed"
            lines.append(f"| {row['package']} | {row['version']} | {row['id']} | {fixes} | {row['status']} |")
        if result["no_longer_reported"]:
            lines += ["", "Baseline entries no longer reported; review and remove obsolete entries:"]
            lines.extend("- " + " / ".join(key) for key in result["no_longer_reported"])
    if result.get("policy"):
        lines += ["", result["policy"]]
    return "\n".join(lines) + "\n"


def scan(requirements_file: Path, report_file: Path, *, hashes: bool) -> tuple[dict, int]:
    completed = subprocess.run(
        [
            "uv",
            "tool",
            "run",
            "--with-requirements",
            str(ROOT / "tools/ci/requirements.txt"),
            "pip-audit",
            "--disable-pip",
            "--require-hashes" if hashes else "--no-deps",
            "--strict",
            "--vulnerability-service",
            "pypi",
            "--progress-spinner",
            "off",
            "--format",
            "json",
            "--output",
            str(report_file),
            "-r",
            str(requirements_file),
        ],
        check=False,
    )
    return json.loads(report_file.read_text()), completed.returncode


def finish(report_dir: Path, prefix: str, title: str, result: dict, code: int) -> int:
    result["passed"] = code == 0
    result["exit_code"] = code
    summary = markdown(result, title)
    (report_dir / f"{prefix}-audit-summary.md").write_text(summary)
    (report_dir / f"{prefix}-audit-status.json").write_text(json.dumps(result, indent=2) + "\n")
    print(summary)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with Path(os.environ["GITHUB_STEP_SUMMARY"]).open("a") as stream:
            stream.write(summary)
    if code == 0 and result["accepted"]:
        print(f"::warning::{result['accepted']} reviewed exceptions in {title}.")
    return code
