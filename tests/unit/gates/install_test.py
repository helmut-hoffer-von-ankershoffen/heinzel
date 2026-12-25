"""The gates of an installation and an update: what is downloaded, installed, replaced and started (src/heinzel)."""

import base64
import contextlib
import hashlib
import io
import json
import os
import shutil
import stat
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest
from packaging.version import Version

from heinzel.heads import (
    _desktop_installation,
    _desktop_kept,
    _desktop_release,
    _desktop_seal,
    _desktop_update,
    _install_channel,
    _kept_versions,
    _tool_install,
)
from heinzel.heads.cli import _app, _app_closing
from heinzel.kernel import HeinzelError, Installation, ReleaseFacts, WheelRelease, _source_loading
from heinzel.modules.system import _channel_file, _channel_list, _github, _listed_releases, _release_index, _service
from heinzel.modules.system.client import _state_directory
from heinzel.modules.system.daemon import _abandoned_mutation, _manager_commands, _mutation_scope, _resident
from heinzel.modules.system.daemon import _service as _daemon_service
from heinzel.modules.system.lifecycle import _profile, _web_support
from heinzel.modules.system.plugin import _change_guards, _needs
from heinzel.modules.system.plugin import _service as _plugin_service
from heinzel.modules.system.updater import (
    _announced,
    _busy,
    _plugin_releases,
    _recovery_staging,
    _schedule,
    _schedule_policy,
    _schedule_release,
    _schedule_retry,
    _trial,
    _update_core,
    _update_report,
    _update_rules,
    _update_skip,
)
from heinzel.modules.system.updater._download import DownloadFailedError
from heinzel.modules.system.updater._update_rules import Installed
from heinzel.services.core import _desktop_update_failure
from heinzel.services.core._identity import CurrentUser
from heinzel.services.install import (
    _installation_continuity,
    _installed_metadata,
    _offline_remover,
    _passed,
    _replaced_files,
    _start_check,
    _startup_adoption,
    _tool_links,
    _uv_locate,
)
from heinzel.services.install._channels import ChannelFileError
from heinzel.services.install._install_source import PLUGIN_CHANGE
from heinzel.services.install._receipt_pins import CorePin
from heinzel.services.install._release import PluginRelease
from heinzel.services.install._startup_adoption import AdoptionRefusedError
from heinzel.services.install._trusted_profile import CoreRelease
from tests._fail_closed import GONE, Case, Gate, assert_fails_closed, give, http_error, ids, inner
from tests.unit.modules import channel_file_test

pytestmark = pytest.mark.unit

A, B = "a" * 64, "b" * 64
COMMIT = "c" * 40
NOW = datetime(2026, 12, 22, 12, tzinfo=UTC)


class Asked:
    """A release source that answers each question from the evidence, or fails like the network."""

    def __init__(self, evidence):
        self.evidence = evidence

    def __getattr__(self, name):
        return lambda *_a, **_k: give(self.evidence[name])


def written(path: Path, value) -> Path:
    """`value` in a file: bytes and text as they are, else as JSON; nothing at all for GONE."""
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    if value is not GONE:
        data = value if isinstance(value, bytes) else value.encode() if isinstance(value, str) else None
        path.write_bytes(data if data is not None else json.dumps(value, default=str).encode())
        path.chmod(0o600)
    return path


# ------------------------------------------------------------------------------------------------ the Mac app

CORE = _desktop_release._CoreManifest.model_validate(
    {
        "schema": 1,
        "project": "heinzel",
        "version": "1.2.3",
        "commit": COMMIT,
        "files": {},
        "producer": {
            "run_id": 123,
            "attempt": 1,
            "source_ref": "refs/heads/main",
            "workflow": ".github/workflows/release-tag.yml",
        },
    }
)
RUN = "actions/runs/123/attempts/1"
COMPARE = f"compare/{COMMIT}...main?per_page=1"


def ask_api(evidence, world, call):
    world.patch.setattr(_desktop_release, "_api", lambda resource, *_: give(evidence[resource]))
    return call()


def official():
    run = {
        "id": 123,
        "run_attempt": 1,
        "head_sha": COMMIT,
        "path": ".github/workflows/release-tag.yml",
        "head_branch": "main",
        "repository": {"full_name": _desktop_release.REPOSITORY},
        "event": "push",
        "status": "completed",
        "conclusion": "success",
    }
    return Case(
        {
            "branches/main": {"protected": True},
            RUN: run,
            "commits/v1.2.3": {"sha": COMMIT},
            COMPARE: {"status": "ahead"},
        }
    )


def flagged_release():
    return Case(
        release={"prerelease": True, "assets": [{"name": _desktop_release.ACCEPTANCE_NAME}]},
        marker={"project": "heinzel", "version": "1.2.3", "accepted": True},
    )


def ask_accepted(evidence, world):
    def answer(*_args):
        given = give(evidence["marker"])
        return given if isinstance(given, bytes) else json.dumps(given, default=str).encode()

    world.patch.setattr(_desktop_release, "_retrying", answer)
    return _desktop_release._accepted("v1.2.3", evidence["release"], _desktop_release.SILENT)


def assets():
    asset = {"name": "app.tar.gz", "id": 7, "digest": f"sha256:{A}"}
    return Case(
        {"releases/tags/v1.2.3": {"tag_name": "v1.2.3", "draft": False, "prerelease": False, "assets": [asset]}}
    )


def attested():
    invocation = f"https://github.com/{_desktop_release.REPOSITORY}/{RUN}"
    statement = {"predicate": {"runDetails": {"metadata": {"invocationId": invocation}}}}
    result = {"signature": {"certificate": {"runInvocationURI": invocation}}, "statement": statement}
    return Case(code=0, proofs=[{"verificationResult": result}])


def ask_attested(evidence, world):
    def gh(*_args):
        proofs = give(evidence["proofs"])
        text = proofs.encode() if isinstance(proofs, str) else json.dumps(proofs, default=str).encode()
        return subprocess.CompletedProcess(["gh"], evidence["code"], text, b"")

    world.patch.setattr(_desktop_release, "_run_gh", gh)
    _desktop_release._verify("gh", world.tmp / "app.tar.gz", world.tmp / "proof", CORE)
    return "passed"


def ask_seal(evidence, world):
    answers = iter((evidence["signed"], evidence["notarized"]))

    def run(*_args):
        return subprocess.CompletedProcess(["codesign"], give(next(answers)), "", "no")

    world.patch.setattr(_desktop_seal, "_run", run)
    world.patch.setattr(_desktop_kept, "forget", lambda: None)
    _desktop_seal.require_download(world.tmp)
    return "passed"


def ask_genuine(evidence, world):
    world.patch.setattr(_desktop_installation, "read_bundle", lambda _: evidence["app"])
    world.patch.setattr(
        _desktop_installation, "inspect_bundle", lambda _: SimpleNamespace(problem=give(evidence["seal"]))
    )
    return _desktop_installation.not_genuine(world.tmp)


def native_app():
    found = SimpleNamespace(
        symlink=False,
        variant="native",
        bundle_id=_desktop_installation.NATIVE_ID,
        executable=_desktop_installation.EXECUTABLES["native"],
    )
    return Case(app=found, seal=None)


def ask_kept(evidence, world):
    world.patch.setattr(_desktop_kept, "_folder", lambda: world.tmp)
    written(world.tmp / _desktop_kept.RECORD, evidence["record"])
    written(world.tmp / "app.tar.gz", evidence["archive"])
    return _desktop_kept.ready("1.2.3", "native")


def ask_replaceable(evidence, world):
    app = world.tmp / "Heinzel.app"
    app.mkdir()
    world.tmp.chmod(evidence["mode"])
    real = Path.lstat

    def lstat(path):
        return give(evidence["app"]) or real(path) if path == app else real(path)

    world.patch.setattr(Path, "lstat", lstat)
    try:
        return _desktop_update_failure.may_replace_app(app)
    finally:
        world.tmp.chmod(0o700)


def ask_replacement(evidence, world):
    ok = ask_replaceable(evidence, world)
    world.patch.setattr(_app_closing, "may_replace_app", lambda _: ok)
    _app_closing.Closing._may_replace(world.tmp / "Heinzel.app")
    return "passed"


def ask_executable(evidence, world):
    path = world.tmp / "hz"
    if evidence["there"]:
        path.write_text("#!/bin/sh\n")
        path.chmod(evidence["mode"])
    _desktop_update._verify_executable(path)
    return "passed"


def ask_published(evidence, world):
    """The whole way to a release's app: GitHub's answers, the manifests, the attestation, the archive."""
    world.patch.setattr(_desktop_release.shutil, "which", lambda _: "/gh")
    folder = world.tmp / "new"
    folder.mkdir()

    def download(path, _size, _asset, *_args):
        path.write_bytes(evidence["files"][path.name])

    def gh(*_args):
        return subprocess.CompletedProcess(["gh"], 0, json.dumps(give(evidence["proofs"]), default=str).encode(), b"")

    world.patch.setattr(_desktop_release, "_download", download)
    world.patch.setattr(_desktop_release, "_run_gh", gh)
    world.patch.setattr(_desktop_release, "_api", lambda resource, *_: give(evidence["answers"][resource]))
    return _desktop_release._fetch_published("1.2.3", folder, _desktop_release.SILENT)


def published():
    name, archive = "heinzel-desktop-swift-1.2.3-darwin-arm64.tar.gz", b"app"
    core = {
        "schema": 1,
        "project": "heinzel",
        "version": "1.2.3",
        "commit": COMMIT,
        "files": {},
        "producer": CORE.producer.model_dump(),
    }
    manifest = {
        "schema": 1,
        "version": "1.2.3",
        "commit": COMMIT,
        "platform": "darwin",
        "arch": "arm64",
        "archive": {"name": name, "sha256": hashlib.sha256(archive).hexdigest(), "size": len(archive)},
    }
    files = {
        _desktop_release.MANIFEST_NAME: json.dumps(manifest).encode(),
        _desktop_release.CORE_MANIFEST_NAME: json.dumps(core).encode(),
        _desktop_release.PROOF_NAME: b"proof",
        name: archive,
    }
    listed = [
        {"name": one, "id": number, "digest": f"sha256:{hashlib.sha256(data).hexdigest()}"}
        for number, (one, data) in enumerate(files.items(), 1)
    ]
    release = {"tag_name": "v1.2.3", "draft": False, "prerelease": False, "assets": listed}
    answers = Case({**official(), "releases/tags/v1.2.3": release})
    return Case(answers=answers, files=Case(files), proofs=attested()["proofs"])


WRAPPED = "`_fetch_published` is the only caller and makes a refusal of it (its own case is the first one here)"
APP = [
    Gate(
        function=_desktop_release._fetch_published,
        ask=ask_published,
        good=published,
        parts=[
            ("proofs",),
            ("proofs", 0),
            ("proofs", 0, "verificationResult", "signature"),
            ("answers", RUN, "repository"),
            ("answers", "releases/tags/v1.2.3", "assets"),
            ("files", _desktop_release.MANIFEST_NAME),
        ],
        sources=[
            ("answers", RUN),
            ("answers", "branches/main"),
            ("answers", "commits/v1.2.3"),
            ("answers", COMPARE),
            ("answers", "releases/tags/v1.2.3"),
        ],
        also={
            "another archive": (("files", "heinzel-desktop-swift-1.2.3-darwin-arm64.tar.gz"), b"xxx"),
            "a cut manifest": (("files", _desktop_release.MANIFEST_NAME), b'{"schema": 1'),
        },
        runs=[("answers", RUN)],
        refusal=HeinzelError,
    ),
    Gate(
        function=_desktop_release._check_producer,
        crash=WRAPPED,
        ask=lambda e, w: ask_api(e, w, lambda: _desktop_release._check_producer(CORE, "v1.2.3")) or "passed",
        good=official,
        parts=[
            ("branches/main", "protected"),
            ("commits/v1.2.3", "sha"),
            (COMPARE, "status"),
            *((RUN, key) for key in ("run_attempt", "path", "head_branch", "repository", "event")),
        ],
        sources=[("branches/main",), (RUN,), ("commits/v1.2.3",), (COMPARE,)],
        runs=[(RUN,)],
        refusal=HeinzelError,
    ),
    Gate(
        function=_desktop_release._accepted,
        crash=WRAPPED,
        ask=ask_accepted,
        good=flagged_release,
        parts=[
            ("release", "assets"),
            ("release", "prerelease"),
            *(("marker", key) for key in ("project", "version", "accepted")),
        ],
        sources=[("marker",)],
        also={"a marker too large": (("marker",), b" " * (_desktop_release.MAX_MARKER + 1))},
        refusal=HeinzelError,
    ),
    Gate(
        function=_desktop_release._release_assets,
        crash=WRAPPED,
        ask=lambda e, w: ask_api(e, w, lambda: _desktop_release._release_assets("v1.2.3", {"app.tar.gz"})),
        good=assets,
        parts=[
            *(("releases/tags/v1.2.3", key) for key in ("tag_name", "draft", "prerelease", "assets")),
            *(("releases/tags/v1.2.3", "assets", 0, key) for key in ("id", "digest", "name")),
        ],
        sources=[("releases/tags/v1.2.3",)],
        refusal=HeinzelError,
    ),
    Gate(
        function=_desktop_release._verify,
        crash=WRAPPED,
        ask=ask_attested,
        good=attested,
        parts=[
            ("proofs", 0),
            ("proofs", 0, "verificationResult"),
            ("proofs", 0, "verificationResult", "signature"),
            ("proofs", 0, "verificationResult", "statement"),
        ],
        sources=[("proofs",)],
        also={"gh refuses": (("code",), 1), "gh hangs": (("proofs",), subprocess.TimeoutExpired("gh", 30))},
        refusal=HeinzelError,
    ),
    Gate(
        function=_desktop_seal.require_release,
        ask=ask_seal,
        good=lambda: Case(signed=0, notarized=0),
        also={
            "not signed by us": (("signed",), 3),
            "not notarized": (("notarized",), 3),
            "no codesign": (("signed",), FileNotFoundError("codesign")),
            "codesign hangs": (("notarized",), subprocess.TimeoutExpired("codesign", 30)),
        },
        refusal=_desktop_seal.ForeignAppError,
    ),
    Gate(
        function=_desktop_seal.require_download,
        ask=ask_seal,
        good=lambda: Case(signed=0, notarized=0),
        also={"not signed by us": (("signed",), 3), "no codesign": (("signed",), FileNotFoundError("codesign"))},
        refusal=_desktop_seal.ForeignAppError,
    ),
    Gate(
        function=_desktop_installation.not_genuine,
        ask=ask_genuine,
        good=native_app,
        parts=[("app", "variant"), ("app", "executable")],
        also={
            "a link": (("app", "symlink"), True),
            "a broken seal": (("seal",), "changed"),
            "no codesign": (("seal",), FileNotFoundError("codesign")),
            "codesign hangs": (("seal",), subprocess.TimeoutExpired("codesign", 30)),
        },
        refused=lambda why: why is not None,
    ),
    Gate(
        function=_desktop_kept.ready,
        ask=ask_kept,
        good=lambda: Case(
            record={"version": "1.2.3", "flavor": "native", "name": "app.tar.gz", "sha256": A, "accepted": True},
            archive=b"app",
        ),
        parts=[("record",), *(("record", key) for key in ("version", "flavor", "name", "accepted"))],
        also={"no record": (("record",), GONE), "no archive": (("archive",), GONE)},
    ),
    Gate(
        function=_desktop_update_failure.may_replace_app,
        ask=ask_replaceable,
        good=lambda: Case(app=None, mode=0o700),
        also={
            "the app can't be read": (("app",), PermissionError(13, "denied")),
            "a disk error": (("app",), OSError(5, "input/output error")),
            "a folder anyone may write": (("mode",), 0o777),
            "a folder nobody may write": (("mode",), 0o500),
        },
    ),
    Gate(
        function=_app_closing.Closing._may_replace,
        ask=ask_replacement,
        good=lambda: Case(app=None, mode=0o700),
        also={"a folder nobody may write": (("mode",), 0o500)},
        refusal=_desktop_installation.DesktopInstallationError,
    ),
    Gate(
        function=_desktop_update._verify_executable,
        ask=ask_executable,
        good=lambda: Case(there=True, mode=0o700),
        also={"no file": (("there",), False), "not executable": (("mode",), 0o600)},
        refusal=HeinzelError,
    ),
]


# ------------------------------------------------------------------------------------------------ channels, releases


def envelope():
    return json.loads(channel_file_test.signed(channel_file_test.content()))


def ask_signed(evidence, _world):
    data = evidence if isinstance(evidence, (bytes, str)) else json.dumps(evidence, default=str)
    return _channel_file.verified(data if isinstance(data, bytes) else data.encode(), channel_file_test.KEYS)


def marker():
    return {"schema": 1, "project": "heinzel", "version": "0.9.100", "accepted": True, "wheel_sha256": A}


def ask_marker(method):
    def ask(evidence, world):
        def read(*_args):
            given = give(evidence["marker"])
            return given if isinstance(given, bytes) else json.dumps(given, default=str).encode()

        world.patch.setattr(_github, "read_asset", read)
        source = _service.GitHubReleases(_service.DEFAULT_REPOSITORY, "dev", world.tmp)
        return getattr(source, method)("0.9.100", 1.0)

    return ask


def not_found():
    return http_error(404, "Not Found")


def candidates():
    return Case(dev_release=WheelRelease("0.9.100", "https://x/w.whl", A), accepted_wheel=A)


def ask_core(evidence, _world):
    schedule = SimpleNamespace(_from_tag=lambda: evidence["from_tag"])
    return _schedule.Schedule._core_verdict(schedule, Asked(evidence), "0.9.100")


def ask_moved(evidence, world):
    kernel = SimpleNamespace(resolve=lambda _: Asked(evidence))
    news = {"core": "0.9.100", "commit": evidence["announced"]}
    return _schedule_release.core_tag_moved(kernel, news, "0.9.99", lambda: True)


def ask_wheel_changed(evidence, _world):
    kernel = SimpleNamespace(resolve=lambda _: Asked(evidence))
    news = {"core": "0.9.100", "digest": evidence["announced"]}
    return _schedule_release.core_wheel_changed(kernel, news, "0.9.99", early=evidence["early"])


def core_facts():
    return Case(from_tag=True, accepted=True, release_facts=ReleaseFacts("0.9.100", NOW, commit=COMMIT))


def listed_release(**changes):
    wheel = f"{_service.RELEASE_WHEELS}0.9.100/heinzel-0.9.100-py3-none-any.whl"
    asset = {"name": wheel.rsplit("/", 1)[1], "digest": f"sha256:{A}", "browser_download_url": wheel}
    release = {
        "tag_name": "v0.9.100",
        "draft": False,
        "prerelease": False,
        "published_at": "2026-12-22T10:00:00Z",
        "assets": [asset],
    }
    return {**release, **changes}


def ask_confirmation(evidence, world):
    """`(False, None)` says that GitHub couldn't be asked, so only Latest may still confirm it."""
    world.patch.setattr(_github, "get_json", lambda *_: give(evidence["release"]))
    lookup = _release_index.Lookup("o/r", _service.RELEASE_WHEELS, world.tmp)
    return lookup.confirm(_release_index.IndexRelease(Version("0.9.100"), A, None), 1.0)[0]


def ask_facts(evidence, world):
    def answer(url, *_args):
        return give(evidence["release"] if "/releases/" in url else {"object": {"type": "commit", "sha": COMMIT}})

    world.patch.setattr(_github, "get_json", answer)
    return _service.GitHubReleases(_service.DEFAULT_REPOSITORY).release_facts("0.9.100", 1.0).prerelease


def ask_latest(evidence, world):
    world.patch.setattr(_github, "latest_release_url", lambda *_: give(OSError("no redirect")))
    world.patch.setattr(_github, "get_json", lambda *_: give(evidence["release"]))
    return _service.GitHubReleases(_service.DEFAULT_REPOSITORY)._latest_listed(1.0)[0]


def ask_plugin_release(method):
    def ask(evidence, _world):
        source = SimpleNamespace(_get=lambda: lambda _path: give(evidence["release"]))
        return getattr(_plugin_releases.PyPIPluginReleases, method)(source, "repos/o/r", "heinzel-x", "0.9.100")

    return ask


def ask_tests(evidence, _world):
    """Why release 0.9.100rc2 is not offered, by its marker and its publication; None when it is."""
    wheel = WheelRelease("0.9.100rc2", "https://x/w.whl", evidence["digest"])
    candidate = _passed.Candidate(wheel, evidence["passed"], since=evidence["since"])
    tests = evidence["marker"]
    return _passed.verdict(candidate, tests and _passed.Marker(**tests), NOW)


def ask_newest(evidence, _world):
    """The release Dev offers when 0.9.100rc2 is its newest and rc1 passed; rc1 is never the answer to a lost one."""
    rc1 = _passed.Marker(accepted=True, sha256=A)
    source = SimpleNamespace(
        published=lambda *_: iter(give(evidence["published"])),
        marker=lambda version, _: give(evidence["marker"]) if version == "0.9.100rc2" else rc1,
    )
    return _passed.newest_passed(source, "dev", 1.0, now=NOW).release.version


FLAGS = [("release", "prerelease"), ("release", "draft")]
MARKER_ODD = {
    "the marker is not there": (("marker",), not_found()),
    "a marker too large": (("marker",), b" " * (_service.MAX_POINTER + 1)),
    "a cut marker": (("marker",), b'{"accepted": tr'),
}
CHANNELS = [
    Gate(
        function=_channel_file.verified,
        ask=ask_signed,
        good=envelope,
        parts=[
            (),
            ("payload",),
            ("signatures",),
            ("signatures", 0),
            ("signatures", 0, "key"),
            ("signatures", 0, "signature"),
        ],
        also={
            "another payload": (("payload",), base64.b64encode(b"{}").decode()),
            "signed by another key": (
                (),
                json.loads(channel_file_test.signed(channel_file_test.content(), key=channel_file_test.OTHER_KEY)),
            ),
        },
        refusal=ChannelFileError,
    ),
    Gate(
        function=_service.GitHubReleases.accepted,
        ask=ask_marker("accepted"),
        good=lambda: Case(marker=marker()),
        parts=[("marker", key) for key in ("project", "version", "accepted")],
        sources=[("marker",)],
        also=MARKER_ODD,
        refusal=(OSError, ValueError),
    ),
    Gate(
        function=_service.GitHubReleases.accepted_wheel,
        ask=ask_marker("accepted_wheel"),
        good=lambda: Case(marker=marker()),
        parts=[("marker", key) for key in marker()],
        sources=[("marker",)],
        also=MARKER_ODD,
        refusal=(OSError, ValueError),
        refused=lambda wheel: not wheel,
    ),
    Gate(
        function=_release_index.Lookup.confirm,
        ask=ask_confirmation,
        good=lambda: Case(release=listed_release()),
        parts=[*FLAGS, ("release", "tag_name")],
        sources=[("release",)],
        also={
            "held for acceptance": (("release", "prerelease"), True),
            "another wheel": (("release", "assets", 0, "digest"), f"sha256:{B}"),
        },
        refusal=ValueError,
    ),
    Gate(
        function=_service.GitHubReleases.release_facts,
        ask=ask_facts,
        good=lambda: Case(release=listed_release()),
        parts=FLAGS,
        sources=[("release",)],
        refusal=(OSError, ValueError),
        refused=bool,
        crash="its docstring names KeyError and TypeError, and `check` treats all four alike: nothing is installed",
    ),
    Gate(
        function=_service.GitHubReleases._latest_listed,
        ask=ask_latest,
        good=lambda: Case(release=listed_release(html_url="https://github.com/o/r/releases/tag/v0.9.100")),
        parts=[("release", "prerelease"), ("release", "tag_name")],
        sources=[("release",)],
        refusal=(OSError, ValueError),
        crash="its docstring names KeyError and TypeError; the release cache records any of them as a failure",
    ),
    Gate(
        function=_plugin_releases.PyPIPluginReleases._published,
        ask=ask_plugin_release("_published"),
        good=lambda: Case(release=listed_release()),
        parts=[*FLAGS, ("release", "published_at")],
        sources=[("release",)],
    ),
    Gate(
        function=_plugin_releases.PyPIPluginReleases._release_digests,
        ask=ask_plugin_release("_release_digests"),
        good=lambda: Case(release=listed_release()),
        parts=[*FLAGS, ("release", "assets"), ("release", "assets", 0, "digest")],
        sources=[("release",)],
        refused=lambda digests: not digests,
    ),
    Gate(
        function=_channel_list._is_stable,
        ask=lambda release, _: _channel_list._is_stable(release),
        good=listed_release,
        parts=[(), ("draft",), ("prerelease",), ("tag_name",)],
    ),
    Gate(
        function=_listed_releases.published_version,
        ask=lambda release, _: _listed_releases.published_version(release, prereleases=False),
        good=listed_release,
        parts=[(), ("draft",), ("prerelease",), ("tag_name",)],
        also={"held for acceptance": (("prerelease",), True)},
    ),
    Gate(
        function=_listed_releases.offered_release,
        ask=lambda release, _: _listed_releases.offered_release([release], "dev"),
        good=listed_release,
        parts=[(), ("draft",), ("prerelease",), ("tag_name",), ("assets",), ("assets", 0, "digest")],
        also={"held for acceptance": (("prerelease",), True)},
        refusal=ValueError,
    ),
    Gate(
        function=_listed_releases.settled,
        ask=lambda e, _: (
            _listed_releases.settled(
                _passed.Candidate(WheelRelease("0.9.100", "https://x/w.whl", A), passed=e["final"]), lambda: e["latest"]
            ).passed
        ),
        good=lambda: Case(final=True, latest=Version("0.9.100")),
        also={
            "it is a candidate": (("final",), False),
            "an older one is Latest": (("latest",), Version("0.9.99")),
            "nobody can say which one is Latest": (("latest",), None),
        },
        refused=lambda passed: passed is False,
    ),
    Gate(
        function=_passed.verdict,
        ask=ask_tests,
        good=lambda: Case(
            marker={"accepted": True, "sha256": A}, digest=A, passed=False, since=NOW - timedelta(minutes=5)
        ),
        also={
            "it failed": (("marker", "accepted"), False),
            "its marker names no wheel": (("marker", "sha256"), ""),
            "another wheel passed": (("marker", "sha256"), B),
            "it has no digest": (("digest",), ""),
            "no marker yet": (("marker",), None),
        },
        refused=lambda left_out: left_out is not None,
    ),
    Gate(
        function=_passed.newest_passed,
        ask=ask_newest,
        good=lambda: Case(
            published=[
                _passed.Candidate(WheelRelease(f"0.9.100rc{n}", "https://x/w.whl", A), since=NOW) for n in (2, 1)
            ],
            marker=_passed.Marker(accepted=True, sha256=A),
        ),
        sources=[("published",), ("marker",)],
        also={
            "it failed": (("marker",), _passed.Marker(accepted=False)),
            "no marker yet": (("marker",), None),
            "another wheel passed": (("marker",), _passed.Marker(accepted=True, sha256=B)),
        },
        refusal=(OSError, ValueError),
        refused=lambda version: version != "0.9.100rc2",
        crash="typed: `published` yields candidates and `marker` answers with a `Marker` or None",
    ),
    Gate(
        function=_install_channel.accepted_candidates,
        ask=lambda e, _: list(_install_channel.accepted_candidates(Asked(e), "dev")),
        good=candidates,
        parts=[("accepted_wheel",)],
        sources=[("dev_release",), ("accepted_wheel",)],
        also={"another wheel": (("accepted_wheel",), B)},
        refusal=HeinzelError,
        refused=lambda offered: not offered,
        crash="only a type no source answers with; the caller of `accepted_candidates` shows it and stops",
    ),
    Gate(
        function=_install_channel.refuse_older,
        ask=lambda e, _: (
            _install_channel.refuse_older(Version(e["selected"]), Version(e["kept"]), lambda: Asked({})) or "passed"
        ),
        good=lambda: Case(selected="0.9.100", kept="0.9.100"),
        also={"newer data": (("kept",), "0.9.101")},
        refusal=HeinzelError,
    ),
    Gate(
        function=_schedule.Schedule._core_verdict,
        ask=ask_core,
        good=core_facts,
        parts=[("accepted",)],
        sources=[("release_facts",)],
        also={
            "a pre-release": (("release_facts",), ReleaseFacts("0.9.100", NOW, commit=COMMIT, prerelease=True)),
            "no network": (("accepted",), OSError("no network")),
            "a tag that names no commit": (("release_facts",), ReleaseFacts("0.9.100", NOW)),
        },
        refused=lambda verdict: verdict[0] != "accepted",
        crash="`check` and the install both ask; a crash there ends the check, and nothing is installed",
        fine={
            f"accepted: {odd}": "typed: `accepted` answers with a bool (its own case above)"
            for odd in ("another type", "not a number", "minus one", "a truncated answer")
        }
        | {
            "release_facts: a tag that names no commit": "`_announced_selection` refuses it: no commit to hold it to",
        },
    ),
    Gate(
        function=_schedule_release.core_tag_moved,
        ask=ask_moved,
        good=lambda: Case(announced=COMMIT, release_facts=ReleaseFacts("0.9.100", NOW, commit=COMMIT)),
        sources=[("release_facts",)],
        also={
            "the tag moved": (("release_facts",), ReleaseFacts("0.9.100", NOW, commit="d" * 40)),
            "it names no commit now": (("release_facts",), ReleaseFacts("0.9.100", NOW)),
        },
        refusal=DownloadFailedError,
        refused=lambda why: why is not None,
    ),
    Gate(
        function=_schedule_release.core_wheel_changed,
        ask=ask_wheel_changed,
        good=lambda: Case(announced=A, early=True, release_wheel=WheelRelease("0.9.100", "https://x/w.whl", A)),
        sources=[("release_wheel",)],
        also={
            "another wheel": (("release_wheel",), WheelRelease("0.9.100", "https://x/w.whl", B)),
            "the channel was left": (("early",), False),
        },
        crash="typed: `release_wheel` answers a WheelRelease or raises",
        refusal=DownloadFailedError,
        refused=lambda why: why is not None,
    ),
    Gate(
        function=_schedule_policy.old_enough,
        ask=lambda e, _: _schedule_policy.AgeGate(24, NOW)(PluginRelease("1.0", e["uploaded"])),
        good=lambda: Case(uploaded=NOW - timedelta(days=2)),
        also={
            "an unknown time": (("uploaded",), None),
            "an hour ago": (("uploaded",), NOW - timedelta(hours=1)),
            "in the future": (("uploaded",), NOW + timedelta(days=2)),
        },
    ),
]


# ------------------------------------------------------------------------------------------ whether a new hz starts


def ask_trial(evidence, world):
    """How a trial start goes whose server answers so; a minute passes at every look, so none waits long."""
    clock = SimpleNamespace(now=0.0)
    clock.monotonic, clock.sleep = lambda: clock.now, lambda _seconds: setattr(clock, "now", clock.now + 60)

    def answer(*_args, **_named):
        given = give(evidence["answer"])
        return io.BytesIO((given if isinstance(given, str) else json.dumps(given, default=str)).encode())

    world.patch.setattr(_trial.urllib.request, "urlopen", answer)
    world.patch.setattr(_trial, "cpu_seconds", lambda _pid: None)
    child = SimpleNamespace(pid=1, stdout=None, poll=lambda: evidence["ended"])
    watch = _trial._Watch(child, "0.9.100", clock, 600.0, 120.0)
    watch._link = "http://127.0.0.1:1/#token=x"
    return watch.verdict()[0]


def ask_start(evidence, world):
    """Whether a server may restart into files that were replaced."""

    world.patch.setattr(_start_check.subprocess, "run", lambda *_args, **_named: give(evidence["process"]))
    world.patch.setattr(_replaced_files, "_started_with", _replaced_files.Files(None, ("heinzel-0.0.1.dist-info",)))
    return _start_check.require() or "starts"


STARTS = [
    Gate(
        function=_trial._Watch.verdict,
        ask=ask_trial,
        good=lambda: Case(ended=None, answer={"instance": "i", "version": "0.9.100"}),
        parts=[("answer",), ("answer", "version")],
        sources=[("answer",)],
        also={"another version": (("answer", "version"), "0.9.99")},
        refused=lambda outcome: outcome != "started",
    ),
    Gate(
        function=_start_check.require,
        ask=ask_start,
        good=lambda: Case(process=SimpleNamespace(returncode=0, stdout="0.9.100\n", stderr="")),
        sources=[("process",)],
        also={
            "it ends with an error": (("process", "returncode"), 1),
            "a signal ends it": (("process", "returncode"), -9),
            "it says nothing, for a file is missing": (("process", "stdout"), ""),
        },
        refusal=_replaced_files.RestartingError,
        crash="typed: `subprocess.run` answers a finished process or raises",
    ),
]


# ------------------------------------------------------------------------------------------------ an installation


def distribution(world, name="heinzel-x", version="1.0", *, requires=(), direct=None, record="x.py,sha256=1,1\n"):  # noqa: PLR0913 - the files of one package
    folder = world.tmp / f"lib/python3.15/site-packages/{name.replace('-', '_')}-{version}.dist-info"
    lines = [
        "Metadata-Version: 2.1",
        f"Name: {name}",
        f"Version: {version}",
        *(f"Requires-Dist: {r}" for r in requires),
    ]
    written(folder / "METADATA", "\n".join(lines) + "\n")
    if record is not GONE:
        written(folder / "RECORD", record)
    if direct is not None:
        written(folder / "direct_url.json", direct)
    return folder


def ask_artifacts(evidence, world):
    distribution(world, "heinzel", evidence["version"], direct=evidence["direct"])
    target = SimpleNamespace(prefix=world.tmp)
    _tool_install.verify_artifacts(target, evidence["expected"])
    return "passed"


def approved_wheel():
    direct = {"url": "file:///w/heinzel.whl", "archive_info": {"hashes": {"sha256": A}}}
    return Case(version="1.0", direct=direct, expected={"heinzel": ("1.0", A)})


def ask_wheels(evidence, world):
    wheel = written(world.tmp / "heinzel.whl", evidence["bytes"])
    if evidence["bytes"] is not GONE:
        wheel.chmod(evidence["mode"])
    if evidence["link"]:
        wheel.rename(world.tmp / "other")
        wheel.symlink_to(world.tmp / "other")
    expected = {"heinzel": ("1.0", hashlib.sha256(b"wheel").hexdigest())}
    _tool_install._verify_wheels(expected, {"heinzel": wheel} if evidence["given"] else {})
    return "passed"


def ask_local_wheel(evidence, world):
    wheel = written(world.tmp / "heinzel.whl", evidence["bytes"])
    if evidence["bytes"] is not GONE:
        wheel.chmod(evidence["mode"])
    _installed_metadata._verify_local_wheel_hash(wheel, hashlib.sha256(b"wheel").hexdigest())
    return "passed"


def ask_kept_versions(evidence, world):
    was = distribution(world, "heinzel-x", "1.0")
    before = _kept_versions._records(world.tmp, {"heinzel-x": "1.0"}) if evidence["known"] else {}
    shutil.rmtree(was)
    if evidence["there"]:
        distribution(world, "heinzel-x", evidence["version"])
    _kept_versions.Kept({"heinzel-x": "heinzel-x==1.0"}, {"heinzel-x": "1.0"}, before).verify(world.tmp)
    return "passed"


def ask_untouched(evidence, world):
    distribution(world, "heinzel-x", "1.0", record=evidence["record"])
    was = ("1.0", "x.py,sha256=1,1\n", "")
    _update_rules.require_untouched(world.tmp, {"heinzel-x": was})
    return "passed"


def ask_allows(evidence, world):
    distribution(world, "heinzel-x", "1.0", requires=evidence["requires"])
    return _announced.allows_core(world.tmp, "heinzel-x", "0.9.100")


def ask_running(evidence, _world):
    core = SimpleNamespace(
        _installation=SimpleNamespace(
            installed_core_version=lambda: give(evidence["installed"]),
            startup_fingerprint=lambda: give(evidence["fingerprint"]),
        )
    )
    core._require_running_version = lambda current: _update_core.UpdateCore._require_running_version(core, current)
    _update_core.UpdateCore._require_generation(core, "0.9.99", "g1")
    return "passed"


PIN = CorePin("index", "heinzel")
PLUGIN = CorePin("index", "heinzel-x", name="heinzel-x")


def ask_selection(evidence, _world):
    installation = SimpleNamespace(
        core_pin=lambda: give(evidence["core"]), plugin_pins=lambda: give(evidence["plugins"])
    )
    _update_core.UpdateCore._verify_selection(
        SimpleNamespace(_installation=installation), PIN, evidence["wanted"], None
    )
    return "passed"


def ask_kept_copies(evidence, world):
    wheel = written(world.tmp / "heinzel_x-1.0-py3-none-any.whl", evidence["copy"])
    pin = CorePin("local", f"heinzel-x @ {wheel.as_uri()}", ref=str(wheel), name="heinzel-x")
    held = {"held": pin}
    world.patch.setattr(_change_guards, "missing_kept_copies", _missing(evidence))
    installation = SimpleNamespace(plugin_pins=lambda: list(held.values()))
    _change_guards.require_kept_copies(installation, ["uv", "tool", "install", "--with", str(wheel)])
    return "passed"


def _missing(evidence):
    return lambda pins: "a kept copy is gone" if pins and evidence["copy"] is GONE else None


def ask_readable(evidence, world):
    pin = CorePin("branch", "heinzel-x @ git+https://github.com/o/x", git="https://github.com/o/x", name="heinzel-x")
    world.patch.setattr(_update_skip, "missing_kept_copies", lambda _: evidence["gone"])
    _update_skip.UpdateSkip.require_readable(SimpleNamespace(_probe=lambda _: give(evidence["probe"])), [pin])
    return "passed"


def ask_known(evidence, _world):
    pin = CorePin("branch", "heinzel-x @ git+https://github.com/o/x", git="https://github.com/o/x", name="heinzel-x")
    skip = SimpleNamespace(
        _installation=SimpleNamespace(plugin_pins=lambda: [pin]),
        plugin_name=lambda one: one.name,
        held_names=lambda _: frozenset(),
    )
    return _update_skip.UpdateSkip.require_known(skip, [evidence["name"]])


def ask_gate(evidence, world):
    prefix, state = world.tmp / "tool", world.tmp / "state"
    prefix.mkdir()
    state.mkdir(mode=0o700)
    paths = (state / "pending",)
    for module in (_recovery_staging,):
        world.patch.setattr(module, "installation_mutation_paths", lambda *_: paths)
    if evidence["there"] == "a file":
        paths[0].write_text("{}")
    elif evidence["there"] == "a link to nothing":
        paths[0].symlink_to(state / "nowhere")
    elif evidence["there"] == "unreadable":
        state.chmod(0)
    try:
        _recovery_staging._require_clear(SimpleNamespace(prefix=prefix), state)
    finally:
        state.chmod(0o700)
    return "passed"


def ask_present(evidence, world):
    from heinzel.services.install import _mutation_gates

    path = world.tmp / "state" / "pending"
    path.parent.mkdir(mode=0o700)
    world.patch.setattr(_mutation_gates, "installation_mutation_paths", lambda *_: (path,))
    if evidence["there"] == "a file":
        path.write_text("{}")
    elif evidence["there"] == "a link to nothing":
        path.symlink_to(path.parent / "nowhere")
    elif evidence["there"] == "unreadable":
        path.parent.chmod(0)
    try:
        return _busy.gate_present(world.tmp, world.tmp)
    finally:
        path.parent.chmod(0o700)


def ask_gone(evidence, world):
    world.patch.setattr(_schedule_retry, "gate_present", lambda *_: give(evidence["present"]))
    kernel = SimpleNamespace(
        resolve=lambda _: SimpleNamespace(prefix=world.tmp), settings=SimpleNamespace(state_dir=world.tmp)
    )
    return _schedule_retry.ScheduleRetry._gate_gone(SimpleNamespace(_kernel=kernel))


def ask_recoverable(evidence, world):
    written(world.tmp / "ui/service.json", "{}")
    _recovery_staging._requires_recovery(world.tmp, lambda _: give(evidence["ready"]))
    return "passed"


def ask_path(evidence, world):
    folder = world.tmp / "bin"
    folder.mkdir(mode=0o700)
    folder.chmod(evidence["mode"])
    return _uv_locate._trusted(evidence["entry"].format(folder))


def ask_environment(evidence, world):
    written(world.tmp / "pyvenv.cfg", evidence)
    _startup_adoption._require_environment(world.tmp, [1 << 20, 100])
    return "passed"


ROWS = {"heinzel/__init__.py": (A, 10)}


def core_release():
    release = CoreRelease.__new__(CoreRelease)
    for name, value in {
        "version": "1.0",
        "rows": ROWS,
        "scripts": ("hz",),
        "targets": {"hz": "heinzel.cli:main"},
    }.items():
        object.__setattr__(release, name, value)
    return release


def installed_rows():
    site = "lib/python3.15/site-packages"
    return Case(installed={f"{site}/heinzel/__init__.py": (A, 10), f"{site}/heinzel-1.0.dist-info/INSTALLER": None})


def ask_release_bytes(evidence, world):
    site = world.tmp / "lib/python3.15/site-packages"
    _startup_adoption._require_release_bytes(
        core_release(), evidence["installed"], site, world.tmp, "heinzel-1.0.dist-info"
    )
    return "passed"


SCRIPT = (
    "#!{python}\n# -*- coding: utf-8 -*-\nimport sys\nfrom heinzel.cli import main\n"
    'if __name__ == "__main__":\n'
    '    if sys.argv[0].endswith("-script.pyw"):\n        sys.argv[0] = sys.argv[0][:-11]\n'
    '    elif sys.argv[0].endswith(".exe"):\n        sys.argv[0] = sys.argv[0][:-4]\n'
    "    sys.exit(main())\n"
)


def ask_script(evidence, world):
    script = written(world.tmp / "bin/hz", evidence["text"].format(python=world.tmp / "bin/python"))
    script.chmod(0o755)
    _startup_adoption._require_script_form(core_release(), world.tmp, evidence["name"])
    return "passed"


def ask_links(evidence, world):
    if evidence["link"]:
        (world.tmp / evidence["link"]).symlink_to(world.tmp / "nowhere")
    _tool_links.refuse_unresolved_links(world.tmp, None)
    return "passed"


def ask_remover(evidence, world):
    from heinzel.services.install._tool_uninstall import owned_file

    copy = written(world.tmp / "uv", b"uv")
    copy.chmod(0o700)
    captured = owned_file(copy, limit=100)
    verified = _offline_remover.VerifiedUV(copy, hashlib.sha256(b"uv").hexdigest(), captured.identity)
    if evidence["change"] == "other bytes":
        copy.write_bytes(b"xx")
    elif evidence["change"] == "gone":
        copy.unlink()
    elif evidence["change"] == "replaced":
        copy.unlink()
        written(copy, b"uv")
    verified.verify()
    return "passed"


def ask_eligible(evidence, _world):
    settings = SimpleNamespace(**evidence["settings"], state_dir=None)
    kernel = SimpleNamespace(
        config=SimpleNamespace(reread=lambda: SimpleNamespace(settings=lambda *_: settings)),
        resolve=lambda _: SimpleNamespace(core_pin=lambda: give(evidence["pin"])),
    )
    return _app._eligible_for_refresh(kernel)


INSTALLED = [
    Gate(
        function=_tool_install.verify_artifacts,
        ask=ask_artifacts,
        good=approved_wheel,
        parts=[
            ("direct",),
            ("direct", "url"),
            ("direct", "archive_info"),
            ("direct", "archive_info", "hashes"),
            ("direct", "archive_info", "hashes", "sha256"),
        ],
        also={
            "another version": (("version",), "2.0"),
            "nothing expected": (("expected",), {}),
            "a folder, not a wheel": (("direct",), {"url": "file:///w", "dir_info": {}}),
        },
        refusal=HeinzelError,
    ),
    Gate(
        function=_tool_install._verify_wheels,
        ask=ask_wheels,
        good=lambda: Case(bytes=b"wheel", mode=0o600, link=False, given=True),
        also={
            "other bytes": (("bytes",), b"other"),
            "no file": (("bytes",), GONE),
            "a file anyone may write": (("mode",), 0o666),
            "a link": (("link",), True),
            "no wheel for an expected package": (("given",), False),
        },
        refusal=HeinzelError,
    ),
    Gate(
        function=_installed_metadata._verify_local_wheel_hash,
        ask=ask_local_wheel,
        good=lambda: Case(bytes=b"wheel", mode=0o600),
        also={
            "other bytes": (("bytes",), b"other"),
            "no file": (("bytes",), GONE),
            "a file anyone may write": (("mode",), 0o666),
        },
        refusal=ValueError,
    ),
    Gate(
        function=_kept_versions.Kept.verify,
        ask=ask_kept_versions,
        good=lambda: Case(there=True, version="1.0", known=True),
        also={
            "another version": (("version",), "2.0"),
            "it is gone": (("there",), False),
            "no record from before, and it is gone": ((), Case(there=False, version="1.0", known=False)),
        },
        refusal=HeinzelError,
    ),
    Gate(
        function=_update_rules.require_untouched,
        ask=ask_untouched,
        good=lambda: Case(record="x.py,sha256=1,1\n"),
        also={"another file": (("record",), "x.py,sha256=2,1\n"), "no list of files": (("record",), GONE)},
        refusal=HeinzelError,
    ),
    Gate(
        function=_announced.allows_core,
        ask=ask_allows,
        good=lambda: Case(requires=["heinzel>=0.9"]),
        also={
            "an older hz only": (("requires",), ["heinzel<0.9.100"]),
            "a requirement nobody can read": (("requires",), ["heinzel <<< 0.9.100"]),
        },
    ),
    Gate(
        function=_update_core.UpdateCore._require_generation,
        ask=ask_running,
        good=lambda: Case(installed="0.9.99", fingerprint="g1"),
        parts=[("fingerprint",)],
        also={
            "another version": (("installed",), "0.9.98"),
            "no version": (("installed",), ""),
            "it can't be read": (("installed",), HeinzelError("no")),
            "the tool can't be read": (("fingerprint",), HeinzelError("no")),
        },
        refusal=HeinzelError,
    ),
    Gate(
        function=_update_core.UpdateCore._require_running_version,
        ask=ask_running,
        good=lambda: Case(installed="0.9.99", fingerprint="g1"),
        also={"another version": (("installed",), "0.9.98"), "no version": (("installed",), "")},
        refusal=HeinzelError,
    ),
    Gate(
        function=_update_core.UpdateCore._verify_selection,
        ask=ask_selection,
        good=lambda: Case(core=PIN, plugins=[PLUGIN], wanted=[PLUGIN]),
        parts=[("core",)],
        also={
            "other plugins": (("plugins",), []),
            "a plugin twice": ((), Case(core=PIN, plugins=[PLUGIN] * 2, wanted=[PLUGIN] * 2)),
            "the receipt can't be read": (("core",), HeinzelError("no")),
        },
        refusal=HeinzelError,
    ),
    Gate(
        function=_update_report.UpdateReport._verify_plugin_versions,
        ask=lambda e, _: _update_report.UpdateReport._verify_plugin_versions(e["wanted"], e["actual"]) or "passed",
        good=lambda: Case(wanted={"heinzel-x": "1.0"}, actual={"heinzel-x": Installed("1.0", None)}),
        also={
            "it is missing": (("actual",), {}),
            "another version": (("actual",), {"heinzel-x": Installed("0.9", None)}),
        },
        refusal=HeinzelError,
    ),
    Gate(
        function=_update_rules.verify_core_selection,
        ask=lambda e, _: (
            _update_rules.verify_core_selection(e["got"], "0.9.99", "0.9.100", explicit_source=False) or "passed"
        ),
        good=lambda: Case(got="0.9.100"),
        also={"older than asked": (("got",), "0.9.99"), "older than installed": (("got",), "0.9.98")},
        refusal=HeinzelError,
    ),
    Gate(
        function=_change_guards.require_kept_copies,
        ask=ask_kept_copies,
        good=lambda: Case(copy=b"wheel"),
        also={"the copy is gone": (("copy",), GONE)},
        refusal=HeinzelError,
    ),
    Gate(
        function=_update_skip.UpdateSkip.require_readable,
        ask=ask_readable,
        good=lambda: Case(probe=None, gone=None),
        also={
            "the repository can't be read": (("probe",), "network error"),
            "a kept copy is gone": (("gone",), "heinzel-x"),
        },
        refusal=HeinzelError,
    ),
    Gate(
        function=_update_skip.UpdateSkip.require_known,
        ask=ask_known,
        good=lambda: Case(name="heinzel-x"),
        also={"another plugin": (("name",), "heinzel-y"), "no name": (("name",), "")},
        refusal=HeinzelError,
    ),
    Gate(
        function=_recovery_staging._require_clear,
        ask=ask_gate,
        good=lambda: Case(there="nothing"),
        also={odd: (("there",), odd) for odd in ("a file", "a link to nothing", "unreadable")},
        refusal=(_recovery_staging.InstallationBusyError, OSError),
    ),
    Gate(
        function=_busy.gate_present,
        ask=ask_present,
        good=lambda: Case(there="nothing"),
        also={odd: (("there",), odd) for odd in ("a file", "a link to nothing", "unreadable")},
        refused=bool,
    ),
    Gate(
        function=_schedule_retry.ScheduleRetry._gate_gone,
        ask=ask_gone,
        good=lambda: Case(present=False),
        also={"there is one": (("present",), True), "it can't be read": (("present",), PermissionError(13, "denied"))},
    ),
    Gate(
        function=_recovery_staging._requires_recovery,
        ask=ask_recoverable,
        good=lambda: Case(ready=True),
        parts=[],
        also={
            "it is not ready": (("ready",), False),
            "it can't be read": (("ready",), PermissionError(13, "denied")),
            "the state is broken": (("ready",), HeinzelError("no")),
        },
        refusal=HeinzelError,
    ),
    Gate(
        function=_uv_locate._trusted,
        ask=ask_path,
        good=lambda: Case(entry="{}", mode=0o700),
        also={
            "a folder anyone may write": (("mode",), 0o777),
            "a relative entry": (("entry",), "bin"),
            "no entry": (("entry",), ""),
            "a folder that is not there": (("entry",), "{}/nowhere"),
        },
    ),
    Gate(
        function=_startup_adoption._require_environment,
        ask=ask_environment,
        good=lambda: "home = /x\ninclude-system-site-packages = false\n",
        also={
            "no file": ((), GONE),
            "an empty file": ((), ""),
            "the packages of the system": ((), "include-system-site-packages = true\n"),
            "a cut file": ((), "include-system-site-pack"),
        },
        refusal=AdoptionRefusedError,
    ),
    Gate(
        function=_startup_adoption._require_release_bytes,
        ask=ask_release_bytes,
        good=installed_rows,
        also={
            "nothing is listed": (("installed",), {}),
            "a file without a hash": (("installed", "lib/python3.15/site-packages/heinzel/__init__.py"), None),
            "another hash": (("installed", "lib/python3.15/site-packages/heinzel/__init__.py"), (B, 10)),
            "a file of its own": (("installed", "lib/python3.15/site-packages/heinzel/x.py"), (A, 1)),
        },
        refusal=AdoptionRefusedError,
    ),
    Gate(
        function=_startup_adoption._require_script_form,
        ask=ask_script,
        good=lambda: Case(text=SCRIPT, name="hz"),
        also={
            "an empty script": (("text",), ""),
            "one more line": (("text",), SCRIPT + "import os\n"),
            "no entry point": (("name",), "other"),
        },
        refusal=AdoptionRefusedError,
    ),
    Gate(
        function=_installation_continuity._require_generation,
        ask=lambda value, _: _installation_continuity._require_generation(value, "g1") or "passed",
        good=lambda: "g1",
        parts=[()],
        refusal=HeinzelError,
    ),
    Gate(
        function=_tool_links.refuse_unresolved_links,
        ask=ask_links,
        good=lambda: Case(link=""),
        also={"a link to nothing": (("link",), "hz")},
        refusal=HeinzelError,
    ),
    Gate(
        function=_offline_remover.VerifiedUV.verify,
        ask=ask_remover,
        good=lambda: Case(change=None),
        also={odd: (("change",), odd) for odd in ("other bytes", "gone", "replaced")},
        refusal=(HeinzelError, OSError),
    ),
    Gate(
        function=_app._eligible_for_refresh,
        ask=ask_eligible,
        good=lambda: Case(settings={"update_check": True, "auto_update": True, "update_channel": "stable"}, pin=PIN),
        parts=[],
        also={
            "the check is off": (("settings", "update_check"), False),
            "automatic updates are off": (("settings", "auto_update"), False),
            "a development version": (("settings", "update_channel"), "main"),
            "no installation": (("pin",), None),
            "a pinned version": (("pin",), CorePin("index", "heinzel==1.0", ref="==1.0")),
        },
    ),
]


# ------------------------------------------------------------------------------------------------ plugins, services


def plugin(**changes):
    fields = {
        "spec": "x",
        "requirement": "x",
        "distribution": "heinzel-x",
        "version": "1.0",
        "summary": "",
        "source": "git",
        "url": "https://github.com/owner/heinzel-x",
        "publisher": "owner",
        "first_party": False,
        "private": None,
        "revision": None,
        "installed_version": None,
        "warnings": [],
    }
    return _needs.PluginCandidate(**{**fields, **changes})


def ask_need(evidence, _world):
    _needs.require_trusted_need(plugin(url=evidence["requirer"]), plugin(url=evidence["found"]), "x")
    return "passed"


def ask_candidate(evidence, _world):
    service = SimpleNamespace(_installation=SimpleNamespace(startup_fingerprint=lambda: give(evidence["now"])))
    mutation = SimpleNamespace(generation=evidence["generation"])
    _plugin_service.PluginService._verify_candidate_generation(service, mutation)
    return "passed"


def ask_developed(evidence, world):
    from importlib.metadata import PathDistribution

    folder = distribution(world, "heinzel-x", "1.0", direct=evidence["direct"])
    if evidence["entry"]:
        written(folder / "entry_points.txt", "[heinzel.modules]\nx = x:module\n")
    found = [] if evidence["direct"] is GONE else [PathDistribution(folder)]
    service = SimpleNamespace(_host_distributions=lambda: found)
    _plugin_service.PluginService._verify_developed(service, Path("/source"), "heinzel-x", "1.0")
    return "passed"


def ask_manager(evidence, _world):
    def run(_command):
        return subprocess.CompletedProcess(_command, give(evidence["code"]), "", "no")

    _manager_commands.require_manager_change(run, ["systemctl", "--user", "enable", "x"])
    return "passed"


def ask_web(evidence, world):
    executable = world.tmp / "hz"
    if evidence["there"]:
        executable.write_text("")
    service = SimpleNamespace(verify=lambda: give(evidence["verifies"]), executable=executable, explain=None)
    _web_support.require_verified(service, "No")
    return "passed"


HOME = Path("/home/u")
PROFILE = dict.fromkeys(_profile._FIELDS, "/x") | {
    "HOME": str(HOME),
    "HZ_STATE_DIR": "/state",
    "UV_TOOL_DIR": "/tools",
    "UV_TOOL_BIN_DIR": "/bin",
    "XDG_CONFIG_DIRS": "/etc/xdg",
}


def ask_profile(profile, _world):
    found = _profile.validated_profile(profile, HOME, Path("/state"), Path("/tools/heinzel"), Path("/bin/hz"))
    _profile.require_installation_profile(found, ())
    return "passed"


def ask_session(evidence, _world):
    service = SimpleNamespace(_platform="darwin", _desktop_session=lambda: give(evidence["name"]))
    phases = SimpleNamespace(step=lambda *_: contextlib.nullcontext())
    _daemon_service.DaemonService._require_desktop_session(service, phases)
    return "passed"


def ask_scope(evidence, _world):
    prints = iter(evidence["prints"])
    authority = SimpleNamespace(
        fingerprint=(lambda: give(next(prints))) if evidence["prints"] else None,
        checkpoint=lambda: give(evidence["checkpoint"]),
        had_checkpoint=True,
    )
    scope = SimpleNamespace(authority=authority, _require_active=lambda: None)
    _mutation_scope.MutationScope._verify(scope, "g1")
    return "passed"


def ask_vouched(evidence, world):
    prints = iter(evidence["prints"])
    world.patch.setattr(_abandoned_mutation, "unrecorded_change", lambda *_: evidence["unrecorded"])
    installation = SimpleNamespace(
        startup_fingerprint=lambda: next(prints), startup_state_matches=lambda: evidence["matches"]
    )
    return _abandoned_mutation._verified_generation(installation, world.tmp, 0)


def ask_destination(evidence, world):
    store, binary = world.tmp / "store", world.tmp / "bin"
    for folder in (store, binary, world.tmp / "other"):
        folder.mkdir()
    tool = SimpleNamespace(_tool_target=lambda: {"UV_TOOL_DIR": str(store), "UV_TOOL_BIN_DIR": str(binary)})
    Installation.verify_tool_destination(tool, world.tmp / evidence["store"], world.tmp / evidence["binary"])
    return "passed"


def state_entry(**changes):
    fields = {"st_mode": stat.S_IFREG | 0o600, "st_uid": os.getuid(), "st_nlink": 1, "st_size": 1}
    return SimpleNamespace(**{**fields, **changes})


ENTRY_ODD = {
    "a link": ((), state_entry(st_mode=stat.S_IFLNK | 0o600)),
    "a folder": ((), state_entry(st_mode=stat.S_IFDIR | 0o700)),
    "of another account": ((), state_entry(st_uid=os.getuid() + 1)),
    "writable by others": ((), state_entry(st_mode=stat.S_IFREG | 0o622)),
    "a second name for it": ((), state_entry(st_nlink=2)),
}


def ask_settled(evidence, world):
    folder = world.tmp / "auto-update"
    if evidence["note"]:
        written(folder / PLUGIN_CHANGE, "recorded\n")
        (folder / "before-update").mkdir()
    _change_guards.require_settled(world.tmp)
    return "passed"


def ask_continuity(evidence, world):
    world.patch.setattr(_installation_continuity, "fingerprint", lambda *_: give(evidence["value"]))
    world.patch.setattr(_installation_continuity, "_remove_stale_marker", lambda _: give(evidence["marker"]))
    return _installation_continuity._verified_generation(world.tmp, lambda: None, "g1", 0)


def ask_owned(evidence, world):
    """Asked before the open app is replaced: is it still the one hz installed?"""
    found = {"the same": ("app", "receipt"), "another": ("app", "other")}
    world.patch.setattr(_desktop_update, "_owned", lambda *_: give(found.get(evidence["now"], evidence["now"])))
    around = {"bundle": "app", "record": "receipt", "home": None, "config": None}
    inner(_desktop_update.update_desktop, "verify", **around)()
    return "passed"


def ask_job_start(name):
    """Whether the resident daemon may start a job, or a task of its own, now."""

    def ask(evidence, world):
        world.patch.setattr(_resident, "lock", lambda _path: contextlib.nullcontext(evidence["lifecycle"]))
        world.patch.setattr(_resident, "acquire", lambda _path: evidence["tick"])
        service = SimpleNamespace(state_dir=world.tmp, _handover_pending=lambda: give(evidence["handover"]))
        held = {"held": []} if name == "admit" else {}
        return inner(_resident.ResidentService._new_scheduler, name, self=service, **held)()

    return ask


def ask_module(evidence, world):
    """Whether hz's own source still is what was captured, asked while one of its modules runs."""
    module = ModuleType("hz_gate_module")
    finder = SimpleNamespace(
        runtime=SimpleNamespace(verify=lambda: give(evidence["runtime"])) if evidence["bound"] else None,
        snapshot=SimpleNamespace(verify=lambda: give(evidence["snapshot"])),
    )
    module.__spec__ = SimpleNamespace(loader=finder if evidence["loader"] else None) if evidence["spec"] else None
    world.patch.setitem(sys.modules, "hz_gate_module", module if evidence["loaded"] else ModuleType("other"))
    return inner(_source_loading.SourceOnlyFinder.exec_module, "verify_context", self=finder, module=module)()


INSIDE = [
    Gate(
        function=inner(_desktop_update.update_desktop, "verify"),
        ask=ask_owned,
        good=lambda: Case(now="the same"),
        also={
            "another app": (("now",), "another"),
            "it is not hz's any more": (("now",), _desktop_installation.DesktopInstallationError("no")),
        },
        refusal=HeinzelError,
    ),
    Gate(
        function=inner(_resident.ResidentService._new_scheduler, "admit"),
        ask=ask_job_start("admit"),
        good=lambda: Case(lifecycle=True, handover=False, tick=object()),
        also={
            "an update runs": (("lifecycle",), False),
            "the daemon is being replaced": (("handover",), True),
            "nobody knows whether it is": (("handover",), OSError("denied")),
            "another job runs": (("tick",), None),
        },
    ),
    Gate(
        function=inner(_resident.ResidentService._new_scheduler, "admit_resident"),
        ask=ask_job_start("admit_resident"),
        good=lambda: Case(lifecycle=True, handover=False, tick=None),
        also={
            "an update runs": (("lifecycle",), False),
            "the daemon is being replaced": (("handover",), True),
            "nobody knows whether it is": (("handover",), OSError("denied")),
        },
    ),
    Gate(
        function=inner(_source_loading.SourceOnlyFinder.exec_module, "verify_context"),
        ask=ask_module,
        good=lambda: Case(bound=True, spec=True, loader=True, loaded=True, runtime=None, snapshot=None),
        also={
            "no runtime": (("bound",), False),
            "no spec": (("spec",), False),
            "another loader": (("loader",), False),
            "another module of that name": (("loaded",), False),
            "the files changed": (("snapshot",), HeinzelError("changed")),
            "the runtime changed": (("runtime",), HeinzelError("changed")),
        },
        refusal=HeinzelError,
    ),
]

PLUGINS = [
    Gate(
        function=_change_guards.require_settled,
        ask=ask_settled,
        good=lambda: Case(note=False),
        also={"a change was cut short": (("note",), True)},
        refusal=HeinzelError,
    ),
    Gate(
        function=_installation_continuity._require_authority,
        ask=lambda found, _: _installation_continuity._require_authority(lambda: give(found), "target") or "passed",
        good=lambda: "target",
        parts=[()],
        also={"it can't be read": ((), HeinzelError("no"))},
        refusal=HeinzelError,
    ),
    Gate(
        function=_installation_continuity._verified_generation,
        ask=ask_continuity,
        good=lambda: Case(value="g1", marker=None),
        parts=[("value",)],
        also={
            "it can't be read": (("value",), HeinzelError("no")),
            "the marker can't be removed": (("marker",), OSError("read-only")),
        },
        refusal=(HeinzelError, OSError),
    ),
    Gate(
        function=_daemon_service.DaemonService._require_desktop_session,
        ask=ask_session,
        good=lambda: Case(name="Aqua"),
        parts=[("name",)],
        refusal=HeinzelError,
    ),
    Gate(
        function=_mutation_scope.MutationScope._verify,
        ask=ask_scope,
        good=lambda: Case(prints=["g1", "g1"], checkpoint=True),
        also={
            "nobody can look": (("prints",), []),
            "another generation": (("prints",), ["g2", "g2"]),
            "it changed meanwhile": (("prints",), ["g1", "g2"]),
            "no generation": (("prints",), [None, None]),
            "no checkpoint": (("checkpoint",), False),
            "it can't be read": (("prints",), [HeinzelError("no"), "g1"]),
        },
        refusal=HeinzelError,
    ),
    Gate(
        function=_abandoned_mutation._verified_generation,
        ask=ask_vouched,
        good=lambda: Case(prints=["g1", "g1"], matches=True, unrecorded=False),
        also={"nothing vouches for it": (("matches",), False), "it changed meanwhile": (("prints",), ["g1", "g2"])},
    ),
    Gate(
        function=Installation.verify_tool_destination,
        ask=ask_destination,
        good=lambda: Case(store="store", binary="bin"),
        also={
            "another store": (("store",), "other"),
            "another folder of commands": (("binary",), "other"),
            "a store that is not there": (("store",), "nowhere"),
        },
        refusal=HeinzelError,
    ),
    Gate(
        function=CurrentUser.verify_private,
        ask=lambda info, _: CurrentUser.verify_private(info) or "passed",
        good=state_entry,
        also=ENTRY_ODD | {"readable by others": ((), state_entry(st_mode=stat.S_IFREG | 0o644))},
        refusal=HeinzelError,
    ),
    Gate(
        function=_state_directory._verify_updater_entry,
        ask=lambda info, _: _state_directory._verify_updater_entry(info) or "passed",
        good=state_entry,
        also=ENTRY_ODD,
        refusal=HeinzelError,
    ),
    Gate(
        function=_needs.require_trusted_need,
        ask=ask_need,
        good=lambda: Case(requirer="https://github.com/owner/heinzel-y", found="https://github.com/owner/heinzel-x"),
        also={
            "another owner": (("found",), "https://github.com/other/heinzel-x"),
            "no address": (("found",), ""),
            "neither has an address": ((), Case(requirer="", found="")),
            "both on PyPI": (
                (),
                Case(requirer="https://pypi.org/project/y", found="https://pypi.org/project/x"),
            ),
        },
        refusal=HeinzelError,
    ),
    Gate(
        function=_plugin_service.PluginService._verify_candidate_generation,
        ask=ask_candidate,
        good=lambda: Case(now="g1", generation="g1"),
        parts=[("now",), ("generation",)],
        also={
            "neither is known": ((), Case(now=None, generation=None)),
            "it can't be read": (("now",), HeinzelError("no")),
        },
        refusal=HeinzelError,
    ),
    Gate(
        function=_plugin_service.PluginService._verify_developed,
        ask=ask_developed,
        good=lambda: Case(direct={"url": "file:///source", "dir_info": {}}, entry=True),
        parts=[("direct",), ("direct", "url"), ("direct", "dir_info")],
        also={"it is not installed": (("direct",), GONE), "no plugin": (("entry",), False)},
        refusal=HeinzelError,
    ),
    Gate(
        function=_plugin_service._refuse_core_distribution,
        ask=lambda e, _: _plugin_service._refuse_core_distribution(e["name"]) or "passed",
        good=lambda: Case(name="heinzel-x"),
        also={"hz itself": (("name",), "Heinzel"), "hz with a dot": (("name",), "heinzel")},
        refusal=HeinzelError,
    ),
    Gate(
        function=_plugin_service._require_git_distribution,
        ask=lambda e, _: _plugin_service._require_git_distribution("git", e["name"]) or "passed",
        good=lambda: Case(name="heinzel-x"),
        also={"no name": (("name",), None)},
        refusal=HeinzelError,
    ),
    Gate(
        function=_manager_commands.require_manager_change,
        ask=ask_manager,
        good=lambda: Case(code=0),
        also={"it refuses": (("code",), 1), "no manager": (("code",), FileNotFoundError("systemctl"))},
        refusal=HeinzelError,
    ),
    Gate(
        function=_web_support.require_verified,
        ask=ask_web,
        good=lambda: Case(verifies=True, there=True),
        also={
            "it does not verify": (("verifies",), False),
            "no executable": (("there",), False),
            "it can't be read": (("verifies",), OSError("no")),
        },
        refusal=HeinzelError,
    ),
    Gate(
        function=_profile.require_installation_profile,
        ask=ask_profile,
        good=lambda: dict(PROFILE),
        parts=[(), *((name,) for name in PROFILE)],
        refusal=HeinzelError,
    ),
]

GATES = [*INSIDE, *APP, *CHANNELS, *STARTS, *INSTALLED, *PLUGINS]


@pytest.mark.parametrize("gate", GATES, ids=ids(GATES))
def test_an_installation_gate_refuses_what_it_cannot_read(gate):
    assert_fails_closed(gate)
