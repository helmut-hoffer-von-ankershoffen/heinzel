"""Stop hook: an agent may only finish after fast checks pass for the changed owners.

Core-root plugin-only changes use metadata scope selection; owning and governed directories use their own Makefile.
It runs when Python, TOML, YAML or template files changed. Exit code 2 keeps the agent working, with the failure as
the reason; `stop_hook_active` prevents an endless loop. Where the host queues heavy checks with `sm gate run`, this
waits its turn so it adds no load; if the turn doesn't come in time, it defers to the pre-push hook, which runs them
anyway. With HZ_REQUIRE_GATE=1 and no `sm`, it says so instead of running unqueued.
"""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

WATCHED = (".py", ".toml", ".yml", ".yaml", ".jinja")
TIMEOUT = 300
GATE_MAX_WAIT, GATE_RUNTIME = 120, 160  # both fit in TIMEOUT: the gate gives up before the hook does
GAVE_UP = 75  # `sm gate run`: nothing ran within --max-wait
DEFER = "Fast checks did not get a turn in the run queue; the pre-push hook runs them."


def main() -> int:
    event = json.load(sys.stdin)
    if event.get("stop_hook_active") or not (shutil.which("make") and shutil.which("uv")):
        return 0
    cwd = event.get("cwd") or None
    changed = subprocess.run(
        ["git", "status", "--porcelain", "-z", "--untracked-files=all"],
        capture_output=True,
        text=True,
        check=False,
        cwd=cwd,
        timeout=30,
    ).stdout
    records = iter(changed.split("\0"))
    paths = []
    for record in records:
        paths.append(record[3:])
        if "R" in record[:2] or "C" in record[:2]:
            paths.append(next(records, ""))
    if not any(path.endswith(WATCHED) for path in paths):
        return 0
    scope = Path(cwd or ".") / "scripts/scoped_checks.py"
    command = (
        ["uv", "run", "--no-project", "--script", str(scope), "fast"] if scope.is_file() else ["make", "check-fast"]
    )
    return run_checks(command, cwd)


def run_checks(command: list[str], cwd: str | None) -> int:
    """Run the fast checks through `sm gate run` where the host has it; 2 keeps the agent working.

    Raises:
        TimeoutExpired: the checks ran unqueued and overran the hook's limit.
    """
    gate = shutil.which("sm")
    if not gate and os.environ.get("HZ_REQUIRE_GATE") == "1":
        print("HZ_REQUIRE_GATE=1 but `sm` is not on PATH, so fast checks would run unqueued.", file=sys.stderr)
        return 2
    if gate:
        limits = ["--timeout", str(GATE_RUNTIME), "--max-wait", str(GATE_MAX_WAIT)]
        command = [gate, "gate", "run", *limits, "--", *command]
    try:
        check = subprocess.run(command, capture_output=True, text=True, check=False, cwd=cwd, timeout=TIMEOUT)
    except subprocess.TimeoutExpired:
        if not gate:
            raise
        print(DEFER, file=sys.stderr)
        return 0
    if gate and check.returncode == GAVE_UP:
        print(DEFER, file=sys.stderr)
        return 0
    if check.returncode != 0:
        tail = "\n".join((check.stdout + check.stderr).splitlines()[-60:])
        print(f"Fast checks fail; fix them before finishing:\n{tail}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
