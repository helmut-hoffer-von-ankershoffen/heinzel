"""What `make` prints from this checkout's Makefile, asked once per test process.

Every call reads the whole Makefile and starts a few shells of its own. That is cheap, but on a busy machine each start
can take seconds, and many cases ask for the same plan.
"""

import functools
import subprocess
from pathlib import Path

from heinzel.testing import process_hang

ROOT = Path(__file__).resolve().parents[1]


@functools.cache
def printed(*arguments: str, stdin: str | None = None) -> str:
    """The output of `make ARGUMENTS` in the repository; only for calls that change nothing (`-n`, a print rule)."""
    return subprocess.run(
        ["make", "--no-print-directory", *arguments],
        cwd=ROOT,
        input=stdin,
        check=True,
        capture_output=True,
        text=True,
        timeout=process_hang(),
    ).stdout
