"""Offline tests for the add-on package file-list check."""

from __future__ import annotations

import importlib.util
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path

SCRIPT = Path(__file__).with_name("check_addon_packages.py").resolve()
spec = importlib.util.spec_from_file_location("check_addon_packages", SCRIPT)
check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check)


class TestCheckAddonPackages(unittest.TestCase):
    def setUp(self) -> None:
        super().setUp()
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)

    def write_file(self, name: str, content: str = "") -> Path:
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return path

    def wheel(self, *names: str) -> Path:
        path = self.root / "addon-1.0-py3-none-any.whl"
        with zipfile.ZipFile(path, "w") as archive:
            for name in names:
                archive.writestr(name, "")
        return path

    def test_addons_need_a_manifest_and_a_pyproject(self) -> None:
        self.write_file("with_both/__manifest__.py")
        self.write_file("with_both/pyproject.toml")
        self.write_file("manifest_only/__manifest__.py")
        self.write_file("pyproject_only/pyproject.toml")
        self.write_file("README.md")
        self.assertEqual(check.addons(self.root), ["with_both"])

    def test_tracked_files_are_what_git_lists(self) -> None:
        self.write_file("addon/__init__.py")
        self.write_file("addon/static/a b.png")
        self.write_file("addon/untracked.txt")
        self.write_file("other/__init__.py")
        subprocess.run(["git", "init", "-q"], cwd=self.root, check=True)
        subprocess.run(
            ["git", "add", "addon/__init__.py", "addon/static", "other"],
            cwd=self.root,
            check=True,
        )
        self.assertEqual(
            check.tracked_files(self.root, "addon"),
            {"addon/__init__.py", "addon/static/a b.png"},
        )

    def test_packaged_files_are_those_of_the_addons_directory(self) -> None:
        wheel = self.wheel(
            "odoo/addons/addon/__init__.py",
            "odoo/addons/addon/static/",
            "odoo/addons/addon/static/icon.png",
            "odoo_addon_addon-1.0.dist-info/METADATA",
        )
        self.assertEqual(
            check.packaged_files(wheel),
            {"addon/__init__.py", "addon/static/icon.png"},
        )

    def test_the_same_files_are_no_problem(self) -> None:
        tracked = {"addon/__init__.py", "addon/pyproject.toml", "addon/data/a.xml"}
        packaged = {"addon/__init__.py", "addon/data/a.xml"}
        self.assertEqual(check.compare("addon", tracked, packaged), [])

    def test_a_tracked_file_missing_from_the_package_is_named(self) -> None:
        tracked = {"addon/__init__.py", "addon/static/lib/sdk.min.js"}
        self.assertEqual(
            check.compare("addon", tracked, {"addon/__init__.py"}),
            ["addon/static/lib/sdk.min.js: tracked, but not in the package"],
        )

    def test_a_packaged_file_that_is_not_tracked_is_named(self) -> None:
        packaged = {"addon/__init__.py", "addon/secret.txt"}
        self.assertEqual(
            check.compare("addon", {"addon/__init__.py"}, packaged),
            ["addon/secret.txt: in the package, but not tracked"],
        )

    def test_an_addon_without_tracked_files_is_a_problem(self) -> None:
        self.assertEqual(
            check.compare("addon", {"addon/pyproject.toml"}, set()),
            ["addon: no tracked file"],
        )


if __name__ == "__main__":
    unittest.main()
