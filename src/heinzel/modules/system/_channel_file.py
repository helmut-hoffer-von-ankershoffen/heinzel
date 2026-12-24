"""The signed file that names the newest release of each channel, read before any other way (`docs/CHANNEL_FILE.md`).

One small file at two fixed addresses, ours and GitHub's, costs none of the anonymous REST API's 60 requests an hour.
It counts only when a key in `_channel_keys` signed exactly its bytes, it is not expired, and its serial number is
neither lower than one this computer saw nor ahead of the clock: an old file served again, or one kept from changing,
is refused.

It names versions and the digests of their wheels, nothing else: hz builds the address itself and installs only when
the file, the release's acceptance marker and the downloaded bytes agree. Whatever is wrong, hz stays on its version and
says why: it never falls back to a way that checks less. Without a key in hz the file is not asked for, and Beta and Dev
are found as they were before it. Stable only learns faster from it: without a usable file it is found as before.

It also names each release's Mac app and our own plugins, with their digests, so nothing else is asked while nothing is
new.
"""

__lazy_modules__ = ["heinzel.modules.system"]

import base64
import hashlib
import json
import os
import re
import urllib.error
from collections.abc import Callable, Generator
from contextlib import contextmanager, suppress
from contextvars import ContextVar
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from pathlib import Path
from typing import Annotated, Literal, cast

from packaging.version import InvalidVersion, Version
from pydantic import AfterValidator, AwareDatetime, ConfigDict, Field, ValidationError, model_validator

from heinzel._adapter_system import SYSTEM_CLOCK
from heinzel.kernel import WheelRelease
from heinzel.modules.system import _channel_keys, _github
from heinzel.services.core._durable_state import set_aside
from heinzel.services.install._channels import ChannelFileError, NothingOfferedError, label
from heinzel.spec._model import BaseModel

REPOSITORY = "helmut-hoffer-von-ankershoffen/heinzel"
URL = f"https://github.com/{REPOSITORY}/releases/download/channels/channels.json"
"""The second address: the asset of a release with the tag `channels`, which is no version, so no lookup takes it."""
OWN_URL = "https://updates.heinzel.team/channels.json"
"""The first address, the same bytes. It is trusted for nothing: only the signature counts."""
WHEELS = f"https://github.com/{REPOSITORY}/releases/download/v"
CONTEXT = b"heinzel-channels-v1\n"
"""Signed before the payload, so a signature made for anything else never fits here."""
MAX_BYTES = 256 * 1024
LONGEST = timedelta(days=14)
"""The longest time a file may be valid: how long an attacker who can block new files can hide a release."""
CLOCK_SKEW = timedelta(minutes=10)
SEEN = "channels-seen.json"
RENEWED = timedelta(hours=24)
"""The writer renews the file daily; an older one may be kept from changing, so the other address is asked as well."""
RECENT = 300.0
"""Seconds for which the plugin check uses the file the release check just read."""
MAX_ARCHIVE_BYTES = 256 * 1024 * 1024
"""The largest Mac app the installer takes; the same as its own limit (a test holds them equal)."""
_PLUGIN = re.compile(r"heinzel-[a-z0-9]+(?:-[a-z0-9]+)*")


def _exact(version: str) -> str:
    try:
        parsed = Version(version)
    except InvalidVersion as exc:
        raise ValueError(str(exc)) from exc
    if str(parsed) != version or parsed.local is not None:
        msg = f"{version} is not written as a published version"
        raise ValueError(msg)
    return version


type ByHand = Literal["look", "start"]
_BY_HAND: ContextVar[ByHand | None] = ContextVar("hz_channel_file_by_hand", default=None)
WHAT = "The note of the last signed release list"


type ExactVersion = Annotated[str, AfterValidator(_exact)]
type Accepted = Callable[[str], str | None]
"""The digest of the wheel a release's acceptance marker accepted; None when it is not accepted."""
type Latest = tuple[str, str | None]
"""A version and its page on github.com."""
type Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class _Part(BaseModel):
    model_config = ConfigDict(frozen=True)  # unknown fields are ignored: a later release side may add some


class SignedArchive(_Part):
    """One Mac app archive of a release."""

    name: str
    sha256: Digest
    size: int = Field(gt=0, le=MAX_ARCHIVE_BYTES, strict=True)


class SignedArchives(_Part):
    """The two Mac apps; one that is missing was not proved."""

    native: SignedArchive | None = None
    electron: SignedArchive | None = None


class SignedApp(_Part):
    """A release's Mac app: the build the release side verified, and its archives."""

    commit: str = Field(pattern=r"^[0-9a-f]{40}$")
    source_ref: str
    run_id: int = Field(ge=1, strict=True)
    attempt: int = Field(ge=1, strict=True)
    archives: SignedArchives


class SignedPlugin(_Part):
    """The newest final version of one of our own plugins that works with the release, and its wheel on PyPI."""

    version: ExactVersion
    sha256: Digest


class SignedRelease(_Part):
    """One release: its version, when it was published, and the digest of its wheel. Its address hz builds itself."""

    version: ExactVersion
    published_at: AwareDatetime
    sha256: Digest
    mac: SignedApp | None = None
    plugins: dict[str, SignedPlugin] | None = None

    @model_validator(mode="after")
    def _own_names(self) -> "SignedRelease":
        if self.mac is not None:
            if self.mac.source_ref not in {"refs/heads/main", f"refs/tags/v{self.version}"}:
                msg = f"the Mac app of {self.version} was built from another source"
                raise ValueError(msg)
            for flavor, prefix in (("native", "heinzel-desktop-swift"), ("electron", "heinzel-desktop")):
                archive = getattr(self.mac.archives, flavor)
                if archive is not None and archive.name != f"{prefix}-{self.version}-darwin-arm64.tar.gz":
                    msg = f"{archive.name} is not the name of a Mac app of {self.version}"
                    raise ValueError(msg)
        for name, plugin in (self.plugins or {}).items():
            if not _PLUGIN.fullmatch(name) or Version(plugin.version).is_prerelease:
                msg = f"{name} {plugin.version} is no final version of a plugin of ours"
                raise ValueError(msg)
        return self

    def wheel_release(self) -> WheelRelease:
        """The release as the updater installs it: only ever from the official repository."""
        url = f"{WHEELS}{self.version}/heinzel-{self.version}-py3-none-any.whl"
        return WheelRelease(self.version, url, self.sha256, self.published_at)


class SignedChannels(_Part):
    """The newest release on Beta, on Dev and, if the file says it, on Stable; null for none."""

    beta: SignedRelease | None
    dev: SignedRelease | None
    stable: SignedRelease | None = None


class Channels(_Part):
    """The signed content: what each channel offers now, and what was withdrawn."""

    format: Literal[1]
    project: Literal["heinzel"]
    serial: int = Field(ge=1, strict=True)
    issued_at: AwareDatetime
    expires_at: AwareDatetime
    channels: SignedChannels
    earlier: tuple[SignedRelease, ...] = ()
    """Accepted releases before those, for who waits a minimum age: the newest one alone would start each wait anew."""
    withdrawn: frozenset[ExactVersion] = frozenset()

    @model_validator(mode="after")
    def _consistent(self) -> "Channels":
        beta, dev, stable = self.channels.beta, self.channels.dev, self.channels.stable
        if any(release is not None and Version(release.version).is_prerelease for release in (beta, stable)):
            msg = "Beta and Stable take plain versions only"
            raise ValueError(msg)
        if any(item is not None and item.version in self.withdrawn for item in (beta, dev, stable, *self.earlier)):
            msg = "a withdrawn version is offered"
            raise ValueError(msg)
        if not timedelta(0) < self.expires_at - self.issued_at <= LONGEST:
            msg = f"it is valid for longer than {LONGEST.days} days, or for no time"
            raise ValueError(msg)
        return self

    def due(self) -> bool:
        """Whether a newer file should be there by now: what it names may be behind, so the old ways are asked too."""
        return datetime.now(UTC) - self.issued_at >= RENEWED

    def named(self, channel: str) -> list[SignedRelease]:
        """What the file names for `channel`: Dev also takes Beta's candidate, whichever is newer."""
        found = (self.channels.beta, self.channels.dev) if channel == "dev" else (self.channels.beta,)
        return [release for release in found if release is not None]

    def older(self, channel: str, below: str, until: datetime) -> WheelRelease | None:
        """The newest release before `below` that `channel` takes and that was published by `until`; None for none."""
        plain = [item for item in self.earlier if channel == "dev" or not Version(item.version).is_prerelease]
        named = [*self.named(channel), *plain, *([] if self.channels.stable is None else [self.channels.stable])]
        found = [item for item in named if Version(item.version) < Version(below) and item.published_at <= until]
        newest = max(found, key=lambda item: Version(item.version), default=None)
        return None if newest is None else newest.wheel_release()

    def offered(self, channel: str) -> SignedRelease | None:
        """The newest release `channel` takes, Stable's included; None when the file names none for it."""
        found = [] if channel == "stable" else self.named(channel)
        found += [] if self.channels.stable is None else [self.channels.stable]
        return max(found, key=lambda release: Version(release.version), default=None)

    def app(self, version: str, flavor: str) -> SignedArchive | None:
        """The Mac app of `version` in `flavor` (native or electron); None when the file doesn't name it."""
        for release in (self.channels.beta, self.channels.dev, self.channels.stable):
            if release is not None and release.version == version and release.mac is not None:
                return None if Version(version).is_devrelease else getattr(release.mac.archives, flavor)
        return None

    def newest(self, channel: str, stable: WheelRelease | None, accepted: Accepted) -> WheelRelease:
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

    def wheel(self, version: str, accepted: Accepted) -> WheelRelease | None:
        """Release `version` when the file names it now; None when it doesn't, as for a final version that is Stable.

        Raises:
            ChannelFileError: If the file withdraws it, or no longer names a build or candidate only it can vouch for.
        """
        if version in self.withdrawn:
            msg = f"release {version} was withdrawn"
            raise ChannelFileError(msg)
        named = (*self.named("dev"), *self.earlier)
        found = next((item.wheel_release() for item in named if item.version == version), None)
        if found is None and Version(version).is_prerelease:
            msg = f"it does not name release {version} any more"
            raise ChannelFileError(msg)
        return None if found is None else _agreed(found, accepted)


def _agreed(release: WheelRelease, accepted: Accepted) -> WheelRelease:
    """`release`, once its own acceptance marker on GitHub names the digest the signed file does.

    Raises:
        ChannelFileError: If the marker is not there, as for a withdrawn release, or names another wheel.
    """
    if accepted(release.version) != release.sha256:
        msg = f"release {release.version} is withdrawn, or its acceptance names another wheel"
        raise ChannelFileError(msg)
    return release


def verified(content: bytes, keys: dict[str, str]) -> bytes:
    """The payload's exact bytes, once any key in `keys` signed them: the one in use or the spare.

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
    except (ValueError, KeyError, TypeError, RecursionError) as exc:  # RecursionError: brackets nested too deeply
        msg = "it is no signed file"
        raise ChannelFileError(msg) from exc
    for name, signature in signatures:
        if name not in keys:
            continue
        key = ed25519.Ed25519PublicKey.from_public_bytes(base64.b64decode(keys[name]))
        with suppress(InvalidSignature):
            key.verify(signature, CONTEXT + payload)
            return payload
    msg = "no key this version knows signed it"
    raise ChannelFileError(msg)


_LAST: dict[Path, tuple[float, Channels]] = {}
_ACCEPTED: dict[str, str] = {}
"""The file last used, by the place that remembers its serial number, and the digests acceptance markers agreed to.
Services are made anew for each check, so this process keeps them here."""


@contextmanager
def by_hand(how: ByHand) -> Generator[None]:
    """While a person updates by hand and the note of the serial number can't be read: look at today's file, or start.

    The plan looks and changes no note; the update takes today's file as the new start. Nothing else does either.
    """
    held = _BY_HAND.set(how)
    try:
        yield
    finally:
        _BY_HAND.reset(held)


class ChannelFile:
    """Reads the file and remembers the highest serial number seen, so an older file is never used again."""

    def __init__(self, repository: str, cache_dir: Path | None, keys: dict[str, str] | None = None) -> None:
        """Read for `repository`, only the official one has a file; `cache_dir` keeps the serial number seen."""
        self._keys = (_channel_keys.KEYS if keys is None else keys) if repository == REPOSITORY else {}
        self._seen = None if cache_dir is None else cache_dir / "release-index" / SEEN

    def read(self, timeout: float) -> Channels | None:
        """What the file names now; None only when this hz knows no key, so there is no file for it.

        Our own address comes first. GitHub's is asked when that one gives no usable file, or one that should have been
        renewed by now; the higher serial number wins. What one does wrong is told only when the other fails too.

        Raises:
            ChannelFileError: If it is missing or must not be used at both; the message says why.
            OSError: If neither can be reached, or they answer with an error.
        """
        if not self._keys:
            return None
        usable: list[Channels] = []
        problems: list[ChannelFileError | OSError] = []
        for ask in (_own_address, _github_address):
            try:
                read = self._checked(ask(timeout), now := datetime.now(UTC))
            except (ChannelFileError, OSError) as exc:
                problems.append(exc)
                continue
            usable.append(read)  # a lower serial number than the first one's was just refused
            if now - read.issued_at < RENEWED:
                break
        if not usable:
            refused = next((problem for problem in problems if isinstance(problem, ChannelFileError)), None)
            if refused is not None:
                raise refused
            raise problems[-1]
        if self._seen is not None and _BY_HAND.get() != "look":  # a plan's look is nothing hz goes by
            _LAST[self._seen] = (SYSTEM_CLOCK.monotonic(), usable[-1])
        return usable[-1]

    def newest(
        self, channel: str, timeout: float, indexed: Callable[[], WheelRelease | None], accepted: Accepted
    ) -> WheelRelease | None:
        """The release to follow on `channel`; None when this hz knows no key.

        `indexed` finds Stable on the package index: asked only when the file doesn't name it, or its marker disagrees.
        A digest the release's marker agreed to is not asked for again; installing always asks (`Channels.wheel`).

        Raises:
            NothingOfferedError: If there is nothing on the channel.
            ChannelFileError: If the file must not be used, or a release's marker names another wheel.
            OSError: If github.com can't be reached.
        """
        found = self.read(timeout)
        if found is None:
            return None

        own, offered = found.channels.stable, found.offered(channel)
        if own is not None and offered is not None:
            release = offered.wheel_release()
            listed = indexed() if found.due() else None
            if listed is not None and listed.version not in found.withdrawn | {release.version}:
                release = max(release, listed, key=lambda item: Version(item.version))
            if release is listed:
                return release
            if _ACCEPTED.get(release.version) == release.sha256:
                return release
            if offered is not own or accepted(own.version) == own.sha256:
                _ACCEPTED[release.version] = _agreed(release, accepted).sha256
                return release
        return found.newest(channel, indexed(), accepted)

    def stable(self, timeout: float, otherwise: Callable[[], Latest]) -> Latest:
        """Stable's version and page; `otherwise` finds it without the file, and also counts once the file is due.

        Raises:
            OSError: If the file doesn't say it and nobody else answers.
            ValueError: If the file doesn't say it and what answers is no release.
        """
        found: Channels | None = None
        with suppress(ChannelFileError, OSError):
            found = self.read(timeout)
        if found is None or found.channels.stable is None:
            return otherwise()
        version = found.channels.stable.version
        if found.due():
            with suppress(OSError, ValueError, KeyError, TypeError):  # the file still says something
                listed = otherwise()
                if listed[0] not in found.withdrawn and Version(listed[0]) > Version(version):
                    return listed
        return version, f"https://github.com/{REPOSITORY}/releases/tag/v{version}"

    def plugins(self, channel: str, timeout: float) -> dict[str, SignedPlugin]:
        """Our own plugins' newest versions for the hz `channel` offers; empty when the file doesn't say or is due.

        Whoever isn't named is asked for on the package index, as without the file. It never means that it is gone.
        """
        last = _LAST.get(self._seen) if self._seen is not None and self._keys else None
        with suppress(ChannelFileError, OSError):
            found = last[1] if last and SYSTEM_CLOCK.monotonic() - last[0] < RECENT else self.read(timeout)
            offered = None if found is None or found.due() else found.offered(channel)
            return (offered.plugins if offered is not None else None) or {}
        return {}

    def app(self, version: str, flavor: str, timeout: float) -> SignedArchive | None:
        """The Mac app of `version` the release side proved; None when no usable file names it."""
        with suppress(ChannelFileError, OSError):
            found = self.read(timeout)
            return None if found is None else found.app(version, flavor)
        return None

    def _checked(self, content: bytes, now: datetime) -> Channels:
        """The content of a file that may be used now; its serial number is remembered.

        Raises:
            ChannelFileError: If it is too large, not signed, malformed, expired, issued later or older than one seen.
        """
        if len(content) > MAX_BYTES:
            msg = "it is too large"
            raise ChannelFileError(msg)
        payload = verified(content, self._keys)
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
        self._never_back(found.serial, hashlib.sha256(payload).hexdigest())
        return found

    def _never_back(self, serial: int, digest: str) -> None:
        """Refuse a serial number below the highest seen, or the same one with other content; remember a higher one.

        One number for all keys: anyone can cut a signature out of an older file, so a count of its own for each key
        would let that file pass as the other key's.

        Raises:
            ChannelFileError: If the file is older than one this computer used, or a second one with its number, or the
                number can't be read, or is damaged and no person updates by hand (`by_hand`).
        """
        if self._seen is None:
            return
        try:
            last = self._last()
        except OSError as exc:  # it may be fine: never put aside
            raise ChannelFileError(self._closed(exc.strerror or type(exc).__name__)) from exc
        if last is None:
            how = _BY_HAND.get()
            if how == "look":
                return
            if how is None:
                msg = (
                    "hz can't read which signed release list it used last, so it uses none; `hz system update` starts "
                    "again from today's"
                )
                raise ChannelFileError(msg)
            if set_aside(self._seen, WHAT) is None:
                raise ChannelFileError(self._closed("damaged, and it can't be put aside"))
            last = (0, None)
        highest, known = last
        if serial < highest:
            msg = f"its serial number {serial} is lower than {highest}, seen before"
            raise ChannelFileError(msg)
        if serial == highest:
            if digest != known:
                msg = f"its serial number {serial} was seen with other content"
                raise ChannelFileError(msg)
            return
        partial = self._seen.with_name(f".{SEEN}.{os.getpid()}")
        with suppress(OSError):
            self._seen.parent.mkdir(parents=True, exist_ok=True)
            partial.write_text(json.dumps({"serial": serial, "sha256": digest}), encoding="utf-8")
            partial.replace(self._seen)

    def _last(self) -> tuple[int, str | None] | None:
        """The highest serial number seen and its file's digest: zero without a note, None when it is damaged.

        Raises:
            OSError: If the note is there and can't be read now.
        """
        if self._seen is None:
            return 0, None
        try:
            kept = json.loads(self._seen.read_text(encoding="utf-8"))
            serial, digest = kept["serial"], kept["sha256"]
            return (serial, digest) if type(serial) is int and isinstance(digest, str) else None
        except FileNotFoundError:
            return 0, None
        except (ValueError, TypeError, KeyError, RecursionError):
            return None

    def _closed(self, why: str) -> str:
        shown = str(self._seen).replace(f"{Path.home()}/", "~/", 1)
        return (
            f"hz can't read which signed release list it used last ({shown}: {why}), so it uses none. Try again; if "
            "this stays, make that file and its folder yours again"
        )

    @property
    def problem(self) -> str | None:
        """Why no list is used: `damaged`, which a person's update ends, or words for a note that can't be read now."""
        if not self._keys:
            return None
        try:
            return None if self._last() is not None else "damaged"
        except OSError as exc:
            return self._closed(exc.strerror or type(exc).__name__)


def _own_address(timeout: float) -> bytes:
    return _found(lambda: _github.read_unredirected(OWN_URL, timeout, MAX_BYTES))


def _github_address(timeout: float) -> bytes:
    return _found(lambda: _github.read_asset(URL, timeout))


def _found(ask: Callable[[], bytes]) -> bytes:
    """What an address answers.

    Raises:
        ChannelFileError: If there is no file.
        HTTPError: If it answers with another error (an `OSError`).
        OSError: If it can't be reached.
    """
    try:
        return ask()
    except urllib.error.HTTPError as exc:
        exc.close()
        if exc.code != HTTPStatus.NOT_FOUND:
            raise
        msg = "it is not there"
        raise ChannelFileError(msg) from None
