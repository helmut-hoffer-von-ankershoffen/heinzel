"""Whether the web job's fixed loopback port is free for it, judged the way the web server binds it.

The server (`heinzel.heads.web._serve.free_socket`) binds a port nothing listens on with SO_REUSEADDR, so the
connections its predecessor closed (TIME_WAIT: 30 seconds on macOS, 60 on Linux) never keep a restart from the port.
A plain bind fails on those connections: that is how a launcher migration right after stopping a web server that
browser tabs had talked to failed until the minute was over.
"""

import errno
import socket
from collections.abc import Callable

HOST = "127.0.0.1"
POLL_SECONDS = 0.1
RELEASE_SECONDS = 30.0
"""How long a migration waits for the web server it stopped to let go of the port: launchd's default ExitTimeOut
(20 seconds, then SIGKILL) and a margin."""


def port_error(port: int) -> OSError | None:
    """Why the server could not bind `port` now; None when it could.

    Something listening keeps it busy; connections that only linger after a close do not.
    """
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            listener.bind((HOST, port))
        except OSError as error:
            return OSError(error.errno, f"{error.strerror or error}: {HOST}:{port}")
    # A wildcard listener does not stop a loopback bind on macOS; a connection finds it. Only after the bind, so a
    # loopback listener that does not accept is never probed into a full backlog (a connect would then wait).
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.settimeout(0.5)
        if probe.connect_ex((HOST, port)) == 0:
            return OSError(errno.EADDRINUSE, f"Address already in use: something listens on {HOST}:{port}")
    return None


def wait_for_port(port: int, *, release: bool, clock: Callable[[], float], sleep: Callable[[float], None]) -> None:
    """Return once the server could bind `port`; with `release` wait up to `RELEASE_SECONDS` for a stopping server.

    Raises:
        OSError: If the port is taken (still, after the wait).
    """
    deadline = clock() + (RELEASE_SECONDS if release else 0.0)
    while (error := port_error(port)) is not None:
        remaining = deadline - clock()
        if remaining <= 0:
            raise error
        sleep(min(POLL_SECONDS, remaining))
