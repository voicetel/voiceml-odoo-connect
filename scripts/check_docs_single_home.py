"""Keep the facts that have drifted before in one home.

Two rules, both learned the hard way during the documentation review:

- release notes (a heading "Upgrading to <version>") belong in
  ``docs/upgrading.md`` only;
- test totals ("334 Odoo tests") belong in ``docs/development.md`` only,
  where they are given as a dated example next to the lines that print them.

Every other page links to those two. A copy elsewhere is what rots.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

RELEASE_NOTES = re.compile(
    r"^#{2,4}\s+(?:After\s+upgrading|Upgrading)\s+to\s+\d+\.\d+", re.MULTILINE
)
TEST_TOTALS = re.compile(r"\b\d+\s+(?:Odoo|browser|relay)\s+tests\b")

RULES = (
    ("a release note", RELEASE_NOTES, "docs/upgrading.md"),
    ("a test total", TEST_TOTALS, "docs/development.md"),
)


def violations(path: str, text: str) -> list[str]:
    """Return the lines of ``text`` that repeat a fact outside its home."""
    found = []
    for name, pattern, home in RULES:
        if path.replace("\\", "/").endswith(home):
            continue
        for match in pattern.finditer(text):
            line = text.count("\n", 0, match.start()) + 1
            found.append(
                f"{path}:{line}: {name} belongs in {home}: {match.group(0).strip()!r}"
            )
    return found


def main(argv: list[str]) -> int:
    if argv:
        files = [Path(arg) for arg in argv]
    else:
        root = Path(__file__).resolve().parent.parent
        files = [root / "README.md"]
        files += sorted((root / "docs").glob("**/*.md"))
        files += sorted(root.glob("voiceml_*/README.md"))
        files += sorted((root / "voiceml_connector" / "readme").glob("*.md"))
    problems = []
    for path in files:
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8")
        problems += violations(path.as_posix(), text)
    if problems:
        sys.stderr.write("".join(f"{problem}\n" for problem in problems))
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
