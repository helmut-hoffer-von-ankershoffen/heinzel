# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
"""One Sonar scan that rides out a short outage of SonarCloud: `python3 -I scripts/sonar_scan.py`.

The `Sonar scan` job of .github/workflows/ci.yml runs this after the pinned scan action has installed the scanner and
put it on PATH (ADR 0167). The scanner gives up at the first error SonarCloud answers, often before it has read a file.
So it starts again after each of PAUSES, but only when the reason it names itself, the last cause of its last error, is
a server error (HTTP 5xx) or a lost connection to SonarCloud. Every other failure keeps its exit code at once: a
finding, a wrong setting, a refused token, a crash, a reason nobody has seen yet.

A second report for the same commit does no harm: scripts/sonar_gate.py judges the last one, by its own task.

Environment: SCAN_ARGS, the scanner's whole configuration, split at white space, and SONAR_TOKEN, which only the scanner
reads. ci.yml pins this file's SHA-256, because it runs with that token: after a change, put the new digest there.
Standard library only.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import time

SCANNER = "sonar-scanner"
PAUSES = (20, 60)  # seconds before the second and the third start
LIMIT = 360  # seconds after which no scan starts again: the gate may still wait 10 of the job's 20 minutes
ERROR = re.compile(r"^[\d:.]+ ERROR ")
STOPPED = "Error during SonarScanner"  # the scanner's and its engine's headline over the reason they stopped
CAUSE = "Caused by: "
OUTAGE = re.compile(
    r"\bHTTP (?:code )?5\d\d\b"
    r"|\b(?:SocketTimeout|HttpTimeout|HttpConnectTimeout|Connect|EOF)Exception\b"
    r"|\bConnection (?:reset|closed)\b|\bBroken pipe\b|\bGOAWAY\b|header parser received no bytes"
)
SONARCLOUD = ("sonarcloud.io", "org.sonar.scanner.http.", "org.sonarsource.scanner.lib.internal.http.")
"""What an error about SonarCloud names: its address, or the scanner's code that talks to it. The scanner also talks to
helpers of its own on this machine, and a lost connection to one of those is no outage."""


def outage(output: list[str]) -> str:
    """The reason the scanner stopped when it is an outage of SonarCloud, else nothing."""
    errors = [number for number, line in enumerate(output) if ERROR.match(line)]
    stops = [number for number in errors if STOPPED in output[number]]
    if not errors:
        return ""
    block = output[stops[-1] :] if stops else [output[errors[-1]]]
    block = [ERROR.sub("", line).strip() for line in block]
    causes = [line for line in block if line.startswith(CAUSE)]
    reason = causes[-1] if causes else block[min(1, len(block) - 1)]
    about_sonarcloud = any(name in line for line in block for name in SONARCLOUD)
    return reason if about_sonarcloud and OUTAGE.search(reason) else ""


def scan(command: list[str]) -> tuple[int, list[str]]:
    """Run the scanner once, pass on what it prints, and return its exit code and output."""
    output: list[str] = []
    with subprocess.Popen(  # noqa: S603 - the installed scanner with ci.yml's arguments, no shell
        command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace"
    ) as process:
        for line in process.stdout or ():
            print(line, end="", flush=True)
            output.append(line)
    return process.returncode, output


def main() -> int:
    """Scan, again after an outage, and return the last scan's exit code."""
    scanner = shutil.which(SCANNER)
    arguments = os.environ.get("SCAN_ARGS", "").split()
    if not scanner or not arguments:
        print(f"::error title=Sonar scan::{SCANNER} is not on PATH or SCAN_ARGS is not set")
        return 2
    began = time.monotonic()
    for pause in PAUSES:
        code, output = scan([scanner, *arguments])
        reason = outage(output) if code else ""
        if not reason or time.monotonic() - began + pause > LIMIT:
            return code
        print(f"::warning title=Scanned once more::SonarCloud did not answer ({reason[:300]}). Again in {pause} s.")
        sys.stdout.flush()
        time.sleep(pause)
    return scan([scanner, *arguments])[0]


if __name__ == "__main__":
    sys.exit(main())
