"""Suggest a change (ADR 0141) in a real `hz ui` with a made-up tracker plugin: say once who gets it, point, write,
send, and hear when it is done, in Chromium and WebKit, on a wide window and a phone, dark and light."""

import json
import os
import re
import subprocess
import sys
import tomllib
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest

from heinzel.testing import scaled

pytestmark = pytest.mark.e2e
REPO = Path(__file__).resolve().parents[2]
WEB = [sys.executable, str(REPO / "scripts" / "web_build.py")]
# Each engine, each size and each look once: the browser lanes have no room for all eight (ci_e2e_lanes_test.py). The
# script takes the others by hand.
SENT = [("chromium", "desktop", "dark"), ("webkit", "phone", "light")]
DONE = ("webkit", "phone", "light")
OFFICE = """from heinzel import Module
from heinzel_acme_tracker import AcmeTracker

module = Module("office-tracker", "The tracker the person's work is in.")
module.provides("tracker", modes={"read", "write"}, hosts=["work.invalid"])(type("OfficeTracker", (AcmeTracker,), {}))
"""


@pytest.fixture
def env(tmp_path: Path) -> dict[str, str]:
    """Made-up configuration in temporary directories: a tracker nobody chose yet, and one the work is in."""
    metadata = tmp_path / "plugins/heinzel_acme_tracker-1.0.0.dist-info"
    metadata.mkdir(parents=True)
    (metadata / "METADATA").write_text("Metadata-Version: 2.1\nName: heinzel-acme-tracker\nVersion: 1.0.0\n")
    (metadata / "entry_points.txt").write_text(
        "[heinzel.modules]\nacme-tracker = heinzel_acme_tracker\noffice-tracker = office_tracker\n"
    )
    (metadata.parent / "office_tracker.py").write_text(OFFICE)
    fixtures = [str(REPO / "tests/fixtures" / name) for name in ("tracker", "github_offline")]
    (tmp_path / "tracker").mkdir()
    return {name: value for name, value in os.environ.items() if not name.startswith("HZ_")} | {
        **{f"HZ_{name}_DIR": str(tmp_path / name.lower()) for name in ("DATA", "CACHE", "STATE", "LOG")},
        "HZ_CONFIG_HOME": str(tmp_path / "config"),
        "HZ_SYSTEM_DAEMON__UNIT_DIR": str(tmp_path / "units"),
        "HZ_CLAUDE_SWITCH_DIR": str(tmp_path / "switch"),
        "HZ_SYSTEM_CREDENTIAL__BACKEND": "environment",
        "HZ_SYSTEM_PLUGIN__CATALOG_FEED": "",
        "HZ_PLUGINS_ENABLED": "true",
        "PYTHONPATH": os.pathsep.join([str(metadata.parent), *fixtures]),
        "HZ_ORG__HANDLE": "mira",
        "HZ_ORG__ROLE": "engineering-manager",
        "HZ_ORG__TIMEZONE": "Europe/Berlin",
        "HZ_ORG__NAME": "Mira Example",
        "HZ_ORG__EMAIL": "mira@example.com",
        "HZ_CAPABILITIES__TRACKER": "office-tracker",
        "ACME_TRACKER_DIR": str(tmp_path / "tracker"),
    }


@pytest.fixture
def address(env: dict[str, str]) -> Iterator[str]:
    """The link of a running `hz ui` that opens no browser."""
    command = [sys.executable, "-m", "heinzel", "ui", "serve", "--no-browser", "--port", "0"]
    with subprocess.Popen(
        command, cwd=REPO, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True
    ) as ui:
        assert ui.stdout is not None
        try:
            yield next(word for line in ui.stdout for word in line.split() if "#token=" in word)
        finally:
            ui.terminate()


def close(tracker: Path, key: str) -> None:
    """Somebody finished the issue: the tracker says so with `closed_at`."""
    rows = json.loads((tracker / "issues.json").read_text(encoding="utf-8"))
    now = datetime.now(UTC).isoformat()
    for row in rows:
        if row["key"] == key:
            row |= {"state": "closed", "closed_at": now, "updated_at": now, "outcome": "The card names each check"}
    (tracker / "issues.json").write_text(json.dumps(rows), encoding="utf-8")


@pytest.mark.timeout(900)
def test_a_person_points_at_a_card_sends_a_wish_and_hears_when_it_is_done(tmp_path, env, address):
    subprocess.run(
        [*WEB, "exec", "playwright-core", "install", "chromium", "webkit"],
        cwd=REPO,
        capture_output=True,
        check=True,
        timeout=scaled(600),
    )
    shots = Path(os.environ.get("HZ_SCREENSHOTS", tmp_path / "screenshots")) / "point"

    def walk(phase: str, engine: str, size: str, scheme: str) -> None:
        driven = subprocess.run(
            [*WEB, "exec", "node", "e2e/point.mjs", address, str(shots), phase, engine, size, scheme],
            cwd=REPO,
            env=env,
            capture_output=True,
            text=True,
            check=False,
            timeout=scaled(120),
        )
        assert driven.returncode == 0, driven.stderr

    for phase, run in zip(("first", "send"), SENT, strict=True):  # asked once, whoever points next
        walk(phase, *run)
    chosen = tomllib.loads((tmp_path / "config/config.toml").read_text(encoding="utf-8"))
    assert chosen["suggest"] == {"tracker": "acme-tracker"}

    tracker = Path(env["ACME_TRACKER_DIR"])
    issues = json.loads((tracker / "issues.json").read_text(encoding="utf-8"))
    # Each run sends one from inside an open dialog first, then the one about the card.
    assert [issue["title"] for issue in issues[::2]] == ["Show the day beside every hit"] * len(SENT)
    for issue, (_, size, scheme) in zip(issues[1::2], SENT, strict=True):
        assert (issue["title"], issue["labels"], issue["fields"], issue["project"]) == (
            "Say here what is wrong, not only how much",
            ["from-hz", "wish"],
            {"type": "feature"},
            "heinzel",
        )
        window = "390 x 844" if size == "phone" else "1440 x 900"
        assert f"- Window: {window}\n- Look: {scheme}" in issue["body"]
        assert re.search(r"- Page: Today\n- Element: \S.{10,}\n", issue["body"])  # the card of what doctor found
        assert "correct horse" not in json.dumps(issue)
        assert (tracker / "files" / issue["key"] / "picture.png").read_bytes().startswith(b"\x89PNG")

    close(tracker, issues[-1]["key"])
    slot = datetime.now(UTC).replace(second=0, microsecond=0).isoformat()
    looked = subprocess.run(
        [sys.executable, "-m", "heinzel", "system", "daemon", "run-job", "suggest:progress", "--slot", slot, "--json"],
        cwd=REPO,
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=scaled(120),
    )
    assert looked.returncode == 0, looked.stdout + looked.stderr
    walk("done", *DONE)
