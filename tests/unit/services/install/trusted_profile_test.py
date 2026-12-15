"""The core wheel digest a verified profile names: the installed profile and the published one (ADR 0108)."""

import io
import json
import sys
from email.message import Message
from types import SimpleNamespace
from urllib.error import HTTPError, URLError
from urllib.request import Request

import pytest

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


def test_the_published_profile_of_exactly_that_release_names_the_core_digest(monkeypatch):
    seen = serve(monkeypatch, lambda request, timeout: Response(profile(), ASSET))
    assert _trusted_profile.published_core_digest("1.2.3") == DIGEST
    assert seen == [f"{_trusted_profile.ROOT}/app-v1.2.3/standard.json"]


@pytest.mark.parametrize("version", ["1.2.3rc1", "1.2.3.dev1", "1.2.3+local", "01.2.3", "main", "1.2.3/../x"])
def test_no_profile_is_asked_for_a_version_that_is_no_canonical_stable_release(monkeypatch, version):
    seen = serve(monkeypatch, lambda request, timeout: pytest.fail("asked"))
    assert _trusted_profile.published_core_digest(version) is None
    assert seen == []


def test_a_profile_of_another_core_version_or_from_another_host_names_nothing(monkeypatch):
    serve(monkeypatch, lambda request, timeout: Response(profile("1.2.4"), ASSET))
    assert _trusted_profile.published_core_digest("1.2.3") is None
    serve(monkeypatch, lambda request, timeout: Response(profile(), "https://example.invalid/standard.json"))
    assert _trusted_profile.published_core_digest("1.2.3") is None
    serve(monkeypatch, lambda request, timeout: Response(profile(), ASSET.replace("https", "http")))
    assert _trusted_profile.published_core_digest("1.2.3") is None
    serve(monkeypatch, lambda request, timeout: Response(b" " * (_trusted_profile.MAX_PROFILE + 1), ASSET))
    assert _trusted_profile.published_core_digest("1.2.3") is None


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
    assert _trusted_profile.published_core_digest("1.2.3") is None
    for answer in (broken, away):
        serve(monkeypatch, answer)
        with pytest.raises(AdoptionDeferredError, match="release server"):
            _trusted_profile.published_core_digest("1.2.3")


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


def test_the_installed_profile_answers_for_its_own_core_and_the_published_one_for_any_other(tmp_path):
    (tmp_path / "standard-app.json").write_bytes(profile())
    asked: list[str] = []

    def published(version: str) -> str | None:
        asked.append(version)
        return "ef" * 32

    trusted = _startup_adoption.trust(tmp_path, published)
    assert trusted.core_digests("1.2.3") == {DIGEST}
    assert asked == []
    assert trusted.core_digests("1.2.4") == {"ef" * 32}
    assert asked == ["1.2.4"]
    assert trusted.artifacts == tmp_path / "app-artifacts"
    assert _startup_adoption.trust(tmp_path, lambda version: None).core_digests("1.2.4") == set()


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
    assert _startup_adoption.trust(tmp_path, lambda version: None).history == {
        "heinzel-a": "heinzel-a @ git+https://example.invalid/a@2"
    }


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
