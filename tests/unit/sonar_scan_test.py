"""The Sonar scan starts again only when the scanner's own last error proves an outage of SonarCloud."""

import os
from pathlib import Path
from types import SimpleNamespace

import pytest

pytestmark = pytest.mark.unit

START = """\
08:14:16.883 INFO  ------------- Run sensors on module heinzel
08:14:16.944 INFO  Load metrics repository
"""
BEAN = "Caused by: org.springframework.beans.BeanInstantiationException: Failed to instantiate"
OVER = """\

08:14:27.435 INFO  EXECUTION FAILURE
08:14:27.436 INFO  Total time: 44.722s
"""
ANSWER = "org.sonar.scanner.http.service.HttpResponseException:"
METRICS_504 = f"""\
{START}08:14:27.409 ERROR Error during SonarScanner Engine execution
java.lang.IllegalStateException: Unable to load component class org.sonar.scanner.sensor.ModuleSensorsExecutor
\tat org.sonar.scanner.http.WebApiErrors.toUserError(WebApiErrors.java:31)
{BEAN} [org.sonar.scanner.repository.MetricsRepository]: Unable to load metrics: HTTP code 504
\t... 110 common frames omitted
Caused by: java.lang.IllegalStateException: Unable to load metrics: HTTP code 504
\t... 113 common frames omitted
Caused by: {ANSWER} GET https://sonarcloud.io/api/metrics/search failed with HTTP 504
\tat org.sonar.scanner.http.service.ServiceClient.toException(ServiceClient.java:114)
{OVER}"""  # job 163126146100, 30 December 2026, shortened
GATE_FAILED = (
    f"04:16:56.976 ERROR QUALITY GATE STATUS: FAILED - View details on https://sonarcloud.io/dashboard?id=x{OVER}"
)
TASK_FAILED = (  # as job 157347654401 said it
    "04:08:51.906 ERROR CE Task finished abnormally with status: FAILED, you can check details here: "
    f"https://sonarcloud.io/api/ce/task?id=x{OVER}"
)


def stopped(cause, about="https://sonarcloud.io/api/settings/values.protobuf"):
    """The log of a scanner that stopped for `cause`."""
    return (
        f"{START}08:14:27.409 ERROR Error during SonarScanner CLI execution\n"
        f"java.lang.IllegalStateException: Call to URL [{about}] failed\nCaused by: {cause}\n\t... 9 more\n{OVER}"
    )


OUTAGES = {
    "a real 504": METRICS_504,
    "502": stopped("org.sonarsource.scanner.lib.internal.http.HttpException: GET x failed with HTTP 502 Bad Gateway"),
    "reset": stopped("java.net.SocketException: Connection reset"),
    "timeout": stopped("java.net.http.HttpTimeoutException: request timed out"),
}
REAL_FAILURES = {
    "a real failed quality gate": GATE_FAILED,
    "a real failed task": TASK_FAILED,
    "a refused token": stopped(f"{ANSWER} GET x failed with HTTP 401"),
    "a missing project": stopped(f"{ANSWER} GET x failed with HTTP 404"),
    "a wrong setting": f"{START}08:14:27.409 ERROR Invalid value for sonar.sources of https://sonarcloud.io\n{OVER}",
    "a crash": stopped("java.lang.OutOfMemoryError: Java heap space"),
    "a helper on this machine": stopped(
        "java.net.ConnectException: Connection refused", "http://127.0.0.1:4711/analyze"
    ),
    "an outage it got over, then a wrong setting": METRICS_504
    + "08:20:00.000 ERROR Error during SonarScanner Engine execution\nCaused by: The folder 'x' does not exist\n",
    "a server error it only warned of": f"08:14:20.000 WARN  GET https://sonarcloud.io/x failed with HTTP 503\n{OVER}",
    "no output": "",
}


@pytest.fixture
def scan(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2]))
    from scripts import sonar_scan

    return sonar_scan


@pytest.mark.parametrize("log", OUTAGES.values(), ids=OUTAGES)
def test_a_server_error_or_a_lost_connection_is_an_outage(scan, log):
    assert scan.outage(log.splitlines(keepends=True))


@pytest.mark.parametrize("log", REAL_FAILURES.values(), ids=REAL_FAILURES)
def test_every_other_failure_is_none(scan, log):
    assert scan.outage(log.splitlines(keepends=True)) == ""


@pytest.fixture
def scanner(scan, monkeypatch, tmp_path):
    """A stand-in on PATH that prints and returns one prepared answer for each start."""

    def answers(*given):
        for number, (code, log) in enumerate(given, 1):
            (tmp_path / f"log-{number}").write_text(log, encoding="utf-8")
            (tmp_path / f"code-{number}").write_text(str(code), encoding="utf-8")
        program = tmp_path / "bin" / "sonar-scanner"
        program.parent.mkdir()
        program.write_text(
            f'#!/bin/sh\necho "$*" >> "{tmp_path}/calls"\nn=$(($(wc -l < "{tmp_path}/calls")))\n'
            f'cat "{tmp_path}/log-$n"\nexit "$(cat "{tmp_path}/code-$n")"\n',
            encoding="utf-8",
        )
        program.chmod(0o755)
        monkeypatch.setenv("PATH", str(program.parent), prepend=os.pathsep)

    now, pauses = [0.0], []

    def sleep(seconds):
        pauses.append(seconds)
        now[0] += seconds

    monkeypatch.setattr(scan, "time", SimpleNamespace(sleep=sleep, monotonic=lambda: now[0]))
    monkeypatch.setenv("SCAN_ARGS", "-Da=1  -Db=2")
    calls = tmp_path / "calls"
    return SimpleNamespace(answers=answers, pauses=pauses, now=now, calls=lambda: calls.read_text().splitlines())


def test_a_scan_that_met_an_outage_is_repeated_with_the_same_arguments(scan, scanner, capsys):
    scanner.answers((3, METRICS_504), (0, "fine\n"))
    assert scan.main() == 0
    assert scanner.calls() == ["-Da=1 -Db=2"] * 2
    assert scanner.pauses == [20]
    said = capsys.readouterr().out
    assert METRICS_504 in said
    assert "failed with HTTP 504). Again in 20 s." in said


def test_an_outage_that_lasts_stays_red_after_the_third_scan(scan, scanner):
    scanner.answers(*[(3, METRICS_504)] * 4)
    assert scan.main() == 3
    assert len(scanner.calls()) == 3
    assert scanner.pauses == [20, 60]


@pytest.mark.parametrize(("code", "log"), [(3, GATE_FAILED), (2, REAL_FAILURES["a refused token"]), (0, METRICS_504)])
def test_a_verdict_is_never_asked_for_again(scan, scanner, code, log):
    scanner.answers((code, log))
    assert scan.main() == code
    assert len(scanner.calls()) == 1
    assert scanner.pauses == []


def test_a_scan_that_took_long_leaves_the_job_its_time_for_the_gate(scan, scanner, monkeypatch):
    scanner.answers((3, METRICS_504))
    real = scan.scan

    def slow(command):
        scanner.now[0] += scan.LIMIT
        return real(command)

    monkeypatch.setattr(scan, "scan", slow)
    assert scan.main() == 3
    assert len(scanner.calls()) == 1


def test_without_a_scanner_or_its_arguments_nothing_passes(scan, monkeypatch, tmp_path):
    monkeypatch.setenv("SCAN_ARGS", "-Da=1")
    monkeypatch.setenv("PATH", str(tmp_path))
    assert scan.main() == 2
