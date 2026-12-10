"""App ID and App Store profile provisioning (ADR 0176) against a fake App Store Connect API; nothing reaches Apple."""

import base64
import importlib.util
import plistlib
import stat
from datetime import UTC, datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SPEC = importlib.util.spec_from_file_location("apple_push_profiles", ROOT / "scripts/apple_push_profiles.py")
assert SPEC
assert SPEC.loader
subject = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(subject)
pytestmark = pytest.mark.unit
NOW = datetime(2026, 11, 28, 20, 0, tzinfo=UTC)
VALID = "2030-01-01T00:00:00.000+00:00"


def share_profile(groups):
    body = plistlib.dumps({"Entitlements": {"com.apple.security.application-groups": groups}})
    return base64.b64encode(b"signed envelope" + body + b"trailer").decode()


class FakeAPI:
    """Bundle ids, capabilities, certificates and profiles as App Store Connect answers them."""

    def __init__(  # noqa: PLR0913 - one switch per account state
        self,
        *,
        notifications=False,
        push=False,
        certificates=None,
        out=None,
        refuse_create=False,
        groups=None,
        share=False,
    ):
        self.calls = []
        self.out = out
        self.refuse_create = refuse_create
        self.bundles = {"team.heinzel.apple": "B-APP"}
        self.groups = [subject.APP_GROUP] if groups is None else groups
        if notifications:
            self.bundles["team.heinzel.apple.notifications"] = "B-NOT"
        if share:
            self.bundles[subject.SHARE] = "B-SHA"
        self.capabilities = {"B-APP": [{"attributes": {"capabilityType": "APP_GROUPS"}}]}
        if push:
            self.capabilities["B-APP"].append({"attributes": {"capabilityType": "PUSH_NOTIFICATIONS"}})
        self.certificates = (
            certificates if certificates is not None else [{"id": "D1", "attributes": {"expirationDate": VALID}}]
        )
        self.profiles = {
            "B-APP": [
                {"id": "P-OLD", "attributes": {"name": "Heinzel iOS App Store Mini", "profileType": "IOS_APP_STORE"}},
                {
                    "id": "P-DEV",
                    "attributes": {"name": "Heinzel iOS App Store Mini", "profileType": "IOS_APP_DEVELOPMENT"},
                },
                {"id": "P-HAND", "attributes": {"name": "Made by hand", "profileType": "IOS_APP_STORE"}},
            ],
            "B-NOT": [],
            "B-SHA": [],
        }

    def __call__(self, method, path, body):  # noqa: C901, PLR0911 - one answer per endpoint, as Apple gives them
        self.calls.append((method, path, body))
        if method == "GET" and path.startswith("/v1/certificates?"):
            assert "filter%5BcertificateType%5D=DISTRIBUTION%2CIOS_DISTRIBUTION" in path
            return {"data": self.certificates}
        if method == "GET" and path.startswith("/v1/bundleIds?"):
            identifier = path.split("filter%5Bidentifier%5D=")[1].split("&")[0]
            found = self.bundles.get(identifier)
            return {"data": [{"id": found, "attributes": {"identifier": identifier}}] if found else []}
        if method == "POST" and path == "/v1/bundleIds":
            attributes = body["data"]["attributes"]
            assert attributes["platform"] == "IOS"
            created = {subject.NOTIFICATIONS: "B-NOT", subject.SHARE: "B-SHA"}[attributes["identifier"]]
            self.bundles[attributes["identifier"]] = created
            return {"data": {"id": created}}
        if method == "GET" and path.endswith("/bundleIdCapabilities"):
            return {"data": self.capabilities.get(path.split("/")[3], [])}
        if method == "POST" and path == "/v1/bundleIdCapabilities":
            bundle = body["data"]["relationships"]["bundleId"]["data"]["id"]
            self.capabilities.setdefault(bundle, []).append({"attributes": body["data"]["attributes"]})
            return {"data": {"id": "CAP"}}
        if method == "GET" and "/profiles" in path:
            return {"data": self.profiles[path.split("/")[3]]}
        if method == "POST" and path == "/v1/profiles":
            if self.refuse_create:
                msg = "POST /v1/profiles: HTTP 409 ENTITY_ERROR"
                raise subject.ProfileError(msg)
            bundle = body["data"]["relationships"]["bundleId"]["data"]["id"]
            # The capability must exist before the app's profile is made, or the profile lacks push.
            if bundle == "B-APP":
                assert any(
                    c["attributes"]["capabilityType"] == "PUSH_NOTIFICATIONS" for c in self.capabilities["B-APP"]
                )
            content = share_profile(self.groups) if bundle == "B-SHA" else f"Q09OVEVOVC0{bundle}"
            return {"data": {"id": f"NEW-{bundle}", "attributes": {"profileContent": content}}}
        if method == "DELETE":
            if self.out is not None:
                # The replacement is written before the old profile goes.
                assert (self.out / "team.heinzel.apple.mobileprovision.b64").read_text() == "Q09OVEVOVC0B-APP"
            return {}
        raise AssertionError((method, path))


def test_registers_the_extension_enables_push_and_makes_both_profiles(tmp_path):
    api = FakeAPI()
    lines = subject.run(api, tmp_path / "out", now=NOW)
    app = tmp_path / "out/team.heinzel.apple.mobileprovision.b64"
    service = tmp_path / "out/team.heinzel.apple.notifications.mobileprovision.b64"
    assert lines == [
        f"HEINZEL_IOS_PROFILE_B64={app}",
        f"HEINZEL_IOS_NOTIFICATIONS_PROFILE_B64={service}",
        f"HEINZEL_IOS_SHARE_PROFILE_B64={tmp_path / 'out/team.heinzel.apple.share.mobileprovision.b64'}",
        "Push was enabled now: refresh the Developer ID profiles with scripts/apple_devid_profiles.py.",
    ]
    assert app.read_text() == "Q09OVEVOVC0B-APP"
    for path in (app, service):
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE((tmp_path / "out").stat().st_mode) == 0o700
    posted = [body["data"]["attributes"]["name"] for method, path, body in api.calls if path == "/v1/profiles"]
    assert posted == [
        "Heinzel iOS App Store Mini",
        "Heinzel iOS Notifications App Store Mini",
        "Heinzel iOS Share App Store Mini",
    ]
    deleted = [path for method, path, _ in api.calls if method == "DELETE"]
    assert deleted == ["/v1/profiles/P-OLD"], "only the same-named App Store profile is replaced"
    assert all("Q09OVEVOVC0" not in line for line in lines)


def test_is_idempotent_when_everything_exists(tmp_path):
    api = FakeAPI(notifications=True, push=True, share=True)
    api.capabilities["B-SHA"] = [{"attributes": {"capabilityType": "APP_GROUPS"}}]
    lines = subject.run(api, tmp_path / "out", now=NOW)
    assert len(lines) == 3
    assert not [call for call in api.calls if call[1] in {"/v1/bundleIds", "/v1/bundleIdCapabilities"}]


@pytest.mark.parametrize(
    ("certificates", "chosen", "message"),
    [
        ([], None, "Found 0 valid"),
        ([{"id": "D1", "attributes": {"expirationDate": VALID}}] * 2, None, "Found 2 valid"),
        ([{"id": "D1", "attributes": {"expirationDate": "2025-01-01T00:00:00+00:00"}}], None, "Found 0 valid"),
        ([{"id": "D1", "attributes": {"expirationDate": VALID}}], "D9", "not a valid Apple Distribution"),
    ],
)
def test_refuses_an_ambiguous_or_missing_certificate_before_changing_anything(tmp_path, certificates, chosen, message):
    api = FakeAPI(certificates=certificates)
    with pytest.raises(subject.ProfileError, match=message):
        subject.run(api, tmp_path / "out", certificate=chosen, now=NOW)
    assert all(method == "GET" for method, _, _ in api.calls)


def test_the_profile_names_are_the_export_options(tmp_path):
    import plistlib

    options = plistlib.loads((ROOT / "apple/distribution/ExportOptions-testflight.plist").read_bytes())
    for identifier, (_, name) in subject.TARGETS.items():
        assert options["provisioningProfiles"][identifier] == name


def test_main_prints_only_the_error_without_credentials(tmp_path, monkeypatch, capsys):
    for name in ("ASC_KEY_ID", "ASC_ISSUER_ID", "ASC_KEY_PATH"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("ASC_ENV_FILE", str(tmp_path / "missing.env"))
    assert subject.main([str(tmp_path / "out")]) == 1
    assert "Missing App Store Connect credentials" in capsys.readouterr().err


def test_the_replacement_is_made_and_written_before_the_old_profile_goes(tmp_path):
    api = FakeAPI(out=tmp_path / "out")
    subject.run(api, tmp_path / "out", now=NOW)
    order = [(method, path) for method, path, _ in api.calls if method in {"POST", "DELETE"} and "profiles" in path]
    assert order.index(("DELETE", "/v1/profiles/P-OLD")) > order.index(("POST", "/v1/profiles"))


def test_a_refused_replacement_keeps_the_old_profile(tmp_path):
    api = FakeAPI(refuse_create=True)
    with pytest.raises(subject.ProfileError, match="409"):
        subject.run(api, tmp_path / "out", now=NOW)
    assert not [path for method, path, _ in api.calls if method == "DELETE"]


def test_only_the_share_extension_leaves_the_other_app_ids_and_profiles_alone(tmp_path):
    api = FakeAPI()
    lines = subject.run(api, tmp_path / "out", now=NOW, only=subject.SHARE)
    assert [line.split("=")[0] for line in lines] == ["HEINZEL_IOS_SHARE_PROFILE_B64"]
    changes = [(method, path, body) for method, path, body in api.calls if method != "GET"]
    assert [path for _, path, _ in changes] == ["/v1/bundleIds", "/v1/bundleIdCapabilities", "/v1/profiles"]
    assert changes[0][2]["data"]["attributes"]["identifier"] == "team.heinzel.apple.share"
    assert changes[1][2]["data"]["attributes"] == {"capabilityType": "APP_GROUPS"}


@pytest.mark.parametrize("groups", [[], ["group.other"]])
def test_a_share_profile_without_the_app_group_is_removed_and_refused(tmp_path, groups):
    api = FakeAPI(groups=groups)
    with pytest.raises(subject.ProfileError, match="assign that App Group"):
        subject.run(api, tmp_path / "out", now=NOW, only=subject.SHARE)
    assert [path for method, path, _ in api.calls if method == "DELETE"] == ["/v1/profiles/NEW-B-SHA"]
    assert not list((tmp_path / "out").iterdir())


def test_unreadable_profile_content_authorizes_no_group():
    assert subject.app_groups("not base64!") == []
