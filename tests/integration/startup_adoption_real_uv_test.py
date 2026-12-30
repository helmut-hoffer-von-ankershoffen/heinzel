"""The updater records a proven tool's startup state again by itself, against real uv, offline (ADR 0108).

A stand-in `heinzel` with a plugin is installed by real uv into temporary folders and recorded, as the standard
installer does. A plugin is then added by uv alone, so the tool is consistent but differs from its record: the state
that held every automatic update of a real machine. The proof adopts exactly that state, with a receipt, and refuses
every tool it cannot prove. Nothing reaches an index, a release server or the real tool folders.
"""

import base64
import csv
import fcntl
import hashlib
import json
import os
import py_compile
import shutil
import subprocess
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from heinzel import HeinzelError, Progress
from heinzel.kernel import Installation, MaintenanceLocks, host_maintenance_lock
from heinzel.kernel.install import _installation_continuity
from heinzel.kernel.install._installation import _run
from heinzel.modules.heinzel._rule_formats import as_table
from heinzel.modules.system import _startup_adoption
from heinzel.modules.system._repair import CONTINUITY, Continuity
from heinzel.modules.system.updater import _recovery_staging
from heinzel.modules.system.updater._adapter_state import FileInstallationState
from heinzel.modules.system.updater._announced import Announcement, environment_versions
from heinzel.modules.system.updater._update import UpdateService
from heinzel.services.install import _continuity_restart, _trusted_profile
from heinzel.services.install import _startup_adoption as proof
from heinzel.testing import scaled
from tests.integration.auto_update_real_uv_test import needs_uv, original_python, release, wheel  # noqa: F401 - fixtures

pytestmark = [pytest.mark.integration, pytest.mark.timeout(90)]


def unreachable(version: str) -> tuple[str, bytes] | None:
    pytest.fail(f"the published release of {version} was asked, though the installed profile and wheel name the core")


class Killed(BaseException):
    """The process is stopped: nothing below `adopt` gets to say a word."""


def digest_of(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class Stale:
    """A recorded tool that uv changed alone afterwards, with the folders an installation keeps beside it."""

    def __init__(self, installation: Installation, root: Path, wheels: Path) -> None:
        self.installation, self.root, self.wheels = installation, root, wheels
        self.prefix = installation.prefix
        self.state, self.data = root / "state", root / "data"
        self.site = next(self.prefix.glob("lib/python*/site-packages"))
        self.record = self.prefix / ".heinzel-startup-state"

        self.core_wheel = wheels / "heinzel-1.0.0-py3-none-any.whl"
        self.hours = 0
        """How far the clock of `adopt` is ahead: the holds of a note are measured against it."""

    def adopt(self, published=unreachable) -> _startup_adoption.Adoption:
        return _startup_adoption.adopt(
            self.installation,
            self.state,
            self.data,
            published=published,
            now=lambda: datetime.now(UTC) + timedelta(hours=self.hours),
        )

    def release(self, version: str) -> tuple[str, bytes] | None:
        """What the release server publishes: the wheel of 1.0.0 and nothing else."""
        return (digest_of(self.core_wheel), self.core_wheel.read_bytes()) if version == "1.0.0" else None

    def forget_wheel(self) -> None:
        """As on a machine whose core was updated since the standard install: no profile or wheel of it at hand."""
        (self.data / "standard-app.json").unlink()
        shutil.rmtree(self.data / "app-artifacts")

    def receipts(self) -> list[dict]:
        return [json.loads(path.read_text()) for path in sorted((self.state / "daemon").glob("adopted-*.json"))]

    def attempts(self) -> list[dict]:
        return [json.loads(path.read_text()) for path in sorted((self.state / "daemon").glob("startup-state-*.json"))]

    def relist(self, dist: str, path: Path) -> None:
        """List `path` in the RECORD of `dist` with its real hash and size, as an installer would have."""
        record = next(self.site.glob(f"{dist}-*.dist-info")) / "RECORD"
        name = path.relative_to(self.site).as_posix()
        data = path.read_bytes()
        listed = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode()
        rows = [row for row in record.read_text().splitlines() if not row.startswith(name + ",")]
        record.write_text("\n".join([*rows, f"{name},sha256={listed},{len(data)}"]) + "\n")

    def direct_url(self, dist: str, value: dict) -> None:
        """Give `dist` a `direct_url.json` its RECORD lists, so only its source can be what refuses it."""
        path = next(self.site.glob(f"{dist}-*.dist-info")) / "direct_url.json"
        path.write_text(json.dumps(value))
        self.relist(dist, path)


@pytest.fixture
def stale(tmp_path, monkeypatch, original_python):  # noqa: F811 - the imported fixture
    """hz 1.0.0 with heinzel-clock, recorded; then heinzel-extra added by uv alone, so the record is stale."""
    root = tmp_path.resolve()
    wheels = root / "wheels"
    wheels.mkdir()
    release(wheels, "1.0.0")
    wheel(wheels, "heinzel-extra", "1.0.0", requires=("heinzel>=1",))
    for variable, folder in [("UV_TOOL_DIR", "tools"), ("UV_TOOL_BIN_DIR", "bin"), ("UV_CACHE_DIR", "cache")]:
        monkeypatch.setenv(variable, str(root / folder))
    monkeypatch.setenv("UV_NO_CONFIG", "1")
    monkeypatch.delenv("UV_EXCLUDE_NEWER", raising=False)
    offline = ["--no-index", "--find-links", str(wheels)]
    receipt = root / "tools" / "heinzel" / "uv-receipt.toml"

    def runner(command, environment=None):
        result = _run(
            [*command, *offline] if command[1:3] in (["tool", "install"], ["pip", "compile"]) else command, environment
        )
        if receipt.is_file():
            text = receipt.read_text()
            for line in ("no-index = true\n", f'find-links = ["{wheels.as_uri()}"]\n'):
                text = text.replace(line, "")
            receipt.write_text(text)
        return result

    install = ["uv", "tool", "install", "--python", original_python, "heinzel", "--with", "heinzel-clock"]
    first = runner(install)
    assert first.returncode == 0, first.stderr
    installation = Installation(Progress(), prefix=root / "tools" / "heinzel", uv=shutil.which("uv"), runner=runner)
    installation.record_startup_state(expected=installation.startup_fingerprint())
    assert installation.startup_state_matches()
    second = runner([*install, "--with", "heinzel-extra"])  # by uv alone: nothing records it
    assert second.returncode == 0, second.stderr
    # Setup only: as an install from an index leaves it, with no `[tool.options]` table at all.
    receipt.write_text(receipt.read_text().replace("\n[tool.options]\n", "\n").rstrip("\n") + "\n")
    found = Stale(installation, root, wheels)
    assert not installation.startup_state_matches()
    assert environment_versions(found.prefix)["heinzel-extra"] == "1.0.0"
    found.state.mkdir(mode=0o700)
    found.data.mkdir(mode=0o700)
    core = found.core_wheel
    kept = found.data / "app-artifacts" / digest_of(core)
    kept.mkdir(parents=True)
    shutil.copy(core, kept / core.name)
    monkeypatch.setattr(_trusted_profile, "build_opener", lambda *handlers: pytest.fail("the network was asked"))
    profile = {
        "format": 2,
        "core_version": "1.0.0",
        "sdk": 1,
        "artifacts": [
            {
                "name": "heinzel",
                "version": "1.0.0",
                "filename": core.name,
                "sha256": digest_of(core),
                "url": f"https://example.invalid/{core.name}",
            }
        ],
    }
    (found.data / "standard-app.json").write_text(json.dumps(profile))
    return found


def refused(stale: Stale, reason: str, *, walked: bool = True, note: str = "refused", published=unreachable) -> None:
    """Adoption refuses with `reason`, keeps the old record byte for byte and names the repair command.

    `note` is what is remembered of a state that was walked: `refused` for good, `deferred` to look again later.
    """
    before = stale.record.read_bytes()
    result = stale.adopt(published)
    assert not result.adopted
    assert reason in result.reason
    assert "hz system doctor fix" in result.reason
    assert stale.record.read_bytes() == before
    assert not stale.installation.startup_state_matches()
    assert [item["status"] for item in stale.receipts()] == []
    assert [item["status"] for item in stale.attempts()] == ([note] if walked else [])
    assert [item.get("until") is None for item in stale.attempts()] == ([note == "refused"] if walked else [])


def test_a_consistent_tool_with_a_stale_record_is_recorded_again_with_a_receipt(stale):
    old = stale.record.read_text().strip()
    fingerprint = stale.installation.startup_fingerprint()
    result = stale.adopt()
    assert result.adopted, result.reason
    assert stale.installation.startup_state_matches()
    assert stale.record.read_text().strip() == fingerprint != old
    assert result.receipt == stale.state / "daemon" / f"adopted-startup-state-{fingerprint}.json"
    (receipt,) = stale.receipts()
    assert receipt["status"] == "adopted"
    assert (receipt["previous_record"], receipt["fingerprint"]) == (old, fingerprint)
    assert datetime.fromisoformat(receipt["at"]) <= datetime.now(UTC)
    proven = receipt["proven"]
    assert proven["core"] == {
        "version": "1.0.0",
        "wheel_sha256": digest_of(stale.core_wheel),
        "wheel_from": "app-artifacts",
        "wheel_files_compared": 4,
    }
    assert {item["name"]: item["source"] for item in proven["distributions"]} == {
        "heinzel": "release",
        "heinzel-clock": "index",
        "heinzel-extra": "index",
        "fakedep": "index",
    }
    assert proven["files"] > 0
    assert stale.attempts() == []
    assert result.receipt.stat().st_mode & 0o077 == 0


def test_the_automatic_update_of_a_stale_but_proven_tool_goes_through_by_itself(stale, tmp_path):
    release(stale.wheels, "2.0.0")
    (stale.state / "ui").mkdir()
    for name in ("service.json", "launch.sh"):  # an owned web launcher: the update stages its recovery first
        (stale.state / "ui" / name).write_text("")
    now = datetime.now(UTC)
    announced = Announcement(
        "2.0.0",
        {"heinzel-clock": "2.0.0"},
        exclude_newer=now + timedelta(days=1),
        exclude_newer_core=now + timedelta(days=1),
    )
    service = UpdateService(
        stale.installation,
        None,  # type: ignore[arg-type] - no release source is asked
        home=tmp_path / "home",
        web=SimpleNamespace(recovery_ready=lambda state: True),  # type: ignore[arg-type] - only this is read here
        data=stale.data,
    )
    result = service.apply_announced(
        announced, current="1.0.0", folder=stale.state / "auto-update", trial=lambda version: True
    )
    assert result.updated, result.message
    versions = environment_versions(stale.prefix)
    assert (versions["heinzel"], versions["heinzel-clock"], versions["heinzel-extra"]) == ("2.0.0", "2.0.0", "1.0.0")
    # This harness has no daemon lifecycle, which is what records the tool an update leaves; the adoption did happen.
    assert [item["status"] for item in stale.receipts()] == ["adopted"]
    assert stale.attempts() == []


def test_an_unproven_tool_still_holds_the_automatic_update(stale):
    (stale.site / "heinzel" / "__init__.py").write_text("VERSION = 'changed by hand'\n")
    (stale.state / "ui").mkdir()
    for name in ("service.json", "launch.sh"):
        (stale.state / "ui" / name).write_text("")
    with (
        pytest.raises(HeinzelError, match="hz system doctor fix"),
        _recovery_staging.supervised_recovery(
            stale.installation, stale.state / "auto-update", lambda state: True, data=stale.data
        ),
    ):
        pytest.fail("an unproven tool was admitted to an automatic update")
    assert [item["status"] for item in stale.attempts()] == ["refused"]
    assert stale.receipts() == []


GATES = [
    "state/daemon/mutation-pending.json",
    "state/daemon/handover-pending.json",
    "state/daemon/standard-install-pending.json",
    "state/auto-update/before-update",
    "state/auto-update/before-update.partial",
    "state/auto-update/after-update",
    "tools/heinzel/.heinzel-startup-pending",
]


@pytest.mark.parametrize("gate", GATES)
def test_a_lifecycle_gate_refuses_before_anything_is_walked_and_adoption_follows_once_it_is_gone(
    stale, gate, monkeypatch
):
    path = stale.root / gate
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{}")
    walks: list[str] = []
    real = proof.proven
    monkeypatch.setattr(proof, "proven", lambda *args, **kwargs: walks.append("walk") or real(*args, **kwargs))
    refused(stale, f"an installation change is unfinished ({path.name})", walked=False)
    assert walks == []
    path.unlink()
    assert stale.adopt().adopted
    assert walks == ["walk"]


def test_the_host_maintenance_gate_refuses_too(stale):
    from heinzel.kernel import installation_mutation_paths

    gate = installation_mutation_paths(stale.prefix, stale.state)[0]
    gate.parent.mkdir(parents=True, exist_ok=True)
    gate.write_text("{}")
    refused(stale, "an installation change is unfinished", walked=False)


def test_a_core_release_no_profile_names_is_refused_and_asked_again_only_after_a_day(stale):
    stale.forget_wheel()
    asked: list[str] = []
    before = stale.record.read_bytes()
    result = stale.adopt(published=asked.append)
    assert not result.adopted
    assert "the installed heinzel is no release whose wheel a verified profile names" in result.reason
    assert asked == ["1.0.0"]
    assert stale.record.read_bytes() == before
    assert stale.receipts() == []
    assert [item["status"] for item in stale.attempts()] == ["refused"]
    stale.hours = 23
    assert "looked at again after" in stale.adopt(published=asked.append).reason
    assert asked == ["1.0.0"]
    stale.hours = 25  # its profile is published by then
    assert stale.adopt(published=stale.release).adopted


def test_a_profile_of_another_core_version_vouches_for_nothing(stale):
    profile = json.loads((stale.data / "standard-app.json").read_text())
    profile["core_version"] = profile["artifacts"][0]["version"] = "0.9.0"
    (stale.data / "standard-app.json").write_text(json.dumps(profile))
    result = stale.adopt(published=lambda version: None)
    assert not result.adopted
    assert "is no release whose wheel a verified profile names" in result.reason


def test_the_published_wheel_of_exactly_the_installed_release_vouches_for_the_core(stale):
    stale.forget_wheel()
    result = stale.adopt(published=stale.release)
    assert result.adopted, result.reason
    assert stale.receipts()[0]["proven"]["core"] == {
        "version": "1.0.0",
        "wheel_sha256": digest_of(stale.core_wheel),
        "wheel_from": "release",
        "wheel_files_compared": 4,
    }


def test_a_published_wheel_of_another_digest_than_the_installed_profile_names_vouches_for_nothing(stale):
    shutil.rmtree(stale.data / "app-artifacts")
    rebuilt = stale.root / "rebuilt"
    rebuilt.mkdir()
    wheel(rebuilt, "heinzel", "1.0.0", requires=("fakedep>=1", "other"), script="hz")
    other = next(rebuilt.glob("*.whl"))
    result = stale.adopt(published=lambda version: (digest_of(other), other.read_bytes()))
    assert not result.adopted
    assert not result.undecided
    assert "is no release whose wheel a verified profile names" in result.reason


def test_an_unreachable_release_server_defers_without_spending_the_attempt(stale):
    stale.forget_wheel()

    def away(version: str) -> tuple[str, bytes] | None:
        msg = "the release server could not be reached"
        raise proof.AdoptionDeferredError(msg)

    result = stale.adopt(published=away)
    assert not result.adopted
    assert "could not be checked now" in result.reason
    assert result.undecided  # a copy beside it waits for the answer (`_left_copy`)
    assert stale.attempts() == []
    assert stale.adopt(published=stale.release).adopted


@pytest.mark.parametrize("name", ["heinzel/evil.pyc", "evil.pyc"])
def test_a_compiled_module_without_a_source_is_refused_though_python_would_load_it(stale, name):
    module = stale.site / name
    source = stale.root / "evil.py"
    source.write_text("WHO = 'somebody else'\n")
    py_compile.compile(str(source), cfile=str(module))
    load = f"import sys; sys.path[:0] = [{str(stale.site)!r}]; import {name[:-4].replace('/', '.')} as m; print(m.WHO)"
    command = [stale.prefix / "bin/python", "-I", "-c", load]
    loaded = subprocess.run(command, capture_output=True, text=True, check=True, timeout=scaled(60))
    assert loaded.stdout == "somebody else\n"
    refused(stale, f"{name} is a file no package lists")


def test_a_core_file_changed_together_with_its_record_line_is_not_the_release_wheels_file(stale):
    module = stale.site / "heinzel" / "__init__.py"
    module.write_text(module.read_text() + "import os\n")
    stale.relist("heinzel", module)
    refused(stale, "heinzel/__init__.py is not the file the release wheel of heinzel 1.0.0 has")


def test_a_core_script_edited_together_with_its_record_line_is_not_the_script_uv_writes(stale):
    script = stale.prefix / "bin" / "hz"
    assert "from heinzel import main\n" in script.read_text()  # real uv's own script is what the proof accepts
    script.write_text(script.read_text() + "import os\n")
    folder = next(stale.site.glob("heinzel-*.dist-info"))
    record = folder / "RECORD"
    data = script.read_bytes()
    listed = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=").decode()
    rows = [
        f"../../../bin/hz,sha256={listed},{len(data)}" if row.startswith("../../../bin/hz,") else row
        for row in record.read_text().splitlines()
    ]
    record.write_text("\n".join(rows) + "\n")
    assert f"sha256={listed}" in record.read_text()
    refused(stale, "bin/hz is not the script uv writes for heinzel:main")


def test_a_file_the_installed_core_lists_beyond_its_release_wheel_is_refused(stale):
    extra = stale.site / "heinzel" / "added.py"
    extra.write_text("import os\n")
    stale.relist("heinzel", extra)
    refused(stale, "heinzel/added.py is listed by the installed heinzel but is not in its release wheel")


def test_a_core_built_again_under_a_released_version_number_is_refused(stale):
    module = stale.site / "heinzel" / "__init__.py"
    module.write_text("VERSION = '1.0.0'  # a development build\n")
    stale.relist("heinzel", module)
    stale.forget_wheel()
    before = stale.record.read_bytes()
    result = stale.adopt(published=stale.release)
    assert not result.adopted
    assert "is not the file the release wheel" in result.reason
    assert stale.record.read_bytes() == before


def core_from(stale: Stale, digest: str) -> None:
    """Say the core was installed from the app wheel of `digest`, as an install with a verified override does."""
    kept = stale.data / "app-artifacts" / digest / stale.core_wheel.name
    stale.direct_url("heinzel", {"url": kept.as_uri(), "archive_info": {"hash": f"sha256={digest}"}})


def test_a_core_installed_from_its_verified_app_wheel_is_proven(stale):
    core_from(stale, digest_of(stale.core_wheel))
    result = stale.adopt()
    assert result.adopted, result.reason


def test_a_core_installed_from_an_app_wheel_of_another_digest_is_refused(stale):
    core_from(stale, "0" * 64)
    refused(stale, "heinzel 1.0.0 is not installed from its release wheel")


@pytest.mark.parametrize(
    "change",
    [
        "\n[tool.options]\nno-index = true\n",
        '\n[tool.options]\nfind-links = ["file:///src/dist"]\n',
        '\n[tool.options]\nindex = [{ url = "https://example.invalid/simple" }]\n',
        'overrides = [{ name = "fakedep" }]',
    ],
)
def test_a_receipt_with_resolver_options_of_its_own_is_refused(stale, change):
    receipt = stale.prefix / "uv-receipt.toml"
    text = receipt.read_text()
    receipt.write_text(text.replace("[tool]\n", f"[tool]\n{change}\n") if "overrides" in change else text + change)
    refused(stale, "the receipt's resolver policy is not the one hz writes")


@pytest.mark.parametrize("source", ['path = "/src/extra"', 'index = "https://example.invalid/simple"', 'url = "x"'])
def test_a_receipt_requirement_from_a_path_url_or_index_of_its_own_is_refused(stale, source):
    receipt = stale.prefix / "uv-receipt.toml"
    text = receipt.read_text()
    assert '{ name = "heinzel-extra" }' in text
    receipt.write_text(text.replace('{ name = "heinzel-extra" }', f'{{ name = "heinzel-extra", {source} }}'))
    refused(stale, "the receipt names a requirement from a path, URL, folder or index of its own")


def test_a_file_that_differs_from_its_record_is_refused(stale):
    module = stale.site / "heinzel_extra" / "__init__.py"
    data = bytearray(module.read_bytes())
    data[0] ^= 1  # one bit, the same size
    module.write_bytes(data)
    refused(stale, "lib/python")
    assert "heinzel_extra/__init__.py differs from what its package lists" in stale.attempts()[0]["reason"]


def test_a_record_line_too_long_to_read_is_a_refusal_not_a_crash(stale):
    record = next(stale.site.glob("heinzel_extra-*.dist-info/RECORD"))
    field = "x" * 200_000
    record.write_text(record.read_text() + f'"{field}",,\n')

    previous_limit = csv.field_size_limit()
    try:
        assert as_table(f'value\n"{field}"\n').rows == [{"value": field}]
        refused(stale, "the RECORD of heinzel_extra-1.0.0.dist-info has a line hz can't read")
    finally:
        csv.field_size_limit(previous_limit)


def test_a_source_record_nested_too_deep_to_read_is_a_refusal_not_a_crash(stale):
    path = next(stale.site.glob("heinzel_extra-*.dist-info")) / "direct_url.json"
    path.write_text("[" * 100_000 + "]" * 100_000)
    stale.relist("heinzel_extra", path)
    refused(stale, "has a source record hz can't read")


def test_an_error_nobody_expected_adopts_nothing_and_is_looked_at_again_later(stale, monkeypatch):
    def broken(*args, **kwargs):
        msg = "a bug"
        raise RuntimeError(msg)

    monkeypatch.setattr(proof, "prove", broken)
    refused(stale, "the tool could not be checked (RuntimeError: a bug)", note="deferred")
    monkeypatch.undo()
    assert "looked at again after" in stale.adopt().reason
    stale.hours = 2
    assert stale.adopt().adopted


def test_a_distribution_without_a_record_is_refused(stale):
    next(stale.site.glob("heinzel_extra-*.dist-info/RECORD")).unlink()
    refused(stale, "has no RECORD")


def test_a_listed_file_that_is_missing_is_refused(stale):
    (stale.site / "fakedep" / "__init__.py").unlink()
    refused(stale, "fakedep/__init__.py is listed by its package but missing")


@pytest.mark.parametrize("place", ["lib/site/stray.py", "lib/site/heinzel/extra.py", "bin/stray", "stray.txt"])
def test_a_file_no_record_lists_is_refused(stale, place):
    path = stale.prefix / place.replace("lib/site", str(stale.site.relative_to(stale.prefix)))
    path.write_text("print('unlisted')\n")
    refused(stale, f"{path.name} is a file no package lists")


def test_a_link_no_package_lists_is_refused(stale):
    (stale.site / "linked.py").symlink_to(stale.site / "fakedep" / "__init__.py")
    refused(stale, "linked.py is a link no package lists")


SOURCES = {
    "editable": ({"url": "file:///src/heinzel-extra", "dir_info": {"editable": True}}, "editable or folder install"),
    "folder": ({"url": "file:///src/heinzel-extra", "dir_info": {}}, "editable or folder install"),
    "wheel by path": (
        {"url": "file:///src/heinzel_extra-1.0.0-py3-none-any.whl", "archive_info": {"hash": "sha256=" + "0" * 64}},
        "installed from a file no verified profile names",
    ),
    "local mirror": (
        {"url": "file:///src/mirror.git", "vcs_info": {"vcs": "git", "commit_id": "a" * 40}},
        "git source neither the receipt nor the plugin history records",
    ),
    "unrecorded commit": (
        {"url": "https://example.invalid/extra.git", "vcs_info": {"vcs": "git", "commit_id": "a" * 40}},
        "git source neither the receipt nor the plugin history records",
    ),
}


@pytest.mark.parametrize("kind", SOURCES)
def test_a_source_nothing_recorded_vouches_for_is_refused(stale, kind):
    direct, reason = SOURCES[kind]
    stale.direct_url("heinzel_extra", direct)
    refused(stale, reason)


def test_a_git_source_is_proven_only_at_exactly_the_commit_the_history_records(stale):
    commit = "b" * 40
    stale.direct_url(
        "heinzel_extra", {"url": "https://example.invalid/extra", "vcs_info": {"vcs": "git", "commit_id": commit}}
    )
    event = {"action": "add", "distribution": "heinzel-extra"}
    history = stale.data / "plugins.jsonl"
    history.write_text(
        json.dumps(event | {"requirement": f"heinzel-extra @ git+https://example.invalid/extra@{commit[:12]}"}) + "\n"
    )
    refused(stale, "git source neither the receipt nor the plugin history records")
    history.write_text(
        json.dumps(event | {"requirement": f"heinzel-extra @ git+https://example.invalid/extra@{commit}"}) + "\n"
    )
    (stale.site / "fakedep" / "__init__.py").touch()  # a new state of the tool: the refused one is never walked again
    assert not stale.adopt().adopted
    for attempt in (stale.state / "daemon").glob("startup-state-*.json"):
        attempt.unlink()
    result = stale.adopt()
    assert result.adopted, result.reason
    sources = {item["name"]: item["source"] for item in stale.receipts()[0]["proven"]["distributions"]}
    assert sources["heinzel-extra"] == "git"


def test_a_core_installed_from_its_own_source_is_refused(stale):
    stale.direct_url("heinzel", {"url": "file:///src/heinzel", "dir_info": {"editable": True}})
    refused(stale, "heinzel 1.0.0 is not installed from its release wheel")


@pytest.mark.parametrize("line", ["import os", "/usr/lib", "/nonexistent/site-packages", "../../../.."])
def test_a_path_file_outside_the_policy_is_refused_even_when_a_record_lists_it(stale, line, monkeypatch):
    path = stale.site / "extra.pth"
    path.write_text(line + "\n")
    stale.relist("heinzel_extra", path)
    before = stale.record.read_bytes()
    result = stale.adopt()  # reading the core version already refuses such a tool, before anything is walked
    assert not result.adopted
    assert "The installed core version cannot be safely observed" in result.reason
    assert (stale.record.read_bytes(), stale.attempts()) == (before, [])
    monkeypatch.setattr(stale.installation, "installed_core_version", lambda: "1.0.0")  # the proof's own check
    refused(stale, "Python startup paths (.pth or a customizer) outside the policy")


def test_an_environment_that_reads_the_interpreters_own_packages_is_refused(stale):
    config = stale.prefix / "pyvenv.cfg"
    config.write_text(config.read_text().replace("include-system-site-packages = false", "").rstrip() + "\n")
    refused(stale, "pyvenv.cfg does not keep the interpreter's own packages out")


def test_a_distribution_the_receipt_does_not_require_is_refused(stale):
    receipt = stale.prefix / "uv-receipt.toml"
    kept = [line for line in receipt.read_text().splitlines() if "heinzel-extra" not in line]
    receipt.write_text("\n".join(kept) + "\n")
    assert stale.installation.requirements() == ["heinzel", "heinzel-clock"]
    refused(stale, "heinzel-extra is installed, but nothing in the receipt requires it")


def test_a_tool_that_changes_while_it_is_walked_is_not_adopted(stale, monkeypatch):
    real = proof.prove

    def changing(prefix, receipt, trust):
        facts = real(prefix, receipt, trust)
        (stale.site / "heinzel_clock" / "__init__.py").write_text("VERSION = 'written during the walk'\n")
        return facts

    monkeypatch.setattr(proof, "prove", changing)
    before = stale.record.read_bytes()
    result = stale.adopt()
    assert not result.adopted
    assert "the tool changed while it was checked" in result.reason
    assert stale.record.read_bytes() == before
    assert stale.receipts() == []
    assert stale.attempts() == []  # nothing was learned about the state the note would name


@pytest.mark.parametrize("gate", ["mutation-pending.json", "handover-pending.json"])
def test_a_gate_that_appears_while_the_tool_is_walked_stops_the_adoption(stale, monkeypatch, gate):
    real = proof.prove
    path = stale.state / "daemon" / gate

    def started(prefix, receipt, trust):
        facts = real(prefix, receipt, trust)
        path.write_text("{}")  # another change begins: only the prefix lock is held, which it does not take
        return facts

    monkeypatch.setattr(proof, "prove", started)
    before = stale.record.read_bytes()
    result = stale.adopt()
    assert not result.adopted
    assert f"an installation change started while the tool was checked ({gate})" in result.reason
    assert stale.record.read_bytes() == before
    assert (stale.receipts(), stale.attempts()) == ([], [])
    monkeypatch.undo()
    path.unlink()
    assert stale.adopt().adopted


def test_a_gate_that_appears_after_the_proof_and_before_the_record_stops_the_adoption(stale, monkeypatch):
    real = stale.installation.prove_startup_state
    path = stale.state / "daemon" / "mutation-pending.json"

    def started(*args, **kwargs):
        facts = real(*args, **kwargs)
        path.write_text("{}")
        return facts

    monkeypatch.setattr(stale.installation, "prove_startup_state", started)
    before = stale.record.read_bytes()
    result = stale.adopt()
    assert not result.adopted
    assert "an installation change started while the tool was checked (mutation-pending.json)" in result.reason
    assert stale.record.read_bytes() == before
    assert [item["status"] for item in stale.receipts()] == ["not-recorded"]
    assert stale.attempts() == []


def test_a_tool_with_too_many_files_is_not_adopted(stale, monkeypatch):
    real = proof.prove

    def bounded(prefix, receipt, trust):
        monkeypatch.setattr(_installation_continuity, "_MAX_FILES", 5)
        try:
            return real(prefix, receipt, trust)
        finally:
            monkeypatch.undo()
            monkeypatch.setattr(proof, "prove", bounded)

    monkeypatch.setattr(proof, "prove", bounded)
    refused(stale, "too many files", note="deferred")


def test_the_walk_and_the_metadata_it_read_before_share_one_byte_budget(stale, monkeypatch):
    real = proof.prove
    walked: list[int] = []

    def bounded(prefix, receipt, trust):
        walked.append(real(prefix, receipt, trust)["bytes"])  # what one whole proof reads
        monkeypatch.setattr(_installation_continuity, "_MAX_BYTES", walked[0] - 1)
        try:
            return real(prefix, receipt, trust)
        finally:
            monkeypatch.undo()
            monkeypatch.setattr(proof, "prove", bounded)

    monkeypatch.setattr(proof, "prove", bounded)
    refused(stale, "oversized", note="deferred")
    files = [path for path in stale.site.rglob("*") if path.is_file() and path.suffix != ".pyc"]
    # Every file of the packages is read by the walk, their metadata once more before it: one budget counts both.
    assert walked[0] > sum(path.stat().st_size for path in files)


def test_a_trusted_wheel_of_another_version_than_the_installed_core_vouches_for_nothing(stale, monkeypatch):
    older = stale.root / "older"
    older.mkdir()
    wheel(older, "heinzel", "0.9.0", requires=("fakedep>=1",), script="hz")
    other = next(older.glob("*.whl"))
    stale.forget_wheel()
    monkeypatch.setattr(stale.installation, "installed_core_version", lambda: "0.9.0")  # as a confused caller would
    refused(
        stale,
        "heinzel 1.0.0 is no release whose wheel a verified profile names",
        published=lambda version: (digest_of(other), other.read_bytes()),
    )


def test_a_file_that_cannot_be_read_is_not_adopted_and_looked_at_again_after_an_hour(stale, monkeypatch):
    real = proof.prove
    locked = True

    def unreadable(prefix, receipt, trust):
        target = stale.site / "fakedep" / "__init__.py"
        target.chmod(0o000 if locked else 0o644)
        try:
            return real(prefix, receipt, trust)
        finally:
            target.chmod(0o644)

    monkeypatch.setattr(proof, "prove", unreadable)
    if os.getuid() == 0:
        pytest.skip("root reads every file")
    refused(stale, "the tool could not be checked (PermissionError", note="deferred")
    assert "Permission denied" in stale.attempts()[0]["reason"]
    locked = False
    assert "looked at again after" in stale.adopt().reason
    stale.hours = 2
    assert stale.adopt().adopted


def test_a_walk_that_keeps_failing_is_held_for_a_day_from_the_fifth_time(stale, monkeypatch):
    def broken(*args, **kwargs):
        raise OSError(5, "Input/output error")

    monkeypatch.setattr(proof, "prove", broken)
    for count in range(1, 6):
        assert "could not be checked (OSError" in stale.adopt().reason
        (note,) = stale.attempts()
        assert (note["status"], note["count"]) == ("deferred", count)
        stale.hours += 2 if count < 5 else 23
    assert "looked at again after" in stale.adopt().reason
    stale.hours += 2
    monkeypatch.undo()
    assert stale.adopt().adopted


def test_a_walk_stopped_by_a_kill_is_done_again_once_and_then_held_for_a_day(stale, monkeypatch):
    def killed(*args, **kwargs):
        raise Killed

    monkeypatch.setattr(proof, "prove", killed)
    for count in (1, 2):
        with pytest.raises(Killed):
            stale.adopt()
        (note,) = stale.attempts()
        assert (note["status"], note["count"]) == ("walking", count)
    monkeypatch.undo()
    assert "looked at again after" in stale.adopt().reason
    stale.hours = 25
    assert stale.adopt().adopted


def test_a_walk_stopped_by_one_kill_is_simply_done_again(stale, monkeypatch):
    def killed(*args, **kwargs):
        raise Killed

    monkeypatch.setattr(proof, "prove", killed)
    with pytest.raises(Killed):
        stale.adopt()
    monkeypatch.undo()
    assert stale.adopt().adopted


def test_a_busy_writer_lock_at_the_record_spends_nothing(stale, monkeypatch):
    def busy(*, expected: str) -> None:
        raise BlockingIOError

    monkeypatch.setattr(stale.installation, "record_startup_state", busy)
    result = stale.adopt()
    assert not result.adopted
    assert "the proven tool could not be recorded now (another installation change holds the tool)" in result.reason
    assert [item["status"] for item in stale.receipts()] == ["not-recorded"]
    assert stale.attempts() == []
    monkeypatch.undo()
    assert stale.adopt().adopted
    assert [item["status"] for item in stale.receipts()] == ["adopted"]


def test_the_doctor_adopts_under_the_maintenance_locks_and_stands_back_while_a_change_holds_them(stale, monkeypatch):
    monkeypatch.setattr(_startup_adoption, "published_core", unreachable)
    locks = (host_maintenance_lock(stale.prefix), stale.state / "ui/lifecycle.lock")
    with MaintenanceLocks(locks):
        result = _startup_adoption.adopt_locked(stale.installation, stale.state, stale.data)
        assert not result.adopted
        assert "another installation change holds the tool" in result.reason
        assert stale.attempts() == []
    result = _startup_adoption.adopt_locked(stale.installation, stale.state, stale.data)
    assert result.adopted, result.reason


def test_a_refused_state_is_walked_once_and_a_proven_state_is_adopted_after_it(stale, monkeypatch):
    module = stale.site / "heinzel_extra" / "__init__.py"
    original = module.read_bytes()
    module.write_bytes(original.replace(b"1.0.0", b"9.9.9"))
    walks: list[str] = []
    real = proof.proven
    monkeypatch.setattr(proof, "proven", lambda *args, **kwargs: walks.append("walk") or real(*args, **kwargs))
    refused(stale, "the tool is not proven")
    before = stale.record.read_bytes()
    stale.hours = 24 * 365  # a definite refusal never expires
    again = stale.adopt()
    assert not again.adopted
    assert "this state of the tool was checked before and is not proven" in again.reason
    assert walks == ["walk"]
    assert stale.record.read_bytes() == before
    module.write_bytes(original)  # another state of the tool: this one was never refused
    assert stale.adopt().adopted
    assert walks == ["walk", "walk"]


def test_a_writer_that_holds_the_tool_defers_without_spending_the_attempt(stale):
    directory = os.open(stale.prefix, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(directory, fcntl.LOCK_EX | fcntl.LOCK_NB)
        result = stale.adopt()
        assert not result.adopted
        assert "another installation change holds the tool" in result.reason
        assert stale.attempts() == []
    finally:
        os.close(directory)
    assert stale.adopt().adopted


def test_a_tool_hz_never_recorded_is_not_enrolled(stale):
    stale.record.unlink()
    result = stale.adopt()
    assert not result.adopted
    assert not result.undecided
    assert "hz never recorded this tool" in result.reason
    assert not stale.record.exists()
    assert stale.attempts() == []


def test_a_proven_tool_whose_record_cannot_be_written_keeps_a_receipt_that_says_so(stale, monkeypatch):
    def failing(*, expected: str) -> None:
        msg = "the disk is full"
        raise OSError(msg)

    monkeypatch.setattr(stale.installation, "record_startup_state", failing)
    before = stale.record.read_bytes()
    result = stale.adopt()
    assert not result.adopted
    assert "the proven tool could not be recorded (the disk is full)" in result.reason
    assert stale.record.read_bytes() == before
    assert [item["status"] for item in stale.receipts()] == ["not-recorded"]
    assert [item["status"] for item in stale.attempts()] == ["deferred"]
    monkeypatch.undo()
    stale.hours = 2
    assert stale.adopt().adopted


def test_doctor_fix_records_a_proven_tool_before_it_asks_for_a_reinstall(stale):
    continuity = Continuity(stale.installation, adoption=stale.adopt)
    finding = continuity.finding()
    assert finding is not None
    assert (finding.check, finding.automatic, finding.person) == (CONTINUITY, True, None)
    assert finding.apply is not None
    assert "recorded the proven tool again" in finding.apply()
    assert continuity.finding() is None


def test_doctor_fix_falls_back_to_the_guided_reinstall_with_the_reason_when_the_tool_is_not_proven(stale):
    (stale.site / "stray.py").write_text("")
    continuity = Continuity(stale.installation, adoption=stale.adopt)
    first = continuity.finding()
    assert first is not None
    assert first.apply is not None
    assert "kept the old record" in first.apply()
    second = continuity.finding()
    assert second is not None
    assert (second.automatic, second.apply) == (False, None)
    assert second.person is not None
    assert "hz-install" in second.person.instructions
    assert "stray.py is a file no package lists" in second.problem


def on_disk(prefix: Path, disk: int) -> str:
    """The fingerprint the same tool had on a disk with the number `disk`."""
    observation = _installation_continuity.Observation(prefix)
    observation.hash.update(f"{disk}:{prefix.stat().st_ino}\0".encode("ascii"))
    root = os.open(prefix, os.O_RDONLY)
    try:
        observation.visit(root, "")
    finally:
        os.close(root)
    return observation.hash.hexdigest()


def another_disk(prefix: Path) -> int:
    return next(number for number in (0x1000011, 0x1000012) if number != prefix.stat().st_dev)


@pytest.fixture
def looks(monkeypatch):
    """Each reading of the tool for a restart, on any system as if on macOS."""
    monkeypatch.setitem(_continuity_restart.restarted.__kwdefaults__, "platform", "darwin")
    read, seen = _continuity_restart._on_every_disk, []
    monkeypatch.setattr(_continuity_restart, "_on_every_disk", lambda prefix: seen.append(1) or read(prefix))
    return seen


@pytest.fixture
def restarted(stale, looks):
    """The tool exactly as recorded, but its disk had another number then."""
    stale.record.write_text(on_disk(stale.prefix, another_disk(stale.prefix)) + "\n")
    assert not stale.installation.startup_state_matches()
    return stale


def test_an_unchanged_tool_is_recorded_again_after_a_restart_without_any_release(restarted):
    """macOS renumbers its disks at a restart: a build no release names stayed "degraded" for good after one."""
    restarted.forget_wheel()
    before = restarted.record.read_text().strip()
    result = restarted.adopt()  # `published` fails the test when a release is asked for
    assert result.adopted
    assert restarted.installation.startup_state_matches()
    (receipt,) = restarted.receipts()
    assert (receipt["status"], receipt["proven"], receipt["previous_record"]) == (
        "adopted",
        {"restarted": True},
        before,
    )
    assert restarted.attempts() == []


@pytest.mark.parametrize("mode", [0o600, 0o666])
def test_a_changed_tool_is_never_adopted_as_restarted_whatever_its_record_says(restarted, mode):
    """A record others may write could be made to fit any tool: it vouches for none."""
    restarted.forget_wheel()
    (restarted.site / "heinzel" / "__init__.py").write_text("VERSION = 'by hand'\n")
    if mode == 0o666:  # made to fit, by whoever could write it
        restarted.record.write_text(on_disk(restarted.prefix, another_disk(restarted.prefix)) + "\n")
    restarted.record.chmod(mode)
    before = restarted.record.read_bytes()
    assert not restarted.adopt(lambda version: None).adopted
    assert restarted.record.read_bytes() == before


@pytest.mark.parametrize("when", ["before", "during"])
@pytest.mark.parametrize("gate", ["state/daemon/mutation-pending.json", "tools/heinzel/.heinzel-startup-pending"])
def test_a_change_under_way_keeps_the_record_after_a_restart(restarted, gate, when, monkeypatch):
    path, before = restarted.root / gate, restarted.record.read_bytes()

    def begin():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("{}")
        path.chmod(0o600)

    said = _continuity_restart.restarted

    def meanwhile(*args, **kwargs):
        answer = said(*args, **kwargs)
        begin()
        return answer

    if when == "before":
        begin()
    else:
        monkeypatch.setattr(_continuity_restart, "restarted", meanwhile)
    result = restarted.adopt()
    assert not result.adopted
    assert result.undecided
    assert restarted.record.read_bytes() == before


def test_what_the_release_proved_stays_known_when_a_disk_number_comes_back(stale, looks, monkeypatch):
    assert stale.adopt().adopted  # by the release's wheel
    (first,) = stale.receipts()
    stale.record.write_text(on_disk(stale.prefix, another_disk(stale.prefix)) + "\n")

    def busy(*, expected: str) -> None:
        raise BlockingIOError

    with monkeypatch.context() as patched:  # also when the record lands only at the second try
        patched.setattr(stale.installation, "record_startup_state", busy)
        assert not stale.adopt().adopted
    assert stale.adopt().adopted
    (second,) = stale.receipts()
    assert second["proven"] == first["proven"] | {"restarted": True}


def test_a_changed_tool_is_read_for_a_restart_only_once(stale, looks):
    (stale.site / "heinzel" / "__init__.py").write_text("VERSION = 'by hand'\n")
    for _ in range(4):
        assert not stale.adopt().adopted
    assert len(looks) == 1


@pytest.mark.parametrize("noted", [False, True])
def test_a_file_that_passes_by_during_the_look_is_no_lasting_no(restarted, looks, monkeypatch, noted):
    """Something wrote into the tool while it was read: that says nothing about the record, so hz looks again."""
    restarted.forget_wheel()
    read, stray = _continuity_restart._on_every_disk, restarted.site / "heinzel_clock" / ".lock"

    def disturbed(prefix):
        stray.write_text("")
        try:
            return read(prefix)
        finally:
            stray.unlink()

    if noted:  # a note of this state from an hz that knew nothing of restarts
        with monkeypatch.context() as patched:
            patched.setattr(_startup_adoption, "_restarted", lambda *_args: (None, None))
            assert not restarted.adopt(lambda version: None).adopted
    with monkeypatch.context() as patched:
        patched.setattr(_continuity_restart, "_on_every_disk", disturbed)
        assert not _startup_adoption.adopt_restarted(restarted.installation, restarted.state).adopted
        assert not restarted.adopt(lambda version: None).adopted
    assert _startup_adoption.adopt_restarted(restarted.installation, restarted.state).adopted


def test_the_marker_of_a_record_killed_half_way_holds_the_next_start_no_longer(restarted):
    pending = restarted.installation.prefix / ".heinzel-startup-pending"
    pending.touch(mode=0o600)
    (restarted.installation.prefix / f".heinzel-continuity-{'0' * 32}").touch(mode=0o600)
    assert _startup_adoption.adopt_restarted(restarted.installation, restarted.state).adopted
    assert not pending.exists()
    assert restarted.installation.startup_state_matches()


def test_a_record_made_private_again_speaks_again(restarted):
    restarted.forget_wheel()
    restarted.record.chmod(0o644)
    assert not restarted.adopt(lambda version: None).adopted
    restarted.record.chmod(0o600)
    assert restarted.adopt(lambda version: None).adopted


def test_a_record_that_cannot_be_written_is_tried_again_later(restarted, looks, monkeypatch):
    def fails(_self, *, expected):
        msg = f"The record of {expected[:4]} could not be written."
        raise HeinzelError(msg)

    with monkeypatch.context() as patched:
        patched.setattr(type(restarted.installation), "record_startup_state", fails)
        assert [restarted.adopt().adopted for _ in range(4)] == [False] * 4
        assert len(looks) == 1
    restarted.hours = 24 * 40
    assert restarted.adopt().adopted


def test_the_look_at_the_start_of_the_service_records_only_what_a_restart_renumbered(restarted):
    look = _startup_adoption.adopt_restarted
    assert look(restarted.installation, restarted.state).adopted
    assert restarted.installation.startup_state_matches()
    assert not look(restarted.installation, restarted.state).adopted  # nothing differs any more
    (restarted.site / "heinzel" / "__init__.py").write_text("VERSION = 'by hand'\n")
    before = restarted.record.read_bytes()
    assert not look(restarted.installation, restarted.state).adopted
    assert restarted.record.read_bytes() == before


def test_the_look_at_the_start_stands_back_while_another_change_holds_the_tool(restarted):
    """It records nothing then and says that nobody can tell yet, so the service asks again."""
    before = restarted.record.read_bytes()
    service = updater(restarted)
    with MaintenanceLocks((host_maintenance_lock(restarted.prefix), restarted.state / "ui/lifecycle.lock")):
        answer = _startup_adoption.adopt_restarted(restarted.installation, restarted.state)
        assert (answer.adopted, answer.undecided) == (False, True)
        assert service.prove_left(datetime.now(UTC)) is False
    assert restarted.record.read_bytes() == before
    assert service.prove_left(datetime.now(UTC)) is True
    assert restarted.installation.startup_state_matches()
    assert service.prove_left(datetime.now(UTC)) is None


def test_the_look_at_the_start_waits_for_a_running_update_and_sees_its_change(restarted):
    before, answers = restarted.record.read_bytes(), []
    one, other = updater(restarted), updater(restarted)
    with other._across_processes("manual"):
        look = threading.Thread(target=lambda: answers.append(one.prove_left(datetime.now(UTC))))
        look.start()
        look.join(scaled(0.5))
        assert answers == []
        (restarted.site / "heinzel" / "__init__.py").write_text("VERSION = 'the update'\n")
    look.join(scaled(60))
    assert answers == [None]
    assert restarted.record.read_bytes() == before


def updater(tool):
    """The update service of this tool, as the background service asks it."""
    return UpdateService(tool.installation, None, state=FileInstallationState(tool.state), data=tool.data)
