"""The update channels Dev, Beta and Stable: what each takes and what it is called (ADR 0114, amended 22 Dec 2026).

One rule for the updater, the installer and the release cache, so they can't disagree:

- `stable`: final versions `X.Y.Z` that GitHub does not flag as a pre-release.
- `beta`: those, and accepted final versions still flagged as a pre-release: the candidates, the same files as later.
- `edge`, shown as Dev: everything, also builds `X.Y.Z.devN` and the earlier release candidates `X.Y.ZrcN`.

`edge` stays the stored word: an older hz, which an update can roll back to, knows no `dev`. Versions decide by order,
and nothing here or in its callers ever moves an installation back.
"""

import re
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from typing import Protocol

from packaging.version import Version

CANDIDATE_CHANNELS = frozenset({"beta", "edge"})
"""The channels that install a release's own wheel from GitHub, bound by its digest, before it is Stable."""
_LABELS = {"edge": "Dev", "beta": "Beta", "release": "stable"}
_BUILT = re.compile(r"\d+\.\d+\.\d+\.dev\d+")
_BUILD = re.compile(r"(?<![\w/=@.-])(v?\d+\.\d+\.\d+(?:rc\d+)?)\.dev(\d+)(?![\w-])")


def label(channel: str) -> str:
    """What people read for a stored channel: `edge` is Dev."""
    return _LABELS.get(channel, channel)


def shown_version(text: str) -> str:
    """`text`, a version or a sentence, with each build as people read it: `0.9.100-dev.31`, not `0.9.100.dev31`.

    A version inside a requirement, a URL or a file name stays as it is: tools read those.
    """
    return _BUILD.sub(r"\1-dev.\2", text)


def without_app(version: str) -> bool:
    """Whether `version` is a build of Dev, `X.Y.Z.devN`: its release has the wheel alone, never a Mac app.

    An app comes only from the workflows that sign and notarize candidates and releases (ADR 0114).
    """
    return _BUILT.fullmatch(version) is not None


def app_stays(app: str | None) -> str:
    """What happens to the Mac app at version `app` when hz runs a build: one line, and no fault."""
    at = "as it is" if app is None else f"at {shown_version(app)}"
    return f"The Mac app stays {at}; Dev builds have none."


def takes(channel: str, version: Version, *, flagged: bool) -> bool:
    """Whether `channel` offers a published `version`, `flagged` as a pre-release on GitHub or not.

    A flagged final version also has to be accepted before anyone gets it; `offered` asks for that.
    """
    if version.local is not None:
        return False
    if channel == "edge":
        return True
    return not version.is_prerelease and (channel == "beta" or not flagged)


@dataclass(frozen=True, slots=True)
class Offer:
    """One published release: its version, GitHub's pre-release flag and, when it has one, its wheel's digest."""

    version: Version
    flagged: bool = False
    sha256: str | None = None


def offered(channel: str, offers: Iterable[Offer], accepted: Callable[[str], str | None]) -> Iterator[Offer]:
    """What `channel` offers, newest first; `accepted` answers the wheel digest a release's acceptance accepted.

    It is asked only for a flagged final version, and only when the caller gets that far.

    Yields:
        Each offer, the newest first.
    """
    for offer in sorted(offers, key=lambda item: item.version, reverse=True):
        if not takes(channel, offer.version, flagged=offer.flagged):
            continue
        if offer.flagged and not offer.version.is_prerelease:
            digest = accepted(str(offer.version))
            if not digest or digest != offer.sha256:
                continue
        yield offer


class NothingOfferedError(ValueError):
    """No published release is one the channel takes."""


class ChannelFileError(ValueError):
    """The signed channel file is missing or must not be used, with why: the installed version stays."""

    def __init__(self, reason: str) -> None:
        """Say `reason` in a sentence a person can read."""
        super().__init__(f"the signed list of new releases can't be used: {reason}")


class _Source[R](Protocol):
    """What a release source answers for the channels before Stable."""

    def beta_release(self, timeout: float) -> R: ...
    def edge_release(self, timeout: float) -> R: ...


def channel_release[R](source: _Source[R], channel: str, timeout: float) -> R:
    """The newest release `channel` (Beta or Dev) takes, with its wheel; whatever `source` raises passes through."""
    return source.beta_release(timeout) if channel == "beta" else source.edge_release(timeout)


__all__ = [
    "CANDIDATE_CHANNELS",
    "ChannelFileError",
    "NothingOfferedError",
    "Offer",
    "app_stays",
    "channel_release",
    "label",
    "offered",
    "shown_version",
    "takes",
    "without_app",
]
