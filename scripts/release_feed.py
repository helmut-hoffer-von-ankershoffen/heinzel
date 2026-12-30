# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
"""Write and sign the channel file: the newest hz on Beta and Dev. `docs/CHANNEL_FILE.md` is the contract with hz.

  release_feed.py build   work/content.json from the published releases (reads GitHub, has no key)
  release_feed.py sign    channels.json: that content numbered, dated and signed with work/channel.pem, an Ed25519
                          PKCS #8 PEM file

Both work on fixed names below the current directory, so no argument can point them at another file. The file online now
lies in work/previous.json; leave it out only when there is none.

`channel-file.yml` runs both after an accepted verdict, after a promotion and once a day: the file is valid for 7 days,
and an hz that knows a key finds nothing new on Beta and Dev without a valid file.

- `beta`: the newest accepted X.Y.Z that is not Stable yet and is newer than Stable, else null.
- `dev`: the newest accepted build, X.Y.ZrcN or X.Y.Z that is newer than Stable, else null.
- `earlier`: for each age in `AGES` the newest accepted release above Stable that is at least so old, on Dev and with a
  plain number for Beta. Who set a minimum age by hand would otherwise wait anew with each release.
- `withdrawn`: every version a file ever offered that was withdrawn since: it is not public, and its tag is gone or
  PyPI's wheel is yanked (ADR 0114). It never comes back. A candidate that is a draft only because newer ones took its
  place (`scripts/release_page.py`) is not named, and is no withdrawal: published again, it counts again. A channel goes
  back only past those two.
- `serial`: the seconds since 1970, and always above the previous one, whose signature must verify. So it also rises
  when an upload stopped halfway and no file is there; starting again at 1 would lock every hz out.
- The key's name is the first 16 hex digits of the SHA-256 of its raw public key, so no setting can disagree.

**The key alone can do no harm.** The file names a version and its wheel's sha256, never an address: hz builds that from
its own fixed repository. It installs only when this file, the release's `acceptance.json` and the downloaded bytes
agree, never goes below the installed version, and refuses a serial or date more than ten minutes ahead. And `build`
names a version only when main's own run accepted it and the wheel carries the provenance of our own publishing workflow
for the tag's commit; what lies on a release proves neither. So neither a leaked key alone nor write access to the
releases alone can bring in another wheel; whoever has both still can. hz
remembers one highest serial for all keys. After a change to the spare key it still rises, because it follows the clock
and nothing here continues a serial ahead of it; the old file is removed first, since this key did not sign it.

The private key does not exist yet; the owner makes it. It belongs in the secret `HEINZEL_CHANNEL_KEY` of a GitHub
environment `release-channel` that admits branch `main` only. No other job names that environment.
"""

from __future__ import annotations

import base64
import hashlib
import importlib.util
import json
import re
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

if TYPE_CHECKING:
    from collections.abc import Callable

CONTEXT = b"heinzel-channels-v1\n"
VALID = timedelta(days=7)
AHEAD = timedelta(minutes=10)
"""How far a serial or date may be ahead of the clock; hz refuses more."""
AGES = tuple(timedelta(hours=hours) for hours in (3, 6, 12, 24, 48, 96, 168))
"""Someone who waits N hours gets a release at most twice as old as that; a few entries reach back a week."""
TAG = re.compile(r"v(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:(\.dev|rc)([1-9]\d*))?", re.ASCII)
RANK = {".dev": 0, "rc": 1, None: 2}
ED25519_SPKI = bytes.fromhex("302a300506032b6570032100")
"""What precedes the raw 32 bytes in an Ed25519 public key's DER form."""
PUBLIC_KEY_BYTES = 32
PUBLISHER, BUILDER = "publish.yml", "dev-build.yml"
"""The workflows that attest what they upload: of candidates and releases, and of builds."""
CONTENT, PREVIOUS = Path("work/content.json"), Path("work/previous.json")
KEY, SIGNED = Path("work/channel.pem"), Path("channels.json")
"""Every file this script reads or writes, in the directory it is started in."""
STAMP = "%Y-%m-%dT%H:%M:%SZ"
UNREADABLE = (ValueError, RuntimeError, LookupError, TypeError, OSError, subprocess.SubprocessError)


type Offer = dict[str, Any] | None
"""What the file says about a release; None for one that is not named."""


class FeedError(RuntimeError):
    """No file may be written: the reason is in the message."""


class Key(Protocol):
    """An Ed25519 key pair."""

    @property
    def public(self) -> bytes:
        """The raw 32 bytes of the public key."""
        ...

    def sign(self, message: bytes) -> bytes:
        """The signature of `message`."""
        ...

    def verify(self, signature: bytes, message: bytes) -> bool:
        """Whether this key made `signature` over `message`."""
        ...


def load_chain() -> Any:  # noqa: ANN401 - a reviewed sibling script, loaded by path
    """`scripts/release_chain.py`: its readers and its check of an acceptance marker.

    Raises:
        FeedError: It cannot be loaded.
    """
    spec = importlib.util.spec_from_file_location("_release_feed_chain", Path(__file__).with_name("release_chain.py"))
    if spec is None or spec.loader is None:  # pragma: no cover - a file path always has a source loader
        msg = "scripts/release_chain.py cannot be loaded"
        raise FeedError(msg)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def load_builds() -> Any:  # noqa: ANN401 - a reviewed sibling script, loaded by path
    """`scripts/dev_build.py`, which lists the builds of Dev."""
    return load_chain().load_script("dev_build")


def order(version: str) -> tuple[int, int, int, int, int]:
    """PEP 440 order of a version: X.Y.Z.devN < X.Y.ZrcN < X.Y.Z.

    Raises:
        FeedError: It is no version.
    """
    match = TAG.fullmatch(f"v{version}")
    if match is None:
        msg = f"{version!r} is no version"
        raise FeedError(msg)
    return int(match[1]), int(match[2]), int(match[3]), RANK[match[4]], int(match[5] or 0)


# ------------------------------------------------------------------------------------------------ the content
def verify_wheel(chain: Any, version: str, digest: str) -> None:  # noqa: ANN401 - the sibling script
    """The uploaded wheel was built and attested by our own publishing workflow, from the commit its tag names.

    Raises:
        FeedError: It is another file than `digest`, or its provenance does not say so.
    """
    commit = chain.load_script("release_stage").tag_commit(chain.get, f"v{version}")
    builder = BUILDER if chain.BUILD.fullmatch(version) else PUBLISHER
    name = f"heinzel-{version}-py3-none-any.whl"
    with tempfile.TemporaryDirectory() as folder:
        chain.run(
            ["gh", "release", "download", f"v{version}", "-R", chain.REPOSITORY, "--clobber", "-p", name, "-D", folder]
        )
        wheel = Path(folder) / name
        if hashlib.sha256(wheel.read_bytes()).hexdigest() != digest:
            msg = f"the wheel of {version} is not the uploaded one"
            raise FeedError(msg)
        options = ("--signer-workflow", f"{chain.REPOSITORY}/.github/workflows/{builder}", "--source-digest", commit)
        chain.run(
            ["gh", "attestation", "verify", str(wheel), "-R", chain.REPOSITORY, *options, "--deny-self-hosted-runners"]
        )


def entry(chain: Any, release: dict[str, Any]) -> dict[str, Any] | None:  # noqa: ANN401 - the sibling script
    """What the file says about an accepted release: version, date and the wheel's sha256; None when it is not accepted.

    Raises:
        FeedError: The acceptance is about another wheel than the uploaded one, or it or the wheel is not our own, or
            the release has no date: hz refuses a file with such an entry as a whole.
    """
    marker = chain.marker_of(release)
    if marker is None or marker.get("accepted") is not True:
        return None
    version = str(release["tag_name"])[1:]
    digest = chain.asset_digest(release, f"heinzel-{version}-py3-none-any.whl")
    if not digest or (marker.get("schema"), marker.get("version"), marker.get("wheel_sha256")) != (1, version, digest):
        msg = f"the acceptance of {version} is not about its uploaded wheel"
        raise FeedError(msg)
    if published(release) is None:
        msg = f"{version} has no date"
        raise FeedError(msg)
    chain.accepting_run(chain.get, version, marker)
    verify_wheel(chain, version, digest)
    return {"version": version, "published_at": release["published_at"], "sha256": digest}


def named(chain: Any, release: dict[str, Any], judged: dict[str, Offer]) -> Offer:  # noqa: ANN401 - the sibling script
    """`entry`, once for each release: `judged` keeps it, for a proof downloads the wheel. None for a bad release."""
    version = str(release["tag_name"])[1:]
    if version not in judged:
        try:
            judged[version] = entry(chain, release)
        except UNREADABLE as error:  # one bad release never hides the good ones, nor stops the file
            print(f"not named: v{version}: {error}", file=sys.stderr)
            judged[version] = None
    return judged[version]


def channels(
    chain: Any,  # noqa: ANN401 - the sibling script
    releases: list[dict[str, Any]],
    stable: str,
    judged: dict[str, Offer] | None = None,
) -> dict[str, Offer]:
    """The newest accepted release of Beta and of Dev above `stable`."""
    judged = {} if judged is None else judged
    found: dict[str, Offer] = {"beta": None, "dev": None}
    listed = [row for row in releases if row.get("draft") is False and TAG.fullmatch(str(row.get("tag_name")))]
    for release in sorted(listed, key=lambda row: order(row["tag_name"][1:]), reverse=True):
        version = release["tag_name"][1:]
        plain = chain.FINAL.fullmatch(version) is not None
        if order(version) <= order(stable) or release.get("prerelease") is not True or (found["dev"] and not plain):
            continue
        if (offer := named(chain, release, judged)) is None:
            continue
        found["dev"] = found["dev"] or offer
        if plain:
            found["beta"] = offer
            break
    return found


def earlier(
    chain: Any,  # noqa: ANN401 - the sibling script
    releases: list[dict[str, Any]],
    stable: str,
    now: datetime,
    judged: dict[str, Offer] | None = None,
) -> list[dict[str, Any]]:
    """For each of `AGES` the newest accepted release above `stable` that is at least so old, newest first."""
    judged = {} if judged is None else judged
    found: dict[str, dict[str, Any]] = {}
    dated: list[tuple[datetime, dict[str, Any]]] = []
    for row in releases:
        if row.get("draft") is not False:
            continue
        if (moment := published(row)) is None:
            print(f"not named: {row.get('tag_name')}: it has no date", file=sys.stderr)
        else:
            dated.append((moment, row))
    for age in AGES:
        old = [row for moment, row in dated if moment <= now - age]
        found |= {offer["version"]: offer for offer in channels(chain, old, stable, judged).values() if offer}
    return [found[version] for version in sorted(found, key=order, reverse=True)]


def published(release: dict[str, Any]) -> datetime | None:
    """When GitHub published the release; None when it doesn't say so with a time zone."""
    try:
        moment = datetime.fromisoformat(str(release.get("published_at")))
    except ValueError:
        return None
    return moment if moment.tzinfo is not None else None


def standing(chain: Any, version: str) -> bool | None:  # noqa: ANN401 - the sibling script
    """True for a public release, None for one that was only put aside, False for a withdrawn one.

    Put aside: a draft because newer candidates took its place. A withdrawal leaves a trace that this job may read,
    unlike the drafts: PyPI's wheel is yanked, or the tag is gone. The file that named the release says that it was
    accepted, and `entry` proves that anew before it is named again.

    Raises:
        OSError: PyPI gives no answer: nothing is written then, for a withdrawal must not be missed.
    """
    if chain.release_of(chain.get, version) is not None:
        return True
    if chain.get(f"git/ref/tags/v{version}") is None or yanked(version):
        return False
    print(f"put aside, not withdrawn: v{version}: no public release, but its tag stands", file=sys.stderr)
    return None


def yanked(version: str) -> bool:
    """Whether PyPI has the wheel of hz `version` and calls it yanked; builds and plain candidates aren't there.

    Raises:
        HTTPError: PyPI answers with another error than that it has no such version.
        OSError: PyPI gives no answer.
    """
    try:
        with urllib.request.urlopen(f"https://pypi.org/pypi/heinzel/{version}/json", timeout=60) as answer:
            files = json.load(answer)["urls"]
    except urllib.error.HTTPError as error:
        error.close()
        if error.code == HTTPStatus.NOT_FOUND:
            return False
        raise
    return any(file["packagetype"] == "bdist_wheel" and file["yanked"] is not False for file in files)


def content(
    found: dict[str, dict[str, Any] | None],
    before: dict[str, Any] | None,
    stable: str,
    state: Callable[[str], bool | None],
    older: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """The channels, the releases before them and what was withdrawn, compared with the file `before`.

    `state` says of an offered version what `standing` does.

    Raises:
        FeedError: A channel would lose or lower a release that is still public and not Stable; a cut-short list of
            releases looks like that.
    """
    known = [*(before or {}).get("channels", {}).values(), *(before or {}).get("earlier", [])]
    offered = [old["version"] for old in known if old]
    withdrawn = {str(version) for version in (before or {}).get("withdrawn", [])}
    states = {version: state(version) for version in offered if version not in withdrawn}
    withdrawn |= {version for version, stands in states.items() if stands is False}
    drafts = {version for version, stands in states.items() if stands is None}
    for name, old in (before or {}).get("channels", {}).items():
        new = found.get(name)
        if not old or old["version"] in withdrawn | drafts or order(old["version"]) <= order(stable):
            continue
        if new is None or order(new["version"]) < order(old["version"]):
            msg = f"{name} would go back from {old['version']}, which is still published"
            raise FeedError(msg)
    if back := [offer["version"] for offer in found.values() if offer and offer["version"] in withdrawn]:
        msg = f"{back[0]} was withdrawn; a withdrawn version never comes back"
        raise FeedError(msg)
    newest = {offer["version"] for offer in found.values() if offer}
    rest = [offer for offer in older or [] if offer["version"] not in withdrawn | newest]
    return {"channels": found, "earlier": rest, "withdrawn": sorted(withdrawn, key=order)}


# ------------------------------------------------------------------------------------------------ the signature
def key_name(public: bytes) -> str:
    """The name hz keeps the public key under."""
    return hashlib.sha256(public).hexdigest()[:16]


def opened(document: bytes) -> tuple[bytes, list[dict[str, str]]]:
    """The payload's exact bytes and the signatures of a channel file; nothing is verified here."""
    data = json.loads(document)
    return base64.b64decode(data["payload"], validate=True), data["signatures"]


def verified(document: bytes, key: Key) -> dict[str, Any]:
    """The payload of the file online now, once `key` signed it.

    Raises:
        FeedError: It did not; a person looks at the file before another one is signed.
    """
    payload, signatures = opened(document)
    for item in signatures:
        signature = base64.b64decode(item["signature"], validate=True)
        if item["key"] == key_name(key.public) and key.verify(signature, CONTEXT + payload):
            return dict(json.loads(payload))
    msg = "the channel file online now is not signed by this key; nothing is signed on top of it"
    raise FeedError(msg)


def finish(data: dict[str, Any], key: Key, previous: bytes | None, now: datetime) -> bytes:
    """The channel file: `data` numbered, dated and signed.

    Raises:
        FeedError: The previous file does not verify, or `data` forgets a withdrawn version.
    """
    before = None if previous is None else verified(previous, key)
    if before is not None and int(before["serial"]) > (now + AHEAD).timestamp():
        msg = f"the serial {before['serial']} online now is ahead of the clock: a person finds out who signed it"
        raise FeedError(msg)
    if set(data) - {"earlier"} != {"channels", "withdrawn"} or set(data["channels"]) != {"beta", "dev"}:
        msg = "only the content that `build` writes is signed"
        raise FeedError(msg)
    for offer in (*data["channels"].values(), *data.get("earlier", [])):
        if offer is not None and set(offer) != {"version", "published_at", "sha256"}:
            msg = "the file names a version, its date and its wheel's sha256, nothing else"
            raise FeedError(msg)
    if before is not None and not set(before.get("withdrawn", [])) <= set(data["withdrawn"]):
        msg = "the content forgets a withdrawn version"
        raise FeedError(msg)
    full = {
        "format": 1,
        "project": "heinzel",
        "serial": max(int(now.timestamp()), int(before["serial"]) + 1 if before else 1),
        "issued_at": now.strftime(STAMP),
        "expires_at": (now + VALID).strftime(STAMP),
        **data,
    }
    payload = json.dumps(full, sort_keys=True, separators=(",", ":")).encode()
    signature = key.sign(CONTEXT + payload)
    signatures = [{"key": key_name(key.public), "signature": base64.b64encode(signature).decode()}]
    return (json.dumps({"payload": base64.b64encode(payload).decode(), "signatures": signatures}) + "\n").encode()


def openssl(*arguments: str) -> subprocess.CompletedProcess[bytes]:
    """One OpenSSL command. OpenSSL 3, which the hosted Ubuntu image has, signs Ed25519 without any package."""
    return subprocess.run(["openssl", *arguments], capture_output=True, check=False, timeout=30)  # noqa: S603, S607


@dataclass(frozen=True)
class PemKey:
    """The private key in a PEM file, used through OpenSSL; its bytes never enter this process."""

    path: Path
    public: bytes

    @classmethod
    def load(cls, path: Path) -> PemKey:
        """The key in `path`.

        Raises:
            FeedError: It is no Ed25519 private key.
        """
        public = openssl("pkey", "-in", str(path), "-pubout", "-outform", "DER").stdout
        if len(public) != len(ED25519_SPKI) + PUBLIC_KEY_BYTES or not public.startswith(ED25519_SPKI):
            msg = "the key is no Ed25519 key"
            raise FeedError(msg)
        return cls(path, public.removeprefix(ED25519_SPKI))

    def sign(self, message: bytes) -> bytes:
        """The signature of `message`.

        Raises:
            FeedError: OpenSSL did not sign.
        """
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "message"
            source.write_bytes(message)
            done = openssl("pkeyutl", "-sign", "-inkey", str(self.path), "-rawin", "-in", str(source))
        if done.returncode:
            msg = "OpenSSL did not sign the file"
            raise FeedError(msg)
        return done.stdout

    def verify(self, signature: bytes, message: bytes) -> bool:
        """Whether this key made `signature` over `message`."""
        with tempfile.TemporaryDirectory() as folder:
            source, proof = Path(folder) / "message", Path(folder) / "signature"
            source.write_bytes(message)
            proof.write_bytes(signature)
            options = ("-inkey", str(self.path), "-rawin", "-in", str(source), "-sigfile", str(proof))
            return openssl("pkeyutl", "-verify", *options).returncode == 0


def main(arguments: list[str]) -> int:
    """The command line."""
    if arguments not in (["build"], ["sign"]):
        print("Usage: release_feed.py build | sign", file=sys.stderr)
        return 2
    try:
        previous = PREVIOUS.read_bytes() if PREVIOUS.exists() else None
        if arguments == ["build"]:
            chain = load_chain()
            stable = chain.latest_final_version(chain.get)
            releases, judged = load_builds().builds(chain.get) + chain.releases(chain.get), dict[str, Offer]()
            data = content(
                channels(chain, releases, stable, judged),
                None if previous is None else json.loads(opened(previous)[0]),
                stable,
                lambda version: standing(chain, version),
                earlier(chain, releases, stable, datetime.now(UTC), judged),
            )
            text = json.dumps(data, indent=2) + "\n"
            CONTENT.write_text(text, encoding="utf-8")
            print(text, end="")
        else:
            data = json.loads(CONTENT.read_text(encoding="utf-8"))
            SIGNED.write_bytes(finish(data, PemKey.load(KEY), previous, datetime.now(UTC)))
    except UNREADABLE as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
