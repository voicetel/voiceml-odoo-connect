"""Validate a translation artifact against the checked-out Git index."""

import argparse
import subprocess
from pathlib import Path


def git(*args):
    return subprocess.check_output(["git", *args])


def stage_templates(artifact):
    tracked = git("ls-files", "-z", "--", ":(glob)*/i18n/*.pot").split(b"\0")
    allowed = {Path(path.decode("utf-8")) for path in tracked if path}
    if not allowed or not artifact.is_dir() or artifact.is_symlink():
        raise ValueError("Expected a directory of tracked translation templates.")
    if git("status", "--porcelain"):
        raise ValueError("The checkout must be clean before staging translations.")

    actual = set()
    for path in artifact.rglob("*"):
        relative = path.relative_to(artifact)
        if path.is_symlink() or not (path.is_file() or path.is_dir()):
            raise ValueError(f"Unexpected artifact entry: {relative}")
        if path.is_file():
            if relative not in allowed:
                raise ValueError(f"Unexpected artifact file: {relative}")
            actual.add(relative)
    if actual != allowed:
        missing = ", ".join(str(path) for path in sorted(allowed - actual))
        raise ValueError(f"Missing translation templates: {missing}")

    templates = {}
    for path in sorted(allowed):
        if not path.is_file() or path.is_symlink():
            raise ValueError(f"Expected a regular tracked template: {path}")
        content = (artifact / path).read_bytes()
        content.decode("utf-8")
        if b"\0" in content or not content:
            raise ValueError(f"Expected a nonempty text template: {path}")
        templates[path] = content

    for path, content in templates.items():
        path.write_bytes(content)
    git("add", "--", *map(str, templates))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("artifact", type=Path)
    try:
        stage_templates(parser.parse_args().artifact)
    except ValueError as exc:
        parser.exit(1, f"{exc}\n")
