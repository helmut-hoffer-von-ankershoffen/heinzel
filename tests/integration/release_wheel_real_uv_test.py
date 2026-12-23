"""An update to a release's own wheel URL bound by its digest, against real uv (Dev, ADR 0114).

Real uv neither checks the `#sha256=` digest of a wheel URL nor records it: `direct_url.json` names the URL alone,
with an empty `archive_info`. The update reads the wheel itself, holds it to the digest before anything changes, and
proves the installed core against its bytes. The wheels are served over a local HTTP server standing in for GitHub's
release downloads; nothing reaches the network.
"""

import base64
import hashlib
import json
import random
import threading
import tomllib
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from functools import partial
from http.server import SimpleHTTPRequestHandler
from pathlib import Path

import pytest

from heinzel import HeinzelError, Settings
from heinzel.heads.web._auto_update import AutoUpdater
from heinzel.kernel import Installation, PluginRelease, PluginReleases, ReleaseSource
from heinzel.modules.system import _startup_adoption
from heinzel.modules.system.updater import _update
from heinzel.modules.system.updater._adapter_state import FileInstallationState
from heinzel.modules.system.updater._announced import Announcement, environment_versions
from heinzel.modules.system.updater._schedule_state import unlock
from heinzel.modules.system.updater._update import UpdateService
from heinzel.services.install import _chosen_wheel, _receipt_pins, _trusted_profile
from heinzel.services.install import _startup_adoption as proof
from heinzel.services.install._own_wheel import OwnWheel
from tests.fixtures.local_http import LoopbackThreadingHTTPServer
from tests.integration.auto_update_real_uv_test import needs_uv, original_python, tool, wheel  # noqa: F401 - fixtures

pytestmark = [pytest.mark.integration, pytest.mark.timeout(90)]


@pytest.fixture
def installed(tool, tmp_path):  # noqa: F811 - the imported fixture
    """hz 1.0.0 from the index with a plugin, installed and recorded by real uv (`auto_update_real_uv_test.tool`)."""
    tool.own_wheel = OwnWheel(tmp_path / "hz-cache")
    return tool


class _Quiet(SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:  # noqa: A002 - the base class names it so
        del format, args


@pytest.fixture
def releases(installed, tmp_path, monkeypatch) -> Iterator[Path]:
    """GitHub's release downloads, `v<version>/heinzel-<version>-py3-none-any.whl`, served from a local folder."""
    root = tmp_path / "releases"
    (root / "v2.0.0").mkdir(parents=True)
    wheel(root / "v2.0.0", "heinzel", "2.0.0", requires=("fakedep>=1",), script="hz")
    server = LoopbackThreadingHTTPServer(("127.0.0.1", 0), partial(_Quiet, directory=str(root)))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    prefix = f"http://127.0.0.1:{server.server_address[1]}/v"
    monkeypatch.setattr(_update, "RELEASE_WHEELS", prefix)
    monkeypatch.setattr(_trusted_profile, "RELEASE_WHEEL_PREFIX", prefix)
    monkeypatch.setattr(_receipt_pins, "RELEASE_WHEEL_PREFIX", prefix)
    try:
        yield root / "v2.0.0" / "heinzel-2.0.0-py3-none-any.whl"
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def announce(installed, tmp_path, digest: str):
    now = datetime.now(UTC)
    announced = Announcement(
        "2.0.0", {}, digest=digest, exclude_newer=now + timedelta(days=1), exclude_newer_core=now + timedelta(days=1)
    )
    state = FileInstallationState(tmp_path / "person")
    service = UpdateService(installed, None, home=tmp_path / "home", state=state)  # type: ignore[arg-type] - asks none
    return service.apply_announced(announced, current="1.0.0", folder=tmp_path / "state", trial=lambda _v: True)


def test_real_uv_moves_to_the_release_wheel_url_and_its_digest_is_proven_from_the_installed_bytes(
    installed, tmp_path, releases
):
    digest = hashlib.sha256(releases.read_bytes()).hexdigest()
    result = announce(installed, tmp_path, digest)
    assert result.updated, result.message
    assert environment_versions(installed.prefix)["heinzel"] == "2.0.0"
    record = next(installed.prefix.glob("lib/python*/site-packages/heinzel-2.0.0.dist-info")) / "direct_url.json"
    url = _trusted_profile.release_wheel_url("2.0.0")
    assert json.loads(record.read_text()) == {"url": url, "archive_info": {}}  # what real uv records: no digest
    assert installed.core_pin().ref == url  # the receipt names the release wheel: the installation is on Dev


def test_a_release_wheel_whose_bytes_are_not_the_digest_installs_nothing(installed, tmp_path, releases):
    before = (installed.prefix / "uv-receipt.toml").read_bytes()
    with pytest.raises(HeinzelError, match="is not the file its digest names; nothing was installed"):
        announce(installed, tmp_path, "0" * 64)
    assert environment_versions(installed.prefix)["heinzel"] == "1.0.0"
    assert (installed.prefix / "uv-receipt.toml").read_bytes() == before


def unpublished(version: str) -> tuple[str, bytes] | None:
    pytest.fail(f"a standard-app profile of {version} was asked, though the core is on its release wheel")


def adopt(installed, tmp_path, dev):
    state, data = tmp_path / "adoption-state", tmp_path / "adoption-data"
    for folder in (state, data):
        folder.mkdir(mode=0o700, exist_ok=True)
    return _startup_adoption.adopt(installed, state, data, published=unpublished, release_core=dev)


def test_doctor_records_a_tool_on_its_release_wheel_again_once_its_bytes_are_proven(installed, tmp_path, releases):
    digest = hashlib.sha256(releases.read_bytes()).hexdigest()
    assert announce(installed, tmp_path, digest).updated
    assert (
        not installed.startup_state_matches()
    )  # as on a machine whose Dev update ended before it recorded the installed
    result = adopt(installed, tmp_path, lambda version: _trusted_profile.release_wheel(version, digest))
    assert result.adopted, result.reason
    assert installed.startup_state_matches()


def test_a_profile_miss_does_not_delay_proof_against_the_release_wheel(installed, tmp_path, releases):
    digest = hashlib.sha256(releases.read_bytes()).hexdigest()
    assert announce(installed, tmp_path, digest).updated
    fingerprint = installed.startup_fingerprint()
    attempt = _startup_adoption.attempt_path(tmp_path / "adoption-state", fingerprint)
    # A doctor that knew only standard-app profiles could not find this release.
    until = datetime.now(UTC) + timedelta(days=1)
    _startup_adoption._write(attempt, {"fingerprint": fingerprint, "until": until.isoformat()}, "refused")

    result = adopt(installed, tmp_path, lambda version: _trusted_profile.release_wheel(version, digest))
    assert result.adopted, result.reason
    assert installed.startup_state_matches()


def test_a_tool_whose_core_is_not_the_bytes_of_its_release_wheel_is_not_recorded(installed, tmp_path, releases):
    digest = hashlib.sha256(releases.read_bytes()).hexdigest()
    assert announce(installed, tmp_path, digest).updated
    module = next(installed.prefix.glob("lib/python*/site-packages")) / "heinzel" / "__init__.py"
    module.write_text(module.read_text().replace("2.0.0", "2.0.1"))  # same size, other bytes
    result = adopt(installed, tmp_path, lambda version: _trusted_profile.release_wheel(version, digest))
    assert not result.adopted
    assert "heinzel/__init__.py" in result.reason
    assert not installed.startup_state_matches()
    retry = adopt(installed, tmp_path, lambda _version: pytest.fail("the altered tool was already checked"))
    assert not retry.adopted
    assert "was checked before and is not proven" in retry.reason


def test_without_a_release_wheel_to_hold_it_to_a_dev_core_is_not_recorded(installed, tmp_path, releases):
    digest = hashlib.sha256(releases.read_bytes()).hexdigest()
    assert announce(installed, tmp_path, digest).updated
    result = adopt(installed, tmp_path, lambda _version: None)
    assert not result.adopted
    assert "no verified release wheel is available for heinzel 2.0.0" in result.reason
    retry = adopt(installed, tmp_path, lambda _version: pytest.fail("the wheel was already asked for"))
    assert not retry.adopted
    assert "looked at again after" in retry.reason


def test_the_check_after_the_install_refuses_a_core_that_is_not_the_bytes_of_the_release_wheel(
    installed, tmp_path, releases
):
    digest = hashlib.sha256(releases.read_bytes()).hexdigest()
    assert announce(installed, tmp_path, digest).updated
    selected = [f"heinzel @ {_trusted_profile.release_wheel_url('2.0.0')}#sha256={digest}"]
    release = _trusted_profile.release_wheel("2.0.0", digest)
    with _trusted_profile.trusting(release):
        assert installed.verify_installed_requirements(selected, expected_version="2.0.0") == {"heinzel": "2.0.0"}
    with pytest.raises(HeinzelError, match="does not match the selected sources"):
        installed.verify_installed_requirements(selected, expected_version="2.0.0")  # nothing proven: refused
    module = next(installed.prefix.glob("lib/python*/site-packages")) / "heinzel" / "__init__.py"
    module.write_text(module.read_text().replace("2.0.0", "2.0.1"))  # same size, other bytes
    with (
        _trusted_profile.trusting(release),
        pytest.raises(HeinzelError, match=r"is not the release wheel of hz 2\.0\.0"),
    ):
        installed.verify_installed_requirements(selected, expected_version="2.0.0")


def relist(installed, path: Path) -> None:
    """List `path` in the core's RECORD with its real hash and size, as an installer of other bytes would have."""
    site = next(installed.prefix.glob("lib/python*/site-packages"))
    record = next(site.glob("heinzel-*.dist-info")) / "RECORD"
    name = path.relative_to(site).as_posix()
    data = path.read_bytes()
    listed = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode()
    rows = [row for row in record.read_text().splitlines() if not row.startswith(name + ",")]
    record.write_text("\n".join([*rows, f"{name},sha256={listed},{len(data)}"]) + "\n")


def test_a_core_changed_together_with_its_record_is_not_the_release_wheel_after_the_install(
    installed, tmp_path, releases
):
    digest = hashlib.sha256(releases.read_bytes()).hexdigest()
    assert announce(installed, tmp_path, digest).updated
    module = next(installed.prefix.glob("lib/python*/site-packages")) / "heinzel" / "__init__.py"
    module.write_text(module.read_text() + "# another build\n")
    relist(installed, module)
    selected = [f"heinzel @ {_trusted_profile.release_wheel_url('2.0.0')}#sha256={digest}"]
    with (
        _trusted_profile.trusting(_trusted_profile.release_wheel("2.0.0", digest)),
        pytest.raises(HeinzelError, match="is not the file the release wheel"),
    ):
        installed.verify_installed_requirements(selected, expected_version="2.0.0")


def test_a_receipt_that_names_another_url_for_a_dev_core_is_not_proven(installed, tmp_path, releases):
    digest = hashlib.sha256(releases.read_bytes()).hexdigest()
    assert announce(installed, tmp_path, digest).updated
    url = _trusted_profile.release_wheel_url("2.0.0")
    receipt = tomllib.loads((installed.prefix / "uv-receipt.toml").read_text())
    receipt["tool"]["requirements"][0]["url"] = url.replace("v2.0.0/", "mirror/")
    release = _trusted_profile.release_wheel("2.0.0", digest)
    with pytest.raises(proof.AdoptionRefusedError, match="the receipt names a source of its own for heinzel"):
        proof.prove(installed.prefix, receipt, proof.StartupTrust(core=release))


class Published(ReleaseSource, PluginReleases):
    """Stable as it is now, old enough and accepted."""

    def __init__(self, stable: str) -> None:
        self.stable = stable

    def latest_version(self, timeout):
        return self.stable

    def highest_version(self, timeout, *, prereleases=False):
        return self.stable

    def accepted(self, version, timeout):
        return True

    def release(self, name, version, timeout):
        return PluginRelease(version, datetime.now(UTC) - timedelta(days=2)) if name == "heinzel" else None


class Web:
    """The web server's updater on Stable, beside a real tool folder: it looks, counts down and installs."""

    def __init__(self, make_kernel, installed, tmp_path, running: str) -> None:
        self.settings = Settings(
            state_dir=tmp_path / "person",
            cache_dir=tmp_path / "hz-cache",
            update_channel="stable",
            update_check=True,
            auto_update=True,
        )
        self.published = Published("1.9.0")
        kernel = make_kernel(builtins=True, settings_=self.settings)
        for service, provider in ((Installation, installed), (ReleaseSource, self.published)):
            kernel.bind(service, provider)
        kernel.bind(PluginReleases, self.published)
        self.now, self.running, self.installs = datetime.now(UTC), running, list[str]()
        self.service = UpdateService(
            installed,
            self.published,  # type: ignore[arg-type] - the stand-in answers what these updates ask
            home=tmp_path / "home",
            state=FileInstallationState(self.settings.state_dir),
        )
        self.updater = AutoUpdater(
            kernel,
            restart=lambda: None,
            clock=lambda: self.now,
            rng=random.Random(1),  # noqa: S311 - jitter in a test, not a secret
            version=running,
            settings=lambda: self.settings,
            update=self.install,
            development=None,
        )

    def install(self, news):
        self.installs.append(news["core"])
        cutoff = datetime.now(UTC) + timedelta(days=1)  # local wheels have no upload time
        announced = Announcement(news["core"], news["plugins"], exclude_newer=cutoff, exclude_newer_core=cutoff)
        return self.service.apply_announced(announced, current=self.running, trial=lambda _version: True)

    def replaced(self) -> None:
        """The restart into the new version ends this process, and with it the apply lock it holds until then."""
        assert self.updater._applying is not None
        unlock(self.updater._applying)

    def pass_time(self) -> None:
        """An hour of the server's life: at least one look, a countdown and, when there is news, the install."""
        for _ in range(60):
            self.now += timedelta(minutes=1)
            self.updater.tick()


def test_from_beta_back_to_stable_waits_and_then_the_newer_stable_installs_by_itself(
    installed, tmp_path, releases, make_kernel
):
    """The whole way with real uv: Beta's wheel, the choice of Stable, an older Stable, a newer one, and the next."""
    digest = hashlib.sha256(releases.read_bytes()).hexdigest()
    assert announce(installed, tmp_path, digest).updated  # Beta installed 2.0.0 from its release's wheel
    assert _chosen_wheel.follows(tmp_path / "person", installed.core_pin(), "stable")  # and noted it as hz's own
    assert installed.core_pin().is_release_wheel
    web = Web(make_kernel, installed, tmp_path, running="2.0.0")
    assert web.updater.reason() is None  # it said "pinned", for good
    web.pass_time()
    assert web.installs == []
    said = web.service.channel_statement("beta", "stable", "2.0.0")
    assert "You stay on hz 2.0.0 until Stable is newer; it has 1.9.0 now." in said
    assert environment_versions(installed.prefix)["heinzel"] == "2.0.0"

    wheel(tmp_path / "wheels", "heinzel", "2.1.0", requires=("fakedep>=1",), script="hz")
    web.published.stable = "2.1.0"
    web.pass_time()
    assert web.installs == ["2.1.0"], web.updater.status()
    assert environment_versions(installed.prefix)["heinzel"] == "2.1.0"
    pin = installed.core_pin()
    assert (pin.kind, pin.requirement) == ("index", "heinzel>=2.1.0")  # it follows Stable as any installation does

    wheel(tmp_path / "wheels", "heinzel", "2.2.0", requires=("fakedep>=1",), script="hz")
    web.replaced()
    after = Web(make_kernel, installed, tmp_path, running="2.1.0")
    after.published.stable = "2.2.0"
    after.pass_time()
    assert (after.installs, after.updater.status().phase) == ([], "waiting")  # Stable restarts once in twelve hours
    for _ in range(12):
        after.pass_time()
    assert environment_versions(installed.prefix)["heinzel"] == "2.2.0"


def test_a_wheel_a_person_named_stays_until_the_person_updates(installed, tmp_path, releases, make_kernel):
    digest = hashlib.sha256(releases.read_bytes()).hexdigest()
    assert announce(installed, tmp_path, digest).updated
    web = Web(make_kernel, installed, tmp_path, running="2.0.0")
    _chosen_wheel.note_chosen(web.settings.state_dir, installed.core_pin().ref)  # as `hz system update --source` does
    web.published.stable = "2.1.0"
    web.pass_time()
    assert "pinned" in (web.updater.reason() or "")
    assert web.installs == []


def test_a_wheel_chosen_with_an_earlier_hz_stays_a_pin_and_one_stuck_since_dev_is_freed(
    installed, tmp_path, releases, make_kernel
):
    """Neither has a note: only the saved plan of a computer that followed Dev tells them apart."""
    digest = hashlib.sha256(releases.read_bytes()).hexdigest()
    assert announce(installed, tmp_path, digest).updated
    web = Web(make_kernel, installed, tmp_path, running="2.0.0")
    (web.settings.state_dir / _chosen_wheel.NOTE).unlink()
    wheel(tmp_path / "wheels", "heinzel", "2.1.0", requires=("fakedep>=1",), script="hz")
    web.published.stable = "2.1.0"
    web.pass_time()
    assert web.installs == []
    assert environment_versions(installed.prefix)["heinzel"] == "2.0.0"
    with web.updater._editing() as plan:
        plan.seen_version = "2.0.0"
    web.pass_time()
    assert web.installs == ["2.1.0"]
    assert environment_versions(installed.prefix)["heinzel"] == "2.1.0"
