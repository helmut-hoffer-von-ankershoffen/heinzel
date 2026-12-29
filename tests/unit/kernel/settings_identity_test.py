"""Kernel settings keep their published path, identity and patch seam after the K1b move, and stay user-scope.

A project `hz.toml` belongs to a repository someone else may control: it must not redirect where the user's state
lives, nor any other field `Settings.ignored_in_project` names (who may reach the API, the web app's port and origins,
MCP, updates, what is loaded, expert mode).
"""

import pickle
from pathlib import Path

import pytest

import heinzel
import heinzel.kernel
from heinzel.kernel import _config
from heinzel.kernel import _settings as published
from heinzel.services.core import _settings as home

pytestmark = pytest.mark.unit

USER_ONLY = {
    "activity_sampling": ("false", False, "true"),
    "api_allowed_hosts": ("['user.example.net']", frozenset({"user.example.net"}), "['project.example.net']"),
    "attention_countdown": ("false", False, "true"),
    "auto_update": ("false", False, "true"),
    "auto_update_min_age_hours": ("12", 12, "0"),
    "auto_update_plugin_min_age_hours": ("48", 48, "0"),
    "cache_dir": ("'/mine/cache'", Path("/mine/cache"), "'/theirs/cache'"),
    "data_dir": ("'/mine/data'", Path("/mine/data"), "'/theirs/data'"),
    "disabled_modules": ("['notes']", frozenset({"notes"}), "[]"),
    "expert": ("true", True, "false"),
    "features": ("['mine']", frozenset({"mine"}), "['theirs']"),
    "heinzel_hands": ("false", False, "true"),
    "heinzel_hands_network": ("false", False, "true"),
    "heinzel_profile": ("false", False, "true"),
    "heinzel_steps": ("false", False, "true"),
    "heinzel_things": ("false", False, "true"),
    "heinzel_voice": ("false", False, "true"),
    "log_dir": ("'/mine/log'", Path("/mine/log"), "'/theirs/log'"),
    "mcp_http": ("false", False, "true"),
    "plugins_enabled": ("false", False, "true"),
    "state_dir": ("'/mine/state'", Path("/mine/state"), "'/theirs/state'"),
    "ui_allowed_origins": (
        "['https://user.example.net']",
        frozenset({"https://user.example.net"}),
        "['https://project.example.net']",
    ),
    "ui_port": ("9001", 9001, "9002"),
    "update_channel": ("'beta'", "beta", "'main'"),
    "update_check": ("false", False, "true"),
    "native_widgets": ("false", False, "true"),
    "point_at_it": ("false", False, "true"),
    "wake_rules": ("false", False, "true"),
    "home_and_work": ("false", False, "true"),
    "work_sessions": ("false", False, "true"),
}


def test_settings_is_one_class_at_every_path():
    assert published.Settings is home.Settings is heinzel.kernel.Settings is heinzel.Settings
    assert published.ModuleSettings is _config.ModuleSettings
    assert issubclass(published.Settings, _config.ModuleSettings)


def test_settings_keeps_its_published_module_and_pickle_path(tmp_path):
    cls = published.Settings
    assert (cls.__module__, cls.__qualname__) == ("heinzel.kernel._settings", "Settings")
    reference = b"cheinzel.kernel._settings\nSettings\np0\n."
    assert pickle.dumps(cls, protocol=0) == reference
    assert pickle.loads(reference) is cls  # noqa: S301 - fixed class reference in test
    settings = cls(data_dir=tmp_path, expert=True)
    assert pickle.loads(pickle.dumps(settings)) == settings  # noqa: S301 - own object


def test_a_patched_platformdirs_on_the_published_path_moves_the_defaults(monkeypatch, tmp_path):
    class Dirs:
        @staticmethod
        def user_data_path(app: str) -> Path:
            return tmp_path / "data" / app

        @staticmethod
        def user_cache_path(app: str) -> Path:
            return tmp_path / "cache" / app

        @staticmethod
        def user_state_path(app: str) -> Path:
            return tmp_path / "state" / app

        @staticmethod
        def user_log_path(app: str) -> Path:
            return tmp_path / "log" / app

    for name in ("HZ_DATA_DIR", "HZ_CACHE_DIR", "HZ_STATE_DIR", "HZ_LOG_DIR"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(published, "platformdirs", Dirs)
    settings = _config.Config.empty().settings(published.Settings, "hz")
    assert (settings.data_dir, settings.cache_dir, settings.state_dir, settings.log_dir) == tuple(
        tmp_path / kind / "hz" for kind in ("data", "cache", "state", "log")
    )


def test_the_user_only_fields_are_exactly_the_reviewed_set():
    assert published.Settings.ignored_in_project == published.Settings.user_only_fields() == frozenset(USER_ONLY)


def _configure(monkeypatch, tmp_path, user: str, project: str) -> Path:
    for name in [f"HZ_{field.upper()}" for field in USER_ONLY] + ["HZ_CONFIG"]:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HZ_CONFIG_HOME", str(tmp_path / "user"))
    (tmp_path / "user").mkdir()
    (tmp_path / "user" / "config.toml").write_text(f"[hz]\n{user}")
    repository = tmp_path / "home" / "work" / "repository"
    repository.mkdir(parents=True)
    (repository / "hz.toml").write_text(f"[hz]\n{project}")
    return repository


@pytest.mark.parametrize("field", sorted(USER_ONLY))
def test_a_project_file_cannot_redirect_a_user_only_setting(monkeypatch, tmp_path, field):
    user, expected, project = USER_ONLY[field]
    repository = _configure(monkeypatch, tmp_path, f"{field} = {user}\n", f"{field} = {project}\n")
    config = _config.Config.load(repository)
    assert [file.scope for file in config.files if file.exists] == ["user", "project"]
    assert getattr(config.settings(published.Settings, "hz"), field) == expected
    assert config.project_keys("hz", published.Settings.user_only_fields()) == [field]


def test_without_a_user_value_a_project_file_still_gets_only_the_default(monkeypatch, tmp_path):
    project = "".join(f"{field} = {value[2]}\n" for field, value in USER_ONLY.items())
    repository = _configure(monkeypatch, tmp_path, "", project)
    settings = _config.Config.load(repository).settings(published.Settings, "hz")
    defaults = published.Settings.model_fields
    for field in USER_ONLY:
        default = defaults[field].get_default(call_default_factory=True)
        assert getattr(settings, field) == default, field


def test_user_scope_identity_ignores_a_project_below_home(monkeypatch, tmp_path):
    """Services that load user scope (`Config.load(Path.home())`) never see a repository's folders."""
    user = f'data_dir = "{tmp_path / "mine"}"\nstate_dir = "{tmp_path / "mine-state"}"\n'
    project = f'data_dir = "{tmp_path / "theirs"}"\nstate_dir = "{tmp_path / "theirs-state"}"\n'
    _configure(monkeypatch, tmp_path, user, project)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    settings = _config.Config.load(Path.home()).settings(published.Settings, "hz")
    assert (settings.data_dir, settings.state_dir) == (tmp_path / "mine", tmp_path / "mine-state")
