"""What people call this computer: the name its owner gave it, else its host name, always one clean line."""

import subprocess
from types import SimpleNamespace

import pytest

from heinzel.services.core import _computer

pytestmark = pytest.mark.unit


def answer(monkeypatch, system: str, given: str | Exception, code: int = 0) -> list[list[str]]:
    asked: list[list[str]] = []

    def run(command, **_):
        asked.append(command)
        if isinstance(given, Exception):
            raise given
        return SimpleNamespace(returncode=code, stdout=given)

    monkeypatch.setattr(_computer.platform, "system", lambda: system)
    monkeypatch.setattr(_computer.subprocess, "run", run)
    monkeypatch.setattr(_computer, "gethostname", lambda: "kitchen-mac.local")
    return asked


@pytest.mark.parametrize(
    ("given", "code", "name"),
    [
        ("Kitchen Mac\n", 0, "Kitchen Mac"),
        ("Kitchen\x1b[31m \u202eMac\n", 0, "Kitchen[31m Mac"),
        ("x" * 200, 0, "x" * 64),
        ("", 0, "kitchen-mac"),
        ("not set", 1, "kitchen-mac"),
        (FileNotFoundError("scutil"), 0, "kitchen-mac"),
        (subprocess.TimeoutExpired("scutil", 5), 0, "kitchen-mac"),
    ],
)
def test_a_mac_goes_by_the_name_its_owner_gave_it(monkeypatch, given, code, name):
    answer(monkeypatch, "Darwin", given, code)
    assert _computer.computer_name() == name


def test_a_failed_look_is_not_kept(monkeypatch):
    answer(monkeypatch, "Darwin", FileNotFoundError("scutil"))
    assert _computer.computer_name() == "kitchen-mac"
    answer(monkeypatch, "Darwin", "Kitchen Mac\n")
    assert _computer.computer_name() == "Kitchen Mac"


def test_elsewhere_the_host_name_counts_and_no_program_starts(monkeypatch):
    asked = answer(monkeypatch, "Linux", "never")
    assert (_computer.computer_name(), asked) == ("kitchen-mac", [])


def test_a_computer_without_any_name_has_none(monkeypatch):
    def none() -> str:
        raise OSError

    answer(monkeypatch, "Linux", "never")
    monkeypatch.setattr(_computer, "gethostname", none)
    assert _computer.computer_name() == ""
