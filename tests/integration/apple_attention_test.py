"""The countdown on Apple devices: compile and run its Swift probes, and the Mac's way to a read credential.

The probes are plain binaries: no app bundle, no network, no sound, no window on screen.
"""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from heinzel import Config
from heinzel.modules.org._attention_service import FEATURE
from heinzel.testing import scaled
from heinzel.testing.transports import WebHarness

ROOT = Path(__file__).resolve().parents[2]
pytestmark = [pytest.mark.integration, pytest.mark.timeout(240)]
TOKEN = "apple-attention-session"
PROBES = {
    "state": (
        ["Shared/AttentionState", "Shared/AttentionClient", "Shared/DeviceActionSigner", "Shared/PushPayload",
         "tests/AttentionStateTests"],
        "attention probe passed",
    ),
    "panel": (
        ["Shared/AttentionState", "Shared/AttentionClient", "Shared/DeviceActionSigner", "Shared/PushPayload",
         "App/CountdownPanel", "App/CountdownSound", "tests/CountdownPanelTests"],
        "countdown panel probe passed",
    ),
    "alerts": (
        ["Shared/AttentionState", "Shared/AttentionClient", "Shared/DeviceActionSigner", "Shared/PushPayload",
         "App/CountdownPanel", "App/CountdownSound", "App/AlertPanel", "tests/AlertPanelTests"],
        "alert panel probe passed",
    ),
}  # fmt: skip


def _said(done: subprocess.CompletedProcess[str] | subprocess.TimeoutExpired) -> str:
    """The end of what a probe wrote: a failed check in Swift names its line on stderr and dies with SIGTRAP."""
    ends = [
        text.decode(errors="replace") if isinstance(text, bytes) else text or "" for text in (done.stdout, done.stderr)
    ]
    how = (
        f"exit {done.returncode}"
        if isinstance(done, subprocess.CompletedProcess)
        else f"no end in {done.timeout:.0f} s"
    )
    return f"the probe: {how}\n--- stderr\n{ends[1][-4000:]}\n--- stdout\n{ends[0][-2000:]}"


def _run(arguments: list[str], environment: dict[str, str]) -> subprocess.CompletedProcess[str]:
    try:
        done = subprocess.run(
            arguments, check=False, capture_output=True, text=True, timeout=scaled(60), env=environment
        )
    except subprocess.TimeoutExpired as late:
        pytest.fail(_said(late))
    assert done.returncode == 0, _said(done)
    return done


@pytest.mark.macos_specific
@pytest.mark.skipif(sys.platform != "darwin", reason="The probes are compiled with the macOS Swift toolchain")
@pytest.mark.parametrize("name", PROBES)
def test_apple_countdown_probe(tmp_path: Path, name: str) -> None:
    sources, passed = PROBES[name]
    probe = tmp_path / name
    files = [str(ROOT / f"apple/{source}.swift") for source in sources]
    command = [
        "xcrun",
        "swiftc",
        "-wmo",
        "-Onone",
        "-parse-as-library",
        "-swift-version",
        "6",
        *files,
        "-o",
        str(probe),
    ]
    subprocess.run(command, check=True, timeout=scaled(150))
    arguments = [str(probe)] if name != "state" else [str(probe), str(ROOT / "apple/tests/fixtures")]
    environment = os.environ.copy()
    if name == "panel" and shutil.which("node"):
        # The drawing of the personal Heinzel is the web app's own, made into a script as the Xcode build does.
        artwork = tmp_path / "HeinzelArtwork.js"
        subprocess.run(
            [
                str(ROOT / "apple/scripts/update-widget-artwork"),
                str(ROOT / "web/src/components/heinzel.ts"),
                str(artwork),
            ],
            check=True,
            timeout=scaled(60),
        )
        environment["HEINZEL_ARTWORK"] = str(artwork)
    done = _run(arguments, environment)
    assert passed in done.stdout, _said(done)
    if name == "panel" and "HEINZEL_ARTWORK" not in environment:
        assert "ART SKIPPED" in done.stdout
        pytest.skip("The drawing part of the panel probe needs node (ART SKIPPED); the rest passed")


@pytest.mark.parametrize("on", [False, True])
def test_the_flag_gates_the_macs_connection(make_kernel, monkeypatch, on: bool) -> None:
    """What `MacCountdown` relies on: without a credential 404 while off and 401 while on; the paired page's widget
    credential then reads."""
    monkeypatch.setenv("HZ_FEATURES", FEATURE if on else "")
    kernel = make_kernel(builtins=True, config=Config(files=(), data={}))
    client = WebHarness(kernel, token=TOKEN, port=8000).client()
    empty = {"Authorization": "Bearer ", "X-Hz-Workspace-Id": ""}

    assert client.get("/api/_web/attention", headers=empty).status_code == (401 if on else 404)
    session = {"Authorization": f"Bearer {TOKEN}"}
    assert client.post("/api/_web/widget-credential", headers=session).status_code == 403
    paired = client.post("/api/_web/device", headers=session, json={"name": "Mac"}).json()
    issued = client.post("/api/_web/widget-credential", headers={"Authorization": f"Bearer {paired['token']}"}).json()
    widget = {"Authorization": f"Bearer {issued['token']}", "X-Hz-Workspace-Id": issued["workspace_id"]}
    answer = client.get("/api/_web/attention", headers=widget)
    assert (answer.status_code, answer.json().get("object")) == ((200, None) if on else (404, None))


@pytest.mark.parametrize("where", ["nowhere", "own", "project"])
def test_the_pop_up_hears_whether_to_hide_titles(make_kernel, monkeypatch, tmp_path: Path, where: str) -> None:
    """Off by default, read again with every look, and never from a project's file (ADR 0191)."""
    monkeypatch.setenv("HZ_FEATURES", FEATURE)
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    project = tmp_path / "project"
    project.mkdir()
    monkeypatch.chdir(project)
    if where == "project":
        (project / "hz.toml").write_text("[org.countdown]\nhide_titles = true\n", encoding="utf-8")
    kernel = make_kernel(builtins=True, config=Config(files=(), data={}))
    client = WebHarness(kernel, token=TOKEN, port=8000).client()
    session = {"Authorization": f"Bearer {TOKEN}"}
    paired = client.post("/api/_web/device", headers=session, json={"name": "Mac"}).json()
    issued = client.post("/api/_web/widget-credential", headers={"Authorization": f"Bearer {paired['token']}"}).json()
    widget = {"Authorization": f"Bearer {issued['token']}", "X-Hz-Workspace-Id": issued["workspace_id"]}

    assert client.get("/api/_web/attention", headers=widget).json()["hide_titles"] is False
    if where == "own":
        monkeypatch.setenv("HZ_ORG_COUNTDOWN__HIDE_TITLES", "true")
    assert client.get("/api/_web/attention", headers=widget).json()["hide_titles"] is (where == "own")
