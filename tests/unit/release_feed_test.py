"""The signed file that names the newest Beta and Dev: what it holds, that it only moves forward, and its signature."""

import base64
import hashlib
import importlib.util
import json
import shutil
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec, ed25519

from heinzel.testing import scaled

pytestmark = pytest.mark.unit
ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("release_feed", ROOT / "scripts/release_feed.py")
assert SPEC
assert SPEC.loader
feed = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = feed
SPEC.loader.exec_module(feed)
WORKFLOWS = ROOT / ".github/workflows"
NOW = datetime(2026, 12, 30, 12, tzinfo=UTC)
WHEEL, PROFILE = "b" * 64, "c" * 64


def release(tag, *, accepted=None, draft=False, wheel=WHEEL):
    version = tag.removeprefix("edge-").removeprefix("v")
    assets = [{"name": f"heinzel-{version}-py3-none-any.whl", "digest": f"sha256:{wheel}"}] if wheel else []
    return {"tag_name": tag, "draft": draft, "published_at": "2026-12-29T00:00:00Z", "assets": assets, "ok": accepted}


@pytest.fixture
def chain(monkeypatch):
    real = feed.load_chain()

    def marker(row):
        return None if row["ok"] is None else {"accepted": row["ok"], "profile_sha256": PROFILE}

    monkeypatch.setattr(real, "marker_of", marker)
    return real


def newest(chain, *rows):
    return {name: found and found["version"] for name, found in feed.channels(chain, list(rows)).items()}


def test_beta_is_the_newest_accepted_plain_number_and_dev_the_newest_of_all(chain):
    rows = [
        release("v0.9.99", accepted=True),
        release("v0.9.100", accepted=False),  # it failed: its number stays unused
        release("v0.9.101", accepted=True),
        release("v0.9.102"),  # not judged yet
        release("v0.9.103.dev31"),
        release("v0.9.104", accepted=True, draft=True),  # withdrawn
        release("v0.9.105", accepted=True, wheel=None),
        release("update-channels"),
        release("app-v0.9.109", accepted=True),
    ]
    assert newest(chain, *rows) == {"beta": "0.9.101", "dev": "0.9.103.dev31"}
    assert newest(chain, *reversed(rows)) == {"beta": "0.9.101", "dev": "0.9.103.dev31"}
    assert newest(chain, *rows[:3]) == {"beta": "0.9.101", "dev": "0.9.101"}
    assert newest(chain, release("v0.9.99rc28", accepted=True)) == {"beta": None, "dev": "0.9.99rc28"}
    assert newest(chain) == {"beta": None, "dev": None}


def test_an_entry_binds_the_wheel_and_the_plugins_it_was_accepted_with(chain):
    found = feed.channels(chain, [release("v0.9.101", accepted=True), release("v0.9.102.dev3")])
    assert found["beta"] == {
        "version": "0.9.101",
        "tag": "v0.9.101",
        "accepted": True,
        "published_at": "2026-12-29T00:00:00Z",
        "wheel": {
            "url": f"https://github.com/{chain.REPOSITORY}/releases/download/v0.9.101/heinzel-0.9.101-py3-none-any.whl",
            "sha256": WHEEL,
        },
        "profile": {
            "url": f"https://github.com/{chain.PLUGINS}/releases/download/app-v0.9.101/standard.json",
            "sha256": PROFILE,
        },
    }
    assert (found["dev"]["accepted"], found["dev"]["profile"]) == (False, None)


def test_versions_sort_as_pep_440_does():
    from packaging.version import Version

    tags = ["v0.9.99rc2", "v0.9.99rc10", "v0.9.99", "v0.9.100.dev2", "v0.9.100.dev31", "v0.9.100", "v0.10.0"]
    mixed = [*tags[3:], *tags[:3]]
    assert sorted(mixed, key=feed.order) == tags == sorted(tags, key=lambda tag: Version(tag[1:]))
    with pytest.raises(feed.FeedError, match="no version tag"):
        feed.order("v1.0")


def some(tag):
    return {"tag": tag, "version": tag[1:]}


def payload(found=None, before=None, now=NOW, withdrawn=lambda _: False):
    return feed.build(found or {"beta": some("v0.9.101"), "dev": some("v0.9.101")}, before, now, withdrawn)


def test_the_payload_rises_and_expires():
    first = json.loads(payload())
    assert first["schema"] == 1
    assert first["serial"] == int(NOW.timestamp())
    assert datetime.fromisoformat(first["expires_at"]) - datetime.fromisoformat(first["issued_at"]) == feed.VALID
    later = json.loads(payload(before=first, now=NOW + timedelta(seconds=1)))
    assert later["serial"] > first["serial"]
    with pytest.raises(feed.FeedError, match="not older than"):
        payload(before=first)


@pytest.mark.parametrize("beta", [some("v0.9.100"), None])
def test_a_channel_goes_back_only_when_its_release_was_withdrawn(beta):
    before = json.loads(payload())
    later = NOW + timedelta(hours=1)
    found = {"beta": beta, "dev": some("v0.9.102")}
    with pytest.raises(feed.FeedError, match=r"beta would go back from 0\.9\.101, which is still published"):
        payload(found, before, later)
    asked = []
    assert json.loads(payload(found, before, later, lambda tag: not asked.append(tag)))["channels"] == found
    assert asked == ["v0.9.101"]


def raw(key):
    return key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)


def pem(tmp_path, key):
    path = tmp_path / "key.pem"
    path.write_bytes(
        key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    )
    return path


def read_as_a_client(data, public):
    """The first of the client's rules, as the module's text says it."""
    document = json.loads(data)
    signed = base64.b64decode(document["payload"], validate=True)
    (signature,) = document["signatures"]
    assert signature["key"] == hashlib.sha256(public).hexdigest()[:16]
    verifier = ed25519.Ed25519PublicKey.from_public_bytes(public)
    verifier.verify(base64.b64decode(signature["signature"], validate=True), b"heinzel update channels v1\n" + signed)
    return json.loads(signed)


@pytest.fixture
def openssl():
    """OpenSSL 3 or newer, as on the hosted runner; macOS's own LibreSSL can't sign Ed25519."""
    path = shutil.which("openssl")
    version = subprocess.check_output([path, "version"], text=True, timeout=scaled(10)) if path else ""
    if not version.startswith("OpenSSL ") or version.split()[1].startswith(("0.", "1.")):
        pytest.skip("needs OpenSSL 3")


@pytest.mark.usefixtures("openssl")
def test_a_client_accepts_the_file_and_no_changed_byte(tmp_path):
    key = ed25519.Ed25519PrivateKey.generate()  # made here, used once; no real key exists
    source, target = tmp_path / "payload.json", tmp_path / "channels.json"
    source.write_bytes(payload())
    assert feed.main(["sign", str(source), str(pem(tmp_path, key)), str(target)]) == 0
    assert read_as_a_client(target.read_bytes(), raw(key)) == json.loads(source.read_bytes())
    document = json.loads(target.read_bytes())
    changed = base64.b64decode(document["payload"]).replace(b"0.9.101", b"0.9.100")
    document["payload"] = base64.b64encode(changed).decode()
    with pytest.raises(InvalidSignature):
        read_as_a_client(json.dumps(document), raw(key))


@pytest.mark.usefixtures("openssl")
def test_only_a_payload_and_only_an_ed25519_key_signs(tmp_path, capsys):
    source = tmp_path / "payload.json"
    source.write_text('{"schema": 1}')
    key = pem(tmp_path, ed25519.Ed25519PrivateKey.generate())
    assert feed.main(["sign", str(source), str(key), str(tmp_path / "out")]) == 1
    source.write_bytes(payload())
    key = pem(tmp_path, ec.generate_private_key(ec.SECP256R1()))
    assert feed.main(["sign", str(source), str(key), str(tmp_path / "out")]) == 1
    assert "no Ed25519 key" in capsys.readouterr().err
    assert not (tmp_path / "out").exists()


def test_the_build_command_reads_the_published_file_and_writes_the_next(tmp_path, monkeypatch, chain, capsys):
    before = json.dumps({"payload": base64.b64encode(payload()).decode(), "signatures": []}).encode()
    rows = [release("v0.9.101", accepted=True), release("v0.9.102", accepted=True)]
    answers = {f"releases/tags/{feed.RELEASE}": {"assets": [{"name": feed.NAME}]}}
    fake = SimpleNamespace(**vars(chain))
    fake.get, fake.releases, fake.fetch = answers.get, lambda _: rows, {feed.ADDRESS: before}.__getitem__
    monkeypatch.setattr(feed, "load_chain", lambda: fake)
    monkeypatch.setattr(feed, "datetime", SimpleNamespace(now=lambda _: NOW + timedelta(hours=1)))
    out = tmp_path / "payload.json"
    assert feed.main(["build", str(out)]) == 0
    assert json.loads(out.read_bytes())["channels"]["beta"]["version"] == "0.9.102"
    rows.clear()  # an empty list of releases is no reason to empty the file
    answers |= {"releases/tags/v0.9.101": {"tag_name": "v0.9.101"}}
    assert feed.main(["build", str(out)]) == 1
    assert "would go back" in capsys.readouterr().err
    assert feed.main(["build"]) == 2


def test_only_the_sign_job_sees_the_key_and_it_stays_dark_without_beta():
    data = yaml.safe_load((WORKFLOWS / "channel-file.yml").read_text(encoding="utf-8"))
    build, sign = data["jobs"]["build"], data["jobs"]["sign"]
    assert "contains(vars.RELEASE_CHANNELS, 'beta')" in build["if"]
    assert "github.ref == 'refs/heads/main'" in build["if"]
    assert sign["needs"] == "build"  # skipped with it
    assert sign["runs-on"] == "ubuntu-24.04"
    assert sign["environment"] == "release-channel"
    assert "secrets." not in str(build)
    holders = [step for step in sign["steps"] if "secrets." in str(step)]
    assert [step["name"] for step in holders] == ["Sign the payload"]
    assert "setup-uv" not in str(sign)  # nothing is installed beside the key
    named = {
        path.name
        for path in WORKFLOWS.glob("*.yml")
        for job in yaml.safe_load(path.read_text(encoding="utf-8"))["jobs"].values()
        if job.get("environment") == "release-channel"
    }
    assert named == {"channel-file.yml"}


@pytest.mark.parametrize(("workflow", "after"), [("release-tail.yml", "verdict"), ("promote.yml", "promote")])
def test_the_file_is_written_after_an_accepted_verdict_and_after_a_promotion(workflow, after):
    job = yaml.safe_load((WORKFLOWS / workflow).read_text(encoding="utf-8"))["jobs"]["channel-file"]
    assert job["uses"] == "./.github/workflows/channel-file.yml"
    assert job["needs"] == after
    assert f"needs.{after}.result == 'success' && contains(vars.RELEASE_CHANNELS, 'beta')" in job["if"]
