"""Adding a newer release of a plugin installed from git replaces its old pin, against real uv (bead n3qo4).

A Mac had `heinzel-example` from a git commit, and its uv receipt kept an exact constraint `heinzel-example==1.0.0`
that an earlier change left. `hz system plugin add` of the same plugin at its newer release tag then failed: uv
couldn't satisfy both the new tag and the old exact version. The add replaces that old pin, as an update does, and
keeps every other constraint. A local `file://` repository stands in for GitHub, the stand-in `hz` and the other
plugin are local wheels; nothing reaches an index or the real tool folders.
"""

import json
import shutil
import tomllib
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from heinzel import HeinzelError, Progress
from heinzel.kernel import Installation, ReleaseSource
from heinzel.kernel.install._installation import _run
from heinzel.modules.system.plugin._service import PluginService, _PackageMutation
from heinzel.modules.system.updater._adapter_state import FileInstallationState
from heinzel.modules.system.updater._announced import Announcement, environment_versions
from heinzel.modules.system.updater._update import UpdateService
from tests._git import git
from tests.integration.auto_update_real_uv_test import needs_uv, original_python, release, wheel  # noqa: F401
from tests.integration.kept_plugin_real_uv_test import BACKEND, repository

pytestmark = [pytest.mark.integration, pytest.mark.timeout(120)]


@pytest.fixture
def case(tmp_path, monkeypatch, original_python):  # noqa: F811 - the imported fixture
    """hz with heinzel-clock and heinzel-example 1.0.0 from a git commit, its receipt pinning both exactly."""
    wheels = tmp_path / "wheels"
    wheels.mkdir()
    release(wheels, "1.0.0")
    (tmp_path / "backend.py").write_text(BACKEND)
    source = tmp_path / "example"
    commit = repository(source)
    for variable, folder in [("UV_TOOL_DIR", "tools"), ("UV_TOOL_BIN_DIR", "bin"), ("UV_CACHE_DIR", "cache")]:
        monkeypatch.setenv(variable, str(tmp_path / folder))
    monkeypatch.setenv("UV_NO_CONFIG", "1")
    monkeypatch.delenv("UV_EXCLUDE_NEWER", raising=False)
    offline = ["--no-index", "--find-links", str(wheels)]
    receipt = tmp_path / "tools" / "heinzel" / "uv-receipt.toml"

    def runner(command, environment=None):
        result = _run([*command, *offline] if command[1:3] == ["tool", "install"] else command, environment)
        if receipt.is_file():
            text = receipt.read_text()
            for line in ("no-index = true\n", f'find-links = ["{wheels.as_uri()}"]\n'):
                text = text.replace(line, "")
            receipt.write_text(text)
        return result

    pins = tmp_path / "pins.txt"
    pins.write_text("heinzel-clock==1.0.0\nheinzel-example==1.0.0\n")  # what an earlier change left in the receipt
    spec = f"heinzel-example @ git+{source.as_uri()}@{commit}"
    command = ["uv", "tool", "install", "--python", original_python, "heinzel", "--with", "heinzel-clock"]
    first = runner([*command, "--with", spec, "--constraints", str(pins)])
    assert first.returncode == 0, first.stderr
    receipt.write_text(receipt.read_text().replace("\n[tool.options]\n", "\n").rstrip("\n") + "\n")
    prefix = (tmp_path / "tools" / "heinzel").resolve()
    installation = Installation(Progress(), prefix=prefix, uv=shutil.which("uv"), runner=runner)
    installation.record_startup_state(expected=installation.startup_fingerprint())
    project = source / "pyproject.toml"
    project.write_text(project.read_text().replace('version = "1.0.0"', 'version = "1.1.0"'))
    git(source, "commit", "-qam", "feat: 1.1.0")
    git(source, "tag", "heinzel-example/v1.1.0")
    return SimpleNamespace(tmp=tmp_path, source=source, receipt=receipt, prefix=prefix, installation=installation)


def added(case, spec):
    """What `hz system plugin add SPEC --confirm` runs to install, with its verification."""
    service = PluginService(
        SimpleNamespace(settings=SimpleNamespace(state_dir=case.tmp / "state")),  # type: ignore[arg-type]
        case.installation,
        SimpleNamespace(github_token=None),  # type: ignore[arg-type]
    )
    service.probe = lambda url: None
    mutation = _PackageMutation(
        SimpleNamespace(record_added=lambda *_: None),  # type: ignore[arg-type]
        case.installation.startup_fingerprint(),
    )
    service._run_package_change(
        service.add_command(spec), "Failed to add plugin.", "Adding plugin", context=(mutation, ()), adding=spec
    )


def constraints(receipt):
    return tomllib.loads(receipt.read_text())["tool"].get("constraints", [])


def test_adding_a_newer_tag_of_a_plugin_replaces_its_old_exact_pin_and_keeps_the_others(case):
    release(case.tmp / "wheels", "2.0.0")  # a newer heinzel-clock exists: its own pin must keep it at 1.0.0
    spec = f"heinzel-example @ git+{case.source.as_uri()}@heinzel-example/v1.1.0"
    added(case, spec)
    found = environment_versions(case.prefix)
    assert (found["heinzel-example"], found["heinzel-clock"]) == ("1.1.0", "1.0.0")
    assert constraints(case.receipt) == [{"name": "heinzel-clock", "specifier": "==1.0.0"}]  # only its own pin went
    requirements = tomllib.loads(case.receipt.read_text())["tool"]["requirements"]
    [example] = [entry for entry in requirements if entry["name"] == "heinzel-example"]
    assert example["git"].endswith("?rev=heinzel-example%2Fv1.1.0")


def test_a_failed_add_keeps_the_old_pin_in_the_receipt(case):
    spec = f"heinzel-example @ git+{case.source.as_uri()}@heinzel-example/v9.9.9"  # no such tag
    before = case.receipt.read_text()
    with pytest.raises(HeinzelError):
        added(case, spec)
    assert case.receipt.read_text() == before
    assert environment_versions(case.prefix)["heinzel-example"] == "1.0.0"


@pytest.fixture
def edge_mac(tmp_path, monkeypatch, original_python):  # noqa: F811 - the imported fixture
    """The Pro on 18 Dec: hz 0.9.99rc8 from its release wheel with heinzel-hm 0.3.61, pinned `==0.3.61`.

    Both releases of the plugin need `heinzel>=0.9.83,<0.10`, as heinzel-hm's do.
    """
    wheels = tmp_path / "wheels"
    wheels.mkdir()
    wheel(wheels, "heinzel", "0.9.99rc8", script="hz")
    core = (wheels / "heinzel-0.9.99rc8-py3-none-any.whl").as_uri()
    for version in ("0.3.61", "0.3.62"):
        wheel(wheels, "heinzel-hm", version, requires=("heinzel>=0.9.83,<0.10",))
    for variable, folder in [("UV_TOOL_DIR", "tools"), ("UV_TOOL_BIN_DIR", "bin"), ("UV_CACHE_DIR", "cache")]:
        monkeypatch.setenv(variable, str(tmp_path / folder))
    monkeypatch.setenv("UV_NO_CONFIG", "1")
    monkeypatch.delenv("UV_EXCLUDE_NEWER", raising=False)
    offline = ["--no-index", "--find-links", str(wheels)]
    receipt = tmp_path / "tools" / "heinzel" / "uv-receipt.toml"

    def runner(command, environment=None):
        result = _run([*command, *offline] if command[1:3] == ["tool", "install"] else command, environment)
        if receipt.is_file():
            text = receipt.read_text()
            for line in ("no-index = true\n", f'find-links = ["{wheels.as_uri()}"]\n'):
                text = text.replace(line, "")
            receipt.write_text(text)
        return result

    pins = tmp_path / "pins.txt"
    pins.write_text("heinzel-hm==0.3.61\n")
    del core  # from the index, as the Mini installs it: uv takes the candidate, the only release there
    command = ["uv", "tool", "install", "--python", original_python, "heinzel", "--with", "heinzel-hm"]
    first = runner([*command, "--constraints", str(pins)])
    assert first.returncode == 0, first.stderr
    receipt.write_text(receipt.read_text().replace("\n[tool.options]\n", "\n").rstrip("\n") + "\n")
    prefix = (tmp_path / "tools" / "heinzel").resolve()
    installation = Installation(Progress(), prefix=prefix, uv=shutil.which("uv"), runner=runner)
    installation.record_startup_state(expected=installation.startup_fingerprint())
    assert environment_versions(prefix)["heinzel-hm"] == "0.3.61"
    return SimpleNamespace(tmp=tmp_path, receipt=receipt, prefix=prefix, installation=installation)


def test_an_automatic_update_moves_a_plugin_past_its_old_pin_on_a_release_candidate(edge_mac):
    later = datetime.now(UTC) + timedelta(days=1)
    announced = Announcement(None, {"heinzel-hm": "0.3.62"}, exclude_newer=later)
    service = UpdateService(edge_mac.installation, None, home=edge_mac.tmp / "home")  # type: ignore[arg-type]
    result = service.apply_announced(
        announced, current="0.9.99rc8", folder=edge_mac.tmp / "state", trial=lambda _version: True
    )
    assert result.updated, result.message
    found = environment_versions(edge_mac.prefix)
    assert (found["heinzel"], found["heinzel-hm"]) == ("0.9.99rc8", "0.3.62")  # the range allows the candidate
    assert constraints(edge_mac.receipt) == []  # the old pin went


class Candidate(ReleaseSource):
    """The release source of an edge Mac whose newest release is the candidate it runs."""

    def latest_version(self, timeout):
        return "0.9.99rc8"

    def highest_version(self, timeout, *, prereleases=False):
        return "0.9.99rc8"


def test_an_update_by_hand_moves_a_plugin_past_its_old_pin_instead_of_holding_it_back(edge_mac, monkeypatch):
    """`hz system update` said "Held back at 0.3.61: it does not allow the new hz yet": uv refused the old pin."""
    wheel(edge_mac.tmp / "wheels", "heinzel-hm", "0.3.63", requires=("heinzel>=0.9.83,<0.10",))

    def hz(*args):
        found = environment_versions(edge_mac.prefix)
        if args == ("--version",):
            return f"hz {found['heinzel']}"
        return json.dumps([{"distribution": n, "version": v} for n, v in found.items() if n.startswith("heinzel-")])

    monkeypatch.setattr(edge_mac.installation, "hz", hz)
    service = UpdateService(
        edge_mac.installation,
        Candidate(),
        home=edge_mac.tmp / "home",
        state=FileInstallationState(edge_mac.tmp / "state"),
        probe=lambda url: None,
    )
    result = service.update(None, current="0.9.99rc8", daemon=False)
    [hm] = [p for p in result.plugins if p.distribution == "heinzel-hm"]
    assert (hm.status, hm.after) == ("upgraded", "0.3.63"), hm.reason
    assert environment_versions(edge_mac.prefix)["heinzel-hm"] == "0.3.63"
