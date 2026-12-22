"""A plugin changes while hz's own release is deleted (a Dev build after a few days), against real uv (ADR 0114).

hz is installed from its release's own wheel, served by a local HTTP server standing in for GitHub. The server then
answers 404 for it. Nothing reaches the network.
"""

import hashlib
import json
import tomllib
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from heinzel import HeinzelError
from heinzel.modules.system.plugin._models import PluginSettings
from heinzel.modules.system.plugin._service import PluginService, _PackageMutation
from heinzel.modules.system.updater._announced import Announcement, environment_versions
from heinzel.services.install._own_wheel import OwnWheel
from tests.integration.auto_update_real_uv_test import needs_uv, original_python, tool, wheel  # noqa: F401 - fixtures
from tests.integration.edge_release_wheel_real_uv_test import Web, announce, installed, releases  # noqa: F401 - fixtures

pytestmark = [pytest.mark.integration, pytest.mark.timeout(120)]


@pytest.fixture
def deleted(installed, tmp_path, releases, make_kernel, monkeypatch):  # noqa: F811 - the imported fixtures
    """hz 2.0.0 from its release's wheel, the release gone since, and heinzel-clock 2.1.0 published."""
    digest = hashlib.sha256(releases.read_bytes()).hexdigest()
    web = Web(make_kernel, installed, tmp_path, running="2.0.0")
    assert announce(installed, tmp_path, digest).updated
    releases.unlink()
    wheel(tmp_path / "wheels", "heinzel-clock", "2.1.0", requires=("heinzel>=1",))
    monkeypatch.setenv("UV_CACHE_DIR", str(tmp_path / "another-cache"))  # uv's cache is no promise: it is cleaned
    return web


def records(installation):
    """What names hz's source: uv's record, the RECORD's rows and hz's entry in the receipt."""
    folder = next(installation.prefix.glob("lib/python*/site-packages/heinzel-2.0.0.dist-info"))
    receipt = tomllib.loads((installation.prefix / "uv-receipt.toml").read_text())["tool"]["requirements"][0]
    rows = sorted((folder / "RECORD").read_text().splitlines())
    return json.loads((folder / "direct_url.json").read_text()), rows, receipt, installation.core_pin()


def without_clock(installation):
    """What `hz system plugin remove heinzel-clock` runs (`PluginService.remove_command`), without its listing."""
    core, *rest = installation.requirements()
    return installation.tool_install_command(core, [item for item in rest if "heinzel-clock" not in item])


def kept(tmp_path):
    return sorted(path.name for path in (tmp_path / "hz-cache/own-wheel").glob("*/*"))


def test_a_plugins_automatic_update_does_not_need_the_deleted_release(deleted, installed, tmp_path):  # noqa: F811
    before = records(installed)
    soon = datetime.now(UTC) + timedelta(days=1)
    news = Announcement(None, {"heinzel-clock": "2.1.0"}, exclude_newer=soon, exclude_newer_core=soon)
    result = deleted.service.apply_announced(news, current="2.0.0", folder=tmp_path / "state", trial=lambda _v: True)
    assert result.updated, result.message
    versions = environment_versions(installed.prefix)
    assert (versions["heinzel"], versions["heinzel-clock"]) == ("2.0.0", "2.1.0")
    assert records(installed) == before  # the receipt and uv's record still name the release, not hz's copy
    assert kept(tmp_path) == ["heinzel-2.0.0-py3-none-any.whl"]


def plugins(installation, make_kernel):
    service = PluginService(make_kernel(), installation, PluginSettings(github_token=None, catalog_sources=[]))
    service.probe = lambda url: None
    return service


def change(service, installation, command):
    mutation = _PackageMutation(SimpleNamespace(record_added=lambda *_: None), installation.startup_fingerprint())  # type: ignore[arg-type]
    service._run_package_change(command, "Failed.", "Changing a plugin", context=(mutation, ()))


def test_a_plugin_is_added_and_removed_without_the_deleted_release(deleted, installed, tmp_path, make_kernel):  # noqa: F811
    """Adding keeps the tool folder, removing makes uv build it anew: both read hz's own wheel again."""
    before, service = records(installed), plugins(installed, make_kernel)
    wheel(tmp_path / "wheels", "heinzel-maps", "1.0.0", requires=("heinzel>=1",))
    change(service, installed, service.add_command("heinzel-maps"))
    assert environment_versions(installed.prefix)["heinzel-maps"] == "1.0.0"
    change(service, installed, without_clock(installed))
    versions = environment_versions(installed.prefix)
    assert "heinzel-clock" not in versions
    assert versions["heinzel"] == "2.0.0"
    assert records(installed) == before


@pytest.mark.parametrize("damage", ["gone", "changed"])
def test_without_a_good_copy_nothing_changes_and_the_message_says_what_to_do(
    deleted,
    installed,  # noqa: F811
    tmp_path,
    make_kernel,
    damage,
):
    [copy] = (tmp_path / "hz-cache/own-wheel").glob("*/*")
    if damage == "gone":
        copy.unlink()
    else:
        copy.write_bytes(copy.read_bytes() + b"x")
    before, service = records(installed), plugins(installed, make_kernel)
    with pytest.raises(HeinzelError, match="not published any more, and this computer has no copy") as refused:
        change(service, installed, without_clock(installed))
    assert "`hz system update` first" in str(refused.value)
    assert records(installed) == before
    assert environment_versions(installed.prefix)["heinzel-clock"] == "1.0.0"


def test_an_update_that_does_not_start_goes_back_to_the_deleted_build_and_keeps_its_wheel(
    deleted,
    installed,  # noqa: F811
    tmp_path,
    releases,  # noqa: F811
):
    before = records(installed)
    newer = releases.parents[1] / "v2.1.0"
    newer.mkdir()
    wheel(newer, "heinzel", "2.1.0", requires=("fakedep>=1",), script="hz")
    digest = hashlib.sha256((newer / "heinzel-2.1.0-py3-none-any.whl").read_bytes()).hexdigest()
    soon = datetime.now(UTC) + timedelta(days=1)
    news = Announcement("2.1.0", {}, digest=digest, exclude_newer=soon, exclude_newer_core=soon)

    def update(starts):
        return deleted.service.apply_announced(news, current="2.0.0", trial=lambda _v: starts)

    failed = update(starts=False)
    assert (failed.updated, failed.restored) == (False, True), failed.message
    assert (records(installed), kept(tmp_path)) == (before, ["heinzel-2.0.0-py3-none-any.whl"])
    assert update(starts=True).updated
    assert kept(tmp_path) == ["heinzel-2.1.0-py3-none-any.whl"]  # one wheel: the one hz runs


def test_moving_to_stable_forgets_the_copy(deleted, installed, tmp_path):  # noqa: F811
    wheel(tmp_path / "wheels", "heinzel", "2.2.0", requires=("fakedep>=1",), script="hz")
    deleted.published.stable = "2.2.0"
    deleted.pass_time()
    assert installed.core_pin().kind == "index"
    assert kept(tmp_path) == []


def test_a_cache_path_uv_spells_differently_changes_the_plugin_and_keeps_the_address(
    deleted,
    installed,  # noqa: F811
    tmp_path,
    make_kernel,
):
    """uv and Python escape some characters of a file's address differently. The change was done, but told as failed."""
    [copy] = (tmp_path / "hz-cache/own-wheel").glob("*/*")
    installed.own_wheel = OwnWheel(tmp_path / "we+ird @(cache), 'it&that'!")
    data = copy.read_bytes()
    installed.own_wheel.keep(installed.core_pin().ref, hashlib.sha256(data).hexdigest(), data)
    before, service = records(installed), plugins(installed, make_kernel)
    change(service, installed, without_clock(installed))
    assert "heinzel-clock" not in environment_versions(installed.prefix)
    assert records(installed) == before


@pytest.mark.parametrize("odd", ["source record", "receipt"])
def test_when_the_address_cannot_be_put_back_the_tool_is_as_it_was(
    deleted,
    installed,  # noqa: F811
    tmp_path,
    make_kernel,
    odd,
):
    installed.record_startup_state(expected=installed.startup_fingerprint())
    before, service, run = records(installed), plugins(installed, make_kernel), installed._runner
    versions, content = environment_versions(installed.prefix), installed.content_fingerprint()
    assert installed.startup_state_matches()

    def another_uv(command, environment=None):
        result = run(command, environment)
        if command[1:3] == ["tool", "install"]:
            [source] = installed.prefix.glob("lib/python*/site-packages/heinzel-2.0.0.dist-info/direct_url.json")
            receipt = installed.prefix / "uv-receipt.toml"
            if odd == "source record":
                source.write_text('{"url": "file:///elsewhere/heinzel.whl"}')
            else:
                receipt.write_text(receipt.read_text().replace("path = ", "file = "))
        return result

    installed._runner = another_uv
    with pytest.raises(HeinzelError, match="put back as it was, so nothing changed"):
        change(service, installed, without_clock(installed))
    assert (records(installed), environment_versions(installed.prefix)) == (before, versions)
    assert installed.content_fingerprint() == content
    assert installed.startup_state_matches()  # the next update and the next change still start
    assert deleted.updater.reason() is None  # no pin
    assert sorted(path.name for path in (tmp_path / "hz-cache").iterdir()) == ["own-wheel"]  # no copy is left
    installed._runner = run
    change(service, installed, without_clock(installed))
    assert "heinzel-clock" not in environment_versions(installed.prefix)
