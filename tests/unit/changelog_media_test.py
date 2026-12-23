"""A change-log entry's `Screenshot:` footer becomes a same-origin image the app's Versions pane shows (7s7z)."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from heinzel.testing import scaled
from tests._git import TEMPLATE

pytestmark = pytest.mark.unit
ROOT = Path(__file__).resolve().parents[2]


def _git(folder: Path, *args: str) -> None:
    environment = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    environment |= {"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1", **TEMPLATE}
    identity = ["-c", "user.name=Ada Example", "-c", "user.email=ada@example.invalid"]
    subprocess.run(
        ["git", *identity, *args], cwd=folder, env=environment, check=True, capture_output=True, timeout=scaled(60)
    )


def _changelog(tmp_path: Path, message: str) -> str:
    _git(tmp_path, "init", "-q", "-b", "main")
    _git(tmp_path, "commit", "-q", "--allow-empty", "-m", message)
    _git(tmp_path, "tag", "v0.4.0")
    cliff = shutil.which("git-cliff")
    assert cliff, "git-cliff comes with the project's dev dependencies"
    return subprocess.run(
        [cliff, "--config", str(ROOT / "pyproject.toml"), "--repository", str(tmp_path), "--offline"],
        check=True,
        capture_output=True,
        text=True,
        timeout=scaled(60),
    ).stdout


@pytest.mark.timeout(60)
def test_a_screenshot_footer_adds_the_image_under_its_entry(tmp_path):
    text = _changelog(tmp_path, "feat(web): show the new pane\n\nWhy it matters.\n\nScreenshot: new-pane.png")
    entry = next(line for line in text.splitlines() if "Show the new pane" in line)
    following = text.splitlines()[text.splitlines().index(entry) + 1]
    assert following.strip() == "![Show the new pane](/changelog-media/0.4.0/new-pane.png)"


@pytest.mark.timeout(60)
def test_an_entry_without_the_footer_has_no_image(tmp_path):
    text = _changelog(tmp_path, "fix(web): keep the field\n\nWhy it matters.")
    assert "changelog-media" not in text


@pytest.mark.timeout(60)
def test_a_footer_naming_anything_but_a_plain_png_adds_no_image(tmp_path):
    text = _changelog(tmp_path, "feat(web): show it\n\nWhy.\n\nScreenshot: ../../etc/x.png")
    assert "changelog-media" not in text
