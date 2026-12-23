# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
"""Find the tests that will fail on another day, before that day comes (.github/workflows/moved-clock.yml).

    python scripts/moved_clock.py run DAYS LEVEL      run the unit or integration level with the clock moved on by DAYS
    python scripts/moved_clock.py report FILE...      put the findings of several runs into one GitHub issue

A test that reads a sample file with a date passes until that date is a day, a month or a year old; then it fails on
every head at once, and nobody has changed anything (channel_file_test.py, 23 December 2026).

`run` moves the clock of the whole machine for the programs that start from then on: a small library (CODE) that
/etc/ld.so.preload puts into each of them. So it reaches the tests' subprocesses too, also those that get an environment
of their own: Python, git, node, uv, sh. File times move along, as a program sees them. It works on a disposable Linux
runner only, and takes itself out again. A test that fails is run twice more, by itself: with the moved clock, and
with the real one. Only one that fails, fails again and passes today is a finding.

**What it cannot reach**: statically linked programs (gh, and others written in Go), the kernel (a process's birth in
/proc) and other machines. A test that compares one of those with the clock fails here though it is right; it is named
in KNOWN with its reason. A test that asks a server on the internet fails too, once the server's certificate has ended:
it should not ask one. What a test must download, its setup fetches before the clock moves (FETCHED).
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterator

ROOT = Path(__file__).resolve().parents[1]
REPORTS = ROOT / "reports" / "moved-clock"
PRELOAD, SETTINGS = Path("/etc/ld.so.preload"), Path("/etc/heinzel-moved-clock")
LIBRARY = Path("/usr/local/lib/heinzel-moved-clock.so")
DAYS = (2, 40, 400)
LEVELS = ("unit", "integration")
REPOSITORY = "helmut-hoffer-von-ankershoffen/heinzel"
SLACK = 600
"""Seconds by which the moved clock may miss its day: the time between two looks at it."""
LONGEST = 60_000
"""Characters of the issue's list: GitHub takes 65,536 for the whole text."""
TITLE = "Tests that will fail on another day"
WHY = "These tests pass today and fail with the clock moved on. On that day they turn every head red at once."
WHAT_TO_DO = (
    "Give the test its own clock, or read a dated sample at the moment it was written. `scripts/moved_clock.py` says "
    "how the clock is moved and what it cannot reach. This text is written anew every day, and the issue closes itself "
    "once nothing is left."
)
BIRTH = "reads a process's birth from /proc, where the clock of the kernel stands"
LEFT_AT_WORK = "tests/unit/modules/system/daemon/left_at_work_test.py"
KNOWN = {
    f"{LEFT_AT_WORK}::test_a_change_goes_on_as_long_as_its_uv_does": BIRTH,
    f"{LEFT_AT_WORK}::test_a_script_that_called_hz_and_goes_on_holds_nothing": BIRTH,
    f"{LEFT_AT_WORK}::test_what_hangs_holds_the_jobs_for_a_quarter_of_an_hour_at_most": BIRTH,
    "tests/unit/modules/daemon_abandoned_mutation_test.py::"
    "test_the_start_of_a_process_is_read_and_a_missing_one_is_unknown": BIRTH,
}
"""Each `file::test` that compares the clock with something the moved clock cannot reach, and what that is. Never a
whole file: a new test in it would never be reported."""
FETCHED = {
    "integration": [
        "tests/integration/auto_update_real_uv_test.py::test_real_uv_moves_to_a_managed_newer_python_the_release_needs",
    ],
}
"""By level, a test for each download that setups keep in a cache: here the Python build that uv installs. The servers'
certificates of today have ended in 400 days, and the servers will have new ones by then."""


class ClockError(Exception):
    """The clock cannot be moved, or the tests did not run: nothing is known then."""


# ------------------------------------------------------------------------------------------------ the moved clock
CODE = r"""
#define _GNU_SOURCE
#include <fcntl.h>
#include <pthread.h>
#include <semaphore.h>
#include <dlfcn.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/syscall.h>
#include <sys/time.h>
#include <time.h>
#include <unistd.h>
#include <utime.h>
#undef stat64
#undef lstat64
#undef fstat64
#undef fstatat64

static long ahead; /* seconds, read once when a program starts: no variable, no lock, no race of threads */

__attribute__((constructor)) static void read_offset(void) {
    char text[32] = {0};
    int file = syscall(SYS_openat, AT_FDCWD, "SETTINGS", O_RDONLY | O_CLOEXEC);
    if (file < 0) return;
    if (syscall(SYS_read, file, text, sizeof text - 1) > 0) ahead = strtol(text, 0, 10);
    syscall(SYS_close, file);
}

/* The clocks. */
int clock_gettime(clockid_t id, struct timespec *at) {
    int result = syscall(SYS_clock_gettime, id, at);
    if (!result && (id == CLOCK_REALTIME || id == CLOCK_REALTIME_COARSE || id == CLOCK_TAI)) at->tv_sec += ahead;
    return result;
}
int timespec_get(struct timespec *at, int base) { return clock_gettime(CLOCK_REALTIME, at) ? 0 : base; }
int gettimeofday(struct timeval *restrict at, void *restrict zone) {
    struct timespec now;
    (void)zone;
    clock_gettime(CLOCK_REALTIME, &now);
    at->tv_sec = now.tv_sec, at->tv_usec = now.tv_nsec / 1000;
    return 0;
}
time_t time(time_t *at) {
    struct timespec now;
    clock_gettime(CLOCK_REALTIME, &now);
    if (at) *at = now.tv_sec;
    return now.tv_sec;
}

/* Waiting until a time of day: the kernel's clock has not moved. A time since the start of the machine is small. */
static const struct timespec *back(const struct timespec *until, struct timespec *real) {
    if (!until || until->tv_sec < 1000000000L) return until;
    *real = *until;
    real->tv_sec -= ahead;
    return real;
}
#define NEXT(name) static __typeof__(&name) next; if (!next) next = (__typeof__(&name))dlsym(RTLD_NEXT, #name)
int pthread_cond_timedwait(pthread_cond_t *restrict c, pthread_mutex_t *restrict m, const struct timespec *restrict u) {
    struct timespec real;
    NEXT(pthread_cond_timedwait);
    return next(c, m, back(u, &real));
}
int pthread_mutex_timedlock(pthread_mutex_t *restrict m, const struct timespec *restrict u) {
    struct timespec real;
    NEXT(pthread_mutex_timedlock);
    return next(m, back(u, &real));
}
int sem_timedwait(sem_t *restrict s, const struct timespec *restrict u) {
    struct timespec real;
    NEXT(sem_timedwait);
    return next(s, back(u, &real));
}

/* File times: a program finds a file as old as it is. */
static int moved(int result, struct stat *s) {
    if (!result) s->st_atim.tv_sec += ahead, s->st_mtim.tv_sec += ahead, s->st_ctim.tv_sec += ahead;
    return result;
}
int fstatat(int d, const char *restrict p, struct stat *restrict s, int f) {
    return moved(syscall(SYS_newfstatat, d, p, s, f), s);
}
int stat(const char *restrict p, struct stat *restrict s) { return fstatat(AT_FDCWD, p, s, 0); }
int lstat(const char *restrict p, struct stat *restrict s) { return fstatat(AT_FDCWD, p, s, AT_SYMLINK_NOFOLLOW); }
int fstat(int d, struct stat *s) { return moved(syscall(SYS_fstat, d, s), s); }
int stat64(const char *restrict p, struct stat64 *restrict s) { return stat(p, (struct stat *)s); }
int lstat64(const char *restrict p, struct stat64 *restrict s) { return lstat(p, (struct stat *)s); }
int fstat64(int d, struct stat64 *s) { return fstat(d, (struct stat *)s); }
int fstatat64(int d, const char *restrict p, struct stat64 *restrict s, int f) {
    return fstatat(d, p, (struct stat *)s, f);
}
/* The same by the names that programs built for an older glibc call, uv's Python among them. */
int __xstat(int v, const char *p, struct stat *s) { return (void)v, stat(p, s); }
int __lxstat(int v, const char *p, struct stat *s) { return (void)v, lstat(p, s); }
int __fxstat(int v, int d, struct stat *s) { return (void)v, fstat(d, s); }
int __fxstatat(int v, int d, const char *p, struct stat *s, int f) { return (void)v, fstatat(d, p, s, f); }
int __xstat64(int v, const char *p, struct stat *s) { return (void)v, stat(p, s); }
int __lxstat64(int v, const char *p, struct stat *s) { return (void)v, lstat(p, s); }
int __fxstat64(int v, int d, struct stat *s) { return (void)v, fstat(d, s); }
int __fxstatat64(int v, int d, const char *p, struct stat *s, int f) { return (void)v, fstatat(d, p, s, f); }
int statx(int d, const char *restrict p, int f, unsigned mask, struct statx *restrict s) {
    int result = syscall(SYS_statx, d, p, f, mask, s);
    if (!result) {
        s->stx_atime.tv_sec += ahead, s->stx_mtime.tv_sec += ahead, s->stx_ctime.tv_sec += ahead;
        if (s->stx_btime.tv_sec) s->stx_btime.tv_sec += ahead;
    }
    return result;
}
static int date(int d, const char *p, const struct timespec *given, int f) {
    struct timespec real[2];
    if (given)
        for (int i = 0; i < 2; i++) {
            real[i] = given[i];
            if (given[i].tv_nsec != UTIME_NOW && given[i].tv_nsec != UTIME_OMIT) real[i].tv_sec -= ahead;
        }
    return syscall(SYS_utimensat, d, p, given ? real : 0, f);
}
static int date_us(int d, const char *p, const struct timeval *given, int f) {
    struct timespec fine[2];
    for (int i = 0; given && i < 2; i++) fine[i].tv_sec = given[i].tv_sec, fine[i].tv_nsec = given[i].tv_usec * 1000;
    return date(d, p, given ? fine : 0, f);
}
int utimensat(int d, const char *p, const struct timespec t[2], int f) { return date(d, p, t, f); }
int futimens(int d, const struct timespec t[2]) { return date(d, 0, t, 0); }
int utimes(const char *p, const struct timeval t[2]) { return date_us(AT_FDCWD, p, t, 0); }
int lutimes(const char *p, const struct timeval t[2]) { return date_us(AT_FDCWD, p, t, AT_SYMLINK_NOFOLLOW); }
int futimes(int d, const struct timeval t[2]) { return date_us(d, 0, t, 0); }
int utime(const char *p, const struct utimbuf *t) {
    struct timeval both[2] = {{t ? t->actime : 0, 0}, {t ? t->modtime : 0, 0}};
    return date_us(AT_FDCWD, p, t ? both : 0, 0);
}
"""


def build() -> None:
    """Compile the clock and put it at LIBRARY.

    Not libfaketime: Ubuntu's 0.9.10 breaks Python's `time.sleep`, and 0.9.14 reads the environment whenever a thread
    waits, which crashed a test worker while another thread changed it.
    """
    with tempfile.TemporaryDirectory() as folder:
        source, made = Path(folder) / "clock.c", Path(folder) / "clock.so"
        source.write_text(CODE.replace("SETTINGS", str(SETTINGS)), encoding="utf-8")
        command = ["cc", "-shared", "-fPIC", "-O2", "-Wall", "-o", str(made), str(source), "-ldl"]
        subprocess.run(command, check=True, timeout=120)  # noqa: S603
        _root("install", "-m", "0755", str(made), str(LIBRARY))


def _root(*command: str, text: str | None = None) -> None:
    subprocess.run(  # noqa: S603
        ["sudo", *command],  # noqa: S607
        input=text,
        text=True,
        check=True,
        stdout=subprocess.DEVNULL,
        timeout=60,
    )


def _clock() -> tuple[int, int]:
    """The time that a new program without any environment sees, and how old it finds a file it dated 100 s back."""
    code = (
        "import os, tempfile, time; now = int(time.time()); file = tempfile.mkstemp()[1]; "
        "os.utime(file, (now - 100, now - 100)); print(now, int(now - os.stat(file).st_mtime)); os.unlink(file)"
    )
    told = subprocess.check_output([sys.executable, "-I", "-c", code], env={}, text=True, timeout=60)  # noqa: S603
    now, age = told.split()
    return int(now), int(age)


@contextlib.contextmanager
def moved(days: int) -> Iterator[None]:
    """Every program that starts in here believes that it is `days` days later.

    Raises:
        ClockError: This is no disposable Linux machine, or the clock did not move.
    """
    if platform.system() != "Linux" or os.environ.get("HZ_DISPOSABLE_CLOCK") != "1":
        msg = "this moves the clock of the whole machine: only on a disposable Linux runner, HZ_DISPOSABLE_CLOCK=1"
        raise ClockError(msg)
    if not LIBRARY.is_file():
        build()
    before, _ = _clock()
    try:
        _root("tee", str(SETTINGS), text=f"{days * 86400}\n")
        _root("tee", str(PRELOAD), text=f"{LIBRARY}\n")
        after, age = _clock()
        if abs(after - before - days * 86400) > SLACK or age != 100:  # noqa: PLR2004 - as `_clock` dates its file
            msg = f"the clock moved by {after - before} s, not {days} days; a file dated 100 s back is {age} s old"
            raise ClockError(msg)
        yield
    finally:
        _root("rm", "-f", str(PRELOAD), str(SETTINGS))


# ------------------------------------------------------------------------------------------------ running
def pytest(level: str, name: str, tests: list[str] | None = None, *options: str) -> list[str]:
    """The node ids that failed, of the whole level or of `tests`.

    Raises:
        ClockError: pytest did not come to an end.
    """
    cache = REPORTS / f"cache-{name}"
    shutil.rmtree(cache, ignore_errors=True)  # what an earlier run remembered as failed
    command = [sys.executable, "-m", "pytest", "-m", f"({level}) and not perf", "-q", "-o", f"cache_dir={cache}"]
    command += ["-n", os.environ.get("PARALLEL_WORKERS", "3"), "--session-timeout=2700", "--tb=short", *options]
    if tests is not None:
        listed = REPORTS / f"{name}.txt"
        listed.write_text("".join(f"{test}\n" for test in tests), encoding="utf-8")
        command += [f"@{listed}"]
    code = subprocess.run(command, cwd=ROOT, check=False, timeout=3600).returncode  # noqa: S603
    if code not in {0, 1}:
        msg = f"pytest ended with {code} ({name})"
        raise ClockError(msg)
    failed = cache / "v" / "cache" / "lastfailed"
    return sorted(json.loads(failed.read_text(encoding="utf-8"))) if code and failed.is_file() else []


def known(test: str) -> bool:
    """Whether KNOWN explains this test."""
    return any(test == name or test.startswith(f"{name}[") for name in KNOWN)


def fetch(level: str, name: str) -> None:
    """Fill the caches of downloads with the real clock, by the tests' own setup; they say later what is missing."""
    if tests := FETCHED.get(level):
        pytest(level, f"{name}-fetched", tests, "--setup-only")


def run(days: int, level: str) -> dict[str, object]:
    """The tests of one level that fail with the clock moved on by `days`, twice, and pass today."""
    REPORTS.mkdir(parents=True, exist_ok=True)
    name = f"{days}-{level}"
    fetch(level, name)
    with moved(days):
        first = pytest(level, f"{name}-moved")
        again = pytest(level, f"{name}-again", first) if first else []
    today = pytest(level, f"{name}-today", again) if again else []
    only_then = [test for test in again if test not in today]
    return {
        "days": days,
        "level": level,
        "found": [test for test in only_then if not known(test)],
        "known": [test for test in only_then if known(test)],
        "also_today": today,
    }


# ------------------------------------------------------------------------------------------------ reporting
def body(results: list[dict[str, object]]) -> str:
    """The issue: each test that fails only on another day, and after how many days; as many as GitHub takes."""
    when: dict[str, list[int]] = {}
    for result in results:
        for test in result["found"]:  # type: ignore[attr-defined]
            when.setdefault(test, []).append(result["days"])  # type: ignore[arg-type]
    lines = [f"- `{test}`: in {', '.join(map(str, sorted(days)))} days" for test, days in sorted(when.items())]
    size = 0
    shown: list[str] = []
    for line in lines:
        size += len(line) + 1
        if size > LONGEST:
            shown.append(f"- and {len(lines) - len(shown)} more, {len(lines)} in all")
            break
        shown.append(line)
    return f"{WHY}\n\n" + "\n".join(shown) + f"\n\n{WHAT_TO_DO}\n"


def gh(*arguments: str, text: str | None = None) -> str:
    """The output of one gh call."""
    return subprocess.run(["gh", *arguments], input=text, capture_output=True, text=True, check=True, timeout=60).stdout  # noqa: S603, S607


def report(results: list[dict[str, object]], repository: str = REPOSITORY) -> str:
    """One open issue while there is a finding, none otherwise; what was done.

    Raises:
        ClockError: A run is missing or there twice, so nobody knows whether nothing was found.
    """
    there = sorted((result["days"], result["level"]) for result in results)
    if there != sorted((days, level) for days in DAYS for level in LEVELS):
        msg = (
            f"the issue stays as it is: one result of each of the {len(DAYS) * len(LEVELS)} runs is needed, not {there}"
        )
        raise ClockError(msg)
    listed = gh("issue", "list", "-R", repository, "--state", "open", "-L", "200", "--json", "number,title,author")
    mine = [row["number"] for row in json.loads(listed) if row["title"] == TITLE and row["author"].get("is_bot")]
    if any(result["found"] for result in results):
        text = body(results)
        if mine:
            gh("issue", "edit", str(mine[0]), "-R", repository, "--body-file", "-", text=text)
            return f"updated issue {mine[0]}"
        return gh("issue", "create", "-R", repository, "--title", TITLE, "--body-file", "-", text=text).strip()
    for number in mine:
        gh("issue", "close", str(number), "-R", repository, "--comment", "No test fails on another day any more.")
    return "nothing found" + (f"; closed issue {mine[0]}" if mine else "")


def main(argv: list[str] | None = None) -> int:
    """The command line. A finding is no failure: 1 only when nothing is known."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    one = commands.add_parser("run")
    one.add_argument("days", type=int)
    one.add_argument("level", choices=LEVELS)
    commands.add_parser("report").add_argument("files", nargs="+", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.command == "run":
            level = next(level for level in LEVELS if level == args.level)  # our own word goes into commands and paths
            result = run(args.days, level)
            (REPORTS / f"{args.days}-{level}.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
            for test in result["found"]:  # type: ignore[attr-defined]
                print(f"::warning::fails in {args.days} days, passes today: {test}")
            print(json.dumps(result, indent=2))
        else:
            print(report([json.loads(file.read_text(encoding="utf-8")) for file in args.files]))
    except (ClockError, OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"::error::{error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
