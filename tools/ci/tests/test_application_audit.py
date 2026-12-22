"""The temporary Pillow decision must never swallow another advisory or a broken scan."""

import json
import tempfile
import unittest
from contextlib import redirect_stdout
from datetime import timedelta
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from tools.ci import audit_application as audit
from tools.ci.dependency_audit import assess


class ApplicationAuditTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        (self.root / "src").mkdir()
        self.package = {
            "name": "pillow",
            "version": "13.0.0",
            "source": {"registry": "https://pypi.org/simple"},
            "wheels": [{"hash": "sha256:" + "a" * 64}],
        }

    def test_registry_export_includes_platform_only_pins_and_validates_all_hashes(self):
        platform = dict(self.package, name="pywin32", version="312", marker="sys_platform == 'win32'")
        project = {"name": "knowledgecenter", "source": {"editable": "."}}
        pins, requirements = audit.export({"package": [project, self.package, platform]})
        self.assertEqual(pins, "pillow==13.0.0\npywin32==312\n")
        self.assertEqual(requirements.count("--hash=sha256:"), 2)
        for change in [{"source": {"editable": "."}}, {"wheels": []}, {"sdist": {"hash": "sha256:bad"}}]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                audit.export({"package": [dict(self.package, **change)]})

    def test_only_the_reviewed_version_and_id_match(self):
        for package, version, identifier, allowed in [
            ("pillow", "13.0.0", "CVE-2026-137940", True),
            ("pillow", "13.0.1", "CVE-2026-137940", False),
            ("pillow", "13.0.0", "CVE-2026-999999", False),
            ("other", "13.0.0", "CVE-2026-137940", False),
        ]:
            dependency = {
                "name": package,
                "version": version,
                "vulns": [{"id": identifier, "fix_versions": []}],
            }
            result = assess(
                {"dependencies": [dependency]},
                {"schema_version": 1, "findings": [audit.REVIEWED]},
                f"{package}=={version}",
                1,
            )
            self.assertEqual(result["accepted"], int(allowed))
            self.assertEqual(result["new"], int(not allowed))

    def test_image_math_guard_including_aliases_and_extension(self):
        source = self.root / "src" / "example.py"
        source.write_text("from PIL import Image, ImageOps\n")
        audit.forbid_image_math(self.root)
        for expression in (
            "from PIL import ImageMath as im",
            "import PIL._imagingmath",
            "from PIL.ImageMath import lambda_eval",
            "PIL.ImageMath.lambda_eval()",
            "importlib.import_module('PIL.ImageMath')",
        ):
            source.write_text(expression)
            with self.subTest(expression=expression), self.assertRaises(ValueError):
                audit.forbid_image_math(self.root)

    def test_expiry_scanner_fix_latest_release_and_network_errors_block(self):
        before = audit.EXPIRES - timedelta(days=1)
        with patch.object(audit, "urlopen") as request:
            for today, fixes in [(audit.EXPIRES, []), (before, ["13.1.0"])]:
                with self.assertRaises(ValueError):
                    audit.pillow_policy(self.root, today, fixes)
            request.assert_not_called()
            for version in ["13.0.0", "13.1.0"]:
                request.return_value.__enter__.return_value = StringIO(
                    json.dumps({"info": {"name": "pillow", "version": version}})
                )
                if version == "13.0.0":
                    self.assertIn("CVE-2026-137940", audit.pillow_policy(self.root, before, []))
                else:
                    with self.assertRaises(ValueError):
                        audit.pillow_policy(self.root, before, [])
            request.side_effect = OSError("offline")
            with self.assertRaises(OSError):
                audit.pillow_policy(self.root, before, [])

    def test_incomplete_scan_discards_previous_report_and_cannot_pass(self):
        report = self.root / "python-audit.json"
        report.write_text('{"dependencies": []}')
        (self.root / "uv.lock").write_text("")
        with (
            patch.object(audit, "ROOT", self.root),
            patch.object(audit.tomllib, "loads", return_value={"package": [self.package]}),
            patch.object(audit.subprocess, "run"),
            patch.dict("os.environ", {}, clear=True),
            redirect_stdout(StringIO()),
        ):
            self.assertEqual(audit.run(self.root), 2)
        self.assertFalse(report.exists())
        self.assertFalse(json.loads((self.root / "python-audit-status.json").read_text())["passed"])
