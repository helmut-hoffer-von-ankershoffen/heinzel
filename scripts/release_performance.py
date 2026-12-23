# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
"""Measure a candidate beside today's Stable on one Mac, and say whether a person would notice it as worse (ADR 0114).

  release_performance.py --version X.Y.Z --stable X.Y.Z --commit SHA --wheel-sha256 DIGEST

It installs the published standard app of each version, by digest, into a Python environment of its own in a temporary
folder, and lets `scripts/perf_bench.py` run both side by side in its sandboxes: the same machine, the same minutes, the
same quiet window. There are no fixed limits: Stable, measured in the same run, is the limit. Each number is the median
of PASSES runs.

`performance.json` is a proof of `scripts/release_promote.py`, which asks `judge` again. Exit 0 not worse, 1 worse or
not measured.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import statistics
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Mapping

CORE = "https://github.com/helmut-hoffer-von-ankershoffen/heinzel/releases/download"
APPS = "https://github.com/helmut-hoffer-von-ankershoffen/heinzel-plugins/releases/download"
RESULT = Path("performance.json")
"""The one file it writes, in the directory it is started in."""
PASSES, ROUNDS, QUIET_SECONDS = 3, 10, 240
TOLERANCE = 1.10
METRICS = {
    "cli_start_ms": ("Start of the command line", "ms", 0.0),
    "daemon_cpu_pct": ("CPU of the background service while quiet", "%", 0.2),
    "daemon_footprint_mb": ("Memory of the background service", "MB", 0.0),
    "web_footprint_mb": ("Memory of the web server", "MB", 0.0),
}
"""By the names of scripts/perf_bench.py: what it is, its unit, and the difference that is noise whatever the ratio.

A quiet service uses a fraction of a percent of one core; there, a tenth more of almost nothing is no finding."""
KEPT_VARIABLES = ("LANG", "LOGNAME", "PATH", "SHELL", "TMPDIR", "USER", "UV_CACHE_DIR")
INSTALL_SECONDS = 900


class NotMeasuredError(RuntimeError):
    """There is no result: the reason is in the message."""


def _number(value: object) -> float:
    """The measured number; -1, which no metric can be, for anything else."""
    return float(value) if isinstance(value, int | float) and not isinstance(value, bool) else -1.0


def judge(stable: Mapping[str, Any], candidate: Mapping[str, Any]) -> tuple[list[str], list[str]]:
    """The metrics that were not measured, and those where `candidate` is worse than `stable`, in words.

    Worse is more than TOLERANCE times Stable's number and more than the metric's noise above it.
    """
    missing, worse = [], []
    for name, (words, unit, noise) in METRICS.items():
        old, new = _number(stable.get(name)), _number(candidate.get(name))
        # A quiet service can really use nothing; memory and time can not.
        if not all(value > 0 or (noise and value == 0) for value in (old, new)):
            missing.append(name)
        elif new > old * TOLERANCE and new - old > noise:
            worse.append(f"{words}: {old:g} to {new:g} {unit}")
    return missing, worse


def exact(version: str) -> str:
    """`version` written again from its numbers: X.Y.Z or X.Y.ZrcN, so nothing else can reach a command line.

    Raises:
        NotMeasuredError: It is no such version.
    """
    match = re.fullmatch(r"(\d{1,6})\.(\d{1,6})\.(\d{1,6})(?:rc(\d{1,6}))?", version, re.ASCII)
    if match is None:
        msg = f"{version!r} is no version X.Y.Z or X.Y.ZrcN"
        raise NotMeasuredError(msg)
    major, minor, patch, candidate = (None if part is None else int(part) for part in match.groups())
    return f"{major}.{minor}.{patch}" + ("" if candidate is None else f"rc{candidate}")


def exact_digest(digest: str) -> str:
    """`digest` written again from its number: 64 hex digits.

    Raises:
        NotMeasuredError: It is no sha256.
    """
    if re.fullmatch(r"[0-9a-f]{64}", digest, re.ASCII) is None:
        msg = "the wheel's sha256 is not 64 hex digits"
        raise NotMeasuredError(msg)
    return f"{int(digest, 16):064x}"


def run(command: list[str], env: dict[str, str], seconds: float) -> str:
    """One command; its output.

    Raises:
        NotMeasuredError: It failed or took too long.
    """
    print("$", *command, flush=True)
    try:
        done = subprocess.run(command, env=env, capture_output=True, text=True, check=False, timeout=seconds)  # noqa: S603
    except subprocess.TimeoutExpired as error:
        msg = f"{command[0]} took longer than {seconds:g} s"
        raise NotMeasuredError(msg) from error
    if done.returncode:
        msg = f"{' '.join(command[:4])} ended {done.returncode}: {(done.stderr or done.stdout).strip()[-900:]}"
        raise NotMeasuredError(msg)
    return done.stdout


def install(folder: Path, name: str, version: str, source: str) -> Path:
    """The `hz` of the published standard app `version` in its own environment; `source` is where its installer is.

    Raises:
        NotMeasuredError: The installation failed, or another version was installed.
    """
    home = folder / "home"
    home.mkdir(exist_ok=True)
    env = {key: os.environ[key] for key in KEPT_VARIABLES if key in os.environ}
    env |= {"HOME": str(home), "HZ_DESKTOP_ISOLATED": "1", "HZ_UPDATE_CHECK": "false"}
    target = folder / name
    run(["uv", "venv", "--quiet", "--managed-python", "--python", "3.15", str(target)], env, INSTALL_SECONDS)
    profile = f"{APPS}/app-v{version}/standard.json"
    installer = ["uvx", "--managed-python", "--python", "3.15", "--from", source, "hz-install", "--no-tools"]
    run([*installer, "--python", str(target / "bin/python"), "--profile", profile], env, INSTALL_SECONDS)
    shown = run([str(target / "bin/hz"), "--version"], env, 60).split()
    if version not in shown and f"v{version}" not in shown:
        msg = f"{name} is {' '.join(shown)}, not {version}"
        raise NotMeasuredError(msg)
    return target / "bin/hz"


def bounded(name: str, value: float, most: int) -> int:
    """`value` as a whole number from 1 to `most`, so only such a number can reach a command line.

    Raises:
        NotMeasuredError: It is outside.
    """
    number = int(value)
    if not 1 <= number <= most:
        msg = f"{name} is {value:g}, not a number from 1 to {most}"
        raise NotMeasuredError(msg)
    return number


def measure(variants: dict[str, Path], passes: int, rounds: int, quiet: int) -> dict[str, dict[str, float]]:
    """The median of each metric over `passes` runs of the bench, for each variant."""
    bench = Path(__file__).with_name("perf_bench.py")
    command = [sys.executable, "-I", str(bench), "--rounds", str(rounds), "--idle", str(quiet)]
    command += [part for name, hz in variants.items() for part in ("--hz", f"{name}={hz}")]
    reports = [json.loads(run(command, dict(os.environ), 900 + 2 * quiet))["variants"] for _ in range(passes)]
    return {
        name: {metric: round(statistics.median(report[name][metric] for report in reports), 2) for metric in METRICS}
        for name in variants
    }


def summary(result: dict[str, Any], missing: list[str], worse: list[str]) -> str:
    """The result in Markdown for the run's page."""
    lines = [f"## {result['version']} beside Stable {result['from']} on this Mac", "", "| | Stable | Candidate |"]
    lines.append("|---|---|---|")
    for name, (words, unit, _) in METRICS.items():
        values = [result["variants"][side].get(name, "not measured") for side in ("stable", "candidate")]
        lines.append(f"| {words} ({unit}) | {values[0]} | {values[1]} |")
    verdict = "Not worse than Stable." if not missing + worse else ""
    if worse:
        verdict = f"**Worse than Stable** by more than {TOLERANCE - 1:.0%}: {'; '.join(worse)}."
    if missing:
        verdict = f"**Not measured**: {', '.join(missing)}."
    return "\n".join([*lines, "", verdict]) + "\n"


def main(argv: list[str] | None = None) -> int:
    """The command line."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for name in ("--version", "--stable", "--commit", "--wheel-sha256"):
        parser.add_argument(name, required=True)
    parser.add_argument("--passes", type=int, default=PASSES)
    parser.add_argument("--rounds", type=int, default=ROUNDS)
    parser.add_argument("--quiet", type=float, default=QUIET_SECONDS, help="seconds in which nobody asks for anything")
    args = parser.parse_args(argv)
    try:
        version, stable, digest = exact(args.version), exact(args.stable), exact_digest(args.wheel_sha256)
        passes, rounds = bounded("--passes", args.passes, 20), bounded("--rounds", args.rounds, 100)
        quiet = bounded("--quiet", args.quiet, 600)
        wheel = f"{CORE}/v{version}/heinzel-{version}-py3-none-any.whl#sha256={digest}"
        with tempfile.TemporaryDirectory(prefix="heinzel-performance-") as name:
            folder = Path(name).resolve()
            variants = {
                "stable": install(folder, "stable", stable, f"heinzel=={stable}"),
                "candidate": install(folder, "candidate", version, f"heinzel @ {wheel}"),
            }
            measured = measure(variants, passes, rounds, quiet)
    except (NotMeasuredError, OSError, KeyError, ValueError) as error:
        print(f"error: not measured: {error}", file=sys.stderr)
        return 1
    result = {
        "schema": 1,
        "project": "heinzel",
        "version": version,
        "commit": args.commit,
        "wheel_sha256": digest,
        "from": stable,
        "run_id": int(os.environ.get("GITHUB_RUN_ID", "0")),
        "passes": passes,
        "quiet_seconds": quiet,
        "variants": measured,
    }
    RESULT.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    missing, worse = judge(measured["stable"], measured["candidate"])
    text = summary(result, missing, worse)
    print(text)
    if page := os.environ.get("GITHUB_STEP_SUMMARY"):
        with Path(page).open("a", encoding="utf-8") as stream:
            stream.write(text)
    return 1 if missing or worse else 0


if __name__ == "__main__":
    sys.exit(main())
