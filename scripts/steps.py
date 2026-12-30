# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
"""Run named steps quietly: one line per passing step, the failures and the tail of the output of a failing one.

Make targets call this so that people and agents read `✓ lint 3.1s` instead of pages of tool output, and so that a
failure is never hidden behind a pipe: the exit code is the failing step's.

A step prefixed with `&` runs concurrently with the step before it, so `"a=…" "&b=…" "&c=…" "d=…"` runs a, b and c
together, then d. Results print in the declared order; the first failure cancels the rest of its group and stops.
`STEPS_KEEP_GOING=1` lets every step finish and reports all failures in one pass (the pre-push hook sets it).
Every step is killed after `STEP_TIMEOUT` seconds (default 600). `VERBOSE=1` runs everything in order and streams.
Every finished step prints its duration, and warns when it took over 85 percent of its cap: the smaller of
`STEP_TIMEOUT` and the one `--session-timeout` of its command.

Of a failing pytest the errors and failures come first with their tracebacks, of bounded length; the list of its skipped
tests is left out.
The last line of a failed test run says why it ended, how far it came and which tests were running then, also when it
was killed: tests/_running.py keeps that in the file named by `STEPS_RUNNING`.

Usage: uv run --script scripts/steps.py "name=command" ["&name=command" ...]
"""

import contextlib
import json
import os
import re
import shlex
import signal
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from typing import IO

TAIL = 40
FAILURE_LINES = 240  # for the tracebacks of all failures together
LEAST_LINES = 24  # for one of them; what then finds no room is only counted, its name stands in pytest's summary
WIDTH = 500
POLL = 0.05
STOP_GRACE = 0.5
REAP_TIMEOUT = 2.0
WARN_SHARE = 0.85
SESSION_TIMEOUT = re.compile(r"--session-timeout=(\d+)")
ANSI = re.compile(r"\x1b\x5b[0-9;?]*[A-Za-z]")  # \x5b is `[`: written out so Copier sees none of its delimiters
SECTION = re.compile(r"=+ (.+) =+")  # pytest's headings
FAILED_SECTIONS = {"ERRORS", "FAILURES"}
FAILURE = re.compile(r"_{3,} .+ _{3,}|_ .+ _")  # the heading of one failure; a long name leaves one underscore
CAPTURED = re.compile(r"-+ Captured .+ -+")
SKIPPED = re.compile(r"SKIPPED \[\d+\] ")
# `uv run --script` points VIRTUAL_ENV at this script's own environment; steps run project commands (`uv run ...`),
# which would warn on every step that it doesn't match the project's .venv.
ENV = {key: value for key, value in os.environ.items() if key != "VIRTUAL_ENV"} | {
    "NO_COLOR": "1",
    "FORCE_COLOR": "",
    "UV_NO_PROGRESS": "1",
}


def failures_of(lines: list[str]) -> tuple[list[list[str]], list[str]]:
    """Pytest's errors and failures, each with its heading, and the other lines without the skipped tests."""
    failures: list[list[str]] = []
    others: list[str] = []
    seen = inside = False
    for line in lines:
        if section := SECTION.fullmatch(line):
            inside = False
            seen = seen or section.group(1) in FAILED_SECTIONS
            if section.group(1) not in FAILED_SECTIONS:
                others.append(line)
        elif seen and FAILURE.fullmatch(line) and set(line) != {"_", " "}:
            inside = True
            failures.append([line])
        elif inside:
            failures[-1].append(line)
        elif not SKIPPED.match(line):
            others.append(line)
    return failures, others


def shortened(lines: list[str], most: int) -> list[str]:
    """At most `most` lines: the beginning and, longer, the end, where a traceback says what went wrong."""
    if len(lines) <= most:
        return lines
    first = most // 4
    last = most - first - 1
    return [*lines[:first], f"… {len(lines) - first - last} lines left out", *lines[-last:]]


def tracebacks(failures: list[list[str]]) -> list[str]:
    """The failures one after the other, so many lines of each that all find room."""
    shown = failures[: FAILURE_LINES // LEAST_LINES]
    result: list[str] = []
    for index, failure in enumerate(shown):
        most = (FAILURE_LINES - len(result)) // (len(shown) - index)  # what a short one leaves goes to the next ones
        captured = next((at for at, line in enumerate(failure) if CAPTURED.fullmatch(line)), len(failure))
        output = shortened(failure[captured:], most // 3)
        result += [*shortened(failure[:captured], most - len(output)), *output]
    if len(failures) > len(shown):
        result.append(f"… {len(failures) - len(shown)} more failures")
    return [line if len(line) <= WIDTH else f"{line[:WIDTH]}…" for line in result]


@dataclass
class Step:
    """A named shell command and, once started, its process."""

    name: str
    command: str
    output: IO[str] = field(default_factory=lambda: tempfile.TemporaryFile("w+", errors="replace"))  # noqa: SIM115 - lives as long as the step
    running: IO[bytes] | None = None
    process: subprocess.Popen[str] | None = None
    started: float = 0.0
    seconds: float = 0.0
    code: int | None = None
    note: str = ""

    def start(self, *, verbose: bool = False) -> None:
        """Start the command in its own process group, so cancelling it also stops what it spawned."""
        self.started = time.monotonic()
        self.running = tempfile.NamedTemporaryFile()  # noqa: SIM115 - lives as long as the step
        self.process = subprocess.Popen(  # noqa: S602 - commands come from the Makefile
            self.command,
            shell=True,
            env=ENV | {"STEPS_RUNNING": self.running.name},
            stdout=None if verbose else self.output,
            stderr=None if verbose else subprocess.STDOUT,
            start_new_session=True,
            text=True,
        )

    def poll(self, timeout: float) -> bool:
        """Whether the step has finished; kills it once it runs longer than `timeout`."""
        if self.code is not None or self.process is None:
            return self.code is not None
        self.seconds = time.monotonic() - self.started
        if (code := self.process.poll()) is not None:
            self.code = code
        elif self.seconds > timeout:
            self.stop(f"timed out after {timeout:.0f}s", code=124)
        return self.code is not None

    def stop(self, note: str, code: int = -1) -> None:
        """Stop this step's owned process group; 124 marks a timeout."""
        stop_steps([self], note, code)

    def warn_near_cap(self, timeout: float) -> None:
        """Say so while a passing step still has some room, before its cap ends a run with exit 124."""
        sessions = SESSION_TIMEOUT.findall(self.command)
        cap = min(timeout, float(sessions[0])) if len(sessions) == 1 else timeout
        if self.process is None or self.note == "cancelled" or self.seconds <= WARN_SHARE * cap:
            return
        prefix = "::warning::" if os.environ.get("GITHUB_ACTIONS") == "true" else "WARNING: "
        print(f"{prefix}{self.name} took {self.seconds:.0f}s, over {WARN_SHARE:.0%} of its {cap:.0f}s cap", flush=True)

    def why(self) -> str:
        """Why a test run ended, how far it came and which tests ran at that moment; empty for any other command."""
        try:
            said = json.loads(self.running.read() if self.running else b"")
        except ValueError:
            return ""
        code = self.code or 0
        killed = -code if code < 0 else code - 128  # uv passes the end of its child on as 128 and the signal
        reason = self.note or said["stopped"] or f"exit code {code}"
        if not self.note and killed in set(signal.Signals):
            reason = f"killed by {signal.Signals(killed).name}"
        went = f"; went wrong: {', '.join(said['wrong'])}" if said["wrong"] else ""
        now = f"running: {', '.join(said['running'])}" if said["running"] else f"the last one: {said['last'] or 'none'}"
        return f"  {self.name} ended: {reason}; {said['done']} of {said['total']} tests had run{went}; {now}"

    def report(self) -> None:
        """One line; for a failure also what failed in pytest, and the tail of the output."""
        if self.process is None:
            print(f"- {self.name} cancelled", flush=True)
            return
        mark = "✓" if self.code == 0 else "✗" if self.note != "cancelled" else "-"
        print(f"{mark} {self.name} {self.seconds:.1f}s{f' ({self.note})' if self.note else ''}", flush=True)
        if self.code and self.note != "cancelled":
            self.output.seek(0)
            lines = ANSI.sub("", self.output.read()).rstrip().splitlines()
            failures, others = failures_of(lines)
            shown = [*tracebacks(failures), *others[-TAIL:]]
            if (hidden := len(lines) - len(shown)) > 0:
                print(f"  … {hidden} other lines; rerun with VERBOSE=1 or run: {self.command}")
            if shown:
                print("\n".join(f"  {line}" for line in shown), flush=True)
            if why := self.why():
                print(why, flush=True)


def groups(argv: list[str]) -> list[list[Step]]:
    """Parse the arguments into groups of steps that run together.

    Raises:
        ValueError: If an argument is not `name=command`.
    """
    result: list[list[Step]] = []
    for arg in argv:
        concurrent = arg.startswith("&")
        name, _, command = arg.removeprefix("&").partition("=")
        if not command:
            msg = f"Not a step (want name=command): {shlex.quote(arg)}"
            raise ValueError(msg)
        if concurrent and result:
            result[-1].append(Step(name, command))
        else:
            result.append([Step(name, command)])
    return result


class Interruption:
    """Record the first termination signal without interrupting process creation or cleanup."""

    def __init__(self) -> None:
        """Start with no termination request."""
        self.signum = 0

    def receive(self, signum: int, _frame: object) -> None:
        """Record only the first termination signal."""
        if not self.signum:
            self.signum = signum

    def exit_code(self) -> int:
        """Return a conventional signal exit code, or zero if not interrupted."""
        return 128 + self.signum if self.signum else 0


def stop_steps(steps: list[Step], note: str, code: int = -1) -> None:
    """Stop only unreaped owned child process groups, then reap each with a deadline."""
    active = [step for step in steps if step.process is not None and step.process.returncode is None]
    for step in active:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(step.process.pid, signal.SIGTERM)  # type: ignore[union-attr]
    if active:
        # Keep each direct child unreaped while signalling, so its process-group ID cannot be reused.
        time.sleep(STOP_GRACE)
    for step in active:
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(step.process.pid, signal.SIGKILL)  # type: ignore[union-attr]
    for step in active:
        try:
            step.process.wait(timeout=REAP_TIMEOUT)  # type: ignore[union-attr]
        except subprocess.TimeoutExpired:
            print(f"Could not confirm that {step.name} stopped.", file=sys.stderr, flush=True)
        step.code, step.note = code, note


def start_group(group: list[Step], interruption: Interruption, *, verbose: bool) -> None:
    """Start every step of the group, unless a termination signal arrived first."""
    for step in group:
        if interruption.signum:
            return
        if verbose:
            print(f"--- {step.name}: {step.command}", flush=True)
        step.start(verbose=verbose)


def report_finished(group: list[Step], reported: int, timeout: float) -> int:
    """Report the finished steps in declared order, and return how many have been reported.

    Streamed (`VERBOSE`) steps have no captured output, so their report is the result and duration line alone.
    """
    while reported < len(group) and group[reported].code is not None:
        group[reported].report()
        group[reported].warn_near_cap(timeout)
        reported += 1
    return reported


def run_group(
    group: list[Step], timeout: float, interruption: Interruption, *, verbose: bool = False, keep_going: bool = False
) -> int:
    """Run owned steps together and cancel their process groups on failure or termination."""
    try:
        start_group(group, interruption, verbose=verbose)
        reported = 0
        while reported < len(group):
            if interruption.signum:
                stop_steps(group, "interrupted", 128 + interruption.signum)
                return 128 + interruption.signum
            for step in group:
                step.poll(timeout)
            if not keep_going and any(step.code for step in group):
                stop_steps([step for step in group if step.code is None], "cancelled")
            reported = report_finished(group, reported, timeout)
            time.sleep(POLL)
        return next((step.code for step in group if step.code and step.note != "cancelled"), 0) or 0
    except BaseException:
        stop_steps(group, "interrupted")
        raise


def report_unrun(groups_after: list[list[Step]]) -> None:
    """Name the steps that did not run because an earlier group failed."""
    for step in (step for group in groups_after for step in group):
        step.report()


def run_plan(execution: list[list[Step]], timeout: float, interruption: Interruption, *, verbose: bool) -> int:
    """Run the groups in order; the first failure stops them, or with `STEPS_KEEP_GOING` every group runs."""
    keep_going = os.environ.get("STEPS_KEEP_GOING", "") not in {"", "0"}
    first_failure = 0
    for index, group in enumerate(execution):
        code = (
            0
            if interruption.signum
            else run_group(group, timeout, interruption, verbose=verbose, keep_going=keep_going)
        )
        if interruption.signum:
            return interruption.exit_code()
        if not code:
            continue
        first_failure = first_failure or code
        if not keep_going:
            if not verbose:
                report_unrun(execution[index + 1 :])
            return code
    return first_failure


def main(argv: list[str]) -> int:
    """Run groups in order, stopping their owned children on SIGINT or SIGTERM."""
    try:
        plan = groups(argv)
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 2
    timeout = float(os.environ.get("STEP_TIMEOUT", "600"))
    interruption = Interruption()
    handlers = {sig: signal.signal(sig, interruption.receive) for sig in (signal.SIGINT, signal.SIGTERM)}
    try:
        verbose = os.environ.get("VERBOSE", "") not in {"", "0"}
        singles = ([step] for group in plan for step in group)  # one group per step, streamed in order
        execution = list(singles) if verbose else plan
        return run_plan(execution, timeout, interruption, verbose=verbose)
    finally:
        for sig, handler in handlers.items():
            signal.signal(sig, handler)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
