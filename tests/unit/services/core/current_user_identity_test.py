"""CurrentUser keeps its kernel path, class homes and seams (K4e), and its home-relative state stays unredirectable.

A repository's `hz.toml` may be someone else's: it must never select where the installation owner is stored, and a
relative user state folder is anchored to the home directory, never to the folder a head happened to start in.
"""

import pickle
from pathlib import Path

import pytest

import heinzel.kernel
from heinzel.kernel import _compose
from heinzel.kernel import _identity as published
from heinzel.services.core import _identity as service

pytestmark = pytest.mark.unit

MODULE = "heinzel.kernel._identity"


def test_the_historical_path_is_the_service_module():
    assert published is service
    for name in ("CurrentUser", "CallIdentity", "Principal", "PRIVATE_WRITE"):
        assert getattr(heinzel.kernel, name) is getattr(service, name), name
    assert service.HeinzelError is heinzel.kernel.HeinzelError


@pytest.mark.parametrize("name", ["CurrentUser", "CallIdentity", "Principal"])
def test_moved_classes_keep_their_published_module_and_pickle_path(name):
    cls = getattr(published, name)
    assert (cls.__module__, cls.__qualname__) == (MODULE, name)
    reference = f"c{MODULE}\n{name}\np0\n.".encode()
    assert pickle.dumps(cls, protocol=0) == reference
    assert pickle.loads(reference) is cls  # noqa: S301 - fixed class reference in test


def test_an_identity_round_trips_through_pickle():
    identity = published.CallIdentity(published.Principal("u-" + "2" * 32), "cli", "local", "hz", frozenset({"a"}))
    assert pickle.loads(pickle.dumps(identity)) == identity  # noqa: S301 - own object


def test_a_patched_owner_pattern_at_the_historical_path_reaches_the_principal_check(monkeypatch):
    monkeypatch.setattr(published, "OWNER", service.re.compile(r"fixture\Z"))
    assert service.Principal("fixture").id == "fixture"
    monkeypatch.undo()
    with pytest.raises(ValueError, match="opaque installation owner"):
        service.Principal("fixture")


def _home(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, user: str, project: str) -> Path:
    for name in ("HZ_CONFIG", "HZ_STATE_DIR", "HZ_DATA_DIR"):
        monkeypatch.delenv(name, raising=False)
    home = tmp_path / "home"
    repository = home / "work" / "repository"
    repository.mkdir(parents=True)
    (repository / "hz.toml").write_text(f"[hz]\n{project}")
    (tmp_path / "user").mkdir()
    (tmp_path / "user" / "config.toml").write_text(f"[hz]\n{user}")
    monkeypatch.setenv("HZ_CONFIG_HOME", str(tmp_path / "user"))
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.chdir(repository)
    return home


def test_a_project_file_cannot_redirect_the_owner_directory(monkeypatch, tmp_path):
    _home(monkeypatch, tmp_path, f'state_dir = "{tmp_path / "mine"}"\n', f'state_dir = "{tmp_path / "theirs"}"\n')
    user = _compose._current_user()
    assert type(user) is service.CurrentUser
    assert user.directory == tmp_path / "mine" / "identity"


def test_a_relative_user_state_is_anchored_to_home_not_the_working_folder(monkeypatch, tmp_path):
    home = _home(monkeypatch, tmp_path, 'state_dir = "relative-state"\n', 'state_dir = "/elsewhere"\n')
    assert _compose._current_user().directory == home / "relative-state" / "identity"
