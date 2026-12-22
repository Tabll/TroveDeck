"""Security regressions for the model audit's explicitly approved exceptions."""

import copy
import json
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from tools.ci.audit_models import run
from tools.ci.dependency_audit import assess


class ModelAuditTests(unittest.TestCase):
    def setUp(self):
        self.requirements = "torch==2.8.0\ntransformers==4.57.6\n"
        self.baseline = {
            "schema_version": 1,
            "findings": [{"package": "torch", "version": "2.8.0", "id": "PYSEC-2025-206"}],
        }
        self.report = {"dependencies": [
            {"name": "torch", "version": "2.8.0", "vulns": [
                {"id": "PYSEC-2025-206", "fix_versions": ["2.9.0"]},
            ]},
            {"name": "transformers", "version": "4.57.6", "vulns": []},
        ]}

    def test_reviewed_findings_are_retained_and_duplicate_records_are_merged(self):
        self.report["dependencies"][0]["vulns"].append(
            {"id": "PYSEC-2025-206", "fix_versions": ["2.9.1"]},
        )
        result = assess(self.report, self.baseline, self.requirements, 1)
        self.assertEqual((result["accepted"], result["new"]), (1, 0))
        self.assertEqual(result["findings"][0]["fix_versions"], ["2.9.0", "2.9.1"])

    def test_new_advisory_cannot_borrow_an_approved_alias(self):
        self.report["dependencies"][0]["vulns"].append(
            {"id": "PYSEC-2099-999", "aliases": ["PYSEC-2025-206"], "fix_versions": []},
        )
        result = assess(self.report, self.baseline, self.requirements, 1)
        self.assertEqual((result["accepted"], result["new"]), (1, 1))

    def test_exception_does_not_extend_to_another_version_or_package(self):
        for name, version in [("torch", "2.9.0"), ("other-package", "2.8.0")]:
            with self.subTest(name=name, version=version):
                report = copy.deepcopy(self.report)
                report["dependencies"][0].update(name=name, version=version)
                requirements = f"{name}=={version}\ntransformers==4.57.6\n"
                result = assess(report, self.baseline, requirements, 1)
                self.assertEqual((result["accepted"], result["new"]), (0, 1))

    def test_incomplete_skipped_duplicate_and_mismatched_results_fail_closed(self):
        reports = [copy.deepcopy(self.report) for _ in range(6)]
        reports[0]["dependencies"].pop()
        reports[1]["dependencies"][1] = {"name": "transformers", "skip_reason": "unavailable"}
        reports[2]["dependencies"].append(copy.deepcopy(reports[2]["dependencies"][0]))
        reports[3]["dependencies"][1]["version"] = "5.0.0"
        reports[4]["dependencies"] = []
        reports[5]["dependencies"][1]["vulns"] = None
        for report in reports:
            with self.subTest(report=report), self.assertRaises(ValueError):
                assess(report, self.baseline, self.requirements, 1)

    def test_scanner_errors_and_inconsistent_exit_codes_fail_closed(self):
        for exit_code in (0, 2, -9):
            with self.subTest(exit_code=exit_code), self.assertRaises(ValueError):
                assess(self.report, self.baseline, self.requirements, exit_code)

    def test_clean_upgrade_needs_no_new_exception(self):
        self.report["dependencies"][0].update(version="3.0.0", vulns=[])
        result = assess(
            self.report, self.baseline, self.requirements.replace("2.8.0", "3.0.0"), 0,
        )
        self.assertEqual((result["accepted"], result["new"]), (0, 0))
        self.assertEqual(result["no_longer_reported"], [["torch", "2.8.0", "PYSEC-2025-206"]])

    def test_failed_scanner_cannot_reuse_a_stale_successful_report(self):
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            baseline = directory / "baseline.json"
            baseline.write_text(json.dumps(self.baseline))
            report = directory / "model-audit.json"
            report.write_text(json.dumps(self.report))
            with (
                patch("tools.ci.audit_models.export", return_value=self.requirements),
                patch("tools.ci.dependency_audit.subprocess.run", return_value=subprocess.CompletedProcess([], 1)),
                patch.dict("os.environ", {}, clear=True),
                redirect_stdout(StringIO()),
            ):
                self.assertEqual(run(directory, baseline), 2)
            self.assertFalse(report.exists())
            status = json.loads((directory / "model-audit-status.json").read_text())
            self.assertFalse(status["passed"])
            self.assertIn("FileNotFoundError", status["error"])


if __name__ == "__main__":
    unittest.main()
