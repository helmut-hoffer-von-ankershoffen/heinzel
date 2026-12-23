"""The standard installer over a tool that updated itself past the release's app profile, against real uv.

| installed by hz's own updates            | reinstall of the frozen profile (core 2.0.0, clock 1.0.0, dial 1.0.0)  |
| ---------------------------------------- | ---------------------------------------------------------------------- |
| a newer plugin                           | keeps it, reinstalls the rest, receipt follows the index as before     |
| a newer core (index or a release's wheel) | keeps it and where it comes from                                       |
| everything newer                         | changes nothing                                                        |
| newer, but the tool was changed by hand  | refuses with the reason and the way out                                |

The tool folders, HOME and uv's cache are the test's own; the stand-in packages are local wheels, so nothing reaches an
index.
"""

import functools
import hashlib
import http.server
import json
import os
import shutil
import subprocess
import threading
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

import pytest

from heinzel import HeinzelError, Settings
from heinzel.heads import _tool_install as tool
from heinzel.heads import install
from heinzel.kernel import Installation
from heinzel.testing import process_hang, scaled
from tests.fixtures.local_http import LoopbackThreadingHTTPServer
from tests.integration.auto_update_real_uv_test import needs_uv, original_python, wheel  # noqa: F401
from tests.integration.unrecorded_constraint_route_real_uv_test import app

pytestmark = [pytest.mark.integration, pytest.mark.timeout(120)]

PROFILE = {"heinzel": "2.0.0", "heinzel-clock": "1.0.0", "heinzel-dial": "1.0.0"}


def _profile(index: Path, artifacts: Path):
    """The frozen standard app: each wheel on the index and, as the installer verified it, in its own folder."""
    items, published = [], []
    for name, version in PROFILE.items():
        if name == "heinzel":
            built = app(index, version)
        else:
            wheel(index, name, version)
            built = index / f"{name.replace('-', '_')}-{version}-py3-none-any.whl"
        digest = hashlib.sha256(built.read_bytes()).hexdigest()
        items.append(install.Artifact(name=name, version=version, filename=built.name, sha256=digest, url="fixture"))
        published.append(artifacts / built.name)
        shutil.copy(built, published[-1])
        published[-1].chmod(0o600)
    return install.AppProfile(format=2, core_version=PROFILE["heinzel"], sdk=1, artifacts=items), published


@pytest.fixture
def mac(tmp_path, monkeypatch, original_python):  # noqa: F811 - the imported fixture
    """Real uv over private folders, an index of local wheels, and the installer of one frozen profile."""
    uv = shutil.which("uv")
    assert uv
    pythons = subprocess.run(
        [uv, "python", "dir"], capture_output=True, text=True, check=True, timeout=process_hang()
    ).stdout.strip()
    index = tmp_path / "index"
    index.mkdir()
    for name, value in {
        "HOME": tmp_path / "home",
        "UV_TOOL_DIR": tmp_path / "tools",
        "UV_TOOL_BIN_DIR": tmp_path / "bin",
        "UV_CACHE_DIR": tmp_path / "cache",
        "UV_PYTHON_INSTALL_DIR": pythons,
        "UV_NO_CONFIG": "1",
        "UV_OFFLINE": "1",  # PyPI has no part in this: uv knows no variable for `--no-index`
        "UV_FIND_LINKS": index,
    }.items():
        monkeypatch.setenv(name, str(value))
    (tmp_path / "home").mkdir()
    settings = Settings(data_dir=tmp_path / "data", state_dir=tmp_path / "state", log_dir=tmp_path / "logs")
    artifacts = settings.data_dir / install.ARTIFACTS
    artifacts.mkdir(parents=True, mode=0o700)
    profile, published = _profile(index, artifacts)
    target = tool.ToolTarget((tmp_path / "tools").resolve(), (tmp_path / "bin").resolve())
    lifecycle = SimpleNamespace(quiescent=lambda _binary: nullcontext())
    kernel = SimpleNamespace(bind=lambda *_: None, provides=lambda _: True, resolve=lambda _: lifecycle)
    receipt = target.prefix / "uv-receipt.toml"

    def forget_offline():
        """uv records the test's local index as options; an install from PyPI records none."""
        text = receipt.read_text()
        for line in ("[tool.options]\n", "no-index = true\n", f'find-links = ["{index.as_uri()}"]\n'):
            text = text.replace(line, "")
        receipt.write_text(text.rstrip("\n") + "\n")

    def bound(selected, executable):
        installation = tool.target_installation(selected, executable)
        run = installation._runner

        def runner(command, environment=None):
            result = run(command, environment)
            forget_offline()
            return result

        installation._runner = runner
        return installation

    monkeypatch.setattr(install, "target_installation", bound)
    monkeypatch.setattr(install, "uv_executable", lambda: uv)
    monkeypatch.setattr(install, "boot", lambda _settings: kernel)

    def updated(core, *plugins):
        """What hz's own update leaves: installed by uv, verified, and recorded."""
        command = [uv, "tool", "install", core, "--no-index", "--python", original_python]
        for plugin in plugins:
            command += ["--with", plugin]
        subprocess.run(command, check=True, capture_output=True, timeout=scaled(60))
        installed = Installation(None, prefix=target.prefix, uv=uv)
        forget_offline()
        text = receipt.read_text()
        for version in ("1.0.0", "1.1.0"):  # an update holds a version for one run only
            text = text.replace(f', specifier = "=={version}"', "")
        receipt.write_text(text)
        installed.record_startup_state(expected=installed.startup_fingerprint())
        return installed

    return SimpleNamespace(
        index=index,
        target=target,
        updated=updated,
        install=lambda: install._managed_install(profile, profile.artifacts, published, settings, set()),
    )


def _versions(installed):
    return installed.installed_versions(list(PROFILE))


def _files(prefix: Path):
    """Inode and time of every file of the tool: what uv replaced and what it left."""
    return {
        str(path.relative_to(prefix)): (path.stat().st_ino, path.stat().st_mtime_ns)
        for path in prefix.rglob("*")
        if path.is_file() and "__pycache__" not in path.parts
    }


def test_a_newer_plugin_stays_and_the_rest_is_reinstalled(mac):
    wheel(mac.index, "heinzel-clock", "1.1.0")
    installed = mac.updated("heinzel", "heinzel-clock", "heinzel-dial")
    before, files = installed.requirements(), _files(mac.target.prefix)

    assert mac.install() == 0

    assert _versions(installed) == PROFILE | {"heinzel-clock": "1.1.0"}
    assert installed.requirements() == before == ["heinzel", "heinzel-clock", "heinzel-dial"]  # later updates move on
    assert installed.tool_constraints() == []
    assert installed.startup_state_matches()
    after = _files(mac.target.prefix)
    assert all(after[path] == item for path, item in files.items() if "heinzel_clock" in path)
    assert all(after[path] != item for path, item in files.items() if "heinzel_dial/" in path)
    assert mac.install() == 0  # and once more


def test_a_newer_plugin_stays_while_the_core_moves_up(mac):
    app(mac.index, "1.0.0")
    wheel(mac.index, "heinzel-clock", "1.1.0")
    installed = mac.updated("heinzel==1.0.0", "heinzel-clock==1.1.0")
    assert mac.install() == 0
    assert _versions(installed) == PROFILE | {"heinzel-clock": "1.1.0"}
    assert installed.startup_state_matches()


def test_a_newer_core_from_the_index_stays(mac):
    app(mac.index, "3.0.0")
    installed = mac.updated("heinzel", "heinzel-clock", "heinzel-dial")
    assert mac.install() == 0
    assert _versions(installed) == PROFILE | {"heinzel": "3.0.0"}
    assert installed.requirements() == ["heinzel", "heinzel-clock", "heinzel-dial"]
    assert installed.startup_state_matches()


def test_a_release_candidate_installed_from_its_own_wheel_stays(mac, tmp_path, monkeypatch):
    """Dev installs the core from its GitHub release (ADR 0114)."""
    released = tmp_path / "release"
    released.mkdir()
    app(released, "3.0.0rc1")
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(released))
    with LoopbackThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        url = f"http://127.0.0.1:{server.server_port}/heinzel-3.0.0rc1-py3-none-any.whl"
        with monkeypatch.context() as patch:
            patch.delenv("UV_OFFLINE")  # it also keeps uv from this server
            installed = mac.updated(f"heinzel @ {url}", "heinzel-clock", "heinzel-dial")
        before = installed.core_pin()
        assert mac.install() == 0
        server.shutdown()
    assert _versions(installed) == PROFILE | {"heinzel": "3.0.0rc1"}
    assert installed.core_pin() == before
    assert before.kind == "url"
    assert installed.startup_state_matches()


def test_an_installation_ahead_of_the_whole_profile_stays_as_it_is(mac):
    app(mac.index, "3.0.0")
    for name in ("heinzel-clock", "heinzel-dial"):
        wheel(mac.index, name, "1.1.0")
    installed = mac.updated("heinzel", "heinzel-clock", "heinzel-dial")
    before = _versions(installed)
    assert mac.install() == 0
    assert _versions(installed) == before
    assert installed.startup_state_matches()


def test_a_newer_wheel_of_another_standard_app_stays_with_its_verified_source(mac, tmp_path):
    folder = tmp_path / "earlier"
    folder.mkdir()
    wheel(folder, "heinzel-clock", "1.1.0")
    newer = folder / "heinzel_clock-1.1.0-py3-none-any.whl"
    digest = hashlib.sha256(newer.read_bytes()).hexdigest()
    installed = mac.updated("heinzel", f"heinzel-clock @ {newer.as_uri()}#sha256={digest}")
    receipt = mac.target.prefix / "uv-receipt.toml"
    receipt.write_text(receipt.read_text().replace(f', path = "{newer}"', ""))  # as the installer normalizes it
    installed.record_startup_state(expected=installed.startup_fingerprint())
    assert installed.requirements() == ["heinzel", "heinzel-clock"]
    assert mac.install() == 0
    assert _versions(installed)["heinzel-clock"] == "1.1.0"
    assert installed.requirements()[1] == "heinzel-clock"


def test_a_tool_changed_by_hand_with_a_newer_plugin_refuses_with_the_way_out(mac):
    wheel(mac.index, "heinzel-clock", "1.1.0")
    installed = mac.updated("heinzel", "heinzel-clock", "heinzel-dial")
    (module,) = mac.target.prefix.glob("lib/python*/site-packages/heinzel_clock/__init__.py")
    module.write_text("changed = True\n")
    files = _files(mac.target.prefix)
    with pytest.raises(HeinzelError, match=r"would downgrade heinzel-clock 1\.1\.0 to 1\.0\.0") as refused:
        mac.install()
    assert "no longer matches its verified record" in str(refused.value)
    assert "tool uninstall heinzel" in str(refused.value) or os.uname().sysname != "Darwin"
    assert _files(mac.target.prefix) == files
    assert _versions(installed)["heinzel-clock"] == "1.1.0"


def test_a_newer_core_that_follows_a_folder_refuses_before_uv(mac, tmp_path):
    installed = mac.updated("heinzel", "heinzel-clock", "heinzel-dial")
    app(mac.index, "3.0.0")
    receipt = mac.target.prefix / "uv-receipt.toml"
    for path in mac.target.prefix.glob("lib/python*/site-packages/heinzel-2.0.0.dist-info/METADATA"):
        path.write_text(path.read_text().replace("2.0.0", "3.0.0"))
    receipt.write_text(
        receipt.read_text().replace('name = "heinzel" }', f'name = "heinzel", directory = "{tmp_path}" }}', 1)
    )
    installed.record_startup_state(expected=installed.startup_fingerprint())
    files = _files(mac.target.prefix)
    with pytest.raises(HeinzelError, match="can't keep heinzel as it is: it follows"):
        mac.install()
    assert _files(mac.target.prefix) == files


def test_the_kept_versions_are_not_written_as_a_downgrade_record(mac):
    """`standard-app.json` names the release's own artifacts, as after any update that moved past them."""
    wheel(mac.index, "heinzel-clock", "1.1.0")
    mac.updated("heinzel", "heinzel-clock", "heinzel-dial")
    assert mac.install() == 0
    data = json.loads((mac.index.parent / "data/standard-app.json").read_text())
    assert {item["name"]: item["version"] for item in data["artifacts"]} == PROFILE


def _git(folder, *arguments):
    identity = ["-c", "user.name=test", "-c", "user.email=test@example.invalid", "-c", "commit.gpgsign=false"]
    return subprocess.run(
        ["git", *identity, *arguments], cwd=folder, check=True, capture_output=True, text=True, timeout=process_hang()
    ).stdout.strip()


def _source(folder, version):
    """A core source tree of `version` whose own tiny build backend needs nothing from an index."""
    shutil.rmtree(folder / "built", ignore_errors=True)
    (folder / "built").mkdir(parents=True)
    built = app(folder / "built", version)
    (folder / "pyproject.toml").write_text(
        f'[project]\nname = "heinzel"\nversion = "{version}"\n'
        '[build-system]\nrequires = []\nbuild-backend = "backend"\nbackend-path = ["."]\n'
    )
    (folder / "backend.py").write_text(
        "import shutil\n\n\ndef build_wheel(directory, config_settings=None, metadata_directory=None):\n"
        f'    shutil.copy("built/{built.name}", directory)\n    return "{built.name}"\n'
    )
    _git(folder, "add", "-A")
    _git(folder, "commit", "-qm", f"feat: {version}")


@pytest.mark.parametrize("ref", ["v3.0.0", "main"])
@pytest.mark.parametrize("moved", [False, True])
def test_a_newer_core_from_git_stays_at_its_commit_even_when_its_ref_moved(mac, tmp_path, ref, moved):
    """uv would resolve a tag or a branch again and replace the core before anything could refuse."""
    repository = tmp_path / "repository"
    repository.mkdir()
    _git(repository, "init", "-q", "-b", "main")
    _source(repository, "3.0.0")
    _git(repository, "tag", "v3.0.0")
    installed = mac.updated(f"heinzel @ git+{repository.as_uri()}@{ref}", "heinzel-clock", "heinzel-dial")
    before = installed.core_pin()
    if moved:
        _source(repository, "3.1.0")
        _git(repository, "tag", "-f", "v3.0.0")
    files = {path: item for path, item in _files(mac.target.prefix).items() if "/heinzel-3" in path}
    assert files
    assert mac.install() == 0
    assert _versions(installed) == PROFILE | {"heinzel": "3.0.0"}
    assert installed.core_pin() == before  # the receipt follows the tag or branch as before
    after = _files(mac.target.prefix)
    assert {path: after.get(path) for path in files} == files
    assert installed.startup_state_matches()


def test_a_git_install_whose_commit_is_unknown_refuses_before_uv(mac, tmp_path):
    repository = tmp_path / "repository"
    repository.mkdir()
    _git(repository, "init", "-q", "-b", "main")
    _source(repository, "3.0.0")
    installed = mac.updated(f"heinzel @ git+{repository.as_uri()}@main", "heinzel-clock", "heinzel-dial")
    (record,) = mac.target.prefix.glob("lib/python*/site-packages/heinzel-3.0.0.dist-info/direct_url.json")
    record.write_text(json.dumps({"url": repository.as_uri(), "vcs_info": {"vcs": "git"}}))
    installed.record_startup_state(expected=installed.startup_fingerprint())
    files = _files(mac.target.prefix)
    with pytest.raises(HeinzelError, match="can't keep heinzel as it is"):
        mac.install()
    assert _files(mac.target.prefix) == files


def test_a_git_commit_gone_from_its_repository_changes_nothing_and_names_the_way_on(mac, tmp_path):
    """Rewritten history: uv finds the installed commit neither in the repository nor in its cache."""
    repository = tmp_path / "repository"
    repository.mkdir()
    _git(repository, "init", "-q", "-b", "main")
    _source(repository, "3.0.0")
    installed = mac.updated(f"heinzel @ git+{repository.as_uri()}@main", "heinzel-clock", "heinzel-dial")
    commit = _git(repository, "rev-parse", "HEAD")
    shutil.rmtree(repository)
    repository.mkdir()
    _git(repository, "init", "-q", "-b", "main")
    _source(repository, "3.1.0")
    shutil.rmtree(tmp_path / "cache")
    before = installed.core_pin()
    with pytest.raises(HeinzelError) as refused:
        mac.install()
    message = str(refused.value)
    assert f"heinzel is installed from commit {commit[:12]}" in message
    assert "run `hz system uninstall`" in message
    assert "hz system update" not in message  # it can leave such a core as it is
    assert _versions(installed) == PROFILE | {"heinzel": "3.0.0"}
    assert installed.core_pin() == before
    assert installed.startup_state_matches()
