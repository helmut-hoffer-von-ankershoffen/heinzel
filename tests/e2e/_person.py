"""A known person for mounted e2e pages: the required first setup step is answered, so a page is the app itself."""

from pathlib import Path

import pytest


def known_person(monkeypatch: pytest.MonkeyPatch) -> None:
    """Answer the profile's required handle, role and time zone, as a person did in setup."""
    monkeypatch.setenv("HZ_ORG__HANDLE", "mira")
    monkeypatch.setenv("HZ_ORG__ROLE", "engineer")
    monkeypatch.setenv("HZ_ORG__TIMEZONE", "Europe/Berlin")


def no_claude(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """This computer has no Claude Code, as on the Linux lanes: a walk must not depend on the one a Mac has installed.

    One that is installed and signed out, as in a private HOME, makes hz say so and hold back its message boxes.
    """
    monkeypatch.setenv("HZ_SYSTEM_RUNNER__CLAUDE_EXECUTABLE", str(tmp_path / "no-claude"))
