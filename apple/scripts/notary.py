#!/usr/bin/env python3
# ruff: noqa: T201 - standalone script run by macOS packaging; it reports on stderr
"""Resumable Apple notarization: submit the exact bytes once, record the submission id, wait for that submission.

  submit ZIP --record FILE        submit unless FILE already records these exact bytes (same SHA-256), so a resumed
                                  job never submits again; writes FILE before it returns and prints the id
  wait --record FILE --budget S   wait for the recorded submission: exit 0 when Apple says Accepted, 1 when Invalid or
                                  Rejected (the notary log is printed), 75 when it is still in progress after S seconds
                                  (the record stays, so a later step or job waits for the same submission)

Credentials are passed to notarytool: --keychain-profile NAME [--keychain PATH]. Standard library only: it runs on a
hosted macOS runner with the system Python.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

PENDING = 75
ACCEPTED = "Accepted"
FAILED = frozenset({"Invalid", "Rejected"})
WAITING = frozenset({"In Progress"})
SUBMISSION = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
DIGEST = re.compile(r"[0-9a-f]{64}")
XCRUN = "/usr/bin/xcrun"
SUBMIT_TIMEOUT = 1800
INFO_TIMEOUT = 120
RETRY_SECONDS = 30
DEFAULT_SLICE = 600


class NotaryError(Exception):
    """Notarization cannot continue; the message says why."""


@dataclass(frozen=True)
class Result:
    """One finished command."""

    rc: int
    out: str = ""
    err: str = ""


def run_command(argv: Sequence[str], timeout: float) -> Result:
    """Run one command without a shell; a timeout is a failed result, never an exception."""
    try:
        done = subprocess.run(list(argv), capture_output=True, text=True, timeout=timeout, check=False)  # noqa: S603 - fixed tools
    except subprocess.TimeoutExpired:
        return Result(124, "", f"{argv[0]} timed out")
    return Result(done.returncode, done.stdout, done.stderr)


def digest(path: Path) -> str:
    """The SHA-256 of one file."""
    sha = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            sha.update(chunk)
    return sha.hexdigest()


def load_record(path: Path) -> dict[str, Any] | None:
    """The recorded submission, or None when there is none.

    Raises:
        NotaryError: The record exists but is malformed.
    """
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        msg = f"unreadable notary record {path.name}"
        raise NotaryError(msg) from exc
    if (
        not isinstance(data, dict)
        or data.get("schema") != 1
        or not SUBMISSION.fullmatch(str(data.get("id", "")))
        or not DIGEST.fullmatch(str(data.get("sha256", "")))
        or not isinstance(data.get("status"), str)
    ):
        msg = f"malformed notary record {path.name}"
        raise NotaryError(msg)
    return data


def save_record(path: Path, record: dict[str, Any]) -> None:
    """Write the record atomically, so a killed job never leaves half a submission id."""
    partial = path.with_name(path.name + ".tmp")
    partial.write_text(json.dumps(record, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    Path(partial).replace(path)


def credentials(profile: str, keychain: str = "") -> list[str]:
    """The notarytool credential arguments."""
    args = ["--keychain-profile", profile]
    if keychain:
        args += ["--keychain", keychain]
    return args


def parse(result: Result, what: str) -> dict[str, Any]:
    """The JSON object notarytool printed.

    Raises:
        NotaryError: The command failed or printed no JSON object.
    """
    if result.rc:
        msg = f"notarytool {what} exited {result.rc}: {(result.err or result.out).strip()[-300:]}"
        raise NotaryError(msg)
    try:
        data = json.loads(result.out)
    except ValueError as exc:
        msg = f"notarytool {what} printed no JSON"
        raise NotaryError(msg) from exc
    if not isinstance(data, dict):
        msg = f"notarytool {what} printed no JSON object"
        raise NotaryError(msg)
    return data


def submit(archive: Path, record_path: Path, creds: Sequence[str], run: Callable[..., Result] = run_command) -> str:
    """Submit the archive once and record the submission before anything waits for it.

    Raises:
        NotaryError: The record belongs to other bytes, or Apple returned no submission id.
    """
    sha = digest(archive)
    known = load_record(record_path)
    if known is not None:
        if known["sha256"] != sha:
            msg = "the notary record belongs to other bytes; refusing to submit a second build"
            raise NotaryError(msg)
        if known["status"] not in FAILED:
            print(f"notary: resuming submission {known['id']} ({known['status']})", file=sys.stderr)
            return str(known["id"])
        msg = f"submission {known['id']} of these bytes ended {known['status']}; sign a fixed build"
        raise NotaryError(msg)
    argv = [XCRUN, "notarytool", "submit", str(archive), *creds, "--no-wait", "--output-format", "json"]
    data = parse(run(argv, SUBMIT_TIMEOUT), "submit")
    submission = str(data.get("id", ""))
    if not SUBMISSION.fullmatch(submission):
        msg = "notarytool submit returned no submission id"
        raise NotaryError(msg)
    now = datetime.now(timezone.utc)  # noqa: UP017 - Apple system Python may predate datetime.UTC
    stamp = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    save_record(
        record_path,
        {
            "schema": 1,
            "id": submission,
            "sha256": sha,
            "name": archive.name,
            "status": "In Progress",
            "submitted": stamp,
        },
    )
    print(f"notary: submitted {archive.name} as {submission}", file=sys.stderr)
    return submission


def current_status(submission: str, creds: Sequence[str], run: Callable[..., Result]) -> str:
    """Apple's status of the submission; a failed read (a network blip) counts as still in progress."""
    info = run([XCRUN, "notarytool", "info", submission, *creds, "--output-format", "json"], INFO_TIMEOUT)
    try:
        return str(parse(info, "info").get("status", ""))
    except NotaryError as exc:
        print(f"notary: {exc}", file=sys.stderr)
        return "In Progress"


def wait(  # noqa: PLR0913 - the clock and runner are injected for tests
    record_path: Path,
    creds: Sequence[str],
    budget: float,
    *,
    slice_seconds: float = DEFAULT_SLICE,
    run: Callable[..., Result] = run_command,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> int:
    """Wait at most `budget` seconds for the recorded submission; 0 Accepted, 1 refused, 75 still in progress.

    Raises:
        NotaryError: There is no record, or Apple reports a status this script does not know.
    """
    record = load_record(record_path)
    if record is None:
        msg = "no notary record to wait for"
        raise NotaryError(msg)
    submission = str(record["id"])
    deadline = clock() + budget
    while True:
        remaining = deadline - clock()
        waited = None
        if remaining > 0:
            step = min(slice_seconds, remaining)
            waited = run(
                [XCRUN, "notarytool", "wait", submission, *creds, "--timeout", str(max(1, int(step)))],
                step + INFO_TIMEOUT,
            )
        status = current_status(submission, creds, run)
        if status != record["status"]:
            record["status"] = status
            save_record(record_path, record)
        if status == ACCEPTED:
            print(f"notary: submission {submission} Accepted", file=sys.stderr)
            return 0
        if status in FAILED:
            log = run([XCRUN, "notarytool", "log", submission, *creds], INFO_TIMEOUT)
            print(log.out or log.err, file=sys.stderr)
            print(f"notary: submission {submission} ended {status}", file=sys.stderr)
            return 1
        if status not in WAITING:
            msg = f"unknown notary status {status!r} for {submission}"
            raise NotaryError(msg)
        if deadline - clock() <= 0:
            print(f"notary: submission {submission} still In Progress; resume waiting for it", file=sys.stderr)
            return PENDING
        if waited is None or waited.rc:  # notarytool wait failed fast: do not spin on it
            sleep(min(RETRY_SECONDS, max(0.0, deadline - clock())))


def main(argv: Sequence[str] | None = None) -> int:
    """The command line."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("submit", "wait"):
        cmd = sub.add_parser(name)
        if name == "submit":
            cmd.add_argument("archive", type=Path)
        else:
            cmd.add_argument("--budget", type=float, required=True)
            cmd.add_argument("--slice", type=float, default=DEFAULT_SLICE)
        cmd.add_argument("--record", type=Path, required=True)
        cmd.add_argument("--keychain-profile", required=True)
        cmd.add_argument("--keychain", default="")
    args = parser.parse_args(argv)
    creds = credentials(args.keychain_profile, args.keychain)
    try:
        if args.command == "submit":
            print(submit(args.archive, args.record, creds))
            return 0
        return wait(args.record, creds, args.budget, slice_seconds=args.slice)
    except NotaryError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
