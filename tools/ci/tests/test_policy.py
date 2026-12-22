"""Regressions for CI gates that must reject malformed or incomplete inputs."""

import tempfile
import unittest
from pathlib import Path

from tools.ci.check_policy import TITLE, content_issues, restricted
from tools.ci.model_requirements import export


class PolicyTests(unittest.TestCase):
    def test_english_scoped_titles_and_dependency_bot_titles(self):
        for title in [
            "feat(todos): add due-date filters",
            "build(deps): Bump the frontend-minor-patch group with 2 updates",
            "ci(deps): bump actions/checkout from 7.0.0 to 7.0.1",
            "fix(vault)!: reject expired access",
        ]:
            with self.subTest(title=title):
                self.assertIsNotNone(TITLE.fullmatch(title))

    def test_invalid_titles_do_not_pass(self):
        for title in [
            "update things",
            "feat: add tests",
            "feat(ci): 添加测试",
            "feat(ci): add tests\nrun something else",
            "feat(ci): ",
        ]:
            with self.subTest(title=title):
                self.assertIsNone(TITLE.fullmatch(title))

    def test_private_material_is_rejected_without_rejecting_source(self):
        for path in [
            ".local/access/servers.json",
            ".env",
            ".env.production",
            "web/.env.local",
            "tmp/vault-recovery.json",
            "tmp/knowledgecenter-recovery.json",
            "tmp/knowledgecenter-vault-recovery-example.json",
            "tmp/TroveDeck-vault-recovery.json",
            "tmp/TroveDeck-vault-recovery-example (1).json",
            "archive/full.kcb",
            "apple/SubscriptionKey_TEST.p8",
            "services/models/vendor/torch.whl",
            "docs/operations/SERVER_ACCESS.md",
            "docs/operations/reports/2026-10-11/server-review.md",
            "deploy/compose.env",
            "ssh_config",
        ]:
            with self.subTest(path=path):
                self.assertTrue(restricted(path))
        for path in [
            ".env.example",
            ".env.production.example",
            "src/knowledgecenter/models.py",
            "services/models/requirements.txt",
            "tests/test_backup_crypto.py",
            "src/knowledgecenter/certificates/AppleRootCA-G3.cer",
        ]:
            with self.subTest(path=path):
                self.assertFalse(restricted(path))

    def test_content_hygiene_rejects_personal_paths_keys_and_doc_public_ips(self):
        personal_home = "/Us" + "ers/jdoe/.ssh/id_ops"
        self.assertTrue(content_issues("docs/README.md", f"key at {personal_home}"))
        self.assertFalse(content_issues("docs/README.md", "path /home/ubuntu/app"))
        pem = "-----BEG" + "IN PRIVATE KEY-----\nabc"
        self.assertTrue(content_issues("src/example.py", pem))
        self.assertTrue(content_issues("docs/operations/DEPLOYMENT.md", "server 203.0.114.5"))
        self.assertFalse(content_issues("docs/operations/DEPLOYMENT.md", "example 203.0.113.5 and 192.168.1.10"))
        self.assertFalse(content_issues("tests/test_runtime.py", "peer 203.0.114.5"))

    def test_model_export_includes_torch_and_rejects_incomplete_pins(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            directory = root / "services/models"
            directory.mkdir(parents=True)
            wheel = (
                "torch @ https://download.pytorch.org/whl/cpu/"
                "torch-2.8.0%2Bcpu-cp312-cp312-manylinux_2_28_x86_64.whl#sha256=" + "a" * 64
            )
            constraints = directory / "constraints.txt"
            requirements = directory / "requirements.txt"
            constraints.write_text("transformers==4.57.6\n")
            requirements.write_text(wheel + "\ntransformers==4.57.6\n")
            self.assertIn("torch==2.8.0\n", export(root))
            requirements.write_text(wheel + "\ntransformers==5.0.0\n")
            with self.assertRaises(ValueError):
                export(root)
            requirements.write_text("transformers==4.57.6\n")
            with self.assertRaises(ValueError):
                export(root)
            requirements.write_text(wheel + "\ntransformers>=4\n")
            with self.assertRaises(ValueError):
                export(root)


if __name__ == "__main__":
    unittest.main()
