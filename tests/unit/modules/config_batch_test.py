"""Several settings written as one change: validated together, saved in one write or not at all."""

import pathlib
import tomllib

import pytest
from pydantic import model_validator

from heinzel import Config, HeinzelError, Module, ModuleSettings
from heinzel.kernel import ConfigFile
from heinzel.modules.system.config import ConfigService
from heinzel.services.core._config import env_prefix

pytestmark = pytest.mark.unit


class Window(ModuleSettings):
    """Settings whose values are only valid together."""

    low: int = 1
    high: int = 2
    loud: bool = False
    name: str = "Hello"

    @model_validator(mode="after")
    def _ordered(self) -> "Window":
        if self.low >= self.high:
            msg = "low must be below high"
            raise ValueError(msg)
        return self


@pytest.fixture
def service(make_kernel, tmp_path, monkeypatch):
    monkeypatch.setenv("HZ_CONFIG_HOME", str(tmp_path))
    module = Module("window", "x")
    module.settings(Window)
    return ConfigService(make_kernel(window=module, config=Config(files=(), data={})))


def _file(tmp_path):
    return tomllib.loads((tmp_path / "config.toml").read_text(encoding="utf-8"))


def test_writes_several_settings_and_removals_in_one_save(service, tmp_path, monkeypatch):
    service.set("window.name", "Moin")
    saves = []
    real_replace = pathlib.Path.replace

    def counted(self, target):
        saves.append(target)
        return real_replace(self, target)

    monkeypatch.setattr("pathlib.Path.replace", counted)
    path = service.set_many(["window.loud=true", "window.low=5", "window.high=9"], unset=["window.name"])
    assert len(saves) == 1
    assert path == tmp_path / "config.toml"
    assert _file(tmp_path) == {"window": {"loud": True, "low": 5, "high": 9}}


def test_validates_the_changes_together_not_one_by_one(service, tmp_path):
    # low=5 alone breaks low < high (high is 2); with high=9 in the same change it is valid.
    with pytest.raises(HeinzelError, match="low must be below high"):
        service.set("window.low", "5")
    service.set_many(["window.low=5", "window.high=9"])
    assert _file(tmp_path) == {"window": {"low": 5, "high": 9}}


@pytest.mark.parametrize(
    ("assign", "unset", "message"),
    [
        (["window.loud=true", "window.low=many"], [], r"Invalid value for window\.low"),
        (["window.loud=true", "window.low=7"], [], "low must be below high"),
        (["window.loud=true", "window.nope=1"], [], r"Unknown setting 'window\.nope'"),
        (["window.loud"], [], r"KEY=VALUE.*window\.loud"),
        (["window.loud=true", "window.loud=false"], [], r"window\.loud more than once"),
        (["window.loud=true"], ["window.loud"], r"window\.loud more than once"),
        ([], [], "Nothing to change"),
    ],
)
def test_one_bad_change_writes_nothing(service, tmp_path, assign, unset, message):
    service.set("window.name", "Moin")
    before = (tmp_path / "config.toml").read_text(encoding="utf-8")
    with pytest.raises(HeinzelError, match=message):
        service.set_many(assign, unset=unset)
    assert (tmp_path / "config.toml").read_text(encoding="utf-8") == before


def test_removing_a_setting_the_file_does_not_hold_is_already_done(service, tmp_path):
    service.set_many(["window.loud=true"], unset=["window.name"])
    assert _file(tmp_path) == {"window": {"loud": True}}


def test_a_value_may_contain_an_equals_sign(service, tmp_path):
    service.set_many(["window.name=a=b"])
    assert _file(tmp_path) == {"window": {"name": "a=b"}}


def test_an_update_channel_this_hz_does_not_know_is_kept_but_never_written(service, tmp_path):
    path = tmp_path / "config.toml"
    path.write_text('[hz]\nupdate_channel = "of-tomorrow"\n')
    service.set_many(["hz.ui_port=4711"])  # any other setting can still be saved
    assert 'update_channel = "of-tomorrow"' in path.read_text()
    for change in (lambda: service.set("hz.update_channel", "nightly"), lambda: service.set("hz.update_channel", "3")):
        with pytest.raises(HeinzelError, match="is unknown; one of: stable, beta, edge, main"):
            change()
    with pytest.raises(HeinzelError, match="is unknown"):
        service.set_many(["hz.update_channel=nightly"])
    service.set("hz.update_channel", "edge")
    assert 'update_channel = "edge"' in path.read_text()
    service.set("hz.update_channel", "dev")  # what people read; an older hz knows only the stored word
    assert _file(tmp_path)["hz"]["update_channel"] == "edge"
    service.set_many(["hz.update_channel=beta"])
    assert _file(tmp_path)["hz"]["update_channel"] == "beta"


class Told(ModuleSettings):
    """A plugin's rule over two settings, which quotes the one that was there."""

    token: str = ""
    limit: int = 1

    @model_validator(mode="after")
    def _fits(self) -> "Told":
        if self.token and self.limit > 5:
            msg = f"token {self.token} allows no more than 5"
            raise ValueError(msg)
        return self


@pytest.mark.parametrize("source", ["file", "variable"])
def test_a_rule_across_settings_never_shows_the_other_value(make_kernel, tmp_path, monkeypatch, source):
    monkeypatch.setenv("HZ_CONFIG_HOME", str(tmp_path))
    module = Module("told", "x")
    module.settings(Told)
    file = tmp_path / "config.toml"
    file.write_text('[told]\ntoken = "tok_marker"\n' if source == "file" else "", encoding="utf-8")
    if source == "variable":
        monkeypatch.setenv(f"{env_prefix('told')}TOKEN", "tok_marker")
    service = ConfigService(make_kernel(told=module, config=Config._read((ConfigFile("user", file),))))
    with pytest.raises(HeinzelError, match="told would not be valid any more") as caught:
        service.set("told.limit", "9")
    assert "tok_marker" not in str(caught.value)
    service.set("told.limit", "4")
