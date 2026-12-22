"""Offline tests for the documentation single-home checker."""

from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).with_name("check_docs_single_home.py").resolve()
ROOT = Path(__file__).resolve().parent.parent


def run(*paths: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *(str(p) for p in paths)],
        capture_output=True,
        text=True,
        check=False,
    )


class TestCheckDocsSingleHome(unittest.TestCase):
    def setUp(self) -> None:
        super().setUp()
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def write_page(self, name: str, text: str) -> Path:
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def test_clean_page_passes(self):
        path = self.write_page(
            "guide.md", "# Guide\n\nSee [Upgrading](upgrading.md).\n"
        )
        self.assertEqual(run(path).returncode, 0, run(path).stdout)

    def test_release_note_heading_outside_its_home_fails(self):
        path = self.write_page(
            "install.md", "# Install\n\n### Upgrading to 19.0.2.0.0\n\nText.\n"
        )
        result = run(path)
        self.assertEqual(result.returncode, 1)
        self.assertIn("docs/upgrading.md", result.stderr)
        self.assertIn("install.md:3", result.stderr)

    def test_after_upgrading_heading_counts_too(self):
        path = self.write_page("configuration.md", "## After upgrading to 19.0.2.2.0\n")
        self.assertEqual(run(path).returncode, 1)

    def test_the_release_page_may_hold_its_notes(self):
        path = self.write_page("docs/upgrading.md", "### Upgrading to 19.0.2.0.0\n")
        self.assertEqual(run(path).returncode, 0, run(path).stdout)

    def test_test_totals_outside_development_fail(self):
        path = self.write_page("README.md", "334 Odoo tests and 193 browser tests\n")
        result = run(path)
        self.assertEqual(result.returncode, 1)
        self.assertIn("docs/development.md", result.stderr)

    def test_test_totals_in_development_pass(self):
        path = self.write_page(
            "docs/development.md", "362 Odoo tests and 209 browser tests\n"
        )
        self.assertEqual(run(path).returncode, 0, run(path).stdout)

    def test_a_numbered_list_of_tests_is_not_a_total(self):
        path = self.write_page("docs/guide.md", "Run the 3 browser profiles.\n")
        self.assertEqual(run(path).returncode, 0)

    def test_the_repository_itself_is_clean(self):
        result = subprocess.run(
            [sys.executable, str(SCRIPT)],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
