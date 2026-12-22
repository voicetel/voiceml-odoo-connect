"""Keep the facts that have drifted before in one home.

Two rules, both learned the hard way during the documentation review:

- release notes (an ATX or setext heading "Upgrading to <version>" or "After
  upgrading to <version>") belong in ``docs/upgrading.md`` only;
- test totals ("334 Odoo tests", "N browser tests", "N relay tests") belong in
  ``docs/development.md`` only, where they are given as a dated example next to
  the lines that print them.

Every other page links to those two. A copy elsewhere is what rots. A file is
its home only when it is that exact path (or under a leading directory such as
an absolute checkout root), never merely because its name ends with the path.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

RELEASE_NOTES = re.compile(
    r"^(?:"
    r"[ ]{0,3}#{1,6}[ \t]+(?:After[ \t]+upgrading|Upgrading)[ \t]+to[ \t]+\d+\.\d+"
    r"|[ ]{0,3}(?:After[ \t]+upgrading|Upgrading)[ \t]+to[ \t]+\d+\.\d+[^\n]*"
    r"\n(?:=+|-+)[ \t]*$"
    r")",
    re.MULTILINE,
)
TEST_TOTALS = re.compile(r"\b\d+\s+(?:Odoo|browser|relay)\s+tests\b")

RULES = (
    ("a release note", RELEASE_NOTES, "docs/upgrading.md"),
    ("a test total", TEST_TOTALS, "docs/development.md"),
)


def is_home(norm_path: str, home: str) -> bool:
    """Whether ``norm_path`` is ``home`` itself, not a lookalike suffix."""
    return norm_path == home or norm_path.endswith("/" + home)


def violations(path: str, text: str) -> list[str]:
    """Return the lines of ``text`` that repeat a fact outside its home."""
    norm = path.replace("\\", "/")
    while norm.startswith("./"):
        norm = norm[2:]
    found = []
    for name, pattern, home in RULES:
        if is_home(norm, home):
            continue
        for match in pattern.finditer(text):
            line = text.count("\n", 0, match.start()) + 1
            snippet = match.group(0).splitlines()[0].strip()
            found.append(f"{path}:{line}: {name} belongs in {home}: {snippet!r}")
    return found


def display_path(path: Path, root: Path) -> str:
    """Repo-relative POSIX path for a file inside ``root``, else ``path``."""
    try:
        return path.resolve().relative_to(root).as_posix()
    except ValueError:
        return path.as_posix()


def main(argv: list[str]) -> int:
    root = Path(__file__).resolve().parent.parent
    if argv:
        files = [Path(arg) for arg in argv]
    else:
        files = [root / "README.md"]
        files += sorted((root / "docs").glob("**/*.md"))
        files += sorted(root.glob("voiceml_*/README.md"))
        files += sorted((root / "voiceml_connector" / "readme").glob("*.md"))
    problems = []
    for path in files:
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8")
        problems += violations(display_path(path, root), text)
    if problems:
        sys.stderr.write("".join(f"{problem}\n" for problem in problems))
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
