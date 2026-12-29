"""The core wheel digest a verified profile names: the installed profile and the published one (ADR 0108)."""

import hashlib
import io
import json
import sys
import zipfile
from email.message import Message
from types import SimpleNamespace
from urllib.error import HTTPError, URLError
from urllib.request import Request

import pytest

from heinzel import HeinzelError
from heinzel.modules.system import _startup_adoption
from heinzel.modules.system.updater import _recovery_staging
from heinzel.services.install import _trusted_profile
from heinzel.services.install._startup_adoption import AdoptionDeferredError

pytestmark = pytest.mark.unit

DIGEST = "ab" * 32
ASSET = "https://release-assets.githubusercontent.com/github-production-release-asset/1/standard.json"


def profile(version: str = "1.2.3", **changes: object) -> bytes:
    artifacts = [
        {"name": "heinzel", "version": version, "sha256": DIGEST},
        {"name": "heinzel-clock", "version": "0.1.0", "sha256": "cd" * 32},
    ]
    return json.dumps({"format": 2, "core_version": version, "sdk": 1, "artifacts": artifacts} | changes).encode()


class Response(io.BytesIO):
    def __init__(self, data: bytes, url: str) -> None:
        super().__init__(data)
        self.url = url


def serve(monkeypatch, answer):
    """Replace the opener: `answer(request, timeout)` returns a response or raises; returns the requests it saw."""
    seen: list[str] = []

    class Opener:
        def open(self, request: Request, timeout: float) -> Response:
            seen.append(request.full_url)
            return answer(request, timeout)

    monkeypatch.setattr(_trusted_profile, "build_opener", lambda *handlers: Opener())
    return seen


def test_a_current_profile_names_each_wheel_by_version_and_digest():
    assert _trusted_profile.profile_artifacts(profile()) == {
        "heinzel": ("1.2.3", DIGEST),
        "heinzel-clock": ("0.1.0", "cd" * 32),
    }


@pytest.mark.parametrize(
    "data",
    [
        b"not json",
        b"[]",
        profile(format=1),
        profile(artifacts="heinzel"),
        profile(artifacts=["heinzel"]),
        profile(core_version="9.9.9"),
        profile(artifacts=[{"name": "heinzel-clock", "version": "0.1.0", "sha256": DIGEST}]),
        profile(artifacts=[{"name": "heinzel", "version": "1.2.3", "sha256": "AB" * 32}]),
        profile(artifacts=[{"name": "heinzel", "version": "1.2.3", "sha256": "ab" * 31}]),
        profile(artifacts=[{"name": "heinzel", "version": 1, "sha256": DIGEST}]),
        profile(artifacts=[{"name": "heinzel", "version": "1.2.3", "sha256": DIGEST}] * 2),
    ],
)
def test_a_profile_that_is_malformed_legacy_or_ambiguous_names_nothing(data):
    assert _trusted_profile.profile_artifacts(data) == {}


def test_the_installed_profile_is_read_only_as_a_file_of_this_user_others_cannot_write(tmp_path):
    path = tmp_path / "standard-app.json"
    assert _trusted_profile.local_profile(path) == {}
    path.write_bytes(profile())
    assert _trusted_profile.local_profile(path)["heinzel"] == ("1.2.3", DIGEST)
    path.chmod(0o666)
    assert _trusted_profile.local_profile(path) == {}
    path.chmod(0o600)
    link = tmp_path / "link.json"
    link.symlink_to(path)
    assert _trusted_profile.local_profile(link) == {}
    path.write_bytes(b" " * (_trusted_profile.MAX_PROFILE + 1))
    assert _trusted_profile.local_profile(path) == {}
    assert _trusted_profile.local_profile(tmp_path) == {}


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def core_wheel(version: str = "1.2.3", *, record: str | None = None, points: str | None = None) -> bytes:
    folder = f"heinzel-{version}.dist-info"
    rows = f"heinzel/__init__.py,sha256={'A' * 43},10\n{folder}/METADATA,sha256={'B' * 43},20\n{folder}/RECORD,,\n"
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as archive:
        archive.writestr("heinzel/__init__.py", "x" * 10)
        archive.writestr(f"{folder}/RECORD", rows if record is None else record)
        archive.writestr(
            f"{folder}/entry_points.txt", "[console_scripts]\nhz = heinzel:main\nHz-Install = heinzel:install\n"
        ) if points is None else archive.writestr(f"{folder}/entry_points.txt", points)
    return data.getvalue()


def published_profile(wheel: bytes, version: str = "1.2.3", **changes: object) -> bytes:
    name = f"heinzel-{version}-py3-none-any.whl"
    artifact = {
        "name": "heinzel",
        "version": version,
        "filename": name,
        "sha256": hashlib.sha256(wheel).hexdigest(),
        "url": f"{_trusted_profile.ROOT}/app-v{version}/{name}",
    } | changes
    return json.dumps({"format": 2, "core_version": version, "sdk": 1, "artifacts": [artifact]}).encode()


def release(monkeypatch, wheel: bytes, profile_data: bytes | None = None) -> list[str]:
    served = profile_data if profile_data is not None else published_profile(wheel)
    return serve(
        monkeypatch,
        lambda request, timeout: Response(served if request.full_url.endswith(".json") else wheel, ASSET),
    )


def test_the_published_release_of_exactly_that_version_gives_the_core_wheel_by_the_digest_its_profile_names(
    monkeypatch,
):
    wheel = core_wheel()
    seen = release(monkeypatch, wheel)
    assert _trusted_profile.published_core("1.2.3") == (hashlib.sha256(wheel).hexdigest(), wheel)
    root = f"{_trusted_profile.ROOT}/app-v1.2.3"
    assert seen == [f"{root}/standard.json", f"{root}/heinzel-1.2.3-py3-none-any.whl"]


@pytest.mark.parametrize("version", ["1.2.3rc1", "1.2.3.dev1", "1.2.3+local", "01.2.3", "main", "1.2.3/../x"])
def test_no_release_is_asked_for_a_version_that_is_no_canonical_stable_release(monkeypatch, version):
    seen = serve(monkeypatch, lambda request, timeout: pytest.fail("asked"))
    assert _trusted_profile.published_core(version) is None
    assert seen == []


@pytest.mark.parametrize(
    "changes",
    [
        {"sha256": "0" * 64},
        {"url": "https://example.invalid/heinzel-1.2.3-py3-none-any.whl"},
        {"filename": "heinzel-1.2.3-cp315-none-any.whl"},
        {"version": "1.2.4"},
    ],
)
def test_a_wheel_that_is_not_the_releases_own_asset_of_the_named_digest_is_not_trusted(monkeypatch, changes):
    wheel = core_wheel()
    release(monkeypatch, wheel, published_profile(wheel, **changes))
    assert _trusted_profile.published_core("1.2.3") is None


def test_a_profile_of_another_core_version_from_another_host_or_too_large_names_nothing(monkeypatch):
    wheel = core_wheel()
    release(monkeypatch, wheel, published_profile(wheel, "1.2.4"))
    assert _trusted_profile.published_core("1.2.3") is None
    for url in ("https://example.invalid/standard.json", ASSET.replace("https", "http")):
        serve(monkeypatch, lambda request, timeout, url=url: Response(published_profile(wheel), url))
        assert _trusted_profile.published_core("1.2.3") is None
    serve(monkeypatch, lambda request, timeout: Response(b" " * (_trusted_profile.MAX_PROFILE + 1), ASSET))
    assert _trusted_profile.published_core("1.2.3") is None


def test_a_valid_profile_padded_past_the_size_cap_names_nothing(monkeypatch):
    wheel = core_wheel()
    padded = published_profile(wheel) + b" " * _trusted_profile.MAX_PROFILE
    assert len(padded) > _trusted_profile.MAX_PROFILE
    release(monkeypatch, wheel, padded)
    assert _trusted_profile.published_core("1.2.3") is None
    release(monkeypatch, wheel)  # the same profile, unpadded, is trusted: only the cap stopped the first
    assert _trusted_profile.published_core("1.2.3") is not None


def test_a_wheel_larger_than_the_wheel_cap_is_not_trusted(monkeypatch):
    wheel = core_wheel()
    release(monkeypatch, wheel)
    monkeypatch.setattr(_trusted_profile, "MAX_WHEEL", len(wheel) - 1)
    assert _trusted_profile.published_core("1.2.3") is None
    monkeypatch.setattr(_trusted_profile, "MAX_WHEEL", len(wheel))
    assert _trusted_profile.published_core("1.2.3") is not None


def error(code: int) -> HTTPError:
    return HTTPError("https://example.invalid", code, "refused", Message(), io.BytesIO())


def test_a_release_without_a_profile_names_nothing_and_an_unreachable_server_defers(monkeypatch):
    def missing(request, timeout):
        raise error(404)

    def broken(request, timeout):
        raise error(503)

    def away(request, timeout):
        raise URLError(OSError())

    serve(monkeypatch, missing)
    assert _trusted_profile.published_core("1.2.3") is None
    for answer in (broken, away):
        serve(monkeypatch, answer)
        with pytest.raises(AdoptionDeferredError, match="release server"):
            _trusted_profile.published_core("1.2.3")


def test_both_downloads_together_end_at_one_deadline_however_slowly_the_server_answers(monkeypatch):
    wheel = core_wheel()
    clock = [0.0]
    timeouts: list[float] = []
    reads: list[float] = []

    class Slow(Response):
        def read(self, size: int | None = -1) -> bytes:
            clock[0] += 40.0  # each read returns within the socket timeout, and still the body never ends in time
            reads.append(clock[0])
            return super().read(1)

    def answer(request, timeout):
        timeouts.append(timeout)
        return Slow(published_profile(wheel), ASSET)

    monkeypatch.setattr(_trusted_profile.time, "monotonic", lambda: clock[0])
    serve(monkeypatch, answer)
    with pytest.raises(AdoptionDeferredError, match="did not answer in time"):
        _trusted_profile.published_core("1.2.3", seconds=100.0)
    assert timeouts == [_trusted_profile.SOCKET_TIMEOUT]
    assert reads == [40.0, 80.0, 120.0]  # it stops reading at the deadline, long before the body ends
    clock[0] = 0.0
    monkeypatch.setattr(_trusted_profile.time, "monotonic", lambda: clock.__setitem__(0, clock[0] + 60.0) or clock[0])
    seen = release(monkeypatch, wheel)
    with pytest.raises(AdoptionDeferredError, match="did not answer in time"):
        _trusted_profile.published_core("1.2.3", seconds=100.0)
    assert len(seen) <= 1  # the wheel is not even asked once the deadline has passed


def test_a_core_wheel_gives_the_files_it_installs_and_the_scripts_an_installer_writes():
    wheel = core_wheel()
    found = _trusted_profile.core_release(wheel, "1.2.3", sha(wheel), "release")
    assert found is not None
    assert found.rows == {
        "heinzel/__init__.py": (f"sha256={'A' * 43}", 10),
        "heinzel-1.2.3.dist-info/METADATA": (f"sha256={'B' * 43}", 20),
    }
    assert (found.version, found.wheel_sha256, found.origin) == ("1.2.3", sha(wheel), "release")
    assert found.scripts == {"hz", "Hz-Install"}
    assert found.targets == {"hz": "heinzel:main", "Hz-Install": "heinzel:install"}
    other = core_wheel(points="[other]\nx = y\n")
    assert _trusted_profile.core_release(other, "1.2.3", sha(other), "x").scripts == set()


def test_a_core_wheel_is_read_only_when_its_bytes_hash_to_the_digest_the_caller_names():
    wheel = core_wheel()
    assert _trusted_profile.core_release(wheel, "1.2.3", DIGEST, "release") is None
    assert _trusted_profile.core_release(wheel + b"x", "1.2.3", sha(wheel), "release") is None


@pytest.mark.parametrize(
    "wheel",
    [
        b"no archive",
        core_wheel("1.2.4"),
        core_wheel(record="heinzel/__init__.py,,10\n"),
        core_wheel(record="heinzel/__init__.py,md5=abc,10\n"),
        core_wheel(record=f"../outside.py,sha256={'A' * 43},10\n"),
        core_wheel(record=f"a.py,sha256={'A' * 43},1\na.py,sha256={'A' * 43},1\n"),
        core_wheel(record=f"a.py,sha256={'A' * 43}\n"),
        core_wheel(record="heinzel-1.2.3.dist-info/RECORD,,\n"),
        core_wheel(points="no section\n"),
    ],
)
def test_bytes_that_are_no_wheel_of_that_release_give_nothing(wheel):
    assert _trusted_profile.core_release(wheel, "1.2.3", sha(wheel), "release") is None


def test_the_verified_app_wheel_is_read_only_when_its_bytes_hash_to_the_folder_it_lies_in(tmp_path):
    wheel = core_wheel()
    digest = hashlib.sha256(wheel).hexdigest()
    assert _trusted_profile.local_wheel(tmp_path, digest, "1.2.3") is None
    for folder in (digest, "0" * 64):
        (tmp_path / folder).mkdir()
        (tmp_path / folder / "heinzel-1.2.3-py3-none-any.whl").write_bytes(wheel)
    assert _trusted_profile.local_wheel(tmp_path, digest, "1.2.3") == wheel
    assert _trusted_profile.local_wheel(tmp_path, "0" * 64, "1.2.3") is None
    assert _trusted_profile.local_wheel(tmp_path, digest, "1.2.4") is None
    link = tmp_path / "1"
    link.mkdir()
    (link / "heinzel-1.2.3-py3-none-any.whl").symlink_to(tmp_path / digest / "heinzel-1.2.3-py3-none-any.whl")
    assert _trusted_profile.local_wheel(tmp_path, "1", "1.2.3") is None


def test_a_redirect_is_followed_only_to_a_release_asset_host_and_carries_no_header():
    handler = _trusted_profile._Redirects()
    request = Request(f"{_trusted_profile.ROOT}/app-v1.2.3/standard.json", headers={"Authorization": "secret"})  # noqa: S310 - never opened
    followed = handler.redirect_request(request, io.BytesIO(), 302, "Found", Message(), ASSET)
    assert followed is not None
    assert (followed.full_url, followed.header_items()) == (ASSET, [])
    for elsewhere in (
        "https://example.invalid/github-production-release-asset/1/standard.json",
        ASSET.replace("https", "http"),
        ASSET.replace("/github-production-release-asset/", "/other/"),
        ASSET + "#fragment",
    ):
        assert handler.redirect_request(request, io.BytesIO(), 302, "Found", Message(), elsewhere) is None


def test_the_wheel_at_hand_answers_for_the_installed_profiles_core_and_the_published_one_for_any_other(tmp_path):
    wheel = core_wheel()
    digest = hashlib.sha256(wheel).hexdigest()
    (tmp_path / "standard-app.json").write_bytes(published_profile(wheel))
    (tmp_path / "app-artifacts" / digest).mkdir(parents=True)
    (tmp_path / "app-artifacts" / digest / "heinzel-1.2.3-py3-none-any.whl").write_bytes(wheel)
    asked: list[str] = []
    newer = core_wheel("1.2.4")

    def published(version: str) -> tuple[str, bytes] | None:
        asked.append(version)
        return (hashlib.sha256(newer).hexdigest(), newer) if version == "1.2.4" else None

    trusted = _startup_adoption.trust(tmp_path, "1.2.3", published)
    assert trusted.core is not None
    assert (trusted.core.wheel_sha256, trusted.core.origin, asked) == (digest, "app-artifacts", [])
    assert trusted.artifacts == tmp_path / "app-artifacts"
    other = _startup_adoption.trust(tmp_path, "1.2.4", published)
    assert other.core is not None
    assert (other.core.version, other.core.origin, asked) == ("1.2.4", "release", ["1.2.4"])
    assert _startup_adoption.trust(tmp_path, "1.2.5", published).core is None


def test_a_published_wheel_must_carry_the_digest_the_installed_profile_names_for_that_version(tmp_path):
    wheel, rebuilt = core_wheel(), core_wheel(points="[console_scripts]\nother = heinzel:main\n")
    (tmp_path / "standard-app.json").write_bytes(published_profile(wheel))  # no wheel at hand
    same = _startup_adoption.trust(tmp_path, "1.2.3", lambda version: (hashlib.sha256(wheel).hexdigest(), wheel))
    assert same.core is not None
    assert same.core.origin == "release"
    other = _startup_adoption.trust(tmp_path, "1.2.3", lambda version: (hashlib.sha256(rebuilt).hexdigest(), rebuilt))
    assert other.core is None


def test_the_plugin_history_names_the_requirement_of_each_plugin_added_and_not_removed(tmp_path):
    rows = [
        {"action": "add", "distribution": "heinzel-a", "requirement": "heinzel-a @ git+https://example.invalid/a@1"},
        {"action": "add", "distribution": "heinzel-a", "requirement": "heinzel-a @ git+https://example.invalid/a@2"},
        {"action": "add", "distribution": "heinzel-b", "requirement": "heinzel-b"},
        {"action": "remove", "distribution": "heinzel-b", "requirement": None},
        {"action": "add", "distribution": "heinzel-c", "requirement": "heinzel-c"},
        {"action": "develop", "distribution": "heinzel-c", "requirement": "heinzel-c @ file:///src/c"},
        {"action": "unpin", "distribution": "heinzel-a", "requirement": "heinzel-a"},
        {"action": "add", "distribution": None, "requirement": "x"},
    ]
    history = tmp_path / "plugins.jsonl"
    history.write_text("not json\n[]\n" + "".join(json.dumps(row) + "\n" for row in rows))
    assert _startup_adoption.trust(tmp_path, "1.2.3", lambda version: None).history == {
        "heinzel-a": "heinzel-a @ git+https://example.invalid/a@2"
    }


def test_an_unusual_line_break_in_a_requirement_keeps_that_plugin_in_the_history(tmp_path):
    row = {"action": "add", "distribution": "heinzel-a", "requirement": "heinzel-a @ file:///one\u2028two"}
    (tmp_path / "plugins.jsonl").write_text(json.dumps(row, ensure_ascii=False) + "\n", encoding="utf-8")
    trusted = _startup_adoption.trust(tmp_path, "1.2.3", lambda version: None)
    assert trusted.history == {"heinzel-a": "heinzel-a @ file:///one\u2028two"}


def test_a_process_whose_modules_predate_the_proof_adopts_nothing(monkeypatch, tmp_path):
    calls: list[str] = []
    monkeypatch.setattr(_startup_adoption, "adopt", lambda *args, **kwargs: calls.append("adopt"))
    _recovery_staging._adopt_proven(SimpleNamespace(), tmp_path, tmp_path)  # type: ignore[arg-type] - never read
    assert calls == ["adopt"]
    monkeypatch.setitem(sys.modules, "heinzel.modules.system._startup_adoption", None)  # the import then fails
    _recovery_staging._adopt_proven(SimpleNamespace(), tmp_path, tmp_path)  # type: ignore[arg-type] - never read
    assert calls == ["adopt"]


def test_an_installation_object_without_the_proof_is_refused_before_anything_is_read(tmp_path):
    old = SimpleNamespace(is_tool=True)
    result = _startup_adoption.adopt(old, tmp_path, tmp_path)  # type: ignore[arg-type] - an older release's object
    assert not result.adopted
    assert "hz does not run from a uv tool of this release" in result.reason
    assert list(tmp_path.iterdir()) == []


DEV = "https://github.com/helmut-hoffer-von-ankershoffen/heinzel/releases/download/v1.3.0rc2"
DEV_WHEEL = f"{DEV}/heinzel-1.3.0rc2-py3-none-any.whl"


@pytest.mark.parametrize(
    ("requirement", "bound"),
    [
        (f"heinzel @ {DEV_WHEEL}#sha256={DIGEST}", ("1.3.0rc2", DEV_WHEEL, DIGEST)),
        (f"heinzel @ {DEV_WHEEL}", None),
        (f"heinzel @ {DEV_WHEEL}#sha256={DIGEST[:-1]}", None),
        (f"heinzel @ {DEV_WHEEL}#sha256={DIGEST.upper()}", None),
        (f"heinzel[web] @ {DEV_WHEEL}#sha256={DIGEST}", None),
        (f"heinzel-clock @ {DEV_WHEEL}#sha256={DIGEST}", None),
        (f"heinzel @ {DEV_WHEEL.replace('v1.3.0rc2/', 'v1.3.0rc1/')}#sha256={DIGEST}", None),
        (f"heinzel @ https://example.org/heinzel-1.3.0rc2-py3-none-any.whl#sha256={DIGEST}", None),
        (f"heinzel @ {DEV_WHEEL}?x=1#sha256={DIGEST}", None),
        ("heinzel>=1", None),
        ("not a requirement @@", None),
    ],
)
def test_only_a_releases_own_core_wheel_bound_by_a_digest_is_a_release_wheel_requirement(requirement, bound):
    assert _trusted_profile.bound_release_wheel(requirement) == bound


def test_the_release_wheel_is_read_from_its_release_and_held_to_the_digest_before_anything_is_installed(monkeypatch):
    wheel = core_wheel("1.3.0rc2")
    seen = serve(monkeypatch, lambda request, timeout: Response(wheel, ASSET))
    release = _trusted_profile.release_wheel("1.3.0rc2", hashlib.sha256(wheel).hexdigest())
    assert seen == [DEV_WHEEL]
    assert (release.version, release.url, release.origin) == ("1.3.0rc2", DEV_WHEEL, "release")
    assert "heinzel/__init__.py" in release.rows
    with pytest.raises(HeinzelError, match="is not the file its digest names; nothing was installed"):
        _trusted_profile.release_wheel("1.3.0rc2", "0" * 64)
    serve(monkeypatch, lambda request, timeout: (_ for _ in ()).throw(error(404)))
    with pytest.raises(HeinzelError, match="could not be read"):
        _trusted_profile.release_wheel("1.3.0rc2", DIGEST)
    serve(monkeypatch, lambda request, timeout: Response(b"no wheel", ASSET))
    with pytest.raises(HeinzelError, match="no wheel hz can check"):
        _trusted_profile.release_wheel("1.3.0rc2", hashlib.sha256(b"no wheel").hexdigest())


def test_the_trust_of_a_dev_core_is_its_release_wheel_and_no_profile_is_asked(tmp_path):
    wheel = core_wheel("1.3.0rc2")
    held = _trusted_profile.core_release(wheel, "1.3.0rc2", hashlib.sha256(wheel).hexdigest(), "release")

    def published(version: str) -> tuple[str, bytes] | None:
        pytest.fail(f"the standard-app profile of {version} was asked for a Dev core")

    trusted = _startup_adoption.trust(tmp_path, "1.3.0rc2", published, lambda version: held)
    assert trusted.core is held
    assert _startup_adoption.trust(tmp_path, "1.3.0rc2", published, lambda version: None).core is None


class Releases:
    answer: object = None

    def __init__(self, repository: str, *, signed: bool = True) -> None:
        assert not signed  # an installed version is proven without the channel file, which names only the newest
        self.repository = repository

    def release_wheel(self, version: str, timeout: float) -> object:
        if isinstance(self.answer, BaseException):
            raise self.answer
        return self.answer


def test_a_dev_core_is_held_to_the_digest_github_names_for_its_release_wheel(monkeypatch):
    from heinzel.modules.system import _service
    from heinzel.services.install._release import WheelRelease

    wheel = core_wheel("1.3.0rc2")
    digest = hashlib.sha256(wheel).hexdigest()
    monkeypatch.setattr(_service, "GitHubReleases", Releases)
    serve(monkeypatch, lambda request, timeout: Response(wheel, ASSET))
    Releases.answer = WheelRelease("1.3.0rc2", DEV_WHEEL, digest)
    found = _startup_adoption.wheel_core("1.3.0rc2")
    assert found is not None
    assert (found.wheel_sha256, found.url) == (digest, DEV_WHEEL)
    Releases.answer = WheelRelease("1.3.0rc2", DEV_WHEEL, "0" * 64)
    assert _startup_adoption.wheel_core("1.3.0rc2") is None
    Releases.answer = WheelRelease("1.3.0rc2", "https://example.org/heinzel-1.3.0rc2-py3-none-any.whl", digest)
    assert _startup_adoption.wheel_core("1.3.0rc2") is None
    Releases.answer = ValueError("no such release")
    assert _startup_adoption.wheel_core("1.3.0rc2") is None
    Releases.answer = OSError("rate limited")
    with pytest.raises(AdoptionDeferredError, match="GitHub could not be asked"):
        _startup_adoption.wheel_core("1.3.0rc2")
