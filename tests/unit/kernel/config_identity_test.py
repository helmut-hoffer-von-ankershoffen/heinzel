"""Configuration and address checks keep their published paths, identities and patch seams after the K1a move."""

import pickle
from pathlib import Path

import pytest

import heinzel
import heinzel.kernel
from heinzel.kernel import _config as published
from heinzel.kernel import _protocols
from heinzel.services.core import _config as loader
from heinzel.spec import _addresses
from heinzel.spec import _config as declared

pytestmark = pytest.mark.unit

MOVED = {
    "ConfigFile": declared,
    "ModuleSettings": declared,
    "ConfigListChange": declared,
    "_SectionSource": declared,
    "Config": loader,
    "ConfigEditor": loader,
}


def test_every_published_name_is_the_moved_object():
    for name in published.__all__:
        for home in (declared, loader):
            if name in vars(home):
                assert getattr(published, name) is vars(home)[name], name
    assert published._SectionSource is declared.SectionSource
    assert published._section is declared.section_values
    assert (published._merge, published._table, published._field) == (
        loader.merge_tables,
        loader.as_table,
        loader.field_name,
    )
    for name in ("Config", "ConfigEditor", "ConfigFile", "ConfigListChange", "ModuleSettings", "user_config_dir"):
        assert getattr(heinzel.kernel, name) is getattr(published, name), name
    for name in ("plain_addresses", "free_busy_people"):
        assert getattr(_protocols, name) is getattr(_addresses, name) is getattr(heinzel, name)
    assert (_protocols.MAX_ATTENDEES, _protocols._ADDRESS) == (_addresses.MAX_ATTENDEES, _addresses.ADDRESS)


@pytest.mark.parametrize("name", sorted(MOVED))
def test_moved_classes_keep_their_published_module_and_pickle_path(name):
    cls = getattr(published, name)
    assert cls is getattr(MOVED[name], name)
    assert (cls.__module__, cls.__qualname__) == ("heinzel.kernel._config", name)
    # Protocol 0's GLOBAL names the published type and contains no executable payload.
    reference = f"cheinzel.kernel._config\n{name}\np0\n.".encode()
    assert pickle.dumps(cls, protocol=0) == reference
    assert pickle.loads(reference) is cls  # noqa: S301 - fixed class reference in test


@pytest.mark.parametrize("function", ["plain_addresses", "free_busy_people"])
def test_moved_functions_keep_their_published_module(function):
    assert getattr(_protocols, function).__module__ == "heinzel.kernel._protocols"
    assert pickle.loads(pickle.dumps(getattr(_protocols, function))) is getattr(_protocols, function)  # noqa: S301


def test_instances_round_trip_through_pickle(tmp_path):
    file = published.ConfigFile("user", tmp_path / "config.toml")
    config = published.Config(files=(file,), data={"hz": {"expert": True}})
    change = published.ConfigListChange(("a",), frozenset({"a"}), frozenset())
    for value in (file, config, change):
        assert pickle.loads(pickle.dumps(value)) == value  # noqa: S301 - own object


def test_the_section_source_still_feeds_module_settings(tmp_path):
    class Example(published.ModuleSettings):
        retention_days: int = 1

    (tmp_path / "config.toml").write_text("[example]\nretention_days = 7\n")
    config = published.Config._read((published.ConfigFile("user", tmp_path / "config.toml"),))
    assert config.settings(Example, "example").retention_days == 7


def test_a_patched_config_files_reaches_the_loader(monkeypatch, tmp_path):
    (tmp_path / "config.toml").write_text('[hz]\nlog_level = "DEBUG"\n')
    chosen = (published.ConfigFile("explicit", tmp_path / "config.toml"),)
    monkeypatch.setattr(published, "config_files", lambda cwd: chosen)
    assert published.Config.load(tmp_path).files == chosen
    assert loader.Config.load(tmp_path).section("hz") == {"log_level": "DEBUG"}


def test_a_patched_user_config_dir_and_platformdirs_reach_the_file_list(monkeypatch, tmp_path):
    monkeypatch.delenv("HZ_CONFIG", raising=False)
    monkeypatch.delenv("HZ_CONFIG_HOME", raising=False)
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    monkeypatch.setattr(published, "user_config_dir", lambda: tmp_path / "user")
    files = published.config_files(tmp_path)
    assert files[1] == published.ConfigFile("user", tmp_path / "user" / "config.toml")

    class Dirs:
        @staticmethod
        def site_config_path(app: str) -> Path:
            return tmp_path / "site" / app

        @staticmethod
        def user_config_path(app: str) -> Path:
            return tmp_path / "platform" / app

    monkeypatch.undo()
    monkeypatch.delenv("HZ_CONFIG_HOME", raising=False)
    monkeypatch.delenv("XDG_CONFIG_HOME", raising=False)
    monkeypatch.setattr(published, "platformdirs", Dirs)
    assert published.user_config_dir() == tmp_path / "platform" / "hz"
    assert published.config_files(tmp_path)[0].path == tmp_path / "site" / "hz" / "config.toml"


def test_patched_address_rules_reach_the_moved_checks(monkeypatch):
    monkeypatch.setattr(_protocols, "MAX_ATTENDEES", 1)
    with pytest.raises(ValueError, match="at most 1 addresses"):
        _protocols.plain_addresses(["ada@example.com", "bea@example.com"])
    monkeypatch.setattr(_protocols, "plain_addresses", lambda values, what: [f"{what}:{len(list(values))}"])
    assert _protocols.free_busy_people("a,b") == ["People:2"]
    monkeypatch.undo()
    assert _addresses.free_busy_people("Ada@Example.com, ") == ["ada@example.com"]
