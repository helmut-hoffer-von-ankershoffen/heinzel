# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
"""The quality gate of exactly this run's Sonar analysis: `python3 -I scripts/sonar_gate.py`.

The `Sonar scan` job of .github/workflows/ci.yml runs this after the scanner has uploaded its report (ADR 0167). The
scanner can wait for the gate itself, but gives up at the first error SonarCloud answers; this asks again. The
scanner's report-task.txt names the task that processes this run's report. Once that task has finished, its analysis
is judged by that analysis's own quality gate, never by the project's or pull request's latest one.

Exit 0 only with a finished task and the gate OK. A failed or cancelled task and any other gate exit 1. No usable
answer within LIMIT seconds, or no task file, exits 2. Every error of a request is asked again until then.

Environment: RUNNER_TEMP, which holds the scanner's work folder, and SONAR_TOKEN. The token is sent to sonarcloud.io
only (a redirect is refused) and never printed. ci.yml pins this file's SHA-256, because it runs with that token: after
a change, put the new digest there. Standard library only.
"""

from __future__ import annotations

import http.client
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

NAME = "Sonar quality gate"
SERVER = "https://sonarcloud.io"
REPORT = "scannerwork/report-task.txt"  # below RUNNER_TEMP: the scan sets sonar.working.directory
LIMIT = 600  # seconds for the task and the gate together
PAUSE = 5  # seconds between two questions
TIMEOUT = 30  # seconds for one answer
MAX_BODY = 1024 * 1024
WAITING = ("PENDING", "IN_PROGRESS")


class GateError(ValueError):
    """The analysis or its quality gate failed: a real verdict."""


class ToolError(RuntimeError):
    """SonarCloud gave no usable answer: no verdict was reached."""


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """Refuses every redirect: urllib would send the token on to the new address."""

    def redirect_request(self, *_args: object, **_kwargs: object) -> None:
        """No new request, so the redirect itself is the (failed) answer."""


def task_id(report: Path) -> str:
    """The id of the task that processes this run's report, from the scanner's report-task.txt.

    Raises:
        ToolError: The file is missing or names no task.
    """
    try:
        lines = report.read_text(encoding="utf-8").splitlines()
    except (OSError, ValueError) as error:
        message = f"the scanner left no readable task file: {type(error).__name__}"
        raise ToolError(message) from error
    found = dict(line.split("=", 1) for line in lines if "=" in line).get("ceTaskId", "").strip()
    if not found:
        message = "the scanner's task file names no task"
        raise ToolError(message)
    return found


class Sonar:
    """Questions to SonarCloud, asked again after an error until the time is over."""

    def __init__(
        self,
        token: str,
        server: str = SERVER,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        """Start the time limit; `server`, `clock` and `sleep` are for tests."""
        self.token, self.server, self.clock, self.sleep = token, server, clock, sleep
        self.end = clock() + LIMIT
        self.opener = urllib.request.build_opener(NoRedirect)

    def once(self, path: str, key: str, **query: str) -> dict[str, Any]:
        """The object under `key` in one answer.

        Raises:
            ToolError: The request failed or its answer is not usable.
        """
        request = urllib.request.Request(  # noqa: S310 - the fixed https server above
            f"{self.server}/api/{path}?{urllib.parse.urlencode(query)}",
            headers={"Authorization": f"Bearer {self.token}"},
        )
        try:
            with self.opener.open(request, timeout=TIMEOUT) as reply:
                body = reply.read(MAX_BODY + 1)
            answer = json.loads(body) if len(body) <= MAX_BODY else None
        except urllib.error.HTTPError as error:
            error.close()
            message = f"SonarCloud answered {path} with HTTP {error.code}"
            raise ToolError(message) from error
        except (OSError, http.client.HTTPException, ValueError) as error:
            message = f"SonarCloud gave no readable answer to {path}: {type(error).__name__}"
            raise ToolError(message) from error
        found = answer.get(key) if isinstance(answer, dict) else None
        if not isinstance(found, dict):
            message = f"SonarCloud's answer to {path} has no {key}"
            raise ToolError(message)
        return found

    def until(self, step: Callable[[], str]) -> str:
        """What `step` returns, asked again while it raises ToolError and time is left.

        Raises:
            ToolError: The time is over; it names the last answer.
        """
        while True:
            try:
                return step()
            except ToolError as error:
                if self.clock() + PAUSE >= self.end:
                    message = f"no result within {LIMIT // 60} minutes; last: {error}"
                    raise ToolError(message) from error
                print(f"{error}; asking again in {PAUSE}s", flush=True)
            self.sleep(PAUSE)

    def analysis(self, task: str) -> str:
        """The id of the analysis that `task` made.

        Raises:
            GateError: The task failed or was cancelled.
            ToolError: The task has not finished, or the answer is about something else.
        """
        found = self.once("ce/task", "task", id=task)
        if found.get("id") != task:
            message = "SonarCloud answered about another task"
            raise ToolError(message)
        status = found.get("status")
        if status in ("FAILED", "CANCELED"):
            message = f"SonarCloud's processing of this run's report ended as {status}"
            raise GateError(message)
        if status in WAITING:
            message = f"the analysis task is {status}"
            raise ToolError(message)
        analysis = found.get("analysisId")
        if status != "SUCCESS" or not isinstance(analysis, str) or not analysis:
            message = "the analysis task names no finished analysis"
            raise ToolError(message)
        return analysis

    def gate(self, analysis: str) -> str:
        """The passing verdict of exactly this analysis's quality gate.

        Raises:
            GateError: The gate is not OK; every failed condition is named.
            ToolError: The answer has no gate status.
        """
        found = self.once("qualitygates/project_status", "projectStatus", analysisId=analysis)
        status = found.get("status")
        if not isinstance(status, str):
            message = "SonarCloud's quality gate has no status"
            raise ToolError(message)
        if status != "OK":
            message = "; ".join([f"the quality gate is {plain(status)}", *failed_conditions(found.get("conditions"))])
            raise GateError(message)
        return f"{NAME} passed: analysis {plain(analysis)}"


def plain(value: object) -> str:
    """A value of an answer, safe and short enough for one log line."""
    return " ".join(str(value).split())[:200]


def failed_conditions(conditions: object) -> list[str]:
    """Each failed condition of a quality gate in plain words."""
    limits = {"GT": "at most", "LT": "at least"}
    return [
        f"{plain(item.get('metricKey')).replace('_', ' ')} is {plain(item.get('actualValue', 'not reported'))}, "
        f"must be {limits.get(str(item.get('comparator')), 'within')} {plain(item.get('errorThreshold'))}"
        for item in (conditions if isinstance(conditions, list) else [])
        if isinstance(item, dict) and item.get("status") != "OK"
    ]


def verdict_of(env: Mapping[str, str], connect: Callable[[str], Sonar]) -> str:
    """The passing verdict of this run's analysis.

    Raises:
        ToolError: A variable is not set.
    """
    temp, token = env.get("RUNNER_TEMP"), env.get("SONAR_TOKEN")
    if not temp or not token:
        message = "RUNNER_TEMP and SONAR_TOKEN must be set"
        raise ToolError(message)
    task = task_id(Path(temp) / REPORT)
    sonar = connect(token)
    analysis = sonar.until(lambda: sonar.analysis(task))
    return sonar.until(lambda: sonar.gate(analysis))


def main(
    env: Mapping[str, str] = os.environ,
    connect: Callable[[str], Sonar] = Sonar,
) -> int:
    """Judge and return the exit code: 0 passed, 1 analysis or gate failed, 2 no verdict."""
    try:
        print(verdict_of(env, connect))
    except GateError as error:
        print(f"::error title={NAME}::{NAME} FAILED: {error}")
        return 1
    except ToolError as error:
        print(f"::error title={NAME}::{NAME} TOOL ERROR (not judged): {error}")
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
