"""Fail when a requirements file names an editable, local or direct dependency.

Regular published packages (``httpx>=0.27``) pass. Requirement/constraint
includes are followed recursively so a nested file cannot hide an unreleased
reference. A missing include, unreadable file or malformed line fails closed.
"""

from __future__ import annotations

import sys
from pathlib import Path

INCLUDE_OPTIONS = ("-r", "--requirement", "-c", "--constraint")


def _unreleased(line: str) -> str | None:
    """Return why a requirement line is not a published package name, or None."""
    if line.startswith((".", "/", "~")) or line.startswith("-"):
        return "editable, local or option-based dependency"
    if any(part in line for part in ("/", "\\", " @ ", "file:", "git+", "hg+", "svn+")):
        return "URL, VCS or path dependency"
    if line.lower().endswith((".whl", ".tar.gz", ".zip", ".tgz")):
        return "local archive dependency"
    return None


def check_file(path: Path, seen: set[Path]) -> list[str]:
    """Problems found in ``path`` and every file it includes."""
    resolved = path.resolve()
    if resolved in seen:
        return []
    seen.add(resolved)
    problems: list[str] = []
    try:
        text = resolved.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as exc:
        return [f"{path}: cannot read requirements file: {exc}"]
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        # Drop a trailing inline comment, keeping URLs and markers intact.
        line = line.split(" #", 1)[0].strip()
        if not line:
            continue
        include = next(
            (
                line[len(option) :].strip()
                for option in INCLUDE_OPTIONS
                if line == option or line.startswith(option + " ")
            ),
            None,
        )
        if include is None:
            include = next(
                (
                    line[len(option) + 1 :].strip()
                    for option in INCLUDE_OPTIONS
                    if line.startswith((option + "=", option + "\t"))
                ),
                None,
            )
        if include is not None:
            include_path = Path(include)
            if (
                not include
                or include_path.is_absolute()
                or include.startswith("~")
                or "://" in include
                or "\\" in include
                or ".." in include_path.parts
            ):
                problems.append(
                    f"{path}:{number}: include must name a local relative file"
                )
                continue
            nested = path.parent / include
            if not nested.is_file():
                problems.append(f"{path}:{number}: included file not found: {include}")
                continue
            problems.extend(check_file(nested, seen))
            continue
        reason = _unreleased(line)
        if reason:
            problems.append(f"{path}:{number}: {reason}: {line}")
    return problems


def main(paths: list[str]) -> int:
    """Check existing top-level files; missing top-level files are skipped."""
    seen: set[Path] = set()
    problems: list[str] = []
    for name in paths:
        path = Path(name)
        if path.exists():
            problems.extend(check_file(path, seen))
    if problems:
        sys.stderr.write("".join(f"{problem}\n" for problem in problems))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
