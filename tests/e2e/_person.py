"""A known person for mounted e2e pages: the required first setup step is answered, so a page is the app itself."""

import pytest


def known_person(monkeypatch: pytest.MonkeyPatch) -> None:
    """Answer the profile's required handle, role and time zone, as a person did in setup."""
    monkeypatch.setenv("HZ_ORG__HANDLE", "mira")
    monkeypatch.setenv("HZ_ORG__ROLE", "engineer")
    monkeypatch.setenv("HZ_ORG__TIMEZONE", "Europe/Berlin")
