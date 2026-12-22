"""The signed channel file: what is used, and what counts as absent (docs/CHANNEL_FILE.md)."""

import base64
import email.message
import hashlib
import io
import json
import re
import time
import urllib.error
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from heinzel.kernel import EdgeRelease
from heinzel.modules.system import GitHubReleases, _channel_file, _channel_keys, _github, _release_index
from heinzel.modules.system._channel_file import CONTEXT, URL, WHEELS, ChannelFile
from heinzel.services.install._channels import ChannelFileError

pytestmark = pytest.mark.unit


SHARED = Path(__file__).parents[2] / "fixtures/channel_file"


def name_of(key):
    return hashlib.sha256(key.public_key().public_bytes_raw()).hexdigest()[:16]


TEST_KEY = Ed25519PrivateKey.from_private_bytes(bytes(range(32)))
"""For tests only: its bytes are public, and hz never ships it."""
OTHER_KEY = Ed25519PrivateKey.from_private_bytes(bytes(32))
KEYS = {name_of(TEST_KEY): base64.b64encode(TEST_KEY.public_key().public_bytes_raw()).decode()}


def release(version, **changes):
    return {"version": version, "published_at": "2026-12-22T10:00:00Z", "sha256": "a" * 64, **changes}


def accepted(_version, _timeout=None):
    """The acceptance marker of every release in these tests: it names the same wheel."""
    return "a" * 64


def content(*, serial=5, beta="0.9.100", dev="0.9.101.dev3", age=timedelta(0), valid=timedelta(days=7), **changes):
    issued = datetime.now(UTC) - age
    channels = {name: None if v is None else release(v) for name, v in (("beta", beta), ("dev", dev))}
    return {
        "format": 1,
        "project": "heinzel",
        "serial": serial,
        "issued_at": issued.isoformat(),
        "expires_at": (issued + valid).isoformat(),
        "channels": channels,
        **changes,
    }


def signed(payload, *, key=TEST_KEY, name=None, context=CONTEXT):
    return signed_bytes(json.dumps(payload).encode(), key=key, name=name, context=context)


def signed_bytes(data, *, key=TEST_KEY, name=None, context=CONTEXT):
    signature = base64.b64encode(key.sign(context + data)).decode()
    signatures = [{"key": name or name_of(key), "signature": signature}]
    return json.dumps({"payload": base64.b64encode(data).decode(), "signatures": signatures}).encode()


@pytest.fixture
def served(monkeypatch):
    """What github.com serves at the fixed address; an exception is raised instead."""
    answer = {"body": signed(content()), "asked": 0}

    def read_asset(url, _timeout):
        assert url == URL
        answer["asked"] += 1
        if isinstance(answer["body"], Exception):
            raise answer["body"]
        return answer["body"]

    monkeypatch.setattr(_github, "read_asset", read_asset)
    return answer


def reader(tmp_path, keys=KEYS):
    return ChannelFile(_channel_file.REPOSITORY, tmp_path, keys)


def test_a_signed_file_names_the_newest_release_of_each_channel(served, tmp_path):
    found = reader(tmp_path).read(1)
    assert found is not None
    assert found.newest("beta", None, accepted).version == "0.9.100"
    assert found.newest("edge", None, accepted) == EdgeRelease(
        "0.9.101.dev3",
        f"{WHEELS}0.9.101.dev3/heinzel-0.9.101.dev3-py3-none-any.whl",
        "a" * 64,
        datetime(2026, 12, 22, 10, tzinfo=UTC),
    )


def test_unknown_fields_of_a_later_release_side_are_ignored(served, tmp_path):
    served["body"] = with_beta(url="https://example.invalid/evil.whl", profile={})
    found = reader(tmp_path).read(1).newest("beta", None, accepted)
    assert found.wheel == f"{WHEELS}0.9.100/heinzel-0.9.100-py3-none-any.whl"  # hz builds the address itself


def not_found():
    return urllib.error.HTTPError(URL, 404, "Not Found", email.message.Message(), io.BytesIO())


def tampered():
    envelope = json.loads(signed(content()))
    payload = base64.b64decode(envelope["payload"]).replace(b"0.9.100", b"0.9.109")
    return json.dumps({**envelope, "payload": base64.b64encode(payload).decode()}).encode()


def with_beta(**changes):
    return signed(content(channels={"beta": release("0.9.100", **changes), "dev": None}))


@pytest.mark.parametrize(
    "body",
    [
        pytest.param(not_found, id="missing"),
        pytest.param(lambda: OSError("offline"), id="offline"),
        pytest.param(lambda: b"", id="empty"),
        pytest.param(lambda: b"[]", id="no envelope"),
        pytest.param(lambda: b'{"payload": "e30="}', id="no signature"),
        pytest.param(lambda: b'{"payload": "e30=", "signatures": []}', id="nobody signed"),
        pytest.param(
            lambda: b'{"payload": "e30=", "signatures": [{"key": [], "signature": ""}]}', id="an odd key name"
        ),
        pytest.param(lambda: b"[" * 200_000, id="nested too deeply"),
        pytest.param(lambda: b'{"payload": ' + b"[" * 200_000, id="nested too deeply inside"),
        pytest.param(lambda: signed_bytes(b"[" * 100_000), id="a signed payload nested too deeply"),
        pytest.param(tampered, id="changed content"),
        pytest.param(
            lambda: signed(content(), key=OTHER_KEY, name=name_of(TEST_KEY)), id="another key under a known name"
        ),
        pytest.param(lambda: signed(content(), key=OTHER_KEY), id="an unknown key"),
        pytest.param(lambda: signed(content(), context=b""), id="signed for something else"),
        pytest.param(lambda: signed(content(age=timedelta(days=8))), id="expired"),
        pytest.param(lambda: signed(content(age=-timedelta(hours=1))), id="from the future"),
        pytest.param(lambda: signed(content(valid=timedelta(days=15))), id="valid too long"),
        pytest.param(lambda: signed(content(valid=timedelta(0))), id="valid for no time"),
        pytest.param(lambda: signed(content(format=2)), id="another format"),
        pytest.param(lambda: signed(content(project="heinzel-plugins")), id="another project"),
        pytest.param(lambda: signed(content(serial=0)), id="no serial number"),
        pytest.param(lambda: signed(content(serial="6")), id="a serial number as text"),
        pytest.param(lambda: signed(content(beta="0.9.100rc1")), id="a pre-release on Beta"),
        pytest.param(lambda: signed(content(dev="0.9.101-dev.3")), id="not the file form"),
        pytest.param(lambda: signed(content(withdrawn=["0.9.100"])), id="offers what it withdraws"),
        pytest.param(lambda: signed(content(serial=int(time.time()) + 3600)), id="a serial number ahead of the clock"),
        pytest.param(lambda: with_beta(sha256="a" * 63), id="no digest"),
        pytest.param(lambda: with_beta(sha256="A" * 64), id="a digest in capitals"),
        pytest.param(lambda: b" " * (_channel_file.MAX_BYTES + 1), id="too large"),
    ],
)
def test_a_file_that_is_missing_invalid_or_expired_is_refused_and_leaves_no_trace(served, tmp_path, body):
    served["body"] = body()
    with pytest.raises((ChannelFileError, OSError)):
        reader(tmp_path).read(1)
    assert list(tmp_path.rglob("*.json")) == []
    served["body"] = signed(content(serial=1))
    assert reader(tmp_path).read(1) is not None  # a refused file never raises the serial number


def test_an_older_file_or_a_second_one_with_the_same_number_is_refused(served, tmp_path):
    first = served["body"]
    assert reader(tmp_path).read(1) is not None
    assert reader(tmp_path).read(1) is not None  # the same file again
    served["body"] = signed(content(serial=5, dev="0.9.101.dev4"))
    with pytest.raises(ChannelFileError, match="seen with other content"):
        reader(tmp_path).read(1)
    served["body"] = signed(content(serial=6, dev="0.9.101.dev4"))
    assert reader(tmp_path).read(1).newest("edge", None, accepted).version == "0.9.101.dev4"
    served["body"] = first
    with pytest.raises(ChannelFileError, match="serial number 5 is lower than 6"):
        reader(tmp_path).read(1)


def test_a_key_can_be_replaced_while_both_sign(served, tmp_path):
    both = json.loads(served["body"])
    payload = base64.b64decode(both["payload"])
    second = {"key": name_of(OTHER_KEY), "signature": base64.b64encode(OTHER_KEY.sign(CONTEXT + payload)).decode()}
    served["body"] = json.dumps({**both, "signatures": [second, *both["signatures"]]}).encode()
    following = {name_of(OTHER_KEY): base64.b64encode(OTHER_KEY.public_key().public_bytes_raw()).decode()}
    assert reader(tmp_path).read(1) is not None
    assert reader(tmp_path, following).read(1) is not None


SPARE = {name_of(OTHER_KEY): base64.b64encode(OTHER_KEY.public_key().public_bytes_raw()).decode()}


@pytest.mark.parametrize("key", [TEST_KEY, OTHER_KEY])
def test_either_of_the_two_shipped_keys_counts_alone(served, tmp_path, key):
    served["body"] = signed(content(), key=key)
    assert reader(tmp_path, KEYS | SPARE).read(1) is not None


def test_an_older_file_with_one_signature_cut_out_is_refused_after_a_change_of_keys(served, tmp_path):
    """Signed by both keys and still valid: without the old key's signature it passed as the spare key's first file."""
    old = json.loads(signed(content(serial=5)))
    old["signatures"] += json.loads(signed(json.loads(base64.b64decode(old["payload"])), key=OTHER_KEY))["signatures"]
    served["body"] = signed(content(serial=6))
    assert reader(tmp_path).read(1) is not None
    for signatures in (old["signatures"], old["signatures"][1:]):
        served["body"] = json.dumps({**old, "signatures": signatures}).encode()
        for keys in (KEYS | SPARE, SPARE):
            with pytest.raises(ChannelFileError, match="serial number 5 is lower than 6"):
                reader(tmp_path, keys).read(1)
    served["body"] = signed(content(serial=7), key=OTHER_KEY)
    assert reader(tmp_path, SPARE).read(1) is not None


@pytest.mark.parametrize("marker", [None, "", "b" * 64])
def test_a_release_whose_acceptance_names_another_wheel_is_never_taken(served, releases, monkeypatch, marker):
    """Neither the key alone nor write access to the releases alone brings in another wheel."""
    monkeypatch.setattr(releases, "accepted_wheel", lambda _version, timeout: marker)
    for ask in (releases.edge_release, releases.beta_release, lambda t: releases.edge_wheel("0.9.100", t)):
        with pytest.raises(ChannelFileError, match="acceptance names another wheel"):
            ask(1)
    releases.indexed = "0.9.102"
    assert releases.beta_release(1).version == "0.9.102"  # Stable is newer: the file's release is not asked


def test_without_a_key_or_for_another_repository_nothing_is_asked(served, tmp_path):
    assert reader(tmp_path, {}).read(1) is None
    assert ChannelFile("someone/heinzel", tmp_path, KEYS).read(1) is None
    assert served["asked"] == 0


def test_every_shipped_key_is_a_public_key_under_its_own_name_and_never_the_tests():
    for name, key in _channel_keys.KEYS.items():
        raw = base64.b64decode(key, validate=True)
        assert (len(raw), hashlib.sha256(raw).hexdigest()[:16]) == (32, name)
        assert name not in {name_of(TEST_KEY), name_of(OTHER_KEY)}


@pytest.fixture
def releases(served, monkeypatch, tmp_path):
    """The release source with a key; GitHub's API may not be asked, PyPI knows what the test says."""
    monkeypatch.setattr(_channel_keys, "KEYS", KEYS)
    monkeypatch.setattr(_github, "get_json", lambda *_: pytest.fail("the file spends no API request"))
    source = GitHubReleases(_channel_file.REPOSITORY, "edge", tmp_path)
    source.indexed = "0.9.99"

    def newest(_timeout, *, prereleases):
        assert not prereleases  # with a key, only Stable is found without the file
        version = source.indexed
        return None if version is None else EdgeRelease(version, "https://example.invalid", "b" * 64)

    monkeypatch.setattr(source, "_newest_indexed", newest)
    monkeypatch.setattr(source, "accepted_wheel", lambda _version, timeout: "a" * 64)
    return source


@pytest.mark.parametrize(
    ("indexed", "withdrawn", "offers"),
    [
        ("0.9.99", [], ("0.9.100", "0.9.101.dev3")),
        (None, [], ("0.9.100", "0.9.101.dev3")),  # PyPI can't be reached
        ("0.9.102", [], ("0.9.102", "0.9.102")),  # the file fell behind Stable
        ("0.9.102", ["0.9.102"], ("0.9.100", "0.9.101.dev3")),
    ],
)
def test_beta_and_dev_take_the_newer_of_the_file_and_pypi(served, releases, indexed, withdrawn, offers):
    releases.indexed = indexed
    served["body"] = signed(content(withdrawn=withdrawn))
    assert (releases.beta_release(1).version, releases.edge_release(1).version) == offers


def test_dev_takes_betas_candidate_when_it_is_newer_than_the_last_build(served, releases):
    served["body"] = signed(content(dev="0.9.100.dev9"))
    assert releases.edge_release(1).version == "0.9.100"


def test_a_release_is_asked_again_from_the_file_and_a_withdrawn_one_never_installs(served, releases, monkeypatch):
    assert releases.edge_wheel("0.9.100", 1).sha256 == "a" * 64
    monkeypatch.setattr(releases, "accepted_wheel", lambda _version, timeout: None)
    with pytest.raises(ChannelFileError, match="withdrawn"):
        releases.edge_wheel("0.9.100", 1)  # GitHub shows only a draft, so its marker is gone
    served["body"] = signed(content(serial=6, beta=None, withdrawn=["0.9.100"]))
    with pytest.raises(ChannelFileError, match="withdrawn"):
        releases.edge_wheel("0.9.100", 1)
    with pytest.raises(ChannelFileError, match="does not name"):
        releases.edge_wheel("0.9.101.dev2", 1)


@pytest.mark.parametrize(("body", "why"), [(not_found, "it is not there"), (tampered, "no key this version knows")])
def test_a_refused_file_is_never_replaced_by_a_way_that_checks_less(served, releases, monkeypatch, body, why):
    monkeypatch.setattr(releases, "_newest_indexed", lambda *_a, **_k: pytest.fail("nothing else is asked"))
    for ask in (releases.edge_release, releases.beta_release, lambda t: releases.edge_wheel("0.9.100", t)):
        served["body"] = body()
        with pytest.raises(ChannelFileError, match=why):
            ask(1)


def test_proving_an_installed_version_never_reads_the_file(served, releases, tmp_path, monkeypatch):
    monkeypatch.setattr(_release_index.Lookup, "wheel", lambda _self, version, _timeout: ("found", version))
    monkeypatch.setattr(_release_index.Lookup, "edge", lambda _self, _found, version: version)
    assert GitHubReleases(_channel_file.REPOSITORY, signed=False).edge_wheel("0.9.101.dev2", 1) == "0.9.101.dev2"
    assert served["asked"] == 0


def test_the_reader_takes_exactly_what_the_release_side_writes(tmp_path):
    """The bytes `scripts/release_feed.py` must produce, shared by both sides."""
    facts = json.loads((SHARED / "facts.json").read_text(encoding="utf-8"))
    files = {name: (SHARED / f"{name}.json").read_bytes() for name in ("current", "older", "tampered", "future")}
    expected = facts["files"]["current"]
    now, end = (datetime.fromisoformat(expected[key]) for key in ("now", "expires_at"))
    keys = {facts["key_name"]: facts["public_key"]}
    assert (facts["context"].encode(), keys) == (CONTEXT, KEYS)
    made = reader(tmp_path, keys)
    assert made._checked(files["older"], now).channels.dev.version == "0.9.101.dev2"
    found = made._checked(files["current"], now)
    assert found.serial == expected["serial"]
    for name, entry in expected["content"]["channels"].items():
        given = getattr(found.channels, name)
        assert (given.version, given.sha256) == (entry["version"], entry["sha256"])
        assert given.published_at == datetime.fromisoformat(entry["published_at"])
    assert sorted(found.withdrawn) == expected["content"]["withdrawn"]
    made._checked(files["current"], end - timedelta(seconds=1))
    refused = {
        "expired": ("current", end),
        "lower than": ("older", now),
        "no key": ("tampered", now),
        "future": ("future", now),
    }
    for why, (name, moment) in refused.items():
        with pytest.raises(ChannelFileError, match=why):
            made._checked(files[name], moment)


def test_the_document_and_the_reader_agree():
    text = (Path(__file__).parents[3] / "docs/CHANNEL_FILE.md").read_text(encoding="utf-8")
    assert URL in text
    assert CONTEXT.decode().strip() in text
    example = json.loads(re.findall(r"```json\n(.*?)```", text, re.DOTALL)[1])
    known = _channel_file.Channels.model_fields.keys()
    assert example.keys() == known
    assert example["channels"]["beta"].keys() == _channel_file.SignedRelease.model_fields.keys()
