"""Offline tests for the unreleased-dependency checker."""

from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).with_name("check_unreleased_deps.py").resolve()


class TestCheckUnreleasedDeps(unittest.TestCase):
    def setUp(self) -> None:
        super().setUp()
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def write_file(self, name: str, content: str) -> Path:
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return path

    def check(self, *names: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(SCRIPT), *names],
            cwd=self.root,
            capture_output=True,
            text=True,
            timeout=10,
        )

    def test_accepts_published_requirements_and_comments(self) -> None:
        path = self.write_file(
            "requirements.txt",
            "# generated\nhttpx>=0.27\n\npackaging  # used for versions\n",
        )
        result = self.check(path.name)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_missing_top_level_file_is_skipped(self) -> None:
        result = self.check("requirements.txt", "test-requirements.txt")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_rejects_editable_local_vcs_and_archive_forms(self) -> None:
        for line in (
            "-e .",
            "--editable .",
            "./local-package",
            "git+https://example.com/org/repo.git",
            "pkg @ https://example.com/pkg.whl",
            "pkg @ file:///tmp/pkg",
            "pkg.whl",
            "https://example.com/pkg.tar.gz",
        ):
            with self.subTest(line=line):
                path = self.write_file("requirements.txt", line + "\n")
                result = self.check(path.name)
                self.assertNotEqual(result.returncode, 0, line)
                self.assertIn(path.name, result.stderr)
                self.assertNotIn("Traceback", result.stderr)

    def test_includes_are_checked_recursively(self) -> None:
        self.write_file("nested/more.txt", "local-package @ file:///tmp/pkg\n")
        self.write_file("nested/deps.txt", "-r more.txt\nhttpx>=0.27\n")
        path = self.write_file("requirements.txt", "packaging\n-r nested/deps.txt\n")
        result = self.check(path.name)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("more.txt:1", result.stderr)

    def test_missing_include_fails_closed(self) -> None:
        path = self.write_file("requirements.txt", "-r missing.txt\n")
        result = self.check(path.name)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("included file not found", result.stderr)

    def test_cyclic_include_terminates(self) -> None:
        self.write_file("a.txt", "-r b.txt\n")
        self.write_file("b.txt", "-r a.txt\n")
        path = self.write_file("requirements.txt", "-r a.txt\nhttpx>=0.27\n")
        result = self.check(path.name)
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == "__main__":
    unittest.main()
