"""Developer ID provisioning profile refresh against a fake App Store Connect API; nothing reaches Apple."""

import importlib.util
import stat
from datetime import UTC, datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SPEC = importlib.util.spec_from_file_location("apple_devid_profiles", ROOT / "scripts/apple_devid_profiles.py")
assert SPEC
assert SPEC.loader
subject = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(subject)
pytestmark = pytest.mark.unit
NOW = datetime(2026, 11, 28, 20, 0, tzinfo=UTC)
CONTENT = {"B-APP": "QVBQLXByb2ZpbGU=", "B-WID": "V0lER0VULXByb2ZpbGU=", "B-SHA": "U0hBUkUtcHJvZmlsZQ=="}


class FakeAPI:
    """Bundle ids, certificates and profiles as App Store Connect answers them, recording every call."""

    def __init__(self, certificates=None, bundles=None, content=CONTENT):
        self.calls = []
        self.certificates = (
            certificates
            if certificates is not None
            else [
                {"id": "C1", "attributes": {"expirationDate": "2030-01-01T00:00:00.000+00:00"}},
                {"id": "C0", "attributes": {"expirationDate": "2025-01-01T00:00:00.000+00:00"}},
            ]
        )
        self.bundles = (
            bundles
            if bundles is not None
            else {
                "team.heinzel.apple": [("B-APP", "team.heinzel.apple"), ("B-WID", "team.heinzel.apple.widgets")],
                "team.heinzel.apple.widgets": [("B-WID", "team.heinzel.apple.widgets")],
                "team.heinzel.apple.share": [("B-SHA", "team.heinzel.apple.share")],
            }
        )
        self.content = content
        self.profiles = {
            "B-APP": [
                {
                    "id": "P-OLD",
                    "attributes": {"name": "Heinzel Developer ID App 20260101000000", "profileType": "MAC_APP_DIRECT"},
                },
                {
                    "id": "P-DEV",
                    "attributes": {"name": "Heinzel macOS App Development", "profileType": "MAC_APP_DEVELOPMENT"},
                },
                {"id": "P-HAND", "attributes": {"name": "Made by hand", "profileType": "MAC_APP_DIRECT"}},
            ],
            "B-WID": [],
            "B-SHA": [],
        }

    def __call__(self, method, path, body):
        self.calls.append((method, path, body))
        if method == "GET" and path.startswith("/v1/certificates?"):
            assert "filter%5BcertificateType%5D=DEVELOPER_ID_APPLICATION%2CDEVELOPER_ID_APPLICATION_G2" in path
            return {"data": self.certificates}
        if method == "GET" and path.startswith("/v1/bundleIds?"):
            identifier = path.split("filter%5Bidentifier%5D=")[1].split("&")[0]
            items = self.bundles.get(identifier, [])
            return {"data": [{"id": rid, "attributes": {"identifier": ident}} for rid, ident in items]}
        if method == "GET" and path.startswith("/v1/bundleIds/"):
            return {"data": self.profiles[path.split("/")[3]]}
        if method == "POST" and path == "/v1/profiles":
            bundle = body["data"]["relationships"]["bundleId"]["data"]["id"]
            return {"data": {"id": f"NEW-{bundle}", "attributes": {"profileContent": self.content.get(bundle)}}}
        if method == "DELETE":
            return {}
        raise AssertionError((method, path))


def test_creates_every_profile_writes_private_base64_and_prints_only_paths(tmp_path):
    api = FakeAPI()
    lines = subject.run(api, tmp_path / "out", now=NOW)
    app = tmp_path / "out/team.heinzel.apple.provisionprofile.b64"
    widget = tmp_path / "out/team.heinzel.apple.widgets.provisionprofile.b64"
    share = tmp_path / "out/team.heinzel.apple.share.provisionprofile.b64"
    assert lines == [
        f"HEINZEL_MAC_APP_PROFILE_B64={app}",
        f"HEINZEL_MAC_WIDGET_PROFILE_B64={widget}",
        f"HEINZEL_MAC_SHARE_PROFILE_B64={share}",
    ]
    assert app.read_text() == CONTENT["B-APP"]
    assert widget.read_text() == CONTENT["B-WID"]
    for path in (app, widget):
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert not any(value in "\n".join(lines) for value in CONTENT.values())
    posts = [body for method, _path, body in api.calls if method == "POST"]
    assert [post["data"]["attributes"] for post in posts] == [
        {"name": "Heinzel Developer ID App 20261128200000", "profileType": "MAC_APP_DIRECT"},
        {"name": "Heinzel Developer ID Widgets 20261128200000", "profileType": "MAC_APP_DIRECT"},
        {"name": "Heinzel Developer ID Share 20261128200000", "profileType": "MAC_APP_DIRECT"},
    ]
    for post, bundle in zip(posts, ("B-APP", "B-WID", "B-SHA"), strict=True):
        assert post["data"]["relationships"] == {
            "bundleId": {"data": {"type": "bundleIds", "id": bundle}},
            "certificates": {"data": [{"type": "certificates", "id": "C1"}]},
        }


def test_removes_only_its_own_older_profiles_after_the_new_one_is_written(tmp_path):
    api = FakeAPI()
    subject.run(api, tmp_path, now=NOW)
    methods = [(method, path) for method, path, _ in api.calls]
    deletes = [path for method, path in methods if method == "DELETE"]
    assert deletes == ["/v1/profiles/P-OLD"]
    assert methods.index(("DELETE", "/v1/profiles/P-OLD")) > methods.index(("POST", "/v1/profiles"))


def test_no_profile_content_keeps_the_old_profiles(tmp_path):
    api = FakeAPI(content={"B-WID": "x"})
    with pytest.raises(subject.ProfileError, match=r"no profile content for team\.heinzel\.apple\."):
        subject.run(api, tmp_path, now=NOW)
    assert not [call for call in api.calls if call[0] == "DELETE"]
    assert not (tmp_path / "team.heinzel.apple.provisionprofile.b64").exists()


@pytest.mark.parametrize(
    ("certificates", "chosen", "message"),
    [
        ([], None, "Found 0 valid"),
        (
            [
                {"id": "C1", "attributes": {"expirationDate": "2030-01-01T00:00:00Z"}},
                {"id": "C2", "attributes": {"expirationDate": "2031-01-01T00:00:00Z"}},
            ],
            None,
            "pass --certificate-id",
        ),
        ([{"id": "C0", "attributes": {"expirationDate": "2025-01-01T00:00:00Z"}}], "C0", "not a valid"),
    ],
    ids=["none", "ambiguous", "named-expired"],
)
def test_certificate_choice_is_never_guessed(tmp_path, certificates, chosen, message):
    api = FakeAPI(certificates=certificates)
    with pytest.raises(subject.ProfileError, match=message):
        subject.run(api, tmp_path, certificate=chosen, now=NOW)
    assert not [call for call in api.calls if call[0] in {"POST", "DELETE"}]


def test_named_certificate_among_several(tmp_path):
    api = FakeAPI(
        certificates=[
            {"id": "C1", "attributes": {"expirationDate": "2030-01-01T00:00:00Z"}},
            {"id": "C2", "attributes": {"expirationDate": "2031-01-01T00:00:00Z"}},
        ]
    )
    subject.run(api, tmp_path, certificate="C2", now=NOW)
    posts = [body for method, _path, body in api.calls if method == "POST"]
    assert {post["data"]["relationships"]["certificates"]["data"][0]["id"] for post in posts} == {"C2"}


def test_unregistered_bundle_is_refused(tmp_path):
    api = FakeAPI(bundles={"team.heinzel.apple": [("B-WID", "team.heinzel.apple.widgets")]})
    with pytest.raises(subject.ProfileError, match=r"team\.heinzel\.apple is not registered"):
        subject.run(api, tmp_path, now=NOW)


def test_credentials_come_from_environment_then_env_file(tmp_path):
    env_file = tmp_path / "asc.env"
    env_file.write_text("export ASC_ISSUER_ID='issuer-from-file'\nASC_KEY_PATH=~/key.p8\n")
    found = subject.load_credentials({"ASC_KEY_ID": "KEY", "ASC_ENV_FILE": str(env_file), "HOME": str(tmp_path)})
    assert found["ASC_KEY_ID"] == "KEY"
    assert found["ASC_ISSUER_ID"] == "issuer-from-file"
    with pytest.raises(subject.ProfileError, match="ASC_KEY_ID, ASC_ISSUER_ID, ASC_KEY_PATH"):
        subject.load_credentials({"ASC_ENV_FILE": str(tmp_path / "missing.env")})


def test_main_reports_errors_without_secrets(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(
        subject, "load_credentials", lambda: {"ASC_KEY_ID": "K", "ASC_ISSUER_ID": "I", "ASC_KEY_PATH": "p"}
    )
    monkeypatch.setattr(subject, "api", lambda _credentials: FakeAPI(certificates=[]))
    assert subject.main([str(tmp_path)]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "Found 0 valid" in captured.err
    monkeypatch.setattr(subject, "api", lambda _credentials: FakeAPI())
    assert subject.main([str(tmp_path)]) == 0
    assert capsys.readouterr().out.splitlines()[0].startswith("HEINZEL_MAC_APP_PROFILE_B64=")


def test_only_one_profile_leaves_the_others_alone(tmp_path):
    api = FakeAPI()
    lines = subject.run(api, tmp_path, now=NOW, only="team.heinzel.apple.share")
    assert [line.split("=")[0] for line in lines] == ["HEINZEL_MAC_SHARE_PROFILE_B64"]
    assert len([call for call in api.calls if call[0] == "POST"]) == 1
    assert not [call for call in api.calls if call[0] == "DELETE"]
