"""The git runner keeps its kernel path, class home and patch seams after moving to services/core (K4a)."""

import pickle
from pathlib import Path

import pytest

import heinzel.kernel
from heinzel.kernel import _git as published
from heinzel.services.core import _environment
from heinzel.services.core import _git as service

pytestmark = pytest.mark.unit


def test_the_historical_path_is_the_service_module():
    assert published is service
    for name in ("GitRunner", "CommandFailed", "GIT_HARDENING", "check_repository_url", "git_command"):
        assert getattr(heinzel.kernel, name) is getattr(service, name), name
    assert service.subprocess_environment is _environment.subprocess_environment


@pytest.mark.parametrize("name", ["GitRunner", "CommandFailed", "check_repository_url"])
def test_moved_definitions_keep_their_published_module_and_pickle_path(name):
    value = getattr(published, name)
    assert (value.__module__, value.__qualname__) == ("heinzel.kernel._git", name)
    reference = f"cheinzel.kernel._git\n{name}\np0\n.".encode()
    assert pickle.dumps(value, protocol=0) == reference
    assert pickle.loads(reference) is value  # noqa: S301 - fixed reference in test


def test_url_checks_still_refuse_commands():
    with pytest.raises(ValueError, match="one line without spaces"):
        published.check_repository_url("ext::sh -c touch% /tmp/pwned")
    assert published.check_repository_url("https://example.org/a.git") == "https://example.org/a.git"


def test_a_patched_environment_at_the_historical_path_reaches_the_runner(monkeypatch, tmp_path: Path):
    monkeypatch.setattr(published, "subprocess_environment", lambda: {"PATH": "/usr/bin", "HZ_CREDENTIAL_X": "s"})
    environment = service._environment()
    assert environment["PATH"] == "/usr/bin"
    monkeypatch.undo()
    assert service.subprocess_environment is _environment.subprocess_environment
