"""What `hz system update` still loads after real uv has replaced the files it runs from.

The running hz is a real one, in a temporary uv tool: this source tree, and the published 0.9.99rc33. Python loads a
module at its first use, so whatever the rest of the command uses for the first time comes from the new version's files.
"""

import base64
import hashlib
import json
import os
import shutil
import subprocess
import sys
import sysconfig
import zipfile
from pathlib import Path

import pytest

from heinzel.testing import scaled
from tests.integration.auto_update_real_uv_test import needs_uv, private_python, unavailable  # noqa: F401 - fixture

pytestmark = [pytest.mark.integration, pytest.mark.real_system, pytest.mark.timeout(120)]

ROOT = Path(__file__).resolve().parents[2]
RECORDER = ROOT / "tests/fixtures/after_swap.py"
PUBLISHED = "0.9.99rc33"
ANSWERS = 'import sys\n\nprint("hz 2.0.0" if "--version" in sys.argv else "[]")\n'
"""All a version without any module answers: what an update asks a newly installed hz in a process of its own."""


def tree_wheel(folder: Path, version: str, root: Path) -> Path:
    """The hz in `root` as a wheel of `version`. It has no dependencies: its first line finds those of this test run.

    hz refuses to update a tool with a path file (`.pth`), so none can name them.
    """
    dist = f"heinzel-{version}"
    paths = [root / "_heinzel_launcher.py", *sorted((root / "heinzel").rglob("*"))]
    left_out = {"static", "__pycache__"}  # the built web app is large, and no command reads it
    files = {
        path.relative_to(root).as_posix(): path.read_bytes()
        for path in paths
        if path.is_file() and not left_out & set(path.relative_to(root).parts)
    }
    dependencies = f"import sys; sys.path.append({sysconfig.get_path('purelib')!r})\n"
    files["heinzel/__init__.py"] = dependencies.encode() + files["heinzel/__init__.py"]
    files[f"{dist}.dist-info/METADATA"] = f"Metadata-Version: 2.1\nName: heinzel\nVersion: {version}\n".encode()
    files[f"{dist}.dist-info/WHEEL"] = (
        b"Wheel-Version: 1.0\nGenerator: test\nRoot-Is-Purelib: true\nTag: py3-none-any\n"
    )
    files[f"{dist}.dist-info/entry_points.txt"] = b"[console_scripts]\nhz = _heinzel_launcher:cli\n"
    record = [
        f"{name},sha256={base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b'=').decode()},{len(data)}"
        for name, data in files.items()
    ]
    files[f"{dist}.dist-info/RECORD"] = "\n".join([*record, f"{dist}.dist-info/RECORD,,\n"]).encode()
    built = folder / f"{dist}-py3-none-any.whl"
    with zipfile.ZipFile(built, "w") as archive:
        for name, data in files.items():
            archive.writestr(name, data)
    return built


@pytest.fixture
def environment(tmp_path) -> dict[str, str]:
    """A home of its own, with uv's folders in it; nothing of the person's settings or of another uv tool."""
    home = tmp_path / "home"
    home.mkdir(mode=0o700)
    path = os.pathsep.join([str(tmp_path / "bin"), str(Path(shutil.which("uv") or "uv").parent), "/usr/bin", "/bin"])
    return {
        "HOME": str(home),
        "PATH": path,
        "UV_NO_CONFIG": "1",
        "UV_TOOL_DIR": str(tmp_path / "tools"),
        "UV_TOOL_BIN_DIR": str(tmp_path / "bin"),
        "UV_CACHE_DIR": str(tmp_path / "cache"),
        "HZ_PLUGINS_ENABLED": "false",
        "HZ_UPDATE_CHECK": "false",
        "NO_COLOR": "1",
    }


@pytest.fixture(scope="session")
def python(tmp_path_factory) -> str:
    """A Python uv tools may use, of this test run's minor version: the dependencies are this run's own."""
    base = tmp_path_factory.getbasetemp()
    shared = base.parent if "PYTEST_XDIST_WORKER" in os.environ else base
    return private_python(shared, f"{sys.version_info.major}.{sys.version_info.minor}")


@pytest.fixture
def published(tmp_path, environment) -> Path:
    """The files of the published release, as uv unpacks them from PyPI."""
    target = tmp_path / "published"
    fetched = subprocess.run(
        ["uv", "pip", "install", "-q", "--no-deps", "--target", str(target), f"heinzel=={PUBLISHED}"],
        env={name: value for name, value in environment.items() if name != "UV_CACHE_DIR"} | {"HOME": str(Path.home())},
        capture_output=True,
        text=True,
        check=False,
        timeout=scaled(60),
    )
    if fetched.returncode != 0:
        unavailable(f"uv couldn't fetch hz {PUBLISHED} from PyPI: {fetched.stderr}")
    return target


def update(tmp_path: Path, environment: dict[str, str], python: str, running: Path, to: Path) -> dict[str, object]:
    """Install the wheel `running` as a uv tool; let that hz update itself to the wheel `to`. What was recorded."""
    installed = subprocess.run(
        ["uv", "tool", "install", "-q", "--python", python, str(running)],
        env=environment,
        capture_output=True,
        text=True,
        check=False,
        timeout=scaled(60),
    )
    assert installed.returncode == 0, installed.stderr
    record = tmp_path / "record.json"
    tool = tmp_path / "tools/heinzel/bin/python"
    done = subprocess.run(
        [tool, "-I", RECORDER, record, "system", "update", "--source", to, "--no-desktop-app"],
        env=environment,
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
        timeout=scaled(100),
    )
    assert record.is_file(), done.stdout + done.stderr
    result = json.loads(record.read_text())
    assert result["code"] == 0, done.stdout + done.stderr
    assert result["replaced"] == 1, done.stdout + done.stderr
    return result


def test_the_update_command_loads_nothing_of_hz_after_the_files_were_replaced(tmp_path, environment, python):
    """The new version here has none of the running one's modules, so one loaded late could only fail."""
    bare = tmp_path / "bare"
    (bare / "heinzel").mkdir(parents=True)
    (bare / "heinzel/__init__.py").touch()
    (bare / "heinzel/__main__.py").write_text(ANSWERS)
    (bare / "_heinzel_launcher.py").write_text("def cli():\n    import heinzel.__main__\n")
    running = tree_wheel(tmp_path, "1.0.0", ROOT / "src")
    result = update(tmp_path, environment, python, running, tree_wheel(tmp_path, "2.0.0", bare))
    assert result["after"] == []


def test_the_published_hz_finds_what_it_still_loads_in_this_tree(tmp_path, environment, python, published):
    """An earlier hz does load the rest of its command from the new files, and that has to work."""
    running = tree_wheel(tmp_path, PUBLISHED, published)
    result = update(tmp_path, environment, python, running, tree_wheel(tmp_path, "1.0.0", ROOT / "src"))
    assert result["failed"] == []
    assert "heinzel.modules.system._render" in result["after"]  # recorded at all: it prints its result last
