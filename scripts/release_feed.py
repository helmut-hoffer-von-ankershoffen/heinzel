# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
"""The signed file that names the newest hz on Beta and Dev, for clients that must not ask GitHub's API or PyPI.

  release_feed.py build OUT                 write the payload from the published releases (reads only)
  release_feed.py sign PAYLOAD KEY OUT      sign it; KEY is a file with the Ed25519 private key (PKCS #8 PEM)

`channel-file.yml` runs both after a candidate's acceptance, after a promotion and once a day, and replaces the file at
its one fixed address (`ADDRESS`; a release download has no request limit). Stable is not in it: Stable stays GitHub's
Latest with its `acceptance.json`.

**The file** is one JSON object, so a client never pairs a payload with another signature:

    {"payload": "<base64>", "signatures": [{"key": "<key id>", "signature": "<base64>"}]}

`payload` is the UTF-8 JSON below, byte for byte as signed. A signature is Ed25519 over `CONTEXT` followed by those
bytes. The key id is the first 16 hex digits of the SHA-256 of the raw 32-byte public key. More than one signature is
there while keys change over.

    {"schema": 1, "project": "heinzel",
     "serial": 1766404800,                    seconds since 1970 when it was written; only ever rises
     "issued_at": "2026-12-22T12:00:00Z",
     "expires_at": "2026-12-29T12:00:00Z",
     "channels": {
       "beta": {"version": "0.9.100", "tag": "v0.9.100", "accepted": true, "published_at": "...",
                "wheel": {"url": "https://github.com/...", "sha256": "..."},
                "profile": {"url": "https://github.com/...", "sha256": "..."}},   the app and plugins it was tested with
       "dev": {...}}}

A channel without a release is null, and so is the `profile` of a version without an accepted acceptance. `beta` is the
newest accepted plain number X.Y.Z, promoted or not. `dev` is the newest published version of any kind; `accepted`
says whether a machine may install it unattended.

**A client** (in this order; any failure means: keep the installed version, say so, try again later, never guess):

1. checks a signature by a key built into hz over `CONTEXT` + payload, before it parses the payload;
2. refuses another `schema` or `project`, and a `serial` lower than the highest it has seen (rollback);
3. after `expires_at` offers nothing from it and warns (freeze); hz keeps running;
4. takes the newer of the channel's version and Stable, and never a version older than the installed one;
5. installs the wheel only with exactly this `sha256`.

**The key** does not exist yet; the owner makes it. The private key is the secret `HEINZEL_CHANNEL_KEY` of a GitHub
environment `release-channel` that admits branch `main` only; no other job names that environment. The public key is
built into hz, together with that of a spare key kept offline, so a lost or stolen key can be replaced by an update
that the spare one signs. It must not be an Apple or a PyPI credential: whoever holds it can only name published files.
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
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable

CONTEXT = b"heinzel update channels v1\n"
"""Signed before the payload, so this key's signature is never one of anything else."""
VALID = timedelta(days=7)
RELEASE, NAME = "update-channels", "channels.json"
ADDRESS = f"https://github.com/helmut-hoffer-von-ankershoffen/heinzel/releases/download/{RELEASE}/{NAME}"
TAG = re.compile(r"(?:edge-)?v(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:(\.dev|rc)([1-9]\d*))?", re.ASCII)
RANK = {".dev": 0, "rc": 1, None: 2}
PUBLIC_KEY_BYTES = 32
STAMP = "%Y-%m-%dT%H:%M:%SZ"
UNREADABLE = (ValueError, RuntimeError, LookupError, TypeError, OSError, subprocess.SubprocessError)


class FeedError(RuntimeError):
    """No file may be written: the reason is in the message."""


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


def order(tag: str) -> tuple[int, int, int, int, int]:
    """PEP 440 order of a version tag: X.Y.Z.devN < X.Y.ZrcN < X.Y.Z.

    Raises:
        FeedError: It is no version tag.
    """
    match = TAG.fullmatch(tag)
    if match is None:
        msg = f"{tag!r} is no version tag"
        raise FeedError(msg)
    return int(match[1]), int(match[2]), int(match[3]), RANK[match[4]], int(match[5] or 0)


def entry(chain: Any, release: dict[str, Any], marker: dict[str, Any] | None) -> dict[str, Any] | None:  # noqa: ANN401
    """What the file says about one release; None when it has no wheel with a digest."""
    tag = str(release["tag_name"])
    version = tag.removeprefix("edge-").removeprefix("v")
    name = f"heinzel-{version}-py3-none-any.whl"
    wheel = chain.asset_digest(release, name)
    if wheel is None:
        return None
    accepted = marker is not None and marker.get("accepted") is True
    app = f"https://github.com/{chain.PLUGINS}/releases/download/app-v{version}/standard.json"
    return {
        "version": version,
        "tag": tag,
        "accepted": accepted,
        "published_at": release.get("published_at"),
        "wheel": {"url": f"https://github.com/{chain.REPOSITORY}/releases/download/{tag}/{name}", "sha256": wheel},
        "profile": {"url": app, "sha256": marker["profile_sha256"]} if accepted and marker else None,
    }


def channels(chain: Any, releases: list[dict[str, Any]]) -> dict[str, dict[str, Any] | None]:  # noqa: ANN401
    """The newest release of Beta (accepted plain numbers) and of Dev (everything published)."""
    listed = sorted(
        (row for row in releases if row.get("draft") is False and TAG.fullmatch(str(row.get("tag_name")))),
        key=lambda row: order(row["tag_name"]),
        reverse=True,
    )
    beta = dev = None
    for release in listed:
        plain = chain.FINAL.fullmatch(release["tag_name"].removeprefix("v")) is not None
        if dev is not None and not plain:
            continue
        found = entry(chain, release, chain.marker_of(release))
        if found is None:
            continue
        dev = dev or found
        if plain and found["accepted"]:
            beta = found
            break
    return {"beta": beta, "dev": dev}


def build(
    found: dict[str, dict[str, Any] | None],
    before: dict[str, Any] | None,
    now: datetime,
    withdrawn: Callable[[str], bool],
) -> bytes:
    """The payload; `before` is the one published now, and `withdrawn` says that a version is not public any more.

    Raises:
        FeedError: It would not be newer than the published file, or a channel would go back or lose its release while
            that release is still public (a cut-short list of releases looks like that).
    """
    serial = int(now.timestamp())
    if before is not None:
        if serial <= int(before["serial"]):
            msg = f"the published file has serial {before['serial']}, not older than {serial}"
            raise FeedError(msg)
        for name, old in before["channels"].items():
            new = found.get(name)
            if old and (new is None or order(new["tag"]) < order(old["tag"])) and not withdrawn(old["tag"]):
                msg = f"{name} would go back from {old['version']}, which is still published"
                raise FeedError(msg)
    data = {
        "schema": 1,
        "project": "heinzel",
        "serial": serial,
        "issued_at": now.strftime(STAMP),
        "expires_at": (now + VALID).strftime(STAMP),
        "channels": found,
    }
    return (json.dumps(data, sort_keys=True, separators=(",", ":")) + "\n").encode()


def openssl(*arguments: str) -> bytes:
    """One OpenSSL command; its output. OpenSSL 3 signs Ed25519 (the hosted Ubuntu image has it)."""
    return subprocess.run(  # noqa: S603 - fixed arguments, the key only by its path
        ["openssl", *arguments],  # noqa: S607
        capture_output=True,
        check=True,
        timeout=30,
    ).stdout


def sign(payload: bytes, key: Path) -> bytes:
    """The finished file: the payload and its signature by the private key in `key`.

    Raises:
        FeedError: The payload is no payload of this script, or the key is no Ed25519 key.
    """
    data = json.loads(payload)
    if not isinstance(data, dict) or data.get("schema") != 1 or data.get("project") != "heinzel":
        msg = "only a payload of `build` is signed"
        raise FeedError(msg)
    public = openssl("pkey", "-in", str(key), "-pubout", "-outform", "DER")
    if len(public) != 12 + PUBLIC_KEY_BYTES or not public.startswith(bytes.fromhex("302a300506032b6570032100")):
        msg = "the key is no Ed25519 key"
        raise FeedError(msg)
    with tempfile.TemporaryDirectory() as folder:
        message = Path(folder) / "message"
        message.write_bytes(CONTEXT + payload)
        signature = openssl("pkeyutl", "-sign", "-inkey", str(key), "-rawin", "-in", str(message))
    return envelope(payload, public[-PUBLIC_KEY_BYTES:], signature)


def envelope(payload: bytes, public: bytes, signature: bytes) -> bytes:
    """The one JSON object clients download."""
    data = {
        "payload": base64.b64encode(payload).decode(),
        "signatures": [
            {"key": hashlib.sha256(public).hexdigest()[:16], "signature": base64.b64encode(signature).decode()}
        ],
    }
    return (json.dumps(data) + "\n").encode()


def published(chain: Any) -> dict[str, Any] | None:  # noqa: ANN401 - the reviewed sibling script
    """The payload at `ADDRESS` now, None when there is no file yet. Its signature is the clients' business."""
    release = chain.get(f"releases/tags/{RELEASE}")
    if not release or not any(asset.get("name") == NAME for asset in release.get("assets", [])):
        return None
    data = json.loads(base64.b64decode(json.loads(chain.fetch(ADDRESS))["payload"], validate=True))
    return dict(data)


def main(arguments: list[str]) -> int:
    """The command line."""
    command, *rest = arguments or [""]
    if {"build": 1, "sign": 3}.get(command) != len(rest):
        print("Usage: release_feed.py build OUT | sign PAYLOAD KEY OUT", file=sys.stderr)
        return 2
    try:
        if command == "build":
            chain = load_chain()
            payload = build(
                channels(chain, chain.releases(chain.get)),
                published(chain),
                datetime.now(UTC),
                lambda tag: chain.get(f"releases/tags/{tag}") is None,
            )
            Path(rest[0]).write_bytes(payload)
            print(payload.decode(), end="")
        else:
            Path(rest[2]).write_bytes(sign(Path(rest[0]).read_bytes(), Path(rest[1])))
    except UNREADABLE as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
