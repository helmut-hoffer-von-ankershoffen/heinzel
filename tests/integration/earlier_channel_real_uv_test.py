"""An automatic update killed at each step, with real uv: Dev keeps its earlier name while the old hz can come back.

hz 1.0.0 stands for one up to 0.9.99, which stores the channel Dev as `edge` and reads `dev` as an unknown one. Its
update to 2.0.0 dies without a word at one step; then the web server of 2.0.0 starts on what is left, as a person who
opens hz does. It puts 1.0.0 back wherever the update was not final, and 1.0.0 must find its own word.
"""

import json
import os
import shutil
import signal
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from heinzel import Progress, Settings
from heinzel.heads.web._auto_update import AutoUpdater
from heinzel.kernel import Installation
from heinzel.kernel._config import Config, ConfigFile
from heinzel.modules.system.updater._adapter_state import FileInstallationState
from heinzel.modules.system.updater._announced import Announcement, ToolSnapshot, environment_versions
from heinzel.modules.system.updater._update import UpdateService
from heinzel.testing import process_hang
from tests.integration.auto_update_real_uv_test import needs_uv, offline_uv, original_python, tool  # noqa: F401 - fixtures
from tests.unit.runtime.updater.system_announced_test import CheckingLifecycle

pytestmark = [pytest.mark.integration, pytest.mark.timeout(90)]

EARLIER = '[hz]\nupdate_channel = "edge"\n'
SEEN = {"edge_seen": "2.0.0", "edge_seen_digest": "d" * 64}


def new_server(tmp_path: Path, state: Path, config: Path) -> AutoUpdater:
    """The web server of 2.0.0 starts, with its own `system` module and the folders given."""
    from heinzel import Kernel
    from heinzel.kernel import discover

    layers = Config._read((ConfigFile("user", config),))
    settings = layers.settings(Settings, "hz").model_copy(update={"state_dir": state, "cache_dir": tmp_path / "hz"})
    kernel = Kernel(settings, discover(plugins=False)[0], config=layers)
    kernel.bind(Installation, Installation(Progress(), prefix=tmp_path / "tools/heinzel", uv=shutil.which("uv")))
    return AutoUpdater(kernel, restart=lambda: None, version="2.0.0", development=None)


def die(*_args, **_kwargs):
    os.kill(os.getpid(), signal.SIGKILL)


def after(function):
    """`function`, then the end of the process."""

    def run(*args, **kwargs):
        function(*args, **kwargs)
        die()

    return run


def update_and_die(tmp_path: Path, step: str) -> None:
    """1.0.0 updates itself to 2.0.0 and is killed at `step`: no handler and no `finally` runs."""
    state, prefix = tmp_path / "state", tmp_path / "tools/heinzel"
    runner = offline_uv(tmp_path / "wheels", prefix / "uv-receipt.toml")
    installation = Installation(Progress(), prefix=prefix, uv=shutil.which("uv"), runner=runner)
    lifecycle = CheckingLifecycle()
    service = UpdateService(
        installation,
        None,  # type: ignore[arg-type] - no release source is asked
        home=tmp_path / "home",
        state=FileInstallationState(state),
        lifecycle=lifecycle,  # type: ignore[arg-type] - records the tool as the daemon's does
    )

    def trial(version: str) -> bool:
        """What 2.0.0 does in its trial start, even with the live settings file behind a link, and before an answer."""
        assert environment_versions(prefix)["heinzel"] == version
        config = tmp_path / "trial/config.toml"
        config.parent.mkdir()
        config.symlink_to(tmp_path / "config/config.toml")
        new_server(tmp_path, tmp_path / "trial/state", config)
        if step == "trial":
            die()
        return True

    with pytest.MonkeyPatch.context() as patch:
        if step == "copied":
            patch.setattr(ToolSnapshot, "take", after(ToolSnapshot.take))
        elif step == "installed":
            patch.setattr(UpdateService, "_install_announced", after(UpdateService._install_announced))
        elif step == "tried":
            patch.setattr(UpdateService, "_installed_for_good", die)
        elif step == "recorded":
            patch.setattr(lifecycle, "verified_complete", die)
        elif step == "going":
            patch.setattr(ToolSnapshot, "discard", die)
        elif step == "gone":
            patch.setattr(ToolSnapshot, "discard", after(ToolSnapshot.discard))
        cutoff = datetime.now(UTC) + timedelta(days=1)  # local wheels have no upload time
        announced = Announcement("2.0.0", {}, exclude_newer=cutoff, exclude_newer_core=cutoff)
        result = service.apply_announced(announced, current="1.0.0", folder=state / "auto-update", trial=trial)
        assert result.updated, result.message


@pytest.mark.parametrize(
    ("step", "final"),
    [
        ("copied", False),  # the old hz was copied, nothing else happened
        ("installed", False),  # uv put 2.0.0 in place
        ("trial", False),  # 2.0.0 runs for the first time, on throwaway folders
        ("tried", False),  # it answered
        ("recorded", False),  # the tool is recorded as verified, the copy is still there
        ("going", False),  # the copy is about to go
        ("gone", True),  # from here on nothing can put 1.0.0 back
        ("finished", True),
    ],
)
def test_the_earlier_name_stays_until_nothing_can_put_the_old_hz_back(tool, tmp_path, monkeypatch, step, final):  # noqa: F811 - the imported fixture
    config, state = tmp_path / "config/config.toml", tmp_path / "state"
    config.parent.mkdir()
    config.write_text(EARLIER)
    saved = state / "web/auto-update.json"
    saved.parent.mkdir(parents=True, mode=0o700)
    state.chmod(0o700)
    saved.write_text(json.dumps(SEEN))
    monkeypatch.setenv("HZ_CONFIG_HOME", str(config.parent))
    monkeypatch.setenv("HEINZEL_AUTO_UPDATE_TEST", "1")  # judged as an installed hz everywhere, the trial too
    monkeypatch.delenv("HZ_UPDATE_CHANNEL", raising=False)
    code = (
        "import runpy, sys, pathlib; "
        "runpy.run_path(sys.argv[1])['update_and_die'](pathlib.Path(sys.argv[2]), sys.argv[3])"
    )
    child = subprocess.run(
        [sys.executable, "-c", code, __file__, str(tmp_path), step],
        cwd=Path(__file__).resolve().parents[2],
        env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[2])},
        capture_output=True,
        text=True,
        check=False,
        timeout=process_hang(),
    )
    assert child.returncode == (0 if step == "finished" else -signal.SIGKILL), child.stderr
    assert config.read_text() == EARLIER  # nothing that ran during the update renamed it
    assert (state / "auto-update/before-update").is_dir() == (not final)

    new_server(tmp_path, state, config)

    version = environment_versions(tool.prefix)["heinzel"]
    names = json.loads(saved.read_text())
    if final:
        assert version == "2.0.0"
        assert config.read_text() == EARLIER.replace("edge", "dev")
        assert not SEEN.keys() & names.keys()
    else:
        assert version == "1.0.0"  # put back by that start
        assert config.read_text() == EARLIER
        assert {name: names[name] for name in SEEN} == SEEN
    assert not (state / "auto-update/before-update").exists()
