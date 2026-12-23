"""A download that failed: nothing was installed, so an automatic update tries again soon, not in six hours (ADR 0116).

Only a network or a server that did not answer counts. A release that is not there, a refused digest, a version
conflict or anything after uv changed the tool folder is a failure of the update itself and keeps the long wait.
"""

import re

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

    def __init__(self) -> None:
        super().__init__("The update couldn't be downloaded: the network or the server didn't answer.")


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
