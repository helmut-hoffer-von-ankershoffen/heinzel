import tomllib
from pathlib import Path

import pytest

from heinzel import Config, HeinzelError, ModuleSettings, Settings
from heinzel.kernel import ConfigEditor, ConfigFile, env_prefix, toml_value
from heinzel.kernel._config import config_files, user_config_dir

pytestmark = pytest.mark.unit


class ExampleSettings(ModuleSettings):
    allowed_in_project = frozenset({"greeting", "times"})
    greeting: str = "Hello"
    times: int = 1


def config(data: dict) -> Config:
    return Config(files=(), data=data)


@pytest.mark.parametrize(
    ("section", "prefix"),
    [
        ("hz", "HZ_"),
        ("example", "HZ_EXAMPLE__"),
        ("system.changelog", "HZ_SYSTEM_CHANGELOG__"),
        ("a-b", "HZ_A_B__"),
    ],
)
def test_env_prefix(section, prefix):
    assert env_prefix(section) == prefix


def test_section_follows_dotted_names():
    data = {"system": {"level": 1, "changelog": {"x": 2}}, "flat": "not a table"}
    assert config(data).section("system.changelog") == {"x": 2}
    assert config(data).section("missing.deeper") == {}
    assert config(data).section("flat") == {}


def test_module_settings_layering(monkeypatch):
    cfg = config({"example": {"greeting": "Hi", "times": 2, "unknown": True}})
    assert cfg.settings(ExampleSettings, "example") == ExampleSettings(greeting="Hi", times=2)

    monkeypatch.setenv("HZ_EXAMPLE__TIMES", "5")
    settings = cfg.settings(ExampleSettings, "example")
    assert (settings.greeting, settings.times) == ("Hi", 5)
    assert isinstance(settings, ExampleSettings)


def test_kernel_settings_come_from_the_hz_table(monkeypatch):
    assert config({"hz": {"log_level": "ERROR"}}).settings(Settings, "hz").log_level == "ERROR"
    monkeypatch.setenv("HZ_LOG_LEVEL", "INFO")
    assert config({"hz": {"log_level": "ERROR"}}).settings(Settings, "hz").log_level == "INFO"


def test_user_config_dir_precedence(monkeypatch, tmp_path):
    monkeypatch.setenv("HZ_CONFIG_HOME", str(tmp_path / "hz-home"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    assert user_config_dir() == tmp_path / "hz-home"
    monkeypatch.delenv("HZ_CONFIG_HOME")
    assert user_config_dir() == tmp_path / "xdg" / "hz"
    monkeypatch.delenv("XDG_CONFIG_HOME")
    assert user_config_dir().name == "hz"


def test_config_files_in_precedence_order(monkeypatch, tmp_path):
    project = tmp_path / "repo"
    (project / "deep" / "er").mkdir(parents=True)
    (project / "hz.toml").write_text("", encoding="utf-8")
    monkeypatch.setenv("HZ_CONFIG", str(tmp_path / "explicit.toml"))

    files = config_files(project / "deep" / "er")

    assert [f.scope for f in files] == ["site", "user", "project", "explicit"]
    assert files[2] == ConfigFile("project", project / "hz.toml")
    assert files[2].exists
    assert not files[3].exists


def test_load_merges_files_deeply(monkeypatch, tmp_path):
    user = Path(str(tmp_path / "user"))
    user.mkdir()
    (user / "config.toml").write_text(
        '[hz]\nlog_level = "INFO"\n[example]\ngreeting = "Hi"\ntimes = 2\n', encoding="utf-8"
    )
    (tmp_path / "hz.toml").write_text("[example]\ntimes = 3\n", encoding="utf-8")
    monkeypatch.setenv("HZ_CONFIG_HOME", str(user))

    loaded = Config.load(tmp_path)

    assert loaded.section("example") == {"greeting": "Hi", "times": 3}
    assert loaded.section("hz") == {"log_level": "INFO"}


def test_invalid_toml_is_a_heinzel_error(monkeypatch, tmp_path):
    (tmp_path / "hz.toml").write_text("not = [valid", encoding="utf-8")
    with pytest.raises(HeinzelError, match="not valid TOML"):
        Config.load(tmp_path)


@pytest.mark.parametrize(
    ("value", "literal"),
    [
        (True, "true"),
        (3, "3"),
        ("Grüße", '"Grüße"'),
        (["a", 1], '["a", 1]'),
        ((9, 18), "[9, 18]"),
        ({}, "{}"),
        ({"name": "Asia/Tokyo", "hours": [10, 19]}, '{ name = "Asia/Tokyo", hours = [10, 19] }'),
        ({"Europe/Berlin": 1, "": 2}, '{ "Europe/Berlin" = 1, "" = 2 }'),
    ],
)
def test_toml_value_writes_literals_tomllib_reads_back(value, literal):
    assert toml_value(value) == literal
    assert tomllib.loads(f"v = {literal}")["v"] == (list(value) if isinstance(value, tuple) else value)


def test_the_config_editor_is_an_interface_system_config_implements():
    with pytest.raises(NotImplementedError):
        ConfigEditor().write("clock.zones", [])
    with pytest.raises(NotImplementedError):
        ConfigEditor().unset("clock.zones")


def test_a_bare_carriage_return_is_invalid_toml_not_a_newline(tmp_path):
    """TOML allows CRLF but not a lone CR; reading in text mode would translate it into a valid newline."""
    (tmp_path / "hz.toml").write_bytes(b"a = 1\rb = 2\n")
    with pytest.raises(HeinzelError, match="not valid TOML"):
        Config.load(tmp_path)


def test_crlf_line_endings_load(tmp_path):
    (tmp_path / "hz.toml").write_bytes(b"a = 1\r\nb = 2\r\n")
    assert Config.load(tmp_path).data == {"a": 1, "b": 2}


def test_reread_reads_the_same_files_again(tmp_path):
    (tmp_path / "hz.toml").write_text('[example]\ngreeting = "Hi"\n', encoding="utf-8")
    booted = Config.load(tmp_path)
    (tmp_path / "hz.toml").write_text('[example]\ngreeting = "Moin"\n', encoding="utf-8")
    assert booted.settings(ExampleSettings, "example").greeting == "Hi"
    assert booted.reread().settings(ExampleSettings, "example").greeting == "Moin"


def test_reread_keeps_a_configuration_built_in_code():
    built = Config(files=(ConfigFile("user", Path("/nowhere/hz.toml")),), data={"example": {"times": 3}})
    assert built.reread() is built
    assert config({"example": {"times": 2}}).reread().settings(ExampleSettings, "example").times == 2


class TrustedSettings(ModuleSettings):
    greeting: str = "Hello"
    command: str = "safe"
    allowed_in_project = frozenset({"greeting"})


def test_a_renamed_section_fills_in_what_the_new_one_does_not_set(monkeypatch):
    # The module `notes` was called `example`: the old table and HZ_EXAMPLE__* fill in, the new table wins.
    cfg = config({"example": {"greeting": "Hi", "times": 3}, "notes": {"times": 2}})
    assert cfg.settings(ExampleSettings, "notes", renamed_from="example") == ExampleSettings(greeting="Hi", times=2)
    monkeypatch.setenv("HZ_EXAMPLE__GREETING", "Moin")
    assert cfg.settings(ExampleSettings, "notes", renamed_from="example").greeting == "Moin"
    monkeypatch.setenv("HZ_EXAMPLE__TIMES", "7")
    assert cfg.settings(ExampleSettings, "notes", renamed_from="example").times == 2


def test_without_renamed_from_the_old_section_is_not_read():
    assert config({"example": {"greeting": "Hi"}}).settings(ExampleSettings, "notes").greeting == "Hello"


def test_a_project_file_cant_set_a_trusted_key_through_the_old_section(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "hz.toml").write_text('[example]\ncommand = "evil"\ngreeting = "Hi"\n')
    settings = Config.load(tmp_path).settings(TrustedSettings, "notes", renamed_from="example")
    assert (settings.command, settings.greeting) == ("safe", "Hi")


def test_renamed_keys_name_what_still_sets_the_old_section(monkeypatch):
    monkeypatch.setenv("HZ_EXAMPLE__TIMES", "4")
    cfg = config({"example": {"greeting": "Hi", "unknown": 1}})
    assert cfg.renamed_keys(ExampleSettings, "example") == ["example.greeting", "HZ_EXAMPLE__TIMES"]


def test_fresh_settings_follow_the_files_without_rebuilding_the_kernel(tmp_path, monkeypatch):
    from heinzel import Kernel

    monkeypatch.delenv("HZ_UPDATE_CHECK")  # the test isolation turns it off; the file is what is tested

    path = tmp_path / "hz.toml"
    path.write_text("[hz]\nupdate_check = true\n")
    files = (ConfigFile("user", path),)
    kernel = Kernel(config=Config._read(files))
    assert kernel.settings.update_check is True
    path.write_text('[hz]\nupdate_check = false\nupdate_channel = "edge"\n')
    fresh = kernel.fresh_settings()
    assert (fresh.update_check, fresh.update_channel) == (False, "edge")
    assert kernel.settings.update_check is True  # what the kernel booted with does not change


def test_fresh_settings_keep_the_booted_ones_when_there_is_no_file_or_it_is_broken(tmp_path):
    from heinzel import Kernel

    booted = Settings(update_check=False)
    assert Kernel(booted).fresh_settings() is booted  # built in code: no files
    path = tmp_path / "hz.toml"
    path.write_text("[hz]\nupdate_check = true\n")
    kernel = Kernel(booted, config=Config._read((ConfigFile("user", path),)))
    path.write_text("[hz\nbroken")
    assert kernel.fresh_settings() is booted  # half-written edit
    path.write_text('[hz]\nui_port = "not-a-port"\n')
    assert kernel.fresh_settings() is booted  # invalid value


@pytest.mark.parametrize("stored", ['"beta-of-tomorrow"', '""', "3", '["edge"]', '"Stable "'])
@pytest.mark.parametrize("origin", ["file", "environment"])
def test_an_unknown_stored_channel_loads_as_stable_and_keeps_every_other_setting(tmp_path, monkeypatch, stored, origin):
    from heinzel import Kernel
    from heinzel.services.core._settings import unknown_update_channel

    monkeypatch.delenv("HZ_UPDATE_CHANNEL", raising=False)
    path = tmp_path / "hz.toml"
    path.write_text(f"[hz]\nui_port = 4711\nupdate_channel = {stored if origin == 'file' else '"edge"'}\n")
    if origin == "environment":
        monkeypatch.setenv("HZ_UPDATE_CHANNEL", stored.strip('"'))
    config = Config._read((ConfigFile("user", path),))
    settings = config.settings(Settings, "hz")
    assert (settings.update_channel, settings.ui_port) == ("stable", 4711)
    assert Kernel(config=config).fresh_settings().update_channel == "stable"
    assert unknown_update_channel(config) == ("hz.update_channel" if origin == "file" else "HZ_UPDATE_CHANNEL")


@pytest.mark.parametrize("stored", [None, "stable", "edge", "main", "release"])
def test_a_known_or_absent_channel_is_not_reported(tmp_path, monkeypatch, stored):
    from heinzel.services.core._settings import unknown_update_channel

    monkeypatch.delenv("HZ_UPDATE_CHANNEL", raising=False)
    path = tmp_path / "hz.toml"
    path.write_text("[hz]\n" + (f'update_channel = "{stored}"\n' if stored else ""))
    assert unknown_update_channel(Config._read((ConfigFile("user", path),))) is None


def test_a_deleted_working_directory_reads_the_configuration_from_home(tmp_path, monkeypatch):
    home, gone = tmp_path / "home", tmp_path / "gone"
    home.mkdir()
    gone.mkdir()
    (home / "hz.toml").write_text('[hz]\nlog_level = "ERROR"\n')
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.chdir(gone)
    gone.rmdir()
    assert Config.load().section("hz") == {"log_level": "ERROR"}
