"""Offline tests for the documentation single-home checker."""

from __future__ import annotations

import importlib.util
import io
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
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


def load_checker():
    spec = importlib.util.spec_from_file_location("check_docs_single_home", SCRIPT)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Cannot load {SCRIPT}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


CHECKER = load_checker()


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

    def test_h1_and_h5_release_headings_fail_outside_home(self):
        for name, heading in (
            ("h1.md", "# Upgrading to 19.0.2.0.0"),
            ("h5.md", "##### After upgrading to 19.0.2.0.0"),
            ("h6.md", "###### Upgrading to 19.0.2.1.0"),
        ):
            with self.subTest(heading=heading):
                path = self.write_page(name, f"{heading}\n")
                result = run(path)
                self.assertEqual(result.returncode, 1)
                self.assertIn(f"{name}:1:", result.stderr)
        home = self.write_page(
            "docs/upgrading.md",
            "# Upgrading to 19.0.2.0.0\n\n##### After upgrading to 19.0.2.0.0\n",
        )
        self.assertEqual(run(home).returncode, 0)

    def test_setext_release_heading_fails_outside_home(self):
        one = self.write_page("guide.md", "Upgrading to 19.0.2.0.0\n===\n")
        result = run(one)
        self.assertEqual(result.returncode, 1)
        self.assertIn("guide.md:1:", result.stderr)

        two = self.write_page(
            "notes.md", "Text.\n\nAfter upgrading to 19.0.2.2.0\n---\n"
        )
        result = run(two)
        self.assertEqual(result.returncode, 1)
        self.assertIn("notes.md:3:", result.stderr)

        home = self.write_page("docs/upgrading.md", "Upgrading to 19.0.2.0.0\n===\n")
        self.assertEqual(run(home).returncode, 0)

    def test_rules_and_prose_are_not_setext_release_notes(self):
        path = self.write_page(
            "guide.md",
            "Some prose before a rule.\n---\n\n"
            "Upgrading to 19.0.2.0.0 is straightforward when you follow the steps.\n\n"
            "More text.\n",
        )
        self.assertEqual(run(path).returncode, 0)

    def test_setext_reports_the_heading_text_line(self):
        found = CHECKER.violations(
            "notes.md", "Intro line\n\nUpgrading to 19.0.2.0.0\n---\n"
        )
        self.assertEqual(len(found), 1)
        self.assertTrue(found[0].startswith("notes.md:3:"), found)
        self.assertNotIn("\n", found[0])

    def test_a_lookalike_directory_is_not_the_home(self):
        for name, text in (
            ("mydocs/upgrading.md", "### Upgrading to 19.0.2.0.0\n"),
            ("docs_extra/upgrading.md", "### Upgrading to 19.0.2.0.0\n"),
            ("other/upgrading.md", "# After upgrading to 19.0.2.0.0\n"),
            ("mydocs/development.md", "334 Odoo tests\n"),
            ("other/development.md", "100 relay tests\n"),
        ):
            with self.subTest(name=name):
                path = self.write_page(name, text)
                self.assertEqual(run(path).returncode, 1)

    def test_violations_normalises_separators_and_home_paths(self):
        self.assertEqual(
            CHECKER.violations("docs\\upgrading.md", "### Upgrading to 19.0.2.0.0\n"),
            [],
        )
        self.assertEqual(
            CHECKER.violations("./docs/upgrading.md", "### Upgrading to 19.0.2.0.0\n"),
            [],
        )
        self.assertEqual(
            CHECKER.violations("docs\\development.md", "334 Odoo tests\n"),
            [],
        )
        self.assertTrue(
            CHECKER.violations("mydocs/upgrading.md", "### Upgrading to 19.0.2.0.0\n")
        )
        self.assertTrue(
            CHECKER.violations("mydocs\\development.md", "334 Odoo tests\n")
        )

    def test_main_reports_repo_relative_posix_paths(self):
        with tempfile.NamedTemporaryFile(
            mode="w",
            suffix=".md",
            prefix="single-home-test-",
            dir=ROOT,
            encoding="utf-8",
            delete=False,
        ) as handle:
            handle.write("334 Odoo tests\n")
            temporary = Path(handle.name)
        try:
            stderr = io.StringIO()
            with redirect_stderr(stderr):
                code = CHECKER.main([temporary.as_posix()])
            self.assertEqual(code, 1)
            self.assertIn(f"{temporary.name}:1:", stderr.getvalue())
            self.assertNotIn(temporary.resolve().as_posix(), stderr.getvalue())
        finally:
            temporary.unlink(missing_ok=True)

    def test_relative_arguments_resolve_from_the_working_directory(self):
        self.write_page("sub/page.md", "334 Odoo tests\n")
        result = subprocess.run(
            [sys.executable, str(SCRIPT), "sub/page.md"],
            cwd=self.root,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn("sub/page.md:1:", result.stderr)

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
