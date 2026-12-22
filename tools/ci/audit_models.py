"""Audit every model pin and gate findings against the explicitly reviewed baseline."""

import argparse
import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

from tools.ci.dependency_audit import ROOT, assess, finish, scan
from tools.ci.model_requirements import export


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
        report, status = scan(requirements_file, report_file, hashes=False)
        result.update(assess(report, json.loads(baseline_text), requirements, status))
        result["requirements_sha256"] = hashlib.sha256(requirements.encode()).hexdigest()
        result["baseline_sha256"] = hashlib.sha256(baseline_text.encode()).hexdigest()
        code = 1 if result["new"] else 0
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        result["error"] = f"{type(error).__name__}: {error}"
    return finish(report_dir, "model", "Model dependency audit", result, code)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report-dir", required=True, type=Path)
    parser.add_argument("--baseline", type=Path, default=ROOT / ".github/model-audit-baseline.json")
    args = parser.parse_args()
    raise SystemExit(run(args.report_dir, args.baseline))
