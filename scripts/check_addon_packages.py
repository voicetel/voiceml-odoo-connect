"""Fail when an add-on's built wheel does not hold the files the repository tracks.

Each directory with a ``__manifest__.py`` and a ``pyproject.toml`` is built as a
wheel, and the files under ``odoo/addons/<add-on>/`` in it are compared with
``git ls-files``. ``pyproject.toml`` itself is not installed and is left out. A
tracked file missing from the wheel would be missing from an installation made
from the package, which no test on a source checkout can see.
"""

from __future__ import annotations

import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

PREFIX = "odoo/addons/"
NOT_PACKAGED = ("pyproject.toml",)


def addons(root: Path) -> list[str]:
    """The add-ons of the repository that are built as packages."""
    return sorted(
        path.name
        for path in root.iterdir()
        if (path / "__manifest__.py").is_file() and (path / "pyproject.toml").is_file()
    )


def tracked_files(root: Path, addon: str) -> set[str]:
    """The files git tracks in the add-on, as paths from the repository root."""
    listed = subprocess.run(
        ["git", "ls-files", "-z", "--", addon],
        cwd=root,
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    return {name for name in listed.split("\0") if name}


def packaged_files(wheel: Path) -> set[str]:
    """The add-on files in a wheel, as paths from the addons directory."""
    with zipfile.ZipFile(wheel) as archive:
        return {
            name[len(PREFIX) :]
            for name in archive.namelist()
            if name.startswith(PREFIX) and not name.endswith("/")
        }


def compare(addon: str, tracked: set[str], packaged: set[str]) -> list[str]:
    """What differs between the tracked files of an add-on and its wheel."""
    expected = {
        name for name in tracked if name not in {f"{addon}/{n}" for n in NOT_PACKAGED}
    }
    problems = [
        f"{name}: tracked, but not in the package"
        for name in sorted(expected - packaged)
    ]
    problems += [
        f"{name}: in the package, but not tracked"
        for name in sorted(packaged - expected)
    ]
    if not expected:
        problems.append(f"{addon}: no tracked file")
    return problems


def build_wheel(root: Path, addon: str, outdir: Path) -> Path:
    """Build the add-on's wheel with the ``build`` front end and return it."""
    subprocess.run(
        [sys.executable, "-m", "build", "--wheel", "--outdir", str(outdir), addon],
        cwd=root,
        check=True,
        stdout=subprocess.DEVNULL,
    )
    (wheel,) = outdir.glob("*.whl")
    return wheel


def main(argv: list[str]) -> int:
    root = Path(argv[1]).resolve() if len(argv) > 1 else Path.cwd()
    names = addons(root)
    if not names:
        sys.stderr.write(f"{root}: no add-on with a pyproject.toml\n")
        return 1
    failed = False
    for addon in names:
        with tempfile.TemporaryDirectory() as scratch:
            try:
                wheel = build_wheel(root, addon, Path(scratch))
            except (subprocess.CalledProcessError, ValueError) as exc:
                sys.stderr.write(f"{addon}: the wheel could not be built: {exc}\n")
                failed = True
                continue
            packaged = packaged_files(wheel)
            problems = compare(addon, tracked_files(root, addon), packaged)
        sys.stderr.write("".join(f"{problem}\n" for problem in problems))
        failed = failed or bool(problems)
        if not problems:
            sys.stdout.write(
                f"{addon}: {wheel.name} holds its {len(packaged)} tracked files\n"
            )
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
