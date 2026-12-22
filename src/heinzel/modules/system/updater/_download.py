"""A download that failed: nothing was installed, so an automatic update tries again soon, not in six hours (ADR 0116).

Only a network or a server that did not answer counts, or a release the package index doesn't list yet. A refused
digest, a version conflict or anything after uv changed the tool folder is a failure of the update itself and keeps the
long wait.
"""

import re
from collections.abc import Collection

from packaging.requirements import InvalidRequirement, Requirement
from packaging.utils import canonicalize_name

from heinzel import HeinzelError

_AWAY = re.compile(
    r"error sending request|error decoding response body|request or response body error"
    r"|HTTP status server error|HTTP Error 5\d\d"
    r"|network timeout|timed out|connection (?:refused|reset|aborted|closed)|remote end closed"
    r"|could not resolve|couldn't resolve|name resolution|nodename nor servname|name or service not known"
    r"|failed to lookup address|failed to connect|error connecting to|could not connect|couldn't connect"
    r"|network is (?:unreachable|down)|no route to host|could not be reached",
    re.IGNORECASE,
)
"""How uv, git, gh and Python say that a server could not be reached or stopped answering."""


class DownloadFailedError(HeinzelError):
    """An automatic update could not be downloaded; the installed tool was not changed."""

    def __init__(
        self, why: str = "The update couldn't be downloaded: the network or the server didn't answer."
    ) -> None:
        super().__init__(why)


class NotThereYetError(DownloadFailedError):
    """An announced release isn't in the package index uv reads yet; nothing was changed (lqgqx).

    hz learns of a release from the index's answer about the project. uv reads another page, which PyPI keeps for up to
    ten minutes, so a release can be announced minutes before it can be installed.
    """

    def __init__(self, releases: list[str]) -> None:
        super().__init__(f"The package index doesn't list {', '.join(releases)} yet; nothing was changed.")
        self.releases = releases


_MISSING = re.compile(r"there is no version of ([\w.-]+==[\w.+!-]*\w)")
_CUT_OFF = re.compile(r"The requested version, v?\S+ was published at")


def not_there_yet(words: str, announced: Collection[str]) -> list[str]:
    """The `announced` releases (`name==version`) uv finds no version for, unless its cut-off time is the reason."""
    if _CUT_OFF.search(words):  # it is there, and waiting doesn't bring it nearer
        return []
    missing = {_release(found) for found in _MISSING.findall(words)}
    return [release for release in announced if _release(release) in missing]


def _release(text: str) -> tuple[str, str]:
    try:
        requirement = Requirement(text)
    except InvalidRequirement:
        return text, ""
    return canonicalize_name(requirement.name), str(requirement.specifier)


def not_downloaded(error: Exception, announced: Collection[str]) -> DownloadFailedError | None:
    """What stopped the download when `error` says so: a server that is away, or a release that isn't there yet."""
    missing = not_there_yet(str(error), announced)
    if not missing and not server_away(error):
        return None
    why = NotThereYetError(missing) if missing else DownloadFailedError()
    why.__cause__ = error
    return why


def raise_if_away(error: Exception) -> None:
    """Raise `error` again when it says that a server could not be reached; any other one is the caller's to judge."""
    if server_away(error):
        raise error


def server_away(words: str | BaseException) -> bool:
    """Whether a tool's output, or an exception with its causes, says that a server could not be reached."""
    if isinstance(words, str):
        return bool(_AWAY.search(words))
    seen: list[BaseException] = []
    error: BaseException | None = words
    while error is not None and error not in seen:
        if isinstance(error, ConnectionError | TimeoutError) or _AWAY.search(str(error)):
            return True
        seen.append(error)
        error = error.__cause__ or error.__context__
    return False
