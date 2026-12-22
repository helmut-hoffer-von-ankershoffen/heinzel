"""How a restart hands its secrets to the process it becomes: through a pipe, never the environment (bead 7mweu).

A process's first environment stays readable for its whole life to every program of the same user (`ps eww` on macOS,
`/proc/<pid>/environ` on Linux); removing a variable at start doesn't change that. So `HEINZEL_UI_RESUME` names only
two inherited descriptors, `<socket fd>:pipe-<fd>`, and the pipe carries the session token and the browser-bridge
token. Whoever reads the pipe empties it, and only the successor inherits it.

The older form, `<socket fd>:<token>` with the bridge token in `HEINZEL_UI_BROWSER_BRIDGE`, is still read, so an update
can restart a service whose running version (before 0.9.99) still writes it. Its tokens stay visible until the next
restart. Remove it, and `heinzel.heads.web.BROWSER_BRIDGE` with it, in the first version after 0.9.99.
"""

import json
import os
import re
import stat
from typing import cast

_PIPE = re.compile(r"(\d{1,9}):pipe-(\d{1,9})")
_MAX_BYTES = 4096
"""More than both tokens need, and less than any pipe holds, so writing before a reader exists never blocks."""
_STANDARD_STREAMS = 2


def offer(listener: int, token: str, bridge: str | None) -> tuple[str, int]:
    """Put the tokens into a new pipe: the value of `HEINZEL_UI_RESUME`, and the inheritable descriptor it names.

    Raises:
        ValueError: If the tokens are longer than a handover may be.
        OSError: If no pipe can be made.
    """
    payload = json.dumps({"token": token, "bridge": bridge}).encode()
    if len(payload) > _MAX_BYTES:
        msg = "The restart handover is too large."
        raise ValueError(msg)
    reader, writer = os.pipe()
    try:
        os.write(writer, payload)
        os.set_inheritable(reader, True)  # noqa: FBT003 - os API
    except OSError:
        os.close(reader)
        raise
    finally:
        os.close(writer)
    return f"{listener}:pipe-{reader}", reader


def accept(resume: str | None, bridge: str | None) -> tuple[str | None, str | None]:
    """The handed-over `<socket fd>:<token>` and bridge token, from the pipe or from an older version's variables.

    A pipe that isn't one, or holds something else, hands over no token, only `<socket fd>:`: the server then starts
    a fresh session on that socket, which would otherwise keep its own port busy.
    """
    named = _PIPE.fullmatch(resume or "")
    if named is None:
        return resume, bridge
    token, handed = _drain(int(named[2]))
    return f"{named[1]}:{token or ''}", handed


def _drain(reader: int) -> tuple[str | None, str | None]:
    """Read the tokens and close the pipe; a descriptor that isn't an inherited pipe is left alone."""
    try:
        if reader <= _STANDARD_STREAMS or not stat.S_ISFIFO(os.fstat(reader).st_mode):
            return None, None
        try:
            os.set_blocking(reader, False)  # it was filled before this process began: never wait for more
            content = os.read(reader, _MAX_BYTES)
        finally:
            os.close(reader)
        value: object = json.loads(content)
    except (OSError, ValueError):
        return None, None
    if not isinstance(value, dict):
        return None, None
    fields = cast("dict[str, object]", value)
    token, bridge = fields.get("token"), fields.get("bridge")
    return token if isinstance(token, str) else None, bridge if isinstance(bridge, str) else None
