"""The writing side of the channel file: what it names, that it only moves forward, and the exact signed bytes."""

import base64
import hashlib
import importlib.util
import io
import json
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec, ed25519

from heinzel.testing import process_hang

pytestmark = pytest.mark.unit
ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("release_feed", ROOT / "scripts/release_feed.py")
assert SPEC
assert SPEC.loader
feed = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = feed
SPEC.loader.exec_module(feed)
WORKFLOWS = ROOT / ".github/workflows"
SHARED = ROOT / "tests/fixtures/channel_file"
"""Read by hz's own reader too (channel_file_test.py): change it only together with that side."""
FACTS = json.loads((SHARED / "facts.json").read_text(encoding="utf-8"))
NOW = datetime(2026, 12, 30, 12, tzinfo=UTC)
WHEEL = "b" * 64


class TestKey:
    """A key made of public bytes; no real key exists."""

    __test__ = False

    def __init__(self, private):
        self.private = ed25519.Ed25519PrivateKey.from_private_bytes(private)
        self.public = self.private.public_key().public_bytes_raw()

    def sign(self, message):
        return self.private.sign(message)

    def verify(self, signature, message):
        try:
            self.private.public_key().verify(signature, message)
        except InvalidSignature:
            return False
        return True


def pem(folder, key):
    path = folder / "channel.pem"
    path.write_bytes(
        key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    )
    return path


KEY = TestKey(bytes.fromhex(FACTS["private_key_hex"]))


# ------------------------------------------------------------------------------------------------ the shared files
@pytest.mark.parametrize("name", ["current", "older", "future"])
def test_the_shared_file_is_exactly_what_this_side_writes(name):
    facts = FACTS["files"][name]
    now = datetime.fromisoformat(facts["now"])
    written = feed.finish(facts["content"], KEY, None, now)
    assert written == (SHARED / f"{name}.json").read_bytes()  # Ed25519 signs the same bytes the same way every time
    payload = json.loads(feed.opened(written)[0])
    assert (payload["format"], payload["project"]) == (1, "heinzel")
    assert (payload["serial"], payload["expires_at"]) == (facts["serial"], facts["expires_at"])
    assert datetime.fromisoformat(payload["expires_at"]) - datetime.fromisoformat(payload["issued_at"]) == feed.VALID
    assert FACTS["context"].encode() == feed.CONTEXT
    assert (base64.b64encode(KEY.public).decode(), feed.key_name(KEY.public)) == (
        FACTS["public_key"],
        FACTS["key_name"],
    )


def test_nothing_is_signed_on_top_of_a_changed_or_foreign_file():
    facts = FACTS["files"]["current"]
    for document, key in (("tampered", KEY), ("current", TestKey(bytes(32)))):
        with pytest.raises(feed.FeedError, match="not signed by this key"):
            feed.finish(facts["content"], key, (SHARED / f"{document}.json").read_bytes(), NOW)


# ------------------------------------------------------------------------------------------------ what it names
def release(tag, *, accepted=True, draft=False, prerelease=True):
    row = {"tag_name": tag, "draft": draft, "prerelease": prerelease, "published_at": "2026-12-29T00:00:00Z"}
    wheel = {"name": f"heinzel-{tag[1:]}-py3-none-any.whl", "digest": f"sha256:{WHEEL}"}
    return row | {"ok": accepted, "assets": [wheel]}


@pytest.fixture
def chain(monkeypatch):
    real = feed.load_chain()

    def marker(row):
        told = {"schema": 1, "version": row["tag_name"][1:], "wheel_sha256": row.get("told", WHEEL)}
        return None if row["ok"] is None else told | {"accepted": row["ok"]}

    monkeypatch.setattr(real, "marker_of", marker)
    monkeypatch.setattr(real, "accepting_run", lambda *_: 7)
    monkeypatch.setattr(feed, "verify_wheel", lambda *_: None)
    return real


def newest(chain, *rows, stable="0.9.99"):
    return {name: offer and offer["version"] for name, offer in feed.channels(chain, list(rows), stable).items()}


def test_each_channel_names_its_newest_accepted_release_above_stable(chain):
    rows = [
        release("v0.9.99", prerelease=False),
        release("v0.9.100", accepted=False),  # it failed: its number stays unused
        release("v0.9.101"),
        release("v0.9.102", accepted=None),  # not judged yet
        release("v0.9.103.dev31"),
        release("v0.9.103.dev32", accepted=None),
        release("v0.9.104", draft=True),  # withdrawn
        release("channels"),
        release("app-v0.9.109"),
        release("nightly-v0.9.110.dev1"),
    ]
    assert newest(chain, *rows) == newest(chain, *reversed(rows)) == {"beta": "0.9.101", "dev": "0.9.103.dev31"}
    assert newest(chain, *rows[:3]) == {"beta": "0.9.101", "dev": "0.9.101"}
    assert newest(chain, *rows, stable="0.9.101") == {"beta": None, "dev": "0.9.103.dev31"}  # promoted
    assert newest(chain, *rows, stable="0.9.103") == {"beta": None, "dev": None}


def test_an_earlier_release_is_named_for_whoever_waits_any_hours(chain, monkeypatch):
    """One release an hour, and the file named the newest alone: a minimum age set by hand never came to its end."""
    rows = [
        release(f"v0.9.100rc{n}") | {"published_at": f"{NOW - timedelta(hours=40 - n):%FT%TZ}"} for n in range(1, 41)
    ]
    rows += [release("v0.9.99", prerelease=False), release("v0.9.101", draft=True) | {"published_at": None}]
    rows += [release("v0.9.99rc1"), release("v0.9.100.dev7") | {"published_at": f"{NOW - timedelta(days=5):%FT%TZ}"}]
    rows[30]["ok"] = False  # rc31, nine hours old
    proven, real = [], feed.entry
    monkeypatch.setattr(feed, "entry", lambda chain, row: proven.append(row["tag_name"]) or real(chain, row))
    judged = {}
    found = feed.channels(chain, rows, "0.9.99", judged)
    offered = feed.earlier(chain, rows, "0.9.99", NOW, judged)
    assert found["dev"]["version"] == "0.9.100rc40"
    assert [offer["version"] for offer in offered] == [f"0.9.100rc{n}" for n in (37, 34, 28, 16)] + ["0.9.100.dev7"]
    assert len(proven) == len(set(proven)) == 6  # each wheel is downloaded and proven once
    ages = [(NOW - datetime.fromisoformat(offer["published_at"])) / timedelta(hours=1) for offer in offered]
    for hours in range(3, 25):
        assert hours <= min(age for age in ages if age >= hours) <= 2 * hours


def test_plain_numbers_are_named_for_beta_as_well(chain):
    old = {"published_at": "2026-12-29T00:00:00Z"}
    rows = [release("v0.9.101") | old, release("v0.9.102rc1") | old, release("v0.9.100") | old]
    assert [offer["version"] for offer in feed.earlier(chain, rows, "0.9.99", NOW)] == ["0.9.102rc1", "0.9.101"]


def test_an_earlier_release_is_signed_remembered_and_dropped_once_withdrawn(chain):
    row = {"version": "0.9.101", "published_at": "2026-12-29T00:00:00Z", "sha256": WHEEL}
    new = offers(None, "0.9.102.dev3")
    made = feed.content(new["channels"], None, "0.9.99", lambda _version: True, [row, new["channels"]["dev"]])
    assert made["earlier"] == [row]  # the newest one is named already
    signed = json.loads(feed.opened(feed.finish(made, KEY, None, NOW))[0])
    assert signed["earlier"] == [row]
    gone = feed.content(new["channels"], signed, "0.9.99", lambda version: version != "0.9.101", [row])
    assert (gone["earlier"], gone["withdrawn"]) == ([], ["0.9.101"])
    with pytest.raises(feed.FeedError, match="its wheel's sha256, nothing else"):
        feed.finish(made | {"earlier": [row | {"url": "https://example.com/x.whl"}]}, KEY, None, NOW)


def test_a_release_candidate_with_rc_in_its_name_is_named_for_dev(chain):
    """An hz that knows a key asks nowhere else, so an rcN the file leaves out would never reach a Dev Mac."""
    rows = [release("v0.9.98", prerelease=False), release("v0.9.99rc9"), release("v0.9.99rc28")]
    assert newest(chain, *rows, stable="0.9.98") == {"beta": None, "dev": "0.9.99rc28"}


def test_an_entry_names_a_version_and_its_wheel_but_never_an_address(chain):
    offer = feed.channels(chain, [release("v0.9.101")], "0.9.99")["beta"]
    assert offer == {"version": "0.9.101", "published_at": "2026-12-29T00:00:00Z", "sha256": WHEEL}
    for name in ("current", "older", "future"):  # no address for a thief of the key to set
        payload = feed.opened((SHARED / f"{name}.json").read_bytes())[0]
        assert not [word for word in (b"http", b"url") if word in payload]
    with_address = {"channels": {"beta": {**offer, "url": "https://example.com/x.whl"}, "dev": None}, "withdrawn": []}
    with pytest.raises(feed.FeedError, match="its wheel's sha256, nothing else"):
        feed.finish(with_address, KEY, None, NOW)


def test_nothing_is_named_whose_acceptance_is_about_another_wheel(chain, capsys):
    for wrong in ({"told": "c" * 64}, {"assets": []}):
        assert newest(chain, release("v0.9.101") | wrong, release("v0.9.100")) == {"beta": "0.9.100", "dev": "0.9.100"}
        assert (
            "not named: v0.9.101: the acceptance of 0.9.101 is not about its uploaded wheel" in capsys.readouterr().err
        )


def test_what_lies_on_a_release_is_never_enough_to_be_named(chain, monkeypatch, capsys):
    """Write access to releases alone makes a release, a wheel and an acceptance.json; it brings nothing in."""
    rows = [release("v0.9.200"), release("v0.9.101")]

    def accepting_run(_read, version, _marker):
        if version == "0.9.200":
            message = "the acceptance of v0.9.200 names no trusted run of main"
            raise chain.ChainError(message)
        return 7

    monkeypatch.setattr(chain, "accepting_run", accepting_run)
    assert newest(chain, *rows) == {"beta": "0.9.101", "dev": "0.9.101"}
    assert "not named: v0.9.200: the acceptance of v0.9.200 names no trusted run" in capsys.readouterr().err

    def verify_wheel(_chain, version, digest):
        assert digest == WHEEL
        if version == "0.9.200":
            message = "gh attestation failed"
            raise chain.ChainError(message)

    monkeypatch.setattr(chain, "accepting_run", lambda *_: 7)  # a real run is named, but the wheel was swapped
    monkeypatch.setattr(feed, "verify_wheel", verify_wheel)
    assert newest(chain, *rows) == {"beta": "0.9.101", "dev": "0.9.101"}


@pytest.mark.parametrize(
    ("version", "builder"),
    [("0.9.101", "publish.yml"), ("0.9.99rc28", "publish.yml"), ("0.9.101.dev3", "dev-build.yml")],
)
def test_the_wheels_provenance_must_be_our_own_builders_from_the_tags_commit(tmp_path, monkeypatch, version, builder):
    chain, asked = feed.load_chain(), []
    tag = {"ref": f"refs/tags/v{version}", "object": {"type": "commit", "sha": "a" * 40}}
    monkeypatch.setattr(chain, "get", {f"git/ref/tags/v{version}": tag}.get)

    def run(argv):
        asked.append(argv)
        if argv[1:3] == ["release", "download"]:
            Path(argv[argv.index("-D") + 1], argv[argv.index("-p") + 1]).write_bytes(b"the wheel")
        return ""

    monkeypatch.setattr(chain, "run", run)
    feed.verify_wheel(chain, version, hashlib.sha256(b"the wheel").hexdigest())
    verify = asked[-1]
    assert verify[:3] == ["gh", "attestation", "verify"]
    assert verify[verify.index("--signer-workflow") + 1] == f"{chain.REPOSITORY}/.github/workflows/{builder}"
    assert verify[verify.index("--source-digest") + 1] == "a" * 40
    assert "--deny-self-hosted-runners" in verify
    with pytest.raises(feed.FeedError, match="is not the uploaded one"):
        feed.verify_wheel(chain, version, "0" * 64)


def test_versions_sort_as_pep_440_does():
    from packaging.version import Version

    versions = ["0.9.99rc2", "0.9.99rc10", "0.9.99", "0.9.100.dev2", "0.9.100.dev31", "0.9.100", "0.10.0"]
    mixed = [*versions[3:], *versions[:3]]
    assert sorted(mixed, key=feed.order) == versions == sorted(mixed, key=Version)
    with pytest.raises(feed.FeedError, match="no version"):
        feed.order("1.0")


# ------------------------------------------------------------------------------------------------ only forward
def offers(beta, dev, withdrawn=()):
    return {
        "channels": {
            name: version and {"version": version, "published_at": "2026-12-29T00:00:00Z", "sha256": WHEEL}
            for name, version in (("beta", beta), ("dev", dev))
        },
        "withdrawn": list(withdrawn),
    }


def compared(new, before, *, stable="0.9.99", gone=()):
    return feed.content(new["channels"], before, stable, lambda version: version not in gone)


def test_a_channel_goes_back_only_past_a_withdrawn_or_a_promoted_version():
    before = offers("0.9.101", "0.9.102.dev3")
    for lower in (offers("0.9.100", "0.9.102.dev3"), offers(None, "0.9.102.dev3")):
        with pytest.raises(feed.FeedError, match=r"beta would go back from 0\.9\.101, which is still published"):
            compared(lower, before)
        assert compared(lower, before, gone=["0.9.101"])["withdrawn"] == ["0.9.101"]
    assert compared(offers(None, "0.9.102.dev3"), before, stable="0.9.101")["withdrawn"] == []  # it is Stable now
    with pytest.raises(feed.FeedError, match="dev would go back"):
        compared(offers("0.9.101", None), before)  # what a cut-short list of releases looks like


def test_a_withdrawn_version_is_remembered_and_never_offered_again():
    before = offers(None, "0.9.102.dev3", ["0.9.101"])
    assert compared(offers(None, "0.9.102.dev4"), before)["withdrawn"] == ["0.9.101"]
    with pytest.raises(feed.FeedError, match=r"0\.9\.101 was withdrawn"):
        compared(offers("0.9.101", "0.9.102.dev4"), before)
    signed = feed.finish(before, KEY, None, NOW)
    with pytest.raises(feed.FeedError, match="forgets a withdrawn version"):
        feed.finish(offers(None, "0.9.102.dev4"), KEY, signed, NOW)


def answers(*, status=200, yanked=False):
    """What PyPI says about one version."""

    def urlopen(url, timeout):
        assert url.startswith("https://pypi.org/pypi/heinzel/0.9.")
        if status != 200:
            raise urllib.error.HTTPError(url, status, "no", None, None)
        return io.BytesIO(json.dumps({"urls": [{"packagetype": "bdist_wheel", "yanked": yanked}]}).encode())

    return urlopen


@pytest.mark.parametrize(
    ("version", "pypi"), [("0.9.101", {"status": 404}), ("0.9.101rc4", {}), ("0.9.101rc4", {"yanked": True})]
)
def test_a_draft_may_come_back_and_a_withdrawn_release_never(  # noqa: PLR0913, PLR0917 - one row each
    work, chain, monkeypatch, capsys, version, pypi
):
    """24 superseded candidates were drafts on 23 December: each counted as withdrawn, and one that was published again,
    for example to be promoted, would have stopped every later file (S28)."""
    tag, listed, online = f"git/ref/tags/v{version}", [release(f"v{version}")], work / "previous.json"
    seen = {"releases/latest": {"tag_name": "v0.9.99"}, tag: {"ref": f"refs/tags/v{version}"}}
    monkeypatch.setattr(urllib.request, "urlopen", answers(**pypi))
    monkeypatch.setattr(chain, "get", seen.get)
    monkeypatch.setattr(chain, "releases", lambda _read: listed)
    monkeypatch.setattr(chain, "release_of", lambda *_: None if listed[0]["draft"] else listed[0])
    monkeypatch.setattr(feed, "load_chain", lambda: chain)
    monkeypatch.setattr(feed, "load_builds", lambda: SimpleNamespace(builds=lambda _read: []))

    def written(*, draft):
        listed[0]["draft"] = draft
        assert feed.main(["build"]) == 0, capsys.readouterr().err
        data = json.loads((work / "content.json").read_text())
        online.write_bytes(feed.finish(data, KEY, online.read_bytes() if online.exists() else None, NOW))
        return data

    first = written(draft=False)
    before = online.read_bytes()
    assert first["channels"]["dev"]["version"] == version
    hidden = written(draft=True)
    assert hidden["channels"] == {"beta": None, "dev": None}  # a draft is never named
    if pypi.get("yanked"):
        assert hidden["withdrawn"] == [version]
        listed[0]["draft"] = False
        assert feed.main(["build"]) == 1
        assert "a withdrawn version never comes back" in capsys.readouterr().err
        return
    assert hidden["withdrawn"] == []
    assert f"put aside, not withdrawn: v{version}" in capsys.readouterr().err
    assert written(draft=False)["channels"] == first["channels"]
    online.write_bytes(before)
    del seen[tag]  # the tag is gone as well: that was a withdrawal
    assert written(draft=True)["withdrawn"] == [version]


def test_no_file_is_written_while_pypi_cannot_say_whether_a_release_was_withdrawn(chain, monkeypatch):
    monkeypatch.setattr(urllib.request, "urlopen", answers(status=503))
    monkeypatch.setattr(chain, "get", lambda path: {"ref": path})
    monkeypatch.setattr(chain, "release_of", lambda *_: None)
    with pytest.raises(OSError, match="503"):
        feed.standing(chain, "0.9.101rc4")


@pytest.mark.parametrize("fault", ["tag", "date", "no time zone", "download"])
def test_one_earlier_release_that_cannot_be_read_is_left_out(chain, monkeypatch, capsys, fault):
    """Up to 14 releases are judged for each file, and one bad one stopped it for all (S29)."""
    dates = {n: f"{NOW - timedelta(hours=h):%FT%TZ}" for n, h in ((9, 0), (6, 4), (5, 7))}
    rows = [release(f"v0.9.100rc{n}") | {"published_at": date} for n, date in dates.items()]
    stages = chain.load_script("release_stage")
    dateless = {"date": None, "no time zone": f"{NOW - timedelta(hours=4):%FT%T}"}

    def verify_wheel(_chain, version, _digest):
        if version == "0.9.100rc6" and fault in {"tag", "download"}:
            message = "the commit of v0.9.100rc6 cannot be read"
            raise stages.StageError(message) if fault == "tag" else FileNotFoundError(message)

    monkeypatch.setattr(feed, "verify_wheel", verify_wheel)
    if fault in dateless:
        rows[1]["published_at"] = dateless[fault]
    assert [offer["version"] for offer in feed.earlier(chain, rows, "0.9.99", NOW)] == ["0.9.100rc5"]
    assert newest(chain, rows[1], rows[2]) == {"beta": None, "dev": "0.9.100rc5"}
    assert "not named: v0.9.100rc6: " in capsys.readouterr().err


def test_the_serial_rises_also_when_the_clock_stands_still_or_goes_back():
    first = feed.finish(offers(None, None), KEY, None, NOW)
    serials = [json.loads(feed.opened(first)[0])["serial"]]
    for now in (NOW, NOW - timedelta(minutes=5), NOW + timedelta(days=1)):
        first = feed.finish(offers(None, None), KEY, first, now)
        serials.append(json.loads(feed.opened(first)[0])["serial"])
    start = int(NOW.timestamp())
    assert serials == [start, start + 1, start + 2, start + 86400]


def test_nothing_continues_a_serial_far_ahead():
    """hz refuses it, so somebody else signed it: a lost key, or a wrong clock."""
    with pytest.raises(feed.FeedError, match="is ahead of the clock"):
        feed.finish(offers(None, None), KEY, (SHARED / "future.json").read_bytes(), NOW)


# ------------------------------------------------------------------------------------------------ the commands
@pytest.fixture
def openssl():
    """OpenSSL 3 or newer, as on the hosted runner; macOS's own LibreSSL can't sign Ed25519."""
    path = shutil.which("openssl")
    version = subprocess.check_output([path, "version"], text=True, timeout=process_hang()) if path else ""
    if not version.startswith("OpenSSL ") or version.split()[1].startswith(("0.", "1.")):
        pytest.skip("needs OpenSSL 3")


@pytest.fixture
def work(tmp_path, monkeypatch):
    """The directory a job is started in; the script finds every file by a fixed name in it."""
    monkeypatch.chdir(tmp_path)
    (tmp_path / "work").mkdir()
    return tmp_path / "work"


@pytest.mark.usefixtures("openssl")
def test_the_sign_command_continues_the_file_online_with_openssl_alone(work, capsys):
    source, online, target = work / "content.json", work / "previous.json", work.parent / "channels.json"
    pem(work, KEY.private)
    source.write_text(json.dumps(FACTS["files"]["current"]["content"]))
    online.write_bytes((SHARED / "current.json").read_bytes())
    assert feed.main(["sign"]) == 0
    payload = feed.verified(target.read_bytes(), KEY)  # another implementation accepts OpenSSL's signature
    assert payload["serial"] > FACTS["files"]["current"]["serial"]
    target.unlink()
    online.write_bytes((SHARED / "tampered.json").read_bytes())
    assert feed.main(["sign"]) == 1
    assert "not signed by this key" in capsys.readouterr().err
    online.unlink()
    pem(work, ec.generate_private_key(ec.SECP256R1()))
    assert feed.main(["sign"]) == 1
    pem(work, KEY.private)
    source.write_text('{"channels": {}}')
    assert feed.main(["sign"]) == 1
    assert not target.exists()


@pytest.mark.parametrize("arguments", [[], ["build", "/etc/hosts"], ["sign", "a", "b", "c"], ["other"]])
def test_no_argument_names_a_file(work, arguments):
    assert feed.main(arguments) == 2
    assert list(work.iterdir()) == []


def test_the_build_command_reads_the_releases_and_the_file_online(work, monkeypatch, chain, capsys):
    rows = [release("v0.9.101"), release("v0.9.102.dev1")]
    fake = SimpleNamespace(**vars(chain))
    fake.get, fake.releases = {"releases/latest": {"tag_name": "v0.9.99"}}.get, lambda _: rows
    fake.release_of = lambda _, version: None if version == "0.9.101.dev3" else {"tag_name": f"v{version}"}
    monkeypatch.setattr(feed, "load_chain", lambda: fake)
    built = [row for row in rows if ".dev" in row["tag_name"]]
    monkeypatch.setattr(feed, "load_builds", lambda: SimpleNamespace(builds=lambda _: built if rows else []))
    (work / "previous.json").write_bytes((SHARED / "current.json").read_bytes())
    assert feed.main(["build"]) == 0
    data = json.loads((work / "content.json").read_text())
    assert data["channels"]["beta"]["version"] == "0.9.101"
    assert data["withdrawn"] == ["0.9.101.dev2", "0.9.101.dev3"]
    rows.clear()
    assert feed.main(["build"]) == 1
    assert "beta would go back from 0.9.100" in capsys.readouterr().err


# ------------------------------------------------------------------------------------------------ the workflow
def test_only_the_sign_job_sees_the_key_and_it_stays_dark_until_switched_on():
    data = yaml.safe_load((WORKFLOWS / "channel-file.yml").read_text(encoding="utf-8"))
    build, sign = data["jobs"]["build"], data["jobs"]["sign"]
    assert "vars.CHANNEL_FILE == 'on'" in build["if"]
    assert "github.ref == 'refs/heads/main'" in build["if"]
    assert sign["needs"] == "build"  # skipped with it
    assert sign["runs-on"] == "ubuntu-24.04"
    assert sign["environment"] == "release-channel"
    assert "secrets." not in str(build)
    holders = [step for step in sign["steps"] if "secrets." in str(step)]
    assert [step["name"] for step in holders] == ["Sign the content"]
    assert "setup-uv" not in str(sign)  # nothing is installed beside the key
    named = {
        path.name
        for path in WORKFLOWS.glob("*.yml")
        for job in yaml.safe_load(path.read_text(encoding="utf-8"))["jobs"].values()
        if job.get("environment") == "release-channel"
    }
    assert named == {"channel-file.yml"}


@pytest.mark.parametrize(
    ("workflow", "after"), [("release-tail.yml", "verdict"), ("promote.yml", "promote"), ("accept-build.yml", "accept")]
)
def test_the_file_is_written_after_an_accepted_verdict_and_after_a_promotion(workflow, after):
    job = yaml.safe_load((WORKFLOWS / workflow).read_text(encoding="utf-8"))["jobs"]["channel-file"]
    assert job["steps"][0]["run"] == 'gh workflow run channel-file.yml -R "$GITHUB_REPOSITORY" --ref main'
    assert job["permissions"] == {"actions": "write"}  # neither the key nor a right to write releases
    assert job["needs"] == after
    assert "vars.CHANNEL_FILE == 'on'" in job["if"]
    assert "always()" not in job["if"]
    assert "cancelled()" not in job["if"] or f"needs.{after}.result == 'success'" in job["if"]
