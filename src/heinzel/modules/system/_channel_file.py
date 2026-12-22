"""The signed file that names the newest release on Beta and Dev, read before any other way (`docs/CHANNEL_FILE.md`).

One small file at a fixed address on github.com costs none of the anonymous REST API's 60 requests an hour. It counts
only when a key in `_channel_keys` signed exactly its bytes, it is not expired, and its serial number is neither lower
than one this computer saw nor ahead of the clock: an old file served again, or one kept from changing, is refused.

It names versions and the digests of their wheels, nothing else: hz builds the address itself and installs only when
the file, the release's acceptance marker and the downloaded bytes agree. Whatever is wrong, hz stays on its version and
says why: it never falls back to a way that checks less. Without a key in hz the file is not asked for, and Beta and Dev
are found as they were before it.
"""

__lazy_modules__ = ["heinzel.modules.system"]

import base64
import hashlib
import json
import os
import urllib.error
from collections.abc import Callable
from contextlib import suppress
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from pathlib import Path
from typing import Annotated, Literal, cast

from packaging.version import InvalidVersion, Version
from pydantic import AfterValidator, AwareDatetime, BaseModel, ConfigDict, Field, ValidationError, model_validator

from heinzel.kernel import EdgeRelease
from heinzel.modules.system import _channel_keys, _github
from heinzel.services.install._channels import ChannelFileError, NothingOfferedError, label

REPOSITORY = "helmut-hoffer-von-ankershoffen/heinzel"
URL = f"https://github.com/{REPOSITORY}/releases/download/channels/channels.json"
"""The fixed address: the asset of a release with the tag `channels`, which is no version, so no lookup takes it."""
WHEELS = f"https://github.com/{REPOSITORY}/releases/download/v"
CONTEXT = b"heinzel-channels-v1\n"
"""Signed before the payload, so a signature made for anything else never fits here."""
MAX_BYTES = 256 * 1024
LONGEST = timedelta(days=14)
"""The longest time a file may be valid: how long an attacker who can block new files can hide a release."""
CLOCK_SKEW = timedelta(minutes=10)
SEEN = "channels-seen.json"


def _exact(version: str) -> str:
    try:
        parsed = Version(version)
    except InvalidVersion as exc:
        raise ValueError(str(exc)) from exc
    if str(parsed) != version or parsed.local is not None:
        msg = f"{version} is not written as a published version"
        raise ValueError(msg)
    return version


type ExactVersion = Annotated[str, AfterValidator(_exact)]
type Accepted = Callable[[str], str | None]
"""The digest of the wheel a release's acceptance marker accepted; None when it is not accepted."""
type Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class _Part(BaseModel):
    model_config = ConfigDict(frozen=True)  # unknown fields are ignored: a later release side may add some


class SignedRelease(_Part):
    """One release: its version, when it was published, and the digest of its wheel. Its address hz builds itself."""

    version: ExactVersion
    published_at: AwareDatetime
    sha256: Digest

    def wheel_release(self) -> EdgeRelease:
        """The release as the updater installs it: only ever from the official repository."""
        url = f"{WHEELS}{self.version}/heinzel-{self.version}-py3-none-any.whl"
        return EdgeRelease(self.version, url, self.sha256, self.published_at)


class SignedChannels(_Part):
    """The newest release on Beta and on Dev, null for none."""

    beta: SignedRelease | None
    dev: SignedRelease | None


class Channels(_Part):
    """The signed content: what each channel offers now, and what was withdrawn."""

    format: Literal[1]
    project: Literal["heinzel"]
    serial: int = Field(ge=1, strict=True)
    issued_at: AwareDatetime
    expires_at: AwareDatetime
    channels: SignedChannels
    withdrawn: frozenset[ExactVersion] = frozenset()

    @model_validator(mode="after")
    def _consistent(self) -> "Channels":
        beta, dev = self.channels.beta, self.channels.dev
        if beta is not None and Version(beta.version).is_prerelease:
            msg = "Beta takes plain versions only"
            raise ValueError(msg)
        if any(release is not None and release.version in self.withdrawn for release in (beta, dev)):
            msg = "a withdrawn version is offered"
            raise ValueError(msg)
        if not timedelta(0) < self.expires_at - self.issued_at <= LONGEST:
            msg = f"it is valid for longer than {LONGEST.days} days, or for no time"
            raise ValueError(msg)
        return self

    def named(self, channel: str) -> list[SignedRelease]:
        """What the file names for `channel`: Dev also takes Beta's candidate, whichever is newer."""
        found = (self.channels.beta, self.channels.dev) if channel == "edge" else (self.channels.beta,)
        return [release for release in found if release is not None]

    def newest(self, channel: str, stable: EdgeRelease | None, accepted: Accepted) -> EdgeRelease:
        """The newer of what the file names for `channel` and `stable`, Stable's release; never a withdrawn version.

        So a file that falls behind Stable never holds a Mac back.

        Raises:
            NothingOfferedError: If there is neither.
        """
        found = [release.wheel_release() for release in self.named(channel)]
        if stable is not None and stable.version not in self.withdrawn:
            found.append(stable)
        if not found:
            msg = f"no published release to follow on {label(channel)}"
            raise NothingOfferedError(msg)
        release = max(found, key=lambda item: Version(item.version))
        return release if release is stable else _agreed(release, accepted)

    def wheel(self, version: str, accepted: Accepted) -> EdgeRelease | None:
        """Release `version` when the file names it now; None when it doesn't, as for a final version that is Stable.

        Raises:
            ChannelFileError: If the file withdraws it, or no longer names a build or candidate only it can vouch for.
        """
        if version in self.withdrawn:
            msg = f"release {version} was withdrawn"
            raise ChannelFileError(msg)
        found = next((item.wheel_release() for item in self.named("edge") if item.version == version), None)
        if found is None and Version(version).is_prerelease:
            msg = f"it does not name release {version} any more"
            raise ChannelFileError(msg)
        return None if found is None else _agreed(found, accepted)


def _agreed(release: EdgeRelease, accepted: Accepted) -> EdgeRelease:
    """`release`, once its own acceptance marker on GitHub names the digest the signed file does.

    Raises:
        ChannelFileError: If the marker is not there, as for a withdrawn release, or names another wheel.
    """
    if accepted(release.version) != release.sha256:
        msg = f"release {release.version} is withdrawn, or its acceptance names another wheel"
        raise ChannelFileError(msg)
    return release


def verified(content: bytes, keys: dict[str, str]) -> tuple[bytes, list[str]]:
    """The payload's exact bytes, and the names of the keys in `keys` that signed them: at least one.

    Raises:
        ChannelFileError: If the envelope can't be read or no known key signed the payload.
    """
    from cryptography.exceptions import InvalidSignature  # noqa: PLC0415 - only on Beta and Dev
    from cryptography.hazmat.primitives.asymmetric import ed25519  # noqa: PLC0415 - as above

    try:
        envelope = cast("dict[str, object]", json.loads(content))
        payload = base64.b64decode(cast("str", envelope["payload"]), validate=True)
        signatures = [
            (str(item["key"]), base64.b64decode(cast("str", item["signature"]), validate=True))
            for item in cast("list[dict[str, object]]", envelope["signatures"])
        ]
    except (ValueError, KeyError, TypeError) as exc:
        msg = "it is no signed file"
        raise ChannelFileError(msg) from exc
    signers: list[str] = []
    for name, signature in signatures:
        if name not in keys:
            continue
        key = ed25519.Ed25519PublicKey.from_public_bytes(base64.b64decode(keys[name]))
        with suppress(InvalidSignature):
            key.verify(signature, CONTEXT + payload)
            signers.append(name)
    if not signers:
        msg = "no key this version knows signed it"
        raise ChannelFileError(msg)
    return payload, signers


class ChannelFile:
    """Reads the file and remembers the highest serial number seen, so an older file is never used again."""

    def __init__(self, repository: str, cache_dir: Path | None, keys: dict[str, str] | None = None) -> None:
        """Read for `repository`, only the official one has a file; `cache_dir` keeps the serial number seen."""
        self._keys = (_channel_keys.KEYS if keys is None else keys) if repository == REPOSITORY else {}
        self._seen = None if cache_dir is None else cache_dir / "release-index" / SEEN

    def read(self, timeout: float) -> Channels | None:
        """What the file names now; None only when this hz knows no key, so there is no file for it.

        Raises:
            ChannelFileError: If it is missing or must not be used; the message says why.
            HTTPError: If github.com answers with another error (an `OSError`).
            OSError: If github.com can't be reached.
        """
        if not self._keys:
            return None
        try:
            return self._checked(_github.read_asset(URL, timeout), datetime.now(UTC))
        except urllib.error.HTTPError as exc:
            exc.close()
            if exc.code != HTTPStatus.NOT_FOUND:
                raise
            msg = "it is not there"
            raise ChannelFileError(msg) from None

    def _checked(self, content: bytes, now: datetime) -> Channels:
        """The content of a file that may be used now; its serial number is remembered.

        Raises:
            ChannelFileError: If it is too large, not signed, malformed, expired, issued later or older than one seen.
        """
        if len(content) > MAX_BYTES:
            msg = "it is too large"
            raise ChannelFileError(msg)
        payload, signers = verified(content, self._keys)
        try:
            found = Channels.model_validate_json(payload)
        except ValidationError as exc:
            msg = f"its content does not fit: {exc.errors()[0]['msg']}"
            raise ChannelFileError(msg) from exc
        if now >= found.expires_at:
            msg = f"it expired {found.expires_at:%Y-%m-%d %H:%M} UTC"
            raise ChannelFileError(msg)
        latest = now + CLOCK_SKEW
        if found.issued_at > latest or found.serial > latest.timestamp():  # serial numbers are Unix seconds
            msg = "it was issued in the future"
            raise ChannelFileError(msg)
        self._never_back(signers, found.serial, hashlib.sha256(payload).hexdigest())
        return found

    def _never_back(self, signers: list[str], serial: int, digest: str) -> None:
        """Refuse a serial number below the highest seen, or the same one with other content; remember a higher one.

        Each key has its own count, so a file signed with a spare key alone is not held up by one a lost key signed.

        Raises:
            ChannelFileError: If the file is older than one this computer used, or a second one with its number.
        """
        if self._seen is None:
            return
        seen = self._counts()
        for highest, known in (seen[name] for name in signers if name in seen):
            if serial < highest:
                msg = f"its serial number {serial} is lower than {highest}, seen before"
                raise ChannelFileError(msg)
            if serial == highest and digest != known:
                msg = f"its serial number {serial} was seen with other content"
                raise ChannelFileError(msg)
        counts = {**seen, **dict.fromkeys(signers, (serial, digest))}
        if counts == seen:
            return
        partial = self._seen.with_name(f".{SEEN}.{os.getpid()}")
        with suppress(OSError):
            self._seen.parent.mkdir(parents=True, exist_ok=True)
            partial.write_text(json.dumps(counts), encoding="utf-8")
            partial.replace(self._seen)

    def _counts(self) -> dict[str, tuple[int, str]]:
        """The highest serial number seen by key, with its content's digest; nothing when missing or corrupt."""
        try:
            kept = cast("dict[str, list[object]]", json.loads(cast("Path", self._seen).read_text(encoding="utf-8")))
            return {name: (int(cast("int", serial)), str(digest)) for name, (serial, digest) in kept.items()}
        except (OSError, ValueError, TypeError, AttributeError):
            return {}
