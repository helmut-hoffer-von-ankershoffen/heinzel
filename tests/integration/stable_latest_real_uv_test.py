"""By hand Stable installs exactly GitHub's Latest, though the package index has a newer final (ADR 0209), with real uv.

The index is a local folder of tiny wheels: hz 1.0.0 is installed, 1.1.0 is Latest, and 1.2.0 is public already while
its tests run, or after they failed. Left to itself uv takes 1.2.0.
"""

import hashlib
import json
import tomllib
from importlib.metadata import distributions

import pytest

from heinzel.kernel import ReleaseSource
from heinzel.modules.system.updater._adapter_state import FileInstallationState
from heinzel.modules.system.updater._announced import environment_versions
from heinzel.modules.system.updater._update import UpdateService
from tests._git import git
from tests.integration.auto_update_real_uv_test import (  # noqa: F401 - the fixtures are used by name
    constraints,
    needs_uv,
    original_python,
    tool,
    uv_tool,
    wheel,
)
from tests.integration.kept_plugin_real_uv_test import BACKEND, repository
from tests.integration.release_wheel_real_uv_test import announce, installed, releases  # noqa: F401 - the same

pytestmark = [pytest.mark.integration, pytest.mark.timeout(120)]


class Stable(ReleaseSource):
    """What Stable takes now; None: nobody can say."""

    def __init__(self, version):
        self.version = version

    def stable_version(self, timeout):
        if self.version is None:
            msg = "GitHub is away"
            raise OSError(msg)
        return self.version


def publish(wheels, *versions):
    for version in versions:
        wheel(wheels, "heinzel", version, requires=("fakedep>=1",), script="hz")


@pytest.fixture
def index(tmp_path, monkeypatch, original_python):  # noqa: F811 - the imported fixture
    """`index(needs, asked, limit)`: hz 1.0.0, installed as `asked` with the constraint `limit`, if any, and a plugin
    that needs hz `needs`; then 1.1.0 and 1.2.0 appear in the index."""

    def made(needs="heinzel>=1", asked="heinzel", limit=None):
        wheels = tmp_path / "wheels"
        wheels.mkdir()
        publish(wheels, "1.0.0")
        wheel(wheels, "fakedep", "1.0.0")
        wheel(wheels, "heinzel-clock", "1.0.0", requires=(needs,))
        command = ["uv", "tool", "install", "--python", original_python, asked, "--with", "heinzel-clock"]
        if limit is not None:
            (tmp_path / "limit.txt").write_text(f"{limit}\n", encoding="utf-8")
            command += ["--constraints", str(tmp_path / "limit.txt")]
        installation = uv_tool(tmp_path, monkeypatch, wheels, command)
        publish(wheels, "1.1.0", "1.2.0")
        return installation

    return made


def by_hand(installation, tmp_path, monkeypatch, stable, *, keep_pins=False):
    """`hz system update`, with the plan it shows first."""

    def hz(*args):
        found = environment_versions(installation.prefix)
        if args == ("--version",):
            return f"hz {found['heinzel']}"
        return json.dumps([{"distribution": n, "version": v} for n, v in found.items() if n.startswith("heinzel-")])

    monkeypatch.setattr(installation, "hz", hz)
    state = FileInstallationState(tmp_path / "person")
    service = UpdateService(installation, Stable(stable), home=tmp_path / "home", state=state, probe=lambda _url: None)
    current = environment_versions(installation.prefix)["heinzel"]
    plan = service.plan(current=current)
    return service.update(current=current, agreed=None if keep_pins else plan, shown=plan, daemon=False)


def versions(installation):
    found = environment_versions(installation.prefix)
    return found["heinzel"], found["heinzel-clock"]


@pytest.mark.parametrize("keep_pins", [False, True], ids=["pins move", "pins kept"])
def test_uv_takes_latest_and_the_newer_one_only_once_that_is_latest(index, tmp_path, monkeypatch, keep_pins):
    installation = index()
    result = by_hand(installation, tmp_path, monkeypatch, "1.1.0", keep_pins=keep_pins)
    assert (result.after, versions(installation)) == ("1.1.0", ("1.1.0", "1.0.0")), result.message
    assert (installation.core_pin().requirement, constraints(installation)) == ("heinzel", [])

    again = by_hand(installation, tmp_path, monkeypatch, "1.1.0", keep_pins=keep_pins)
    assert (again.after, again.updated, versions(installation)) == ("1.1.0", False, ("1.1.0", "1.0.0"))

    result = by_hand(installation, tmp_path, monkeypatch, "1.2.0", keep_pins=keep_pins)
    assert (result.after, versions(installation)) == ("1.2.0", ("1.2.0", "1.0.0")), result.message
    assert constraints(installation) == []


def test_when_nobody_says_which_one_is_latest_uv_takes_none(index, tmp_path, monkeypatch):
    installation = index()
    result = by_hand(installation, tmp_path, monkeypatch, None)
    assert (result.after, result.updated, versions(installation)) == ("1.0.0", False, ("1.0.0", "1.0.0"))
    assert "hz asks again with the next `hz system update`" in result.message
    assert constraints(installation) == []


@pytest.mark.parametrize("asked", ["heinzel", "heinzel>=1.0.0"])
def test_with_the_pins_kept_a_plugin_that_forbids_latest_keeps_hz_and_stays(index, tmp_path, monkeypatch, asked):
    installation = index("heinzel>=1,<1.1", asked)
    result = by_hand(installation, tmp_path, monkeypatch, "1.1.0", keep_pins=True)
    assert (result.after, versions(installation)) == ("1.0.0", ("1.0.0", "1.0.0")), result.message
    assert "The newest stable release is 1.1.0" in result.message
    assert (installation.core_pin().requirement, constraints(installation)) == (asked, [])


@pytest.mark.parametrize("limit", ["!=1.1.0", "==1.0.0"])
def test_with_the_pins_kept_a_constraint_without_latest_keeps_hz_and_stays(index, tmp_path, monkeypatch, limit):
    installation = index(limit=f"heinzel{limit}")
    result = by_hand(installation, tmp_path, monkeypatch, "1.1.0", keep_pins=True)
    assert (result.after, versions(installation)) == ("1.0.0", ("1.0.0", "1.0.0")), result.message
    assert constraints(installation) == [{"name": "heinzel", "specifier": limit}]


def test_a_range_without_latest_lets_no_newer_one_in(index, tmp_path, monkeypatch):
    installation = index(asked="heinzel!=1.1.0")
    result = by_hand(installation, tmp_path, monkeypatch, "1.1.0")
    assert (result.after, versions(installation)) == ("1.0.0", ("1.0.0", "1.0.0")), result.message
    assert (installation.core_pin().requirement, constraints(installation)) == ("heinzel!=1.1.0", [])


def test_back_from_beta_uv_takes_latest_too(installed, tmp_path, releases, monkeypatch):  # noqa: F811 - the fixtures
    assert announce(installed, tmp_path, hashlib.sha256(releases.read_bytes()).hexdigest()).updated
    assert installed.core_pin().is_release_wheel
    publish(tmp_path / "wheels", "2.1.0", "2.2.0")
    result = by_hand(installed, tmp_path, monkeypatch, "2.1.0")
    assert (result.after, environment_versions(installed.prefix)["heinzel"]) == ("2.1.0", "2.1.0"), result.message
    assert installed.core_pin().requirement == "heinzel>=2.1.0"
    receipt = tomllib.loads((installed.prefix / "uv-receipt.toml").read_text())
    assert not [item for item in receipt["tool"].get("constraints", []) if item["name"] == "heinzel"]


# --- a plugin on a branch whose newest commit can't go in beside Latest, though the installed one can ----------------


def inventory(installation):
    """What a fresh `hz system plugin list --json` says: with the commit a plugin from git was installed at."""
    [site] = installation.prefix.glob("lib/python*/site-packages")
    found = {}
    for one in distributions(path=[str(site)]):
        source = json.loads(one.read_text("direct_url.json") or "{}")
        found[one.metadata["Name"]] = (one.version, source.get("vcs_info", {}).get("commit_id"))
    return found


@pytest.mark.parametrize("keep_pins", [False, True], ids=["pins move", "pins kept"])
@pytest.mark.parametrize("needs", ["heinzel>=1.2", "fakedep>=9"])
@pytest.mark.parametrize("asked", ["heinzel", "heinzel>=1.0.0"])
def test_a_branch_whose_newest_commit_does_not_fit_does_not_hold_hz_back(  # noqa: PLR0913, PLR0917
    tmp_path,
    monkeypatch,
    original_python,  # noqa: F811 - the imported fixture
    needs,
    asked,
    keep_pins,
):
    wheels = tmp_path / "wheels"
    wheels.mkdir()
    publish(wheels, "1.0.0")
    wheel(wheels, "fakedep", "1.0.0")
    (tmp_path / "backend.py").write_text(BACKEND)
    source = tmp_path / "clock"
    repository(source, "heinzel>=1", name="heinzel-clock")
    spec = f"heinzel-clock @ git+{source.as_uri()}@main"
    command = ["uv", "tool", "install", "--python", original_python, asked, "--with", spec]
    installation = uv_tool(tmp_path, monkeypatch, wheels, command)
    publish(wheels, "1.1.0")
    project = source / "pyproject.toml"
    project.write_text(project.read_text().replace('"heinzel>=1"', f'"{needs}"').replace("1.0.0", "1.1.0"))
    git(source, "commit", "--quiet", "-am", "feat: needs more")

    def hz(*args):
        found = inventory(installation)
        if args == ("--version",):
            return f"hz {found['heinzel'][0]}"
        plugins = {n: v for n, v in found.items() if n.startswith("heinzel-")}
        return json.dumps([{"distribution": n, "version": v, "revision": r} for n, (v, r) in plugins.items()])

    monkeypatch.setattr(installation, "hz", hz)
    state = FileInstallationState(tmp_path / "person")
    service = UpdateService(installation, Stable("1.1.0"), home=tmp_path / "home", state=state, probe=lambda _url: None)
    plan = service.plan(current="1.0.0")
    result = service.update(current="1.0.0", agreed=None if keep_pins else plan, shown=plan, daemon=False)
    found = {name: version for name, (version, _commit) in inventory(installation).items()}
    assert (found["heinzel"], found.get("heinzel-clock")) == ("1.1.0", "1.0.0"), result.message
    assert constraints(installation) == []
