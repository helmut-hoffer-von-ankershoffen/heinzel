"""The channel Dev under its earlier name (stored as `edge` up to 0.9.99): no Mac loses it, the name is gone."""

import json
import re
import subprocess
import tomllib
from datetime import UTC, datetime
from pathlib import Path

import pytest

from heinzel import ConfigEditor, HeinzelError, Kernel, Settings
from heinzel.heads.web._auto_update import AutoUpdater
from heinzel.kernel import CorePin
from heinzel.kernel._config import Config, ConfigFile
from heinzel.modules.system.config._service import ConfigService
from heinzel.modules.system.updater._schedule_plan import Plan
from heinzel.services.core._earlier_channel import rewrite
from heinzel.services.core._settings import unknown_update_channel
from heinzel.services.install import _chosen_wheel
from heinzel.testing import scaled

pytestmark = pytest.mark.unit
ROOT = Path(__file__).resolve().parents[2]

WRITTEN_BY_RC31 = '[hz]\nupdate_channel = "edge"\n'
"""Byte for byte what `hz system config set hz.update_channel edge` of 0.9.99rc31 and rc32 wrote (22 Dec 2026)."""
WHEEL = "https://github.com/helmut-hoffer-von-ankershoffen/heinzel/releases/download/v0.9.99rc31/heinzel-0.9.99rc31.whl"


@pytest.fixture
def mac(tmp_path, monkeypatch):
    """A computer whose settings file rc31 wrote, and its kernel as the newer hz boots it."""
    monkeypatch.delenv("HZ_UPDATE_CHANNEL", raising=False)
    monkeypatch.setenv("HZ_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("HZ_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("HZ_CACHE_DIR", str(tmp_path / "cache"))
    path = tmp_path / "config/config.toml"
    path.parent.mkdir()
    path.write_text(WRITTEN_BY_RC31)

    def boot():
        config = Config._read((ConfigFile("user", path),))
        kernel = Kernel(settings=config.settings(Settings, "hz"), config=config)
        kernel.bind(ConfigEditor, ConfigService(kernel))
        return kernel

    return path, boot


def start(kernel, version="0.9.100", **plan):
    """The web server of hz `version` starts, with the plan the server before it left."""
    folder = kernel.settings.state_dir / "web"
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    if plan:
        (folder / "auto-update.json").write_text(json.dumps(plan))
    return AutoUpdater(
        kernel,
        restart=lambda: None,
        version=version,
        development=None,
        clock=lambda: datetime(2026, 12, 30, tzinfo=UTC),
    )


def test_a_file_that_rc31_wrote_is_dev_before_anything_is_rewritten(mac):
    path, boot = mac
    kernel = boot()
    assert kernel.settings.update_channel == "dev"
    assert unknown_update_channel(kernel.config) is None  # doctor and the installer have nothing to say
    assert path.read_text() == WRITTEN_BY_RC31


def test_an_automatic_update_from_rc31_keeps_the_channel_and_names_it_once(mac):
    path, boot = mac
    plan = {"core": "0.9.100", "restarting_to": "0.9.100", "edge_seen": "0.9.100", "edge_seen_digest": "d" * 64}
    server = start(boot(), **plan)
    assert path.read_text() == '[hz]\nupdate_channel = "dev"\n'
    assert (server.plan.seen_version, server.plan.seen_digest) == ("0.9.100", "d" * 64)  # a replaced wheel is noticed
    assert server.plan.restarting_to is None
    written = path.stat().st_mtime_ns
    assert boot().settings.update_channel == "dev"
    start(boot())
    assert path.stat().st_mtime_ns == written  # once


def test_comments_and_every_other_setting_stay(mac):
    path, boot = mac
    path.write_text('# mine\n[hz]\nui_port = 4711 # kept\nupdate_channel = "edge" # early\n\n[example]\nname = "x"\n')
    start(boot())
    text = path.read_text()
    assert "# mine" in text
    assert "ui_port = 4711 # kept" in text
    assert tomllib.loads(text) == {"hz": {"ui_port": 4711, "update_channel": "dev"}, "example": {"name": "x"}}


def test_a_development_server_and_another_channel_write_nothing(mac):
    path, boot = mac
    AutoUpdater(boot(), restart=lambda: None, version="0.9.100", development="a checkout")
    assert path.read_text() == WRITTEN_BY_RC31
    for text in ('[hz]\nupdate_channel = "beta"\n', '[hz]\nupdate_channel = "of-tomorrow"\n', "[hz]\nui_port = 4711\n"):
        path.write_text(text)
        start(boot())
        assert path.read_text() == text


def test_a_file_that_cannot_be_written_still_means_dev(mac, monkeypatch):
    path, boot = mac
    kernel = boot()

    def refuse(*_):
        message = "the settings file is locked"
        raise HeinzelError(message)

    monkeypatch.setattr(kernel.resolve(ConfigEditor), "write", refuse)
    start(kernel)
    assert path.read_text() == WRITTEN_BY_RC31
    assert boot().settings.update_channel == "dev"


def test_the_environment_variable_and_a_projects_file_are_translated_and_never_written(tmp_path, monkeypatch):
    monkeypatch.setenv("HZ_UPDATE_CHANNEL", "edge")
    assert (Settings().update_channel, unknown_update_channel(Config.empty())) == ("dev", None)
    monkeypatch.delenv("HZ_UPDATE_CHANNEL")
    path = tmp_path / "hz.toml"
    path.write_text(WRITTEN_BY_RC31)
    config = Config._read((ConfigFile("project", path),))
    assert config.settings(Settings, "hz").update_channel == "dev"
    assert rewrite(config, lambda *_: pytest.fail("a project's file is not hz's to write")) is False


def test_the_saved_plan_of_a_computer_that_left_dev_keeps_its_wheel_updating(tmp_path):
    """rc31 noted no wheel as its own: on Stable only the old plan shows that hz chose it, not a person."""
    state = tmp_path / "state"
    (state / "web").mkdir(parents=True)
    pin = CorePin("url", f"heinzel @ {WHEEL}", WHEEL)
    assert not _chosen_wheel.follows(state, pin, "stable")
    (state / _chosen_wheel.PLAN).write_text(json.dumps({"edge_seen": "0.9.99rc31"}))
    assert _chosen_wheel.follows(state, pin, "stable")
    saved = Plan.from_json({"edge_seen": "0.9.99rc31"}).to_json()
    assert saved["seen_version"] == "0.9.99rc31"
    assert not any("edge" in key for key in saved)


# ------------------------------------------------------------------------------------------------ the name stays gone
CHANNEL_WORD = re.compile(
    r"""["'`]edge["'`]|\bedge[ -](?:channel|releases?|builds?|wheels?|candidates?|fleet|installations?|versions?)\b"""
    r"""|\b(?:on|follows?|(?<!edge )to|from|than|leaving) edge\b|\bedge(?:_|-v|-channel|\.yml|\.json)"""
    r"""|(?<!pad)_edge\b"""
    r"""|\bEDGE_|[a-z]\.edge\b(?!Runtime)|[=|]edge\b|EdgeRelease"""
    r"""|\bEdge (?:channel|release|build|wheel)|\bcalled Edge""",
)
ALLOWED = {
    "src/heinzel/services/core/_earlier_channel.py": "the one place that reads the earlier name, with its end",
    "apple/App/Endpoint.swift": "an hz up to 0.9.99 on another Mac answers it",
    "apple/App/WorkspaceDirectory.swift": "the same, for where that hz was installed from",
    "apple/App/WorkspaceDirectoryRow.swift": "the same, for a sighting kept from one",
    "apple/tests/WorkspaceDirectoryRowTests.swift": "tests that answer",
    "apple/tests/WorkspaceFooterGeometryTests.swift": "tests that answer",
    "docs/adr/0114-green-main-releases-to-dev-and-acceptance-promotes-to-stable.md": "says once what Dev was called",
    "docs/guides/install.md": "says once what Dev was called",
    "tests/unit/cross_version_imports_test.py": "names of the published kernel that are gone",
    "tests/unit/dev_channel_name_test.py": "this test",
    "tests/unit/heads/install_channel_test.py": "the installer reads an old file",
    "tests/unit/modules/config_batch_test.py": "the earlier name is refused when somebody writes it",
}
"""Each file that may still name the channel's earlier word, with why. This list only shrinks."""
OTHER_EDGES = re.compile(
    r"modules/(?:graph|heinzel|ui)/|components/graph|pages/(?:graph|workflow)|team-graph|openapi\.json|schema\.d\.ts"
    r"|CountdownPanel\.swift|pnpm-lock|mirror|browser_runtime_setup|contexts_test|workspaceAnchor|web/src/(?:sound|audio)"
    r"|calendar|agendaModel|public_suffix|docs/(?:research|adr/00)|heinzel_graph|apple_soundscape|CHANGELOG\.md|\.svg$"
)
"""Files about the edges of graphs, windows and pictures, and about hosts with that name."""


def test_the_channels_earlier_name_does_not_come_back():
    listed = subprocess.run(
        ["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, check=True, timeout=scaled(30)
    ).stdout.decode()
    found: dict[str, list[str]] = {}
    for name in filter(None, listed.split("\0")):
        path = ROOT / name
        if OTHER_EDGES.search(name) or path.is_symlink() or not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        if re.search(r"(?:^|[/_.-])edge(?:[_.-]|$)", name):
            found.setdefault(name, []).append("the file's name")
        if "dge" in text or "EDGE" in text:
            lines = enumerate(text.splitlines(), 1)
            found.setdefault(name, []).extend(
                f"{at}: {line.strip()}" for at, line in lines if CHANNEL_WORD.search(line)
            )
    found = {name: lines for name, lines in found.items() if lines}
    assert {name: lines for name, lines in found.items() if name not in ALLOWED} == {}, "say Dev, and store `dev`"
    assert sorted(ALLOWED.keys() - found.keys()) == [], "take these out of ALLOWED"


@pytest.mark.parametrize(
    "line",
    [
        'settings.update_channel == "edge"',
        "plan.edge_seen",
        "Automatic updates on edge install at once",
        "the edge channel",
        "class EdgeRelease:",
        "RELEASE_CHANNELS=edge",
        "releases/download/edge-v0.9.11",
    ],
)
def test_the_search_finds_the_ways_the_name_was_written(line):
    assert CHANNEL_WORD.search(line)


@pytest.mark.parametrize(
    "line",
    ["at the right edge of the app", "safeAreaInset(edge: .bottom)", "acknowledge", "MAX_LEDGER", "Chrome, Edge"],
)
def test_the_search_leaves_other_edges_alone(line):
    assert not CHANNEL_WORD.search(line)
