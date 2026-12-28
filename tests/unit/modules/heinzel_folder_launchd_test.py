"""A command of a job in a folder has no way to the background services of macOS (ADR 0224).

On every Mac: launchd gives it no answer. Real orders, with a service of the test's own, only on a throwaway machine:
no Mac of a person gets one from a test, the maintainers' own included.
"""

import os
import plistlib
import re
import secrets
import subprocess
import sys
import time
from collections.abc import Mapping

import pytest

from heinzel.testing import process_hang, scaled
from tests.unit.modules.heinzel_folder_space_test import Work
from tests.unit.modules.heinzel_thing_operations_test import on_a_mac

pytestmark = [pytest.mark.unit, pytest.mark.timeout(scaled(60))]
DOMAIN = f"gui/{os.getuid()}"


def thrown_away(env: Mapping[str, str], *, virtual: bool) -> bool:
    """Whether this machine is gone after the job: a runner of GitHub's or one of the maintainers' virtual ones."""
    hosted = env.get("RUNNER_ENVIRONMENT") == "github-hosted"
    own = (
        env.get("RUNNER_ENVIRONMENT") == "self-hosted"
        and re.fullmatch(r"ghr-(mini|mini-pro|air)-\d+-\d{8}-\d{6}", env.get("RUNNER_NAME", "")) is not None
        and env.get("HEINZEL_VM_RUNNER") == "ephemeral-jit"
    )
    return virtual and env.get("GITHUB_ACTIONS") == "true" and (hosted or own)


def is_virtual() -> bool:
    if sys.platform != "darwin":
        return False
    said = subprocess.run(
        ["/usr/sbin/sysctl", "-n", "kern.hv_vmm_present"],
        capture_output=True,
        text=True,
        check=False,
        timeout=process_hang(),
    )
    return said.stdout.strip() == "1"


HOSTED = {"GITHUB_ACTIONS": "true", "RUNNER_ENVIRONMENT": "github-hosted"}
OWN = {
    "GITHUB_ACTIONS": "true",
    "RUNNER_ENVIRONMENT": "self-hosted",
    "RUNNER_NAME": "ghr-mini-1-20261225-120000",
    "HEINZEL_VM_RUNNER": "ephemeral-jit",
}


@pytest.mark.parametrize(
    ("env", "virtual", "answer"),
    [
        (HOSTED, True, True),
        (OWN, True, True),
        (HOSTED, False, False),
        (OWN, False, False),
        ({}, True, False),
        (HOSTED | {"GITHUB_ACTIONS": "false"}, True, False),
        (OWN | {"RUNNER_NAME": "a-mac-of-somebody"}, True, False),
        (OWN | {"HEINZEL_VM_RUNNER": ""}, True, False),
    ],
)
def test_only_a_machine_that_is_thrown_away_gives_launchd_an_order(env, virtual, answer):
    assert thrown_away(env, virtual=virtual) is answer


@pytest.fixture
def work(tmp_path, monkeypatch):
    made = Work(tmp_path.resolve())
    monkeypatch.setenv("HOME", str(made.person))
    return made


def launchctl(*words: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["/bin/launchctl", *words], capture_output=True, text=True, timeout=scaled(20), check=False)


@on_a_mac
@pytest.mark.parametrize("network", [True, False])
def test_launchd_gives_a_command_no_answer(work, network):
    """Only a question. An order goes the same way, and there is none."""
    code, said = work.run(f"/bin/launchctl print user/{os.getuid()}", network=network)
    assert code
    assert "services = {" not in said


def number(service: str) -> str:
    """The process number of the service; empty when it does not run."""
    lines = launchctl("print", service).stdout.splitlines()
    return next((line.split("=")[1].strip() for line in lines if line.strip().startswith("pid =")), "")


@on_a_mac
@pytest.mark.skipif(
    not thrown_away(os.environ, virtual=is_virtual()), reason="gives launchd real orders: only on a throwaway machine"
)
def test_a_command_can_not_restart_switch_off_end_or_make_a_background_service(work):
    label = f"dev.heinzel.test.{secrets.token_hex(8)}"
    service, file = f"{DOMAIN}/{label}", work.folder / "service.plist"
    about = {"Label": label, "ProgramArguments": ["/bin/sleep", "600"], "RunAtLoad": True}
    file.write_bytes(plistlib.dumps(about))
    made = launchctl("bootstrap", DOMAIN, str(file))
    assert made.returncode == 0, made.stderr
    try:
        until = time.monotonic() + scaled(10)
        while not (before := number(service)) and time.monotonic() < until:
            time.sleep(scaled(0.05))
        assert before
        for words in ("kickstart -k", "disable", "kill SIGKILL", "bootout"):
            code, _said = work.run(f"/bin/launchctl {words} {service}", network=True)
            assert code, words
        assert f'"{label}" => disabled' not in launchctl("print-disabled", DOMAIN).stdout
        assert number(service) == before
        name = "HZ_TEST_LOGIN_VARIABLE"
        assert work.run(f"/bin/launchctl setenv {name} larch", network=True)[0]
        assert not launchctl("getenv", name).stdout.strip()
        file.write_bytes(plistlib.dumps(about | {"Label": f"{label}.new"}))
        assert work.run(f"/bin/launchctl bootstrap {DOMAIN} {file}", network=True)[0]
        assert launchctl("print", f"{service}.new").returncode
    finally:
        launchctl("bootout", service)
