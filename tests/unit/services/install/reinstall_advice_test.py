"""The one helper that words a reinstall: which version decides, and what an unknown one means."""

import json
from types import SimpleNamespace

import pytest

from heinzel import HeinzelError
from heinzel.services.install import _reinstall_advice as advice

pytestmark = pytest.mark.unit


@pytest.fixture
def mac(tmp_path, monkeypatch):
    for name in ("CONFIG_HOME", "DATA_DIR", "STATE_DIR"):
        monkeypatch.setenv(f"HZ_{name}", str(tmp_path))
    monkeypatch.setattr(advice.Path, "home", lambda: tmp_path)
    monkeypatch.delenv("HZ_UPDATE_CHANNEL", raising=False)
    return tmp_path


def edge(mac):
    (mac / "config.toml").write_text('[hz]\nupdate_channel = "edge"\n')


@pytest.mark.parametrize(
    ("installed", "kept", "command"),
    [
        (None, None, "uvx --from heinzel@latest hz-install"),
        ("0.9.98", None, "uvx --from heinzel@latest hz-install"),
        ("0.9.99rc2", "0.9.98", advice.exact_command(advice.Version("0.9.99rc2"))),
        ("0.9.98", "0.9.99rc2", advice.exact_command(advice.Version("0.9.99rc2"))),
        ("0.9.99rc3", "0.9.99rc2", advice.exact_command(advice.Version("0.9.99rc3"))),
        ("0.9.99rc3", "0.9.99", "uvx --from heinzel@latest hz-install"),
        ("0.9.99.dev1", None, advice.exact_command(advice.Version("0.9.99.dev1"))),
        ("not a version", None, "uvx --from heinzel@latest hz-install"),
    ],
)
def test_the_newer_of_tool_and_data_decides(mac, installed, kept, command):
    """A candidate is named with its profile: the installers of 0.9.99rc1 to rc22 do not follow the channel."""
    edge(mac)
    if kept is not None:
        (mac / "standard-app.json").write_text(json.dumps({"core_version": kept}))
    assert advice.repair_command(installed) == command


def test_stable_names_the_exact_candidate_and_the_launcher_only_opens_on_edge(mac):
    exact = advice.exact_command(advice.Version("0.9.99rc2"))
    assert advice.repair_command("0.9.99rc2") == exact
    assert advice.repair_command("0.9.99rc2", launcher=True) == exact
    edge(mac)
    assert advice.repair_command("0.9.99rc2", launcher=True) == "uvx heinzel@0.9.99rc2"
    assert advice.repair_command("0.9.98", launcher=True) == "uvx heinzel@latest"


def test_unreadable_settings_still_give_a_command(mac):
    (mac / "config.toml").write_text("[hz\n")
    assert advice.repair_command("0.9.99rc2") == advice.exact_command(advice.Version("0.9.99rc2"))


def test_a_tool_that_cannot_be_read_has_no_version():
    def unreadable():
        msg = "half installed"
        raise HeinzelError(msg)

    assert advice.tool_version(SimpleNamespace(installed_core_version=lambda: "0.9.98")) == "0.9.98"
    assert advice.tool_version(SimpleNamespace(installed_core_version=unreadable)) is None
