"""Settings → From Claude on a mounted server (l7mb): the browser clicks a found MCP server's switch.

A temporary HOME holds a made-up `~/.claude.json` with one user-scope server, `notes-demo`; the switch state lives
in a temporary `HZ_CLAUDE_SWITCH_DIR`. Off writes the state file, Rescan keeps it off, on shows the notice, Got it
closes it for good. The real `~/.claude.json` is never written.
"""

import json
import os
import sys
from pathlib import Path

import pytest

from heinzel import Config, Settings
from tests.e2e._browser_result import check_browser, require_browser, wait_browser
from tests.e2e._mounted import MountedServer
from tests.e2e.docs_test import GuardedCommand
from tests.e2e.durable_five_minute_journey_test import BROWSER_CACHE, web_build

pytestmark = pytest.mark.e2e
ROOT = Path(__file__).resolve().parents[2]
REAL_CLAUDE = Path.home() / ".claude.json"


def _mtime(path: Path) -> int | None:
    try:
        return path.stat().st_mtime_ns
    except FileNotFoundError:
        return None


@pytest.mark.timeout(600)
@pytest.mark.parametrize("engine", ["chromium", "webkit"])
@pytest.mark.parametrize("viewport", ["phone", "desktop"])
def test_the_from_claude_switch_persists_through_rescan_and_the_notice_stays_closed(
    make_kernel, tmp_path, monkeypatch, engine, viewport
):
    real = _mtime(REAL_CLAUDE)
    web_build.ensure_built()
    home = tmp_path / "home"
    for name, folder in {
        "HOME": "home",
        "HZ_CLAUDE_HOME": "home",
        "HZ_CLAUDE_SWITCH_DIR": "switch",
        "HZ_CONFIG_HOME": "hz-config",
        "XDG_CONFIG_HOME": "config",
        "XDG_DATA_HOME": "xdg-data",
        "XDG_STATE_HOME": "xdg-state",
        "XDG_CACHE_HOME": "xdg-cache",
    }.items():
        monkeypatch.setenv(name, str(tmp_path / folder))
    home.mkdir()
    (home / ".claude.json").write_text(
        json.dumps({"mcpServers": {"notes-demo": {"type": "stdio", "command": "notes-demo-server", "args": []}}}),
        encoding="utf-8",
    )
    # A complete profile, so the first-run wizard stays closed over Settings.
    (tmp_path / "hz-config").mkdir()
    (tmp_path / "hz-config/config.toml").write_text(
        '[org]\nhandle = "mira"\nrole = "engineer"\ntimezone = "Europe/Berlin"\n', encoding="utf-8"
    )
    shots = Path(os.environ.get("HZ_SCREENSHOTS") or tmp_path / "shots")
    shots.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", str(BROWSER_CACHE))
    settings = Settings(
        data_dir=tmp_path / "data",
        cache_dir=tmp_path / "cache",
        state_dir=tmp_path / "state",
        log_dir=tmp_path / "logs",
    )
    kernel = make_kernel(builtins=True, settings_=settings, config=Config.load(home))
    state = tmp_path / "switch/claude/servers.json"

    with MountedServer(kernel, monkeypatch) as server:
        token = server.token
        command = [
            sys.executable,
            str(ROOT / "scripts/web_build.py"),
            "exec",
            "node",
            "e2e/from-claude-switch.mjs",
            server.url,
            engine,
            viewport,
            str(state),
            str(shots),
        ]
        guarded = GuardedCommand(command, cwd=ROOT, env=os.environ.copy())
        try:
            returncode = require_browser(wait_browser(guarded, 240))
        finally:
            guarded.stop()
        stdout, stderr = guarded.capture.text("stdout"), guarded.capture.text("stderr")
        check_browser(returncode, (stderr + "\n" + stdout).replace(token, "<redacted-session>"))
    assert json.loads(stdout.strip().splitlines()[-1]) == {"off": False, "acknowledged": 1}
    saved = json.loads(state.read_text(encoding="utf-8"))
    assert saved["disabled"] == []
    assert len(saved["acknowledged"]) == 1
    assert sorted(shots.glob(f"from-claude-{engine}-{viewport}-*.png"))
    # The made-up configuration was only read, and the real one never touched.
    assert json.loads((home / ".claude.json").read_text(encoding="utf-8"))["mcpServers"].keys() == {"notes-demo"}
    assert _mtime(REAL_CLAUDE) == real
