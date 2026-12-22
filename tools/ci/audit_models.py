"""Audit every model pin and gate findings against the explicitly reviewed baseline."""

import argparse
import hashlib
import json
import os
import re
import subprocess
from datetime import UTC, datetime
from pathlib import Path

from tools.ci.model_requirements import PIN, export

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
            raise ValueError("A model dependency was skipped or has no audit result.")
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
        raise ValueError("Audited dependencies do not exactly match every exported model pin.")
    if exit_code != (1 if findings else 0):
        raise ValueError("Scanner failed or its exit code disagrees with its complete report.")
    rows = [
        {
            "package": name, "version": version, "id": identifier,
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


def markdown(result: dict) -> str:
    lines = ["## Model dependency audit", ""]
    if result.get("error"):
        lines += ["**Audit failed; no baseline decision was made.**", "", result["error"]]
    else:
        lines += [
            f"Audited {result['dependencies']} exact pins. Existing baseline findings: "
            f"**{result['accepted']}**. New findings: **{result['new']}**.",
            "", "Every dependency is scanned. Only explicitly reviewed exact-version exceptions are accepted.",
            "", "| Package | Version | Advisory | Reported fixes | Gate |",
            "| --- | --- | --- | --- | --- |",
        ]
        for row in result["findings"]:
            fixes = ", ".join(row["fix_versions"]) or "No fix listed"
            lines.append(
                f"| {row['package']} | {row['version']} | {row['id']} | {fixes} | {row['status']} |"
            )
        if result["no_longer_reported"]:
            lines += ["", "Baseline entries no longer reported; review and remove obsolete entries:"]
            lines.extend("- " + " / ".join(key) for key in result["no_longer_reported"])
    return "\n".join(lines) + "\n"


def run(report_dir: Path, baseline_file: Path) -> int:
    report_dir.mkdir(parents=True, exist_ok=True)
    report_file = report_dir / "model-audit.json"
    # Never accept a report left by an earlier invocation after a scanner/network error.
    report_file.unlink(missing_ok=True)
    requirements_file = report_dir / "model-requirements.txt"
    result = {"scanned_at": datetime.now(UTC).isoformat(timespec="seconds")}
    code = 2
    try:
        requirements = export(ROOT)
        requirements_file.write_text(requirements)
        baseline_text = baseline_file.read_text()
        completed = subprocess.run([
            "uv", "tool", "run", "--with-requirements", str(ROOT / "tools/ci/requirements.txt"),
            "pip-audit", "--disable-pip", "--no-deps", "--strict",
            "--vulnerability-service", "pypi", "--progress-spinner", "off",
            "--format", "json", "--output", str(report_file), "-r", str(requirements_file),
        ], check=False)
        result.update(assess(
            json.loads(report_file.read_text()), json.loads(baseline_text),
            requirements, completed.returncode,
        ))
        result["requirements_sha256"] = hashlib.sha256(requirements.encode()).hexdigest()
        result["baseline_sha256"] = hashlib.sha256(baseline_text.encode()).hexdigest()
        code = 1 if result["new"] else 0
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        result["error"] = f"{type(error).__name__}: {error}"
    result["passed"] = code == 0
    result["exit_code"] = code
    summary = markdown(result)
    (report_dir / "model-audit-summary.md").write_text(summary)
    (report_dir / "model-audit-status.json").write_text(json.dumps(result, indent=2) + "\n")
    print(summary)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with Path(os.environ["GITHUB_STEP_SUMMARY"]).open("a") as stream:
            stream.write(summary)
    if code == 0 and result["accepted"]:
        print(f"::warning::{result['accepted']} existing model advisories remain in the reviewed baseline.")
    return code


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report-dir", required=True, type=Path)
    parser.add_argument("--baseline", type=Path, default=ROOT / ".github/model-audit-baseline.json")
    args = parser.parse_args()
    raise SystemExit(run(args.report_dir, args.baseline))
