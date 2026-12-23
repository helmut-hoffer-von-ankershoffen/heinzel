"""The signed channel file: what is used, and what counts as absent (docs/CHANNEL_FILE.md)."""

import base64
import contextlib
import email.message
import hashlib
import io
import json
import re
import threading
import time
import urllib.error
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from heinzel import __version__
from heinzel._adapter_system import SYSTEM_CLOCK
from heinzel.kernel import WheelRelease
from heinzel.modules.system import GitHubReleases, _channel_file, _channel_keys, _github, _release_index
from heinzel.modules.system._channel_file import CONTEXT, OWN_URL, URL, WHEELS, ChannelFile
from heinzel.services.install._channels import ChannelFileError
from heinzel.testing import scaled
from tests.fixtures.local_http import LoopbackThreadingHTTPServer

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
    """What github.com serves (`body`) and our own address (`own`, not live here); an exception is raised instead."""
    answer = {"body": signed(content()), "asked": 0, "own": urllib.error.URLError("not live"), "own_asked": 0}

    def read_own(url, _timeout, limit):
        assert (url, limit) == (OWN_URL, _channel_file.MAX_BYTES)
        answer["own_asked"] += 1
        if isinstance(answer["own"], Exception):
            raise answer["own"]
        return answer["own"]

    monkeypatch.setattr(_github, "read_unredirected", read_own)
    monkeypatch.setattr(_channel_file, "_ACCEPTED", {})
    monkeypatch.setattr(_channel_file, "_LAST", {})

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
    assert found.newest("dev", None, accepted) == WheelRelease(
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


DAMAGE = {
    "half a file": b'{"serial": 5, "sha',
    "another shape": b"[5]",
    "no number": b'{"serial": "5", "sha256": "a"}',
    "no text": b"\xff\xfe\x00",
    "nested too deeply": b"[" * 100_000,
}


@pytest.mark.parametrize("damage", DAMAGE.values(), ids=DAMAGE)
def test_a_damaged_number_refuses_every_file_until_a_person_starts_again(served, tmp_path, damage):
    """It counted as nothing seen, so an older file passed for new."""
    served["body"] = signed(content(serial=6))
    assert reader(tmp_path).read(1).serial == 6
    _channel_file._LAST.clear()
    note = tmp_path / "release-index" / _channel_file.SEEN
    note.write_bytes(damage)
    served["body"] = signed(content(serial=5))
    assert reader(tmp_path).problem == "damaged"
    with pytest.raises(ChannelFileError, match="can't read which signed release list it used last"):
        reader(tmp_path).read(1)
    with _channel_file.by_hand("look"):
        assert reader(tmp_path).read(1).serial == 5  # the plan of a person's update
    assert reader(tmp_path).problem == "damaged"  # changed nothing
    assert _channel_file._LAST == {}  # and nothing else goes by what it saw
    with _channel_file.by_hand("start"):
        assert reader(tmp_path).read(1).serial == 5
    assert reader(tmp_path).problem is None
    assert len(list(note.parent.glob(f"{_channel_file.SEEN}.damaged-*"))) == 1  # the old note stays beside it
    served["body"] = signed(content(serial=4))
    with pytest.raises(ChannelFileError, match="serial number 4 is lower than 5"):
        reader(tmp_path).read(1)


@pytest.mark.parametrize("how", [None, "look", "start"])
def test_a_number_that_cannot_be_read_now_refuses_also_by_hand_and_names_the_file(served, tmp_path, monkeypatch, how):
    """The number may be fine: put aside, an older file would pass for new."""
    monkeypatch.setenv("HOME", str(tmp_path))
    note = tmp_path / "release-index" / _channel_file.SEEN
    note.mkdir(parents=True)  # no file that can be read, for every user
    asked = contextlib.nullcontext() if how is None else _channel_file.by_hand(how)
    refused = pytest.raises(ChannelFileError, match=r"used last \(~/release-index/channels-seen\.json: .*Try again")
    with asked, refused:
        reader(tmp_path).read(1)
    assert note.is_dir()
    assert "~/release-index/channels-seen.json" in reader(tmp_path).problem


def test_a_new_start_without_a_usable_file_changes_nothing(served, tmp_path):
    note = tmp_path / "release-index" / _channel_file.SEEN
    note.parent.mkdir()
    note.write_text("damaged")
    served["body"] = tampered()
    with _channel_file.by_hand("start"), pytest.raises(ChannelFileError):
        reader(tmp_path).read(1)
    assert note.read_text() == "damaged"


def test_an_older_file_or_a_second_one_with_the_same_number_is_refused(served, tmp_path):
    first = served["body"]
    assert reader(tmp_path).read(1) is not None
    assert reader(tmp_path).read(1) is not None  # the same file again
    served["body"] = signed(content(serial=5, dev="0.9.101.dev4"))
    with pytest.raises(ChannelFileError, match="seen with other content"):
        reader(tmp_path).read(1)
    served["body"] = signed(content(serial=6, dev="0.9.101.dev4"))
    assert reader(tmp_path).read(1).newest("dev", None, accepted).version == "0.9.101.dev4"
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
    for ask in (releases.dev_release, releases.beta_release, lambda t: releases.release_wheel("0.9.100", t)):
        with pytest.raises(ChannelFileError, match="acceptance names another wheel"):
            ask(1)
    releases.indexed = "0.9.102"
    assert releases.beta_release(1).version == "0.9.102"  # Stable is newer: the file's release is not asked


def test_without_a_key_or_for_another_repository_nothing_is_asked(served, tmp_path):
    assert reader(tmp_path, {}).read(1) is None
    assert ChannelFile("someone/heinzel", tmp_path, KEYS).read(1) is None
    assert (served["asked"], served["own_asked"]) == (0, 0)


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
    source = GitHubReleases(_channel_file.REPOSITORY, "dev", tmp_path)
    source.indexed = "0.9.99"

    def newest(_timeout, *, prereleases):
        assert not prereleases  # with a key, only Stable is found without the file
        version = source.indexed
        return None if version is None else WheelRelease(version, "https://example.invalid", "b" * 64)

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
    assert (releases.beta_release(1).version, releases.dev_release(1).version) == offers


def test_dev_takes_betas_candidate_when_it_is_newer_than_the_last_build(served, releases):
    served["body"] = signed(content(dev="0.9.100.dev9"))
    assert releases.dev_release(1).version == "0.9.100"


def test_who_waits_a_minimum_age_gets_an_earlier_release_from_the_file(served, releases):
    """The file named the newest one alone, so each release started a wait set by hand anew."""
    now = datetime.now(UTC)
    moments = {"0.9.101rc8": 3, "0.9.101rc5": 6, "0.9.100": 7, "0.9.101.dev1": 12}
    older = [release(v, published_at=(now - timedelta(hours=h)).isoformat()) for v, h in moments.items()]
    served["body"] = signed(content(beta=None, dev="0.9.101rc11", earlier=older))
    until = now - timedelta(hours=6)
    assert releases.older_release("dev", "0.9.101rc11", until, 1).version == "0.9.101rc5"
    assert releases.older_release("dev", "0.9.101rc5", until, 1).version == "0.9.101.dev1"
    assert releases.older_release("beta", "0.9.101", until, 1).version == "0.9.100"
    assert releases.older_release("dev", "0.9.101rc11", now - timedelta(hours=13), 1) is None
    assert releases.dev_release(1).version == "0.9.101rc11"  # who doesn't wait gets the newest, as before
    assert releases.release_wheel("0.9.101rc5", 1).sha256 == "a" * 64  # asked again just before it installs
    served["body"] = signed(content(serial=6, beta=None, dev="0.9.101rc11", earlier=older, withdrawn=["0.9.101rc5"]))
    with pytest.raises(ChannelFileError, match="a withdrawn version is offered"):
        releases.dev_release(1)


def test_a_release_is_asked_again_from_the_file_and_a_withdrawn_one_never_installs(served, releases, monkeypatch):
    assert releases.release_wheel("0.9.100", 1).sha256 == "a" * 64
    monkeypatch.setattr(releases, "accepted_wheel", lambda _version, timeout: None)
    with pytest.raises(ChannelFileError, match="withdrawn"):
        releases.release_wheel("0.9.100", 1)  # GitHub shows only a draft, so its marker is gone
    served["body"] = signed(content(serial=6, beta=None, withdrawn=["0.9.100"]))
    with pytest.raises(ChannelFileError, match="withdrawn"):
        releases.release_wheel("0.9.100", 1)
    with pytest.raises(ChannelFileError, match="does not name"):
        releases.release_wheel("0.9.101.dev2", 1)


@pytest.mark.parametrize(("body", "why"), [(not_found, "it is not there"), (tampered, "no key this version knows")])
def test_a_refused_file_is_never_replaced_by_a_way_that_checks_less(served, releases, monkeypatch, body, why):
    monkeypatch.setattr(releases, "_newest_indexed", lambda *_a, **_k: pytest.fail("nothing else is asked"))
    for ask in (releases.dev_release, releases.beta_release, lambda t: releases.release_wheel("0.9.100", t)):
        served["body"] = body()
        with pytest.raises(ChannelFileError, match=why):
            ask(1)


def test_proving_an_installed_version_never_reads_the_file(served, releases, tmp_path, monkeypatch):
    monkeypatch.setattr(_release_index.Lookup, "wheel", lambda _self, version, _timeout: ("found", version))
    monkeypatch.setattr(_release_index.Lookup, "bound", lambda _self, _found, version: version)
    assert GitHubReleases(_channel_file.REPOSITORY, signed=False).release_wheel("0.9.101.dev2", 1) == "0.9.101.dev2"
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
    assert OWN_URL in text
    assert CONTEXT.decode().strip() in text
    example = json.loads(re.findall(r"```json\n(.*?)```", text, re.DOTALL)[1])
    known = _channel_file.Channels.model_fields.keys()
    assert example.keys() == known
    assert example["channels"].keys() == _channel_file.SignedChannels.model_fields.keys()
    assert example["channels"]["beta"].keys() == _channel_file.SignedRelease.model_fields.keys()
    assert example["channels"]["beta"]["mac"].keys() == _channel_file.SignedApp.model_fields.keys()
    assert example["channels"]["beta"]["mac"]["archives"].keys() == _channel_file.SignedArchives.model_fields.keys()


# Two addresses


def test_our_own_address_comes_first_and_a_good_file_there_is_all_that_is_asked(served, tmp_path):
    served["own"] = signed(content(serial=9, dev="0.9.101.dev9"))
    assert reader(tmp_path).read(1).channels.dev.version == "0.9.101.dev9"
    assert (served["own_asked"], served["asked"]) == (1, 0)


@pytest.mark.parametrize(
    "own",
    [
        pytest.param(not_found, id="missing"),
        pytest.param(tampered, id="changed content"),
        pytest.param(
            lambda: urllib.error.HTTPError(OWN_URL, 301, "Moved", email.message.Message(), io.BytesIO()), id="redirect"
        ),
        pytest.param(lambda: OSError("offline"), id="offline"),
        pytest.param(lambda: b"<html>", id="a page"),
        pytest.param(lambda: signed(content(age=timedelta(days=8))), id="expired"),
        pytest.param(lambda: signed(content(), key=OTHER_KEY), id="an unknown key"),
        pytest.param(lambda: b" " * (_channel_file.MAX_BYTES + 1), id="too large"),
    ],
)
def test_nothing_at_our_own_address_ever_blocks_githubs(served, tmp_path, own):
    served["own"] = own()
    assert reader(tmp_path).read(1).serial == 5


def test_an_older_file_at_one_address_is_passed_over_without_a_word(served, tmp_path):
    served["own"] = signed(content(serial=6))
    made = reader(tmp_path)
    assert made.read(1).serial == 6
    served["own"], served["body"] = signed(content(serial=5)), served["own"]  # that copy is a minute behind
    assert made.read(1).serial == 6
    served["body"] = signed(content(serial=4))
    with pytest.raises(ChannelFileError, match="serial number 5 is lower than 6"):
        made.read(1)


def test_a_file_that_should_have_been_renewed_is_compared_and_the_higher_number_wins(served, tmp_path):
    """Whoever holds our address can serve a valid old file; GitHub's shows it within a day, not at its expiry."""
    served["own"] = signed(content(serial=5, age=timedelta(hours=25)))
    served["body"] = signed(content(serial=6, dev="0.9.101.dev4"))
    assert reader(tmp_path).read(1).serial == 6
    served["own"], served["body"] = signed(content(serial=7, age=timedelta(hours=25))), served["body"]
    assert reader(tmp_path).read(1).serial == 7


@pytest.fixture
def server():
    """A real server on this computer: `/slow` sends a byte at a time for ever, `/moved` redirects to `/file`."""
    stop = threading.Event()
    asked = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            asked.append((self.path, self.headers["User-Agent"]))
            if self.path == "/moved":
                self.send_response(301)
                self.send_header("Location", "/file")
                self.end_headers()
                return
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"x" * 50)
            while self.path == "/slow" and not stop.wait(scaled(0.02)):
                try:
                    self.wfile.write(b"x")
                except OSError:
                    return

        def log_message(self, *_args):
            pass

    made = LoopbackThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=made.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{made.server_port}", asked
    stop.set()
    made.shutdown()
    made.server_close()
    thread.join()


def test_our_own_address_is_read_without_following_a_redirect(server):
    url, asked = server
    assert len(_github.read_unredirected(f"{url}/file", 5, 10)) == 11
    with pytest.raises(urllib.error.HTTPError) as caught:
        _github.read_unredirected(f"{url}/moved", 5, 10)
    caught.value.close()
    assert asked == [("/file", f"heinzel/{__version__}"), ("/moved", f"heinzel/{__version__}")]


def test_a_server_that_sends_slowly_for_ever_is_given_up_after_one_limit(server, monkeypatch):
    """Each piece came within the connection's timeout, so the whole read had no end."""
    monkeypatch.setattr(_github, "WHOLE_READ", 0.3)
    url = f"{server[0]}/slow"
    with pytest.raises(TimeoutError):
        _github.read_unredirected(url, 5, _channel_file.MAX_BYTES)
    limit = SYSTEM_CLOCK.deadline(scaled(5))
    while url in _github._reading and SYSTEM_CLOCK.monotonic() < limit:
        SYSTEM_CLOCK.sleep(0.01)
    assert url not in _github._reading  # the read in the background ended as well


def test_an_address_that_still_hangs_is_not_asked_a_second_time(monkeypatch):
    monkeypatch.setattr(_github, "_reading", {OWN_URL: (SYSTEM_CLOCK.monotonic() - 1, Future())})
    with pytest.raises(TimeoutError):
        _github._within(OWN_URL, lambda: pytest.fail("asked again"))


def test_who_reads_the_same_file_meanwhile_gets_the_same_answer():
    """Two checks of one server at the same moment: the second failed as if the address hung."""
    go, asked = threading.Event(), []

    def ask():
        asked.append(1)
        assert go.wait(scaled(5))
        return b"file"

    with ThreadPoolExecutor(4) as pool:
        reads = [pool.submit(_github._within, OWN_URL, ask) for _ in range(4)]
        limit = SYSTEM_CLOCK.deadline(scaled(5))
        while not all(read.running() for read in reads) and SYSTEM_CLOCK.monotonic() < limit:
            SYSTEM_CLOCK.sleep(0.005)
        SYSTEM_CLOCK.sleep(0.05)
        go.set()
        assert [read.result(scaled(5)) for read in reads] == [b"file"] * 4
    assert asked == [1]
    assert _github._within(OWN_URL, lambda: b"next") == b"next"


# Stable, the Mac app and our plugins


def app_of(version, **changes):
    archives = {
        "native": {"name": f"heinzel-desktop-swift-{version}-darwin-arm64.tar.gz", "sha256": "c" * 64, "size": 7},
        "electron": {"name": f"heinzel-desktop-{version}-darwin-arm64.tar.gz", "sha256": "d" * 64, "size": 8},
    }
    archives["native"] |= changes.pop("native", {})
    return {
        "commit": "e" * 40,
        "source_ref": "refs/heads/main",
        "run_id": 1,
        "attempt": 1,
        "archives": archives,
    } | changes


CLOCK = {"heinzel-clock": {"version": "0.9.18", "sha256": "f" * 64}}


@pytest.mark.parametrize(
    "changes",
    [
        {"mac": app_of("0.9.99")},
        {"mac": app_of("0.9.100", native={"name": "../evil.tar.gz"})},
        {"mac": app_of("0.9.100", native={"size": 0})},
        {"mac": app_of("0.9.100", native={"size": 256 * 1024 * 1024 + 1})},
        {"mac": app_of("0.9.100", source_ref="refs/heads/other")},
        {"mac": app_of("0.9.100", source_ref="refs/tags/v0.9.99")},
        {"plugins": {"heinzel-clock": {"version": "0.9.18rc1", "sha256": "f" * 64}}},
        {"plugins": {"clock": {"version": "0.9.18", "sha256": "f" * 64}}},
        {"plugins": {"heinzel-clock": {"version": "0.9.18"}}},
    ],
)
def test_an_app_or_a_plugin_that_does_not_fit_makes_the_file_unusable(served, tmp_path, changes):
    served["body"] = with_beta(**changes)
    with pytest.raises(ChannelFileError, match="its content does not fit"):
        reader(tmp_path).read(1)


@pytest.mark.parametrize("changes", [{"stable": release("0.9.100rc1")}, {"stable": release("0.9.90")}])
def test_stable_is_a_plain_version_that_was_not_withdrawn(served, tmp_path, changes):
    channels = {"beta": None, "dev": None, **changes}
    served["body"] = signed(content(channels=channels, withdrawn=["0.9.90"]))
    with pytest.raises(ChannelFileError, match="does not fit"):
        reader(tmp_path).read(1)


def test_the_app_is_named_by_version_and_flavor_and_never_for_a_build(served, tmp_path):
    channels = {
        "beta": release("0.9.100", mac=app_of("0.9.100", source_ref="refs/tags/v0.9.100")),
        "dev": release("0.9.101.dev3", mac=app_of("0.9.101.dev3")),
    }
    served["body"] = signed(content(channels=channels))
    made = reader(tmp_path)
    assert made.app("0.9.100", "native", 1).sha256 == "c" * 64
    assert made.app("0.9.100", "electron", 1).size == 8
    assert (made.app("0.9.101.dev3", "native", 1), made.app("0.9.99", "native", 1)) == (None, None)
    served["body"] = OSError("offline")
    assert made.app("0.9.100", "native", 1) is None  # the installer proves the release itself


def test_the_largest_app_is_the_installers_own_limit():
    from heinzel.heads._desktop_archive import MAX_ARCHIVE_BYTES

    assert MAX_ARCHIVE_BYTES == _channel_file.MAX_ARCHIVE_BYTES


def shared(tmp_path, monkeypatch):
    """The reader at the moment `full.json` was written."""
    facts = json.loads((SHARED / "facts-full.json").read_text(encoding="utf-8"))
    written = datetime.fromisoformat(facts["now"])
    made = reader(tmp_path)
    found = made._checked((SHARED / "full.json").read_bytes(), written)
    monkeypatch.setattr(made, "read", lambda _timeout: found)
    # A day later the file is due, and this would test the date instead of the reader.
    monkeypatch.setattr(_channel_file.Channels, "due", lambda file: written - file.issued_at >= _channel_file.RENEWED)
    return made, found, facts["content"]


def test_the_reader_takes_the_full_file_the_release_side_writes(tmp_path, monkeypatch):
    made, found, said = shared(tmp_path, monkeypatch)
    for channel in ("stable", "dev"):
        entry, given = said["channels"][channel], getattr(found.channels, channel)
        assert given.model_dump(mode="json", exclude={"published_at"}, exclude_none=True) == {
            key: value for key, value in entry.items() if key != "published_at"
        }
    assert found.channels.beta is None
    slack = said["channels"]["stable"]["plugins"]["heinzel-slack"]
    for channel in ("stable", "beta"):  # nothing on Beta: it follows Stable, and so do its plugins
        assert made.plugins(channel, 1)["heinzel-slack"].model_dump() == slack
    assert made.plugins("dev", 1) == {}  # its release names no plugins: the package index is asked
    assert made.stable(1, lambda: pytest.fail("the file says it"))[0] == "0.9.99"


def with_stable(version="0.9.99", **changes):
    channels = {"beta": release("0.9.100"), "dev": None, "stable": release(version, **changes)}
    return signed(content(channels=channels))


def test_stable_learns_from_the_file_first_and_from_github_without_one(served, monkeypatch, tmp_path):
    monkeypatch.setattr(_channel_keys, "KEYS", KEYS)
    monkeypatch.setattr(
        _github,
        "latest_release_url",
        lambda repository, _timeout: f"https://github.com/{repository}/releases/tag/v0.9.98",
    )
    source = GitHubReleases(_channel_file.REPOSITORY, "stable", tmp_path)
    served["body"] = with_stable()
    page = f"https://github.com/{_channel_file.REPOSITORY}/releases/tag/v0.9.99"
    assert source.latest(1) == ("0.9.99", page)
    for body in (signed(content()), tampered(), OSError("offline")):  # says nothing of Stable, or can't be used
        served["body"] = body
        assert source.latest(1)[0] == "0.9.98"


OLD = timedelta(hours=25)


def aged(age, version="0.9.99", **changes):
    channels = {"beta": None, "dev": None, "stable": release(version, plugins=CLOCK)}
    return signed(content(channels=channels, age=age, **changes))


@pytest.mark.parametrize(
    ("age", "listed", "withdrawn", "expected"),
    [
        (timedelta(0), "0.9.100", [], "0.9.99"),  # renewed: nobody else is asked
        (OLD, "0.9.100", [], "0.9.100"),
        (OLD, "0.9.98", [], "0.9.99"),
        (OLD, "0.9.100", ["0.9.100"], "0.9.99"),
        (OLD, None, [], "0.9.99"),  # nobody else answers
    ],
)
def test_a_file_nobody_renews_hides_nothing_newer(  # noqa: PLR0913, PLR0917 - one row each
    served, releases, monkeypatch, tmp_path, age, listed, withdrawn, expected
):
    served["body"] = aged(age, withdrawn=withdrawn)
    releases.indexed = listed
    asked = []

    def latest(repository, _timeout):
        asked.append(repository)
        if listed is None:
            raise OSError
        return f"https://github.com/{repository}/releases/tag/v{listed}"

    monkeypatch.setattr(_github, "latest_release_url", latest)
    monkeypatch.setattr(_github, "get_json", lambda *_: (_ for _ in ()).throw(OSError()))
    stable = GitHubReleases(_channel_file.REPOSITORY, "stable", tmp_path)
    assert stable.latest(1)[0] == expected
    assert bool(asked) is (age == OLD)
    assert releases.beta_release(1).version == releases.dev_release(1).version == expected
    assert bool(stable.named_plugins(1)) is (age != OLD)  # due: the package index is asked for every plugin


def test_with_stable_in_the_file_the_package_index_is_not_asked_and_a_marker_only_once(served, releases, monkeypatch):
    served["body"] = with_stable()
    asked = []
    monkeypatch.setattr(releases, "_newest_indexed", lambda *_a, **_k: pytest.fail("the file says it"))
    monkeypatch.setattr(releases, "accepted_wheel", lambda version, timeout: asked.append(version) or "a" * 64)
    for _ in range(3):
        assert releases.dev_release(1).version == releases.beta_release(1).version == "0.9.100"
    assert asked == ["0.9.100"]
    releases.release_wheel("0.9.100", 1)
    assert asked == ["0.9.100"] * 2  # installing always asks


def test_a_file_whose_stable_no_marker_confirms_leaves_stable_to_the_package_index(served, releases, monkeypatch):
    served["body"] = with_stable("0.9.102")
    releases.indexed = "0.9.101"
    monkeypatch.setattr(releases, "accepted_wheel", lambda version, timeout: None)
    assert releases.beta_release(1).version == "0.9.101"


def test_the_plugin_check_uses_the_file_the_release_check_just_read(served, releases):
    served["body"] = signed(content(channels={"beta": None, "dev": release("0.9.101", plugins=CLOCK)}))
    assert releases.dev_release(1).version == "0.9.101"
    assert releases.named_plugins(1) == {"heinzel-clock": ("0.9.18", "f" * 64)}
    assert served["asked"] == 1
