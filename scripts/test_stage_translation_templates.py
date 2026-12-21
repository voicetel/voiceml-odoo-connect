"""Exercise the publish job's artifact boundary in a scratch repository."""

import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).with_name("stage_translation_templates.py").resolve()
POT = Path("addon/i18n/addon.pot")


class TestStageTemplates(unittest.TestCase):
    def setUp(self):
        super().setUp()
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        self.repo = root / "repo"
        self.artifact = root / "artifact"
        for directory in (self.repo, self.artifact):
            (directory / POT.parent).mkdir(parents=True)
        (self.repo / POT).write_text("# Old translation template\n")
        (self.artifact / POT).write_text("# Updated translation template\n")
        (self.repo / "README.md").write_text("Documented\n")
        self.git("init", "--quiet")
        self.git("add", "--", str(POT), "README.md")
        self.git(
            "-c",
            "user.name=Translations",
            "-c",
            "user.email=translations@example.test",
            "-c",
            "commit.gpgsign=false",
            "commit",
            "--quiet",
            "-m",
            "Initial files",
        )

    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.repo, text=True)

    def run_stager(self):
        return subprocess.run(
            ["python3", SCRIPT, self.artifact],
            cwd=self.repo,
            capture_output=True,
            text=True,
            timeout=10,
        )

    def assert_rejected(self, error):
        result = self.run_stager()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(error, result.stderr)
        self.assertEqual(self.git("status", "--porcelain"), "")

    def test_stages_only_the_tracked_template(self):
        result = self.run_stager()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.git("diff", "--cached", "--name-only"), f"{POT}\n")
        self.assertEqual(
            (self.repo / POT).read_bytes(), (self.artifact / POT).read_bytes()
        )

    def test_rejects_a_non_template(self):
        (self.artifact / "README.md").write_text("Not a template\n")
        self.assert_rejected("Unexpected artifact file: README.md")

    def test_rejects_an_untracked_template(self):
        (self.artifact / POT.with_name("extra.pot")).write_text("# Unexpected\n")
        self.assert_rejected("Unexpected artifact file: addon/i18n/extra.pot")

    def test_requires_the_tracked_template(self):
        (self.artifact / POT).unlink()
        self.assert_rejected("Missing translation templates: addon/i18n/addon.pot")

    def test_rejects_a_symlink_at_an_allowed_path(self):
        (self.artifact / POT).unlink()
        (self.artifact / POT).symlink_to(self.repo / "README.md")
        self.assert_rejected("Unexpected artifact entry: addon/i18n/addon.pot")


if __name__ == "__main__":
    unittest.main()
