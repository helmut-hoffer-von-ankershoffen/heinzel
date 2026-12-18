"""Adding a newer release of a plugin installed from git replaces its old pin, against real uv (bead n3qo4).

A Mac had `heinzel-example` from a git commit, and its uv receipt kept an exact constraint `heinzel-example==1.0.0`
that an earlier change left. `hz system plugin add` of the same plugin at its newer release tag then failed: uv
couldn't satisfy both the new tag and the old exact version. The add replaces that old pin, as an update does, and
keeps every other constraint. A local `file://` repository stands in for GitHub, the stand-in `hz` and the other
plugin are local wheels; nothing reaches an index or the real tool folders.
"""

import shutil
import tomllib
from types import SimpleNamespace

import pytest

from heinzel import HeinzelError, Progress
from heinzel.kernel import Installation
from heinzel.kernel.install._installation import _run
from heinzel.modules.system.plugin._service import PluginService, _PackageMutation
from heinzel.modules.system.updater._announced import environment_versions
from tests._git import git
from tests.integration.auto_update_real_uv_test import needs_uv, original_python, release  # noqa: F401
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
