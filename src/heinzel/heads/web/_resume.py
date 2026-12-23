"""How a restart hands its secrets to the process it becomes: through a pipe, never the environment (bead 7mweu).

A process's first environment stays readable for its whole life to every program of the same user (`ps eww` on macOS,
`/proc/<pid>/environ` on Linux); removing a variable at start doesn't change that. So `HEINZEL_UI_RESUME` names only
two inherited descriptors, `<socket fd>:pipe-<fd>`, and the pipe carries the session token, the browser-bridge token
and which devices hold which sign-in link (`_sign_ins`), so removing a device counts after the restart too. Whoever
reads the pipe empties it, and only the successor inherits it.

The older form, `<socket fd>:<token>` with the bridge token in `HEINZEL_UI_BROWSER_BRIDGE`, is still read, so an update
can restart a service whose running version (before 0.9.99) still writes it. Its tokens stay visible until the next
restart. Remove it, and `heinzel.heads.web.BROWSER_BRIDGE` with it, in the first version after 0.9.99.
"""

import json
import os
import re
import stat
from typing import TYPE_CHECKING, cast

if TYPE_CHECKING:
    from collections.abc import Sequence

    from heinzel.heads.web._sign_ins import Handed

_PIPE = re.compile(r"(\d{1,9}):pipe-(\d{1,9})")
_MAX_BYTES = 4096
"""More than both tokens need, and less than any pipe holds, so writing before a reader exists never blocks."""
_STANDARD_STREAMS = 2


def offer(listener: int, token: str, bridge: str | None, links: "Sequence[Handed]" = ()) -> tuple[str, int]:
    """Put the tokens into a new pipe: the value of `HEINZEL_UI_RESUME`, and the inheritable descriptor it names.

    As many of `links` go with them as fit, the newest first: a page whose link does not falls back to its own device
    token. An older hz reads the tokens and leaves the rest.

    Raises:
        ValueError: If the tokens are longer than a handover may be.
        OSError: If no pipe can be made.
    """
    kept = list(links)
    while True:
        payload = json.dumps({"token": token, "bridge": bridge, "links": kept}).encode()
        if len(payload) <= _MAX_BYTES or not kept:
            break
        del kept[0]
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


def accept(
    resume: str | None, bridge: str | None, links: "list[Handed] | None" = None
) -> tuple[str | None, str | None]:
    """The handed-over `<socket fd>:<token>` and bridge token, from the pipe or from an older version's variables.

    The sign-in links that came with them are added to `links`; none when an older version handed over.

    A pipe that isn't one, or holds something else, hands over no token, only `<socket fd>:`: the server then starts
    a fresh session on that socket, which would otherwise keep its own port busy.
    """
    named = _PIPE.fullmatch(resume or "")
    if named is None:
        return resume, bridge
    token, handed, held = _drain(int(named[2]))
    if links is not None:
        links += held
    return f"{named[1]}:{token or ''}", handed


def _drain(reader: int) -> "tuple[str | None, str | None, list[Handed]]":
    """Read the tokens and links and close the pipe; a descriptor that isn't an inherited pipe is left alone."""
    try:
        if reader <= _STANDARD_STREAMS or not stat.S_ISFIFO(os.fstat(reader).st_mode):
            return None, None, []
        try:
            os.set_blocking(reader, False)  # it was filled before this process began: never wait for more
            content = os.read(reader, _MAX_BYTES)
        finally:
            os.close(reader)
        value: object = json.loads(content)
    except (OSError, ValueError):
        return None, None, []
    if not isinstance(value, dict):
        return None, None, []
    fields = cast("dict[str, object]", value)
    token, bridge = fields.get("token"), fields.get("bridge")
    return (
        token if isinstance(token, str) else None,
        bridge if isinstance(bridge, str) else None,
        _links(fields.get("links")),
    )


def _listed(value: object) -> list[object]:
    return cast("list[object]", value) if isinstance(value, list) else []


def _texts(value: object) -> tuple[str, ...] | None:
    """A list of texts; None for anything else, also when one of its items is no text."""
    items = _listed(value)
    texts = tuple(item for item in items if isinstance(item, str))
    return texts if isinstance(value, list) and len(texts) == len(items) else None


def _links(value: object) -> "list[Handed]":
    """The links as they were handed on; anything else in their place is none."""
    found: list[Handed] = []
    for entry in _listed(value):
        match _listed(entry):
            case [str() as key, first, second]:
                held, makers = _texts(first), _texts(second)
                if held is not None and makers is not None:
                    found.append((key, held, makers))
            case _:
                continue
    return found
