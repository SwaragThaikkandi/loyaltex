"""Regenerate the hash-pinned CI requirement files from requirements/in/*.in.

    python scripts/lock_requirements.py            # keep current versions where possible
    python scripts/lock_requirements.py --upgrade  # move everything to the newest release

Needs uv (pip install uv). Each lock (requirements/<name>.txt) is universal: one file
works on Linux, macOS and Windows for every supported Python (3.11+), and pins every
package, the build backend included, by version and sha256. CI installs them with
``pip install --require-hashes``, so a tampered or re-uploaded file on PyPI fails the
build instead of being installed. Dependabot bumps the pins weekly; run this script after
editing a .in file. The .in files live in their own folder so that Dependabot treats the
locks as plain hashed requirement files instead of re-running pip-compile on Linux,
which would drop the Windows- and macOS-only packages.
"""

from __future__ import annotations

import shutil
import subprocess  # nosec B404
import sys
from pathlib import Path

REQUIREMENTS = Path(__file__).resolve().parent.parent / "requirements"
SOURCES = REQUIREMENTS / "in"
COMMAND = "python scripts/lock_requirements.py"


def main(argv: list[str]) -> int:
    uv = shutil.which("uv")
    if uv is None:
        print("uv is not installed: pip install uv", file=sys.stderr)
        return 1
    extra = ["--upgrade"] if "--upgrade" in argv else []
    for source in sorted(SOURCES.glob("*.in")):
        target = REQUIREMENTS / f"{source.stem}.txt"
        cmd = [
            uv,
            "pip",
            "compile",
            "--quiet",
            "--universal",
            "--python-version",
            "3.11",
            "--generate-hashes",
            "--custom-compile-command",
            COMMAND,
            *extra,
            source.name,
            "-o",
            f"../{target.name}",
        ]
        print("locking", target.relative_to(REQUIREMENTS.parent).as_posix())
        # Bandit B603 reviewed: fixed argv, local uv binary
        subprocess.run(cmd, cwd=SOURCES, check=True)  # noqa: S603  # nosec B603
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
