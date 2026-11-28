"""The journey image and the license audit install binaries only and never run a third-party build backend.

The reviewed exceptions stay: PyYAML through scripts/bootstrap-pyyaml.sh and the first-party editable wheel built
with the backend that uv.lock already installed.
"""

import os
import re
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

from heinzel.testing import scaled

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[2]
DOCKERFILE = ROOT / "desktop/e2e/browser-journey.Dockerfile"
LICENSES = ROOT / "scripts/check_licenses.sh"


def _commands(text: str) -> list[str]:
    """The shell commands of a Dockerfile or script, continuation lines joined, split at `&&`."""
    joined = re.sub(r"\\\n\s*", " ", text)
    lines = [line for line in joined.splitlines() if not line.lstrip().startswith("#")]
    return [part.strip() for line in lines for part in line.split("&&")]


def _uv_installs(text: str) -> list[str]:
    return [command for command in _commands(text) if re.search(r"\buv (sync|pip install|run|tool)\b", command)]


def test_journey_installs_uv_from_a_wheel_only() -> None:
    installs = [command for command in _commands(DOCKERFILE.read_text()) if "pip install" in command]
    pip = [command for command in installs if "uv pip install" not in command]
    assert pip, "the image installs uv with pip"
    assert all("--only-binary=:all:" in command for command in pip), pip


def test_journey_uv_steps_refuse_source_builds() -> None:
    installs = _uv_installs(DOCKERFILE.read_text())
    assert installs, "the image installs its environment with uv"
    assert all("--no-build" in command for command in installs), installs
    assert "bash scripts/bootstrap-pyyaml.sh" in DOCKERFILE.read_text()


def test_journey_runs_scripts_in_the_locked_environment_not_an_ad_hoc_script_one() -> None:
    """`uv run --script` would resolve the script's own dependencies outside uv.lock."""
    text = DOCKERFILE.read_text()
    assert "--script" not in text
    assert ".venv/bin/python scripts/web_build.py build" in text


def test_journey_build_inputs_cannot_be_replaced_by_the_build_user() -> None:
    copies = [command for command in _commands(DOCKERFILE.read_text()) if command.startswith("COPY")]
    assert not any(re.search(r"COPY\s+(--chown=\S+\s+)?\.\s", command) for command in copies), "whole context copy"
    root_owned = " ".join(command for command in copies if "--chown=root:root" in command)
    for name in ("uv.lock", "pyproject.toml", "hatch_build.py", "scripts/bootstrap-pyyaml.sh", "scripts/web_build.py"):
        assert name in root_owned, name


def test_license_audit_keeps_reviewed_bootstrap_and_binary_only_dependencies() -> None:
    script = LICENSES.read_text()
    installs = _uv_installs(script)
    assert installs
    assert all("--no-build" in command for command in installs), installs
    sync = script.index("uv sync --quiet --frozen --no-build")
    bootstrap = script.index('bash "$(dirname "$0")/bootstrap-pyyaml.sh"')
    install = script.index("uv pip install --quiet --no-build --python")
    assert sync < bootstrap < install


def test_no_build_refuses_a_source_only_package_without_running_its_backend(tmp_path: Path) -> None:
    """The flag the image and the audit rely on stops a source distribution before its backend runs."""
    package = tmp_path / "source_only_probe-1.0"
    package.mkdir()
    (package / "pyproject.toml").write_text(
        '[build-system]\nrequires = []\nbuild-backend = "probe_backend"\nbackend-path = ["."]\n'
    )
    (package / "probe_backend.py").write_text(
        'import os\nfrom pathlib import Path\nPath(os.environ["PROBE_SENTINEL"]).write_text("executed")\n'
    )
    (package / "PKG-INFO").write_text("Metadata-Version: 2.1\nName: source-only-probe\nVersion: 1.0\n")
    with tarfile.open(tmp_path / "source_only_probe-1.0.tar.gz", "w:gz") as archive:
        archive.add(package, arcname=package.name)
    sentinel = tmp_path / "backend-executed"
    env = {**os.environ, "PROBE_SENTINEL": str(sentinel), "UV_CACHE_DIR": str(tmp_path / "cache")}
    env.pop("UV_NO_BUILD", None)
    venv = tmp_path / "venv"
    subprocess.run(
        ["uv", "venv", "--python", sys.executable, str(venv)],
        env=env,
        check=True,
        capture_output=True,
        timeout=scaled(120),
    )
    install = ["uv", "pip", "install", "--no-build", "--python", str(venv / "bin/python")]
    install += ["--no-index", "--find-links", str(tmp_path), "source-only-probe==1.0"]
    control = [arg for arg in install if arg != "--no-build"]
    subprocess.run(control, env=env, capture_output=True, text=True, check=False, timeout=scaled(120))
    assert sentinel.exists(), "without the flag the fixture's backend runs, so the probe can tell"
    sentinel.unlink()
    result = subprocess.run(install, env=env, capture_output=True, text=True, check=False, timeout=scaled(120))
    assert result.returncode != 0, result.stdout + result.stderr
    assert not sentinel.exists()
