"""The channel Dev under its earlier name (stored as `edge` up to 0.9.99): no Mac loses it, the name is gone."""

import json
import re
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from heinzel import ConfigEditor, HeinzelError, Kernel, Settings, __version__
from heinzel.heads.web._auto_update import AutoUpdater
from heinzel.kernel import CorePin, Installation
from heinzel.kernel._config import Config, ConfigFile
from heinzel.modules import system
from heinzel.modules.system.config._service import ConfigService
from heinzel.modules.system.updater._schedule_plan import Plan
from heinzel.services.core import _earlier_channel
from heinzel.services.core._settings import unknown_update_channel
from heinzel.services.install import _chosen_wheel
from heinzel.testing import scaled

pytestmark = pytest.mark.unit
ROOT = Path(__file__).resolve().parents[2]

WRITTEN_BY_RC31 = '[hz]\nupdate_channel = "edge"\n'
"""Byte for byte what `hz system config set hz.update_channel edge` of 0.9.99rc31 and rc32 wrote (22 Dec 2026)."""
NAMED_NOW = WRITTEN_BY_RC31.replace("edge", "dev")
NEW = __version__
WHEEL = "https://github.com/helmut-hoffer-von-ankershoffen/heinzel/releases/download/v0.9.99rc31/heinzel-0.9.99rc31.whl"


class Tool:
    """The installed uv tool as the updater asks it: by default the running hz, verified and recorded."""

    is_tool = True

    def __init__(self, prefix):
        self.prefix, self.version, self.recorded, self.asked = prefix, NEW, True, 0
        prefix.mkdir(parents=True)

    def installed_core_version(self):
        self.asked += 1
        return self.version

    def startup_state_matches(self):
        return self.recorded

    def core_pin(self):
        return None


@pytest.fixture
def mac(tmp_path, monkeypatch):
    """A computer whose settings file rc31 wrote, with the newer hz installed; `boot` starts a process of it."""
    monkeypatch.delenv("HZ_UPDATE_CHANNEL", raising=False)
    monkeypatch.setenv("HEINZEL_AUTO_UPDATE_TEST", "1")  # judged as an installed hz, not as a test
    for name in ("CONFIG_HOME", "STATE_DIR", "CACHE_DIR"):
        monkeypatch.setenv(f"HZ_{name}", str(tmp_path / name))
    path = tmp_path / "CONFIG_HOME/config.toml"
    path.parent.mkdir()
    path.write_text(WRITTEN_BY_RC31)
    tool = Tool(tmp_path / "tools/heinzel")

    def boot():
        config = Config._read((ConfigFile("user", path),))
        kernel = Kernel(settings=config.settings(Settings, "hz"), config=config)
        kernel.bind(ConfigEditor, ConfigService(kernel))
        kernel.bind(Installation, tool)
        return kernel

    return SimpleNamespace(path=path, boot=boot, tool=tool, state=tmp_path / "STATE_DIR")


def start(kernel, **plan):
    """The web server of the newer hz starts, with the plan the server before it left; its saved plan then."""
    folder = kernel.settings.state_dir / "web"
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    if plan:
        (folder / "auto-update.json").write_text(json.dumps(plan))
    clock = lambda: datetime(2026, 12, 30, tzinfo=UTC)  # noqa: E731
    server = AutoUpdater(kernel, restart=lambda: None, version=NEW, development=None, clock=clock)
    saved = folder / "auto-update.json"
    return server, json.loads(saved.read_text()) if saved.exists() else {}


def by_hand(kernel, fails=None):
    """`hz system update` of the newer hz; `fails` is what the updater says instead of updating."""

    def update(*_args, **_kwargs):
        if fails:
            raise HeinzelError(fails)
        return SimpleNamespace(model_copy=lambda update: update)

    service = SimpleNamespace(plan=lambda **_: SimpleNamespace(token="t"), update=update)
    return system.update(service, kernel)


def test_a_file_that_rc31_wrote_is_dev_before_anything_is_rewritten(mac):
    kernel = mac.boot()
    assert kernel.settings.update_channel == "dev"
    assert unknown_update_channel(kernel.config) is None  # doctor and the installer have nothing to say
    assert mac.path.read_text() == WRITTEN_BY_RC31


SEEN = {"edge_seen": NEW, "edge_seen_digest": "d" * 64}


def test_an_automatic_update_from_rc31_keeps_the_channel_and_names_it_once(mac):
    server, saved = start(mac.boot(), core=NEW, restarting_to=NEW, **SEEN)
    assert mac.path.read_text() == NAMED_NOW
    assert (server.plan.seen_version, server.plan.seen_digest) == (NEW, "d" * 64)  # a replaced wheel is noticed
    assert server.plan.restarting_to is None
    assert not SEEN.keys() & saved.keys()
    written, asked = mac.path.stat().st_mtime_ns, mac.tool.asked
    assert mac.boot().settings.update_channel == "dev"
    start(mac.boot())
    assert mac.path.stat().st_mtime_ns == written  # once
    assert mac.tool.asked == asked  # and the tool is not read through again for it


def test_an_update_by_hand_names_it_too_on_a_computer_without_a_web_server(mac):
    by_hand(mac.boot())
    assert mac.path.read_text() == NAMED_NOW


def outside_its_tool(mac, monkeypatch):
    """`uv tool run`, or a checkout: this hz only runs."""
    del monkeypatch
    mac.tool.is_tool = False


def the_old_one_is_installed(mac, monkeypatch):
    """The old hz was put back under this process, or another one is installed beside it."""
    del monkeypatch
    mac.tool.version = "0.9.99rc31"


def not_verified_yet(mac, monkeypatch):
    """uv put the files there; the trial start has not answered."""
    del monkeypatch
    mac.tool.recorded = False


def for_development(mac, monkeypatch):
    """A state folder that is not the default, as the trial start and a test have."""
    del mac
    monkeypatch.delenv("HEINZEL_AUTO_UPDATE_TEST")


def left_over(relative):
    def change(mac, monkeypatch):
        del monkeypatch
        path = (mac.tool.prefix if relative.startswith(".") else mac.state) / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()

    change.__name__ = relative
    return change


@pytest.mark.parametrize("way", ["server", "by hand"])
@pytest.mark.parametrize(
    "before",
    [
        outside_its_tool,
        the_old_one_is_installed,
        not_verified_yet,
        for_development,
        left_over("auto-update/before-update"),
        left_over("auto-update/before-update.partial"),
        left_over("auto-update/after-update"),
        left_over("daemon/mutation-pending.json"),
        left_over("daemon/standard-install-pending.json"),
        left_over(".heinzel-startup-pending"),
    ],
    ids=lambda change: change.__name__,
)
def test_nothing_is_renamed_while_an_earlier_hz_is_installed_or_can_come_back(mac, monkeypatch, before, way):
    before(mac, monkeypatch)
    if way == "by hand":
        by_hand(mac.boot())
    else:
        server, saved = start(mac.boot(), core=NEW, **SEEN)
        assert (server.plan.seen_version, server.plan.seen_digest) == (NEW, "d" * 64)
        assert {name: saved[name] for name in SEEN} == SEEN  # what the earlier hz reads when it is back
    assert mac.path.read_text() == WRITTEN_BY_RC31
    assert mac.boot().settings.update_channel == "dev"


def test_an_update_by_hand_that_is_refused_renames_nothing(mac):
    with pytest.raises(HeinzelError, match="wasn't installed"):
        by_hand(mac.boot(), fails="Heinzelmännchen wasn't installed with `uv tool install`")
    assert mac.path.read_text() == WRITTEN_BY_RC31


def test_comments_and_every_other_setting_stay(mac):
    text = '# mine\n[hz]\nui_port = 4711 # kept\nupdate_channel = "edge" # early\n\n[example]\nname = "x"\n'
    mac.path.write_text(text)
    start(mac.boot())
    assert mac.path.read_text() == text.replace("edge", "dev")


def test_a_choice_made_at_the_same_moment_stays(mac, monkeypatch):
    """Somebody saves Stable after this start read the file and before it has the file's lock."""
    kernel = mac.boot()
    recorded = mac.tool.startup_state_matches

    def chooses():
        ConfigService(kernel).set("hz.update_channel", "stable")
        return recorded()

    monkeypatch.setattr(mac.tool, "startup_state_matches", chooses)
    start(kernel)
    assert mac.path.read_text() == '[hz]\nupdate_channel = "stable"\n'


def test_a_development_server_and_another_channel_write_nothing(mac):
    AutoUpdater(mac.boot(), restart=lambda: None, version=NEW, development="a checkout")
    assert mac.path.read_text() == WRITTEN_BY_RC31
    for text in ('[hz]\nupdate_channel = "beta"\n', '[hz]\nupdate_channel = "of-tomorrow"\n', "[hz]\nui_port = 4711\n"):
        mac.path.write_text(text)
        start(mac.boot())
        assert mac.path.read_text() == text


def test_a_file_that_cannot_be_written_still_means_dev(mac, monkeypatch):
    kernel = mac.boot()

    def refuse(*_):
        message = "the settings file is locked"
        raise HeinzelError(message)

    monkeypatch.setattr(kernel.resolve(ConfigEditor), "replace", refuse)
    _, saved = start(kernel, **SEEN)
    assert mac.path.read_text() == WRITTEN_BY_RC31
    assert saved["edge_seen"] == NEW
    assert mac.boot().settings.update_channel == "dev"


def test_the_environment_variable_is_translated_and_a_projects_file_chooses_no_channel(tmp_path, monkeypatch):
    monkeypatch.setenv("HZ_UPDATE_CHANNEL", "edge")
    assert (Settings().update_channel, unknown_update_channel(Config.empty())) == ("dev", None)
    monkeypatch.delenv("HZ_UPDATE_CHANNEL")
    path = tmp_path / "hz.toml"
    path.write_text(WRITTEN_BY_RC31)
    config = Config._read((ConfigFile("project", path),))
    assert config.settings(Settings, "hz").update_channel == "stable"
    assert unknown_update_channel(config) is None
    assert not _earlier_channel.stored(config)  # a project's file is not hz's to write either
    path.write_text('[hz]\nupdate_channel = "nightly"\n')
    assert unknown_update_channel(Config._read((ConfigFile("project", path),))) is None  # nor one to complain about


def test_the_saved_plan_of_a_computer_that_left_dev_keeps_its_wheel_updating(tmp_path):
    """rc31 noted no wheel as its own: on Stable only the old plan shows that hz chose it, not a person."""
    state = tmp_path / "state"
    (state / "web").mkdir(parents=True)
    pin = CorePin("url", f"heinzel @ {WHEEL}", WHEEL)
    assert not _chosen_wheel.follows(state, pin, "stable")
    (state / _chosen_wheel.PLAN).write_text(json.dumps({"edge_seen": "0.9.99rc31"}))
    assert _chosen_wheel.follows(state, pin, "stable")
    plan = Plan.from_json({"edge_seen": "0.9.99rc31"})
    assert plan.to_json()["seen_version"] == plan.to_json()["edge_seen"] == "0.9.99rc31"
    plan.earlier = False
    assert not any("edge" in key for key in plan.to_json())


# ------------------------------------------------------------------------------------------------ the name stays gone
WORD = re.compile(r"(?<![A-Za-z])(?:edge|Edge|EDGE)(?![a-z])|[a-z]Edge(?![a-z])")
"""The word, also as a part of a name: `edge`, `edge_seen`, `on_edge`, `EDGE_WHEEL`, `EdgeRelease`, `optionalEdge`."""
OTHER_EDGE = re.compile(
    r"(?i)\b(?:right|left|top|bottom|upper|lower|screen|window|viewport|workspace|longest|trailing|leading|pad|its own)"
    r"[ _-]edge\b|\bedge to edge\b|\bLONGEST_EDGE\b|\bat the edge of\b|\bedge cases?\b"
    r"|Chrome(?:, |/)Edge\b|\bGraphEdge\b|`needs` edge|graph has an edge|edge leads to|iOS-to-verdict edge|iOS edge"
    r"|no_edge_to_or_from|anonymous(?: download |-)edge|flapping edge|and edge blocks|/edge-certificates/"
    r"|\bMicrosoft Edge\b|\bmicrosoft-edge\b"
)
"""What the word is about elsewhere: a border, a browser, a graph, a content network. Say which one and it may stay."""
SCREENS = re.compile(
    r"^(?:apple|desktop|design|relay)/"
    r"|^web/(?!src/(?:features/runtime|messages|api)/|src/layout/(?:UpdateChannel|settingsSections)|e2e/update-)"
)
"""Where pictures and windows are drawn, `edge` is mostly a border: only what can mean the channel counts there."""
ON_SCREENS = re.compile(
    r"""["'`]edge["'`]|(?i:channel).*(?<![A-Za-z])[eE]dge(?![a-z])|(?<![A-Za-z])[eE]dge(?![a-z]).*(?i:channel)"""
    r"""|\bedge (?:releases?|builds?|wheels?|candidates?)\b|\bon [eE]dge\b|\bedge_|\bedge-v|\bEdge[A-Z(]"""
    r"""|(?<!Chrome/)\bEdge\b(?! or Safari)"""
)
GENERATED = re.compile(r"^web/(?:openapi\.json|src/api/schema\.d\.ts)$")
IN_THE_API = re.compile(
    r"""["'`]edge(?:_\w+)?["'`]|(?<![\w"])edge(?:_\w+)?\??:"""
    r"""|\b(?:on|follows|the) [eE]dge\b(?! from| of)|\b(?:stable|beta|dev|main),? (?:or )?edge\b|\bEdge [A-Z]"""
)
"""A field, a value of a list or a sentence about the channel; the graph's `Edge` and its description are not one."""
ALLOWED = {
    "src/heinzel/services/core/_earlier_channel.py": (3, "the one place that knows the earlier name, with its end"),
    "apple/App/Endpoint.swift": (1, "an hz up to 0.9.99 on another Mac answers it"),
    "apple/App/WorkspaceDirectory.swift": (1, "the same, for where that hz was installed from"),
    "apple/App/WorkspaceDirectoryRow.swift": (1, "the same, for a sighting kept from one"),
    "apple/tests/WorkspaceDirectoryRowTests.swift": (1, "a test that answers it"),
    "apple/tests/WorkspaceFooterGeometryTests.swift": (2, "a test that answers it"),
    "docs/adr/0114-green-main-releases-to-dev-and-acceptance-promotes-to-stable.md": (1, "says what Dev was called"),
    "docs/guides/install.md": (1, "says what Dev was called"),
    "tests/integration/earlier_channel_real_uv_test.py": (
        0,
        "an update from an hz that stored it, killed at each step",
    ),
    "tests/unit/cross_version_imports_test.py": (3, "names an earlier hz holds in memory"),
    "tests/unit/dev_channel_name_test.py": (0, "this test"),
    "tests/unit/heads/install_channel_test.py": (1, "the installer reads an old file"),
    "tests/unit/modules/config_batch_test.py": (1, "the earlier name is refused when somebody writes it"),
}
"""Each file that may still name the channel's earlier word: in how many lines (0: a test about it), and why."""
OTHER_FILES = re.compile(
    r"^CHANGELOG\.md$|^docs/(?:adr/00(?:23|24|34|46|49|52|68)-|research/|schemas/team-graph)|/CountdownPanel\.swift$"
    r"|^src/heinzel/modules/(?:graph/|heinzel/_(?:graph|models|results)\.py$|ui/browser/)|^web/src/api/device\.ts$"
    r"|^src/heinzel/modules/heinzel/_(?:making/|make_\w+\.py$|thing_\w+\.py$|note_(?:index|models|shown)\.py$)"
    r"|^tests/unit/modules/heinzel_make_picture_test\.py$|^web/src/components/net/"
    r"|ubuntu_browser_mirror|browser_runtime_setup|^tests/unit/(?:contexts_test|modules/(?:graph_|heinzel_graph))"
    r"|^web/src/(?:components/graph/|pages/(?:graph|workflow)/|layout/agendaModel)"
    r"|apple_soundscape_widget|pnpm-lock\.yaml$|public_suffix_list|\.svg$"
)
"""History, and files about the edges of graphs and pictures, and about hosts with that name."""


def names_the_channel(name: str, line: str) -> bool:
    """Whether `line` of the file `name` uses the channel's earlier name."""
    if GENERATED.search(name):
        return IN_THE_API.search(line) is not None
    if SCREENS.search(name):
        return ON_SCREENS.search(line) is not None
    return WORD.search(OTHER_EDGE.sub("", line)) is not None


def test_the_channels_earlier_name_does_not_come_back():
    listed = subprocess.run(
        ["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, check=True, timeout=scaled(30)
    ).stdout.decode()
    found: dict[str, list[str]] = {}
    for name in filter(None, listed.split("\0")):
        path = ROOT / name
        if OTHER_FILES.search(name) or path.is_symlink() or not path.is_file():
            continue
        data = path.read_bytes()
        lines = ["the file's name"] if re.search(r"(?:^|[/_.-])edge(?:[_.-]|$)", name) else []
        if b"edge" in data or b"Edge" in data or b"EDGE" in data:  # reading each file as text took most of the time
            try:
                text = data.decode()
            except UnicodeDecodeError:
                continue
            lines += [f"{at}: {x.strip()}" for at, x in enumerate(text.splitlines(), 1) if names_the_channel(name, x)]
        if lines:
            found[name] = lines
    new = {name: lines for name, lines in found.items() if name not in ALLOWED}
    assert new == {}, "say Dev, and store `dev`; for another edge say which, or add it to OTHER_EDGE"
    left = {name: len(found.get(name, ())) for name in ALLOWED}
    allowed = {name: count or max(left[name], 1) for name, (count, _) in ALLOWED.items()}
    assert left == allowed, "the list of allowed places only shrinks"


API, SCHEMA = "web/openapi.json", "web/src/api/schema.d.ts"


@pytest.mark.parametrize(
    ("name", "line"),
    [
        ("src/heinzel/modules/system/_models.py", "    edge: str | None = Field("),
        ("src/heinzel/modules/system/_models.py", "    edge_candidate: bool = Field("),
        ("src/heinzel/modules/system/updater/_schedule.py", 'settings.update_channel == "edge"'),
        ("src/heinzel/modules/system/updater/_schedule_early.py", "Automatic updates on edge install at once"),
        ("src/heinzel/services/install/_release.py", "class EdgeRelease:"),
        ("src/heinzel/services/install/_release.py", "Edge installs a release by itself only when"),
        ("src/heinzel/services/install/_receipt_pins.py", "EDGE_WHEEL_PREFIX = "),
        ("src/heinzel/modules/system/_startup_adoption.py", "if edge is not None and on_edge:"),
        (API, '          "edge_candidate": {'),
        (API, '          "edge": {'),
        (API, '            "enum": ["stable", "edge"],'),
        (API, '              "edge",'),
        (API, '"description": "The release the edge channel takes today"'),
        (API, '            "title": "Edge Candidate",'),
        (API, '"description": "The channel followed now: stable, beta, edge or main."'),
        (SCHEMA, "            edge?: string | null;"),
        (SCHEMA, "            edge_candidate: boolean;"),
        (SCHEMA, '            channel?: ("stable" | "edge" | "main") | null;'),
        (".github/workflows/candidate.yml", "          channel: edge"),
        (".github/workflows/candidate.yml", "# reads back RELEASE_CHANNELS=edge"),
        ("scripts/release_cut.py", 'CHANNELS = "edge,rc"'),
        ("scripts/release_stage.py", 'DEV = re.compile(r"(?:edge-)?")'),
        ("web/src/messages/runtime.ts", '  "channel.dev": "Edge (every build)",'),
        ("web/src/messages/runtime.ts", '  "channel.now": "You are on Edge now.",'),
        ("web/src/messages/runtime.ts", '  "updates.target.optionalEdge": "Skips its tests",'),
        ("web/src/layout/UpdateChannelRow.tsx", "const ICONS = { stable: ShieldCheck, edge: Hammer };"),
        ("web/src/layout/AccountMenu.tsx", 'const channel = "edge";'),
        ("web/src/layout/AccountMenu.tsx", "  // On Edge the row keeps saying it"),
        ("apple/App/WorkspaceDirectoryRow.swift", '        case "edge": "Dev"'),
        ("apple/App/HeinzelApp.swift", 'Text("Edge (every build)")'),
        ("docs/adr/0114-x.md", "- Good: edge users get a signed release"),
        ("docs/guides/install.md", "hz system channel --to edge --yes"),
        ("tests/unit/heads/install_channel_test.py", "def test_edge_takes_stable_once_it_is_the_newest(mac):"),
        ("AGENTS.md", "two channels, `stable` (default) and `edge`"),
    ],
)
def test_the_search_finds_the_ways_the_name_was_written(name, line):
    assert names_the_channel(name, line)


@pytest.mark.parametrize(
    ("name", "line"),
    [
        ("src/heinzel/modules/system/ui/_models.py", "the audio visualizer at the right edge of the app"),
        ("src/heinzel/modules/ai/__init__.py", "table = Table(box=None, pad_edge=False)"),
        ("src/heinzel/services/session/_self_chat.py", "acknowledged = MAX_LEDGER"),
        ("web/src/messages/onboarding.ts", "open this page in Chrome, Edge or Safari."),
        ("web/src/pwa/install.ts", "keep Chrome/Edge's prompt until asked"),
        ("web/src/chat/DurableSession.tsx", "One edge under the conversation, whichever sits below it"),
        ("web/src/lib/viewport.ts", "const inset = (edge: string) => Number.parseFloat("),
        ("apple/App/HeinzelApp.swift", ".safeAreaInset(edge: .bottom, spacing: 0) {"),
        ("apple/App/Navigation.swift", "of: view, preferredEdge: .minY)"),
        (API, '      "Edge": {'),
        (API, '"description": "A JGF edge from a Heinzelmännchen to an artifact: it reads it or writes it."'),
        (SCHEMA, "        EdgeMetadata: {"),
        ("tests/unit/tools_test.py", "its last retry of a flapping edge"),
    ],
)
def test_the_search_leaves_other_edges_alone(name, line):
    assert not names_the_channel(name, line)
