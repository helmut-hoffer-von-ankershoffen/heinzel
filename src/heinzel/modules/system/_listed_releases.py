"""What GitHub's answers about releases say: the version a tag names, its wheel with its digest, when it was published.

Nothing here asks: `_service.GitHubReleases` does. Every field comes from outside and is checked before it counts.
"""

__lazy_modules__ = [
    "heinzel.modules.system",
]

import re
import unicodedata
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime
from typing import cast

from packaging.version import InvalidVersion, Version

from heinzel.kernel import WheelRelease
from heinzel.modules.system import _release_index
from heinzel.services.install._channels import NothingOfferedError, Offer, label, offered, takes
from heinzel.services.install._passed import Candidate

DEFAULT_REPOSITORY = "helmut-hoffer-von-ankershoffen/heinzel"
"""Where releases come from when the installation doesn't say, e.g. in a development checkout."""
RELEASE_WHEELS = f"https://github.com/{DEFAULT_REPOSITORY}/releases/download/v"
"""Where each release's wheel lives; Dev installs only from here (ADR 0114)."""
CONTROLS = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f\u2028\u2029]")
"""Control characters but tab and line feed, and the Unicode line and paragraph separators."""
ZERO_WIDTH_JOINER = "\u200d"
"""The one invisible format character kept: emoji are built with it."""
VARIATION_SELECTORS = re.compile(r"[\U000e0100-\U000e01ef]|(?<=[\ufe00-\ufe0f])[\ufe00-\ufe0f]+|^[\ufe00-\ufe0f]+")
"""Supplementary variation selectors, and the basic ones but the first after a character (emoji need U+FE0F): a run of
them after one visible character can carry a payload a reader can't see."""
_SHA256 = re.compile(r"[0-9a-f]{64}")


def clean(text: str) -> str:
    """Third-party text without control or invisible format characters, with line feeds for line breaks.

    Format characters (Unicode category Cf) are bidirectional controls, zero-width characters and tag characters: they
    make text show something other than it says, or hide text a reader can't see but a model reads. So can a run of
    variation selectors, which keeps at most one.
    """
    text = CONTROLS.sub("", text.replace("\r\n", "\n").replace("\r", "\n"))
    text = "".join(c for c in text if c == ZERO_WIDTH_JOINER or unicodedata.category(c) != "Cf")
    return VARIATION_SELECTORS.sub("", text)


def _tagged_version(release: dict[str, object]) -> Version | None:
    """The version a published release's tag names; None for a draft and for a tag that is no version."""
    if release.get("draft") is not False:
        return None
    try:
        return Version(clean(str(release.get("tag_name", ""))).removeprefix("v"))
    except InvalidVersion:
        return None


def published_version(item: object, *, prereleases: bool) -> Version | None:
    """A published release's version from GitHub's answer; None for drafts, unwanted pre-releases and non-releases."""
    if not isinstance(item, dict):
        return None
    release = cast("dict[str, object]", item)
    version = _tagged_version(release)
    if version is None:
        return None
    if (_release_index.flagged(release) or version.is_prerelease) and not prereleases:
        return None
    if _release_index.flagged(release) and not version.is_prerelease:
        return None  # a final version still held for acceptance (ADR 0114): not released yet, whoever asks
    return version


def not_accepted(_version: str) -> str | None:
    return None


def offered_release(
    releases: list[object], channel: str = "dev", accepted: Callable[[str], str | None] = not_accepted
) -> WheelRelease:
    """The highest release in `releases` that `channel` takes, with its wheel and that wheel's digest, each checked.

    Drafts, final versions still held for acceptance and tags of another shape never count. The installer then
    verifies the wheel against the digest GitHub computed for the asset.

    Raises:
        NothingOfferedError: If no release counts.
        ValueError: If the highest one has no wheel of the official repository with a digest.
    """
    found = {
        Offer(version, _release_index.flagged(release), _wheel_digest(release, version)): release
        for release in (cast("dict[str, object]", item) for item in releases if isinstance(item, dict))
        if (version := _tagged_version(release)) is not None
    }
    newest = next(offered(channel, found, accepted), None)
    if newest is None:
        msg = f"no published release to follow on {label(channel)}"
        raise NothingOfferedError(msg)
    version, release = newest.version, found[newest]
    if newest.sha256 is None:
        msg = f"release {version} has no wheel with a digest to install on {label(channel)}"
        raise ValueError(msg)
    # A moment that is absent, odd or without a time zone is unknown: too new for updates that wait any hours.
    return WheelRelease(str(version), _wheel_url(version), newest.sha256, moment_of(release.get("published_at")))


def candidates(releases: list[object], channel: str) -> list[Candidate]:
    """The published releases that `channel` takes, highest first, before anybody asks for their tests.

    What GitHub doesn't flag as a pre-release passed if it is Latest (`settled`). One without a wheel and a digest never
    passes.
    """
    found = list[Candidate]()
    for item in releases:
        release = cast("dict[str, object]", item) if isinstance(item, dict) else {}
        version, flagged = _tagged_version(release), _release_index.flagged(release)
        if version is None or not takes(channel, version, flagged=flagged):
            continue
        digest, since = _wheel_digest(release, version), moment_of(release.get("published_at"))
        wheel = WheelRelease(str(version), _wheel_url(version), digest or "", since)
        found.append(Candidate(wheel, not flagged and not version.is_prerelease and digest is not None, since))
    return sorted(found, key=version_of, reverse=True)


def settled(candidate: Candidate, latest: Callable[[], Version | None]) -> Candidate:
    """`candidate`, which passed without a marker only if it is GitHub's `latest` release.

    A final release is published without the pre-release flag before its tests ran, and becomes Latest once they
    accepted it (ADR 0114). Until then, and while nobody can say which release is Latest, its marker decides.
    """
    return replace(candidate, passed=False) if candidate.passed and version_of(candidate) != latest() else candidate


def version_of(candidate: Candidate) -> Version:
    return Version(candidate.release.version)


def _wheel_url(version: Version) -> str:
    return f"{RELEASE_WHEELS}{version}/heinzel-{version}-py3-none-any.whl"


def _wheel_digest(release: dict[str, object], version: Version) -> str | None:
    """The sha256 GitHub computed for the official wheel of `version` in `release`; None when there is none."""
    expected = _wheel_url(version)
    assets = release.get("assets")
    for asset in cast("list[object]", assets) if isinstance(assets, list) else []:
        fields = cast("dict[str, object]", asset) if isinstance(asset, dict) else {}
        digest = fields.get("digest")
        if (
            fields.get("name") == expected.rsplit("/", 1)[1]
            and fields.get("browser_download_url") == expected
            and isinstance(digest, str)
            and digest.startswith("sha256:")
            and _SHA256.fullmatch(digest.removeprefix("sha256:"))
        ):
            return digest.removeprefix("sha256:")
    return None


def moment_of(published: object) -> datetime | None:
    """GitHub's `published_at` as an aware UTC moment; None if absent or odd."""
    if not isinstance(published, str):
        return None
    try:
        moment = datetime.fromisoformat(published)
    except ValueError:
        return None
    return moment.astimezone(UTC) if moment.tzinfo is not None else None
