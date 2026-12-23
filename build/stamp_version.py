"""Put the release tag into deadboot/__init__.py, so the app shows the version it was released as.

Usage: python build/stamp_version.py v1.7.0   (CI runs this when a build is started from a tag)
"""

import re
import sys
from pathlib import Path

INIT = Path(__file__).resolve().parents[1] / "deadboot" / "__init__.py"


def stamp(tag: str, init: Path = INIT) -> str:
    version = tag.lstrip("vV")
    if not re.fullmatch(r"\d+(\.\d+)+", version):
        raise SystemExit(f"stamp_version.py: {tag!r} is not a version tag like v1.7.0")
    text, n = re.subn(r'^__version__ = "[^"]*".*$', f'__version__ = "{version}"', init.read_text(encoding="utf-8"),
                      flags=re.M)
    if n != 1:
        raise SystemExit(f"stamp_version.py: no __version__ line in {init}")
    init.write_text(text, encoding="utf-8")
    return version


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("usage: stamp_version.py TAG")
    print("Version " + stamp(sys.argv[1]))
