"""Serving the web head: the listening socket and token, the uvicorn run loop, and the restart hand-over.

Every collaborator resolves through the `heinzel.heads.web` facade at call time, so historical patches of
`web.build`, `web.AutoUpdater` (through the built app), `web.WebPublication`, `web._session`, `web.free_socket`,
`web.sys` and the other names keep steering a server started through `web.serve`.
"""

import contextlib
import logging
import socket
import sys
import threading
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import TYPE_CHECKING, cast

from heinzel.heads.web._between import visiting
from heinzel.heads.web._resume import accept, offer
from heinzel.heads.web._self_heal import change_left, heal_command, healing
from heinzel.heads.web._shutdown import Stopping, restart_deadline
from heinzel.heads.web._sign_ins import Handed, SignIns
from heinzel.kernel import FoundMcpServers, HeinzelError, installation_mutation_pending
from heinzel.kernel._logging import log_event
from heinzel.services.core._activity import sampling
from heinzel.services.core._error_kind import broke
from heinzel.services.install import _replaced_files, _start_check
from heinzel.services.session._first_answer import FirstAnswer
from heinzel.services.session._outside_crew import OutsideCrew
from heinzel.spec._picture_sessions import END, OPEN
from heinzel.spec._updater_looks import ASK, READ

if TYPE_CHECKING:
    from fastapi import FastAPI
    from pydantic import JsonValue

    from heinzel.heads.web._auto_update import AutoUpdater
    from heinzel.heads.web._pictures import Pictures
    from heinzel.heads.web._supervision import WebPublication
    from heinzel.kernel._head_view import HeadKernel
else:
    from heinzel.kernel import _kernel

    HeadKernel = getattr(_kernel, "HeadKernel", _kernel.Kernel)

log = logging.getLogger(__name__)


def _head() -> ModuleType:
    """The web facade, whose current bindings are the historical patch seams."""
    return sys.modules[__package__ or "heinzel.heads.web"]


def listener_on(host: str, port: int) -> bool:
    """Whether something accepts connections on `host:port` right now."""
    with _head().socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.settimeout(1.0)
        answer: int = probe.connect_ex((host, port))
        return answer == 0


def free_socket(host: str, port: int) -> socket.socket:
    """A listening socket on `host`; port 0 picks a free one. Bound before the server starts, so no one takes it.

    Raises:
        OSError: If the port is taken.
    """
    web = _head()
    sock: socket.socket = web.socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        # Never on Windows: there SO_REUSEADDR lets another process bind a port in use (a hijack), so it keeps the
        # exclusive default. Elsewhere it only frees TIME_WAIT ports, and the probe above guards macOS.
        if port and web.sys.platform != "win32" and not web._listener_on(host, port):  # noqa: SLF001 - historical hook
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind((host, port))
        sock.listen(128)
    except OSError:
        sock.close()
        raise
    return sock


def _publish(
    publication: "WebPublication",
    kernel: "HeadKernel",
    supervised: str | None,
    *,
    announce: Callable[[str], None],
    browser: bool,
) -> None:
    """Publish the started server; the owned job's server then has a launcher the old code wrote migrated.

    Then it prepares for the first message.
    """
    publication.publish(announce, browser=browser)
    _share_servers(kernel)
    _hear_outside_agents(kernel)
    if supervised is not None and publication.control is not None:
        # An update restarted this server under the launcher the old code wrote: migrate it now.
        _head().migrate_own_launcher(kernel, supervised)
    _prepare_first_answer(kernel)


def _prepare_first_answer(kernel: "HeadKernel") -> None:
    """Whoever writes right after a start or an update shouldn't wait for it; what fails is the answer's to say."""
    with contextlib.suppress(Exception):
        if kernel.provides(FirstAnswer):
            kernel.resolve(FirstAnswer).prepare()


def session_url(port: int, token: str, base: str | None) -> str:
    """The URL that opens the app with its token in the fragment, which browsers never send to a server."""
    return f"{base or f'http://{_head().HOST}:{port}'}/#token={token}"


SUCCESSOR = Path(__file__).with_name("_resume.py")
"""What reads the handover pipe in the hz now on disk; a version before 0.9.99, installed or put back, has none."""


def restart_after_answering(restart: Callable[[], None]) -> Callable[[], None]:
    """`restart` for the control socket, whose client waits two seconds: a busy Mac starts the new hz slower to ask it.

    Only where the installed files changed is there something to ask. If that hz doesn't start, this server stays, and
    its updater goes on trying.
    """

    def ask_then_restart() -> None:
        try:
            restart()
        except HeinzelError as exc:
            _replaced_files.notice()
            log_event(log, "web.restart", level=logging.WARNING, outcome="stays", error=broke(exc))

    def request() -> None:
        if _replaced_files.changed():
            threading.Thread(target=ask_then_restart, name="hz-restart", daemon=True).start()
        else:
            restart()

    return request


class _Handover:
    """What a restart gives the successor, and the one replacement of this process by it."""

    def __init__(
        self,
        sock: socket.socket,
        token: str,
        bridge: Callable[[], str | None],
        execute: Callable[[str, list[str], dict[str, str]], object],
        *,
        pending: Callable[[], bool],
    ) -> None:
        self.sign_ins: SignIns | None = None
        """The sign-in links with who holds them, handed on beside the token; set by `serve`."""
        self.sock, self.token, self.bridge, self.execute, self.pending = sock, token, bridge, execute, pending
        self.let_go: Callable[[], None] = lambda: None
        """Ends what this process runs beside itself: the next one keeps its number and knows nothing of it."""
        self.fd: int | None = None
        self.taken = threading.Lock()  # one replacement: the finished shutdown's, or the deadline's

    def prepare(self, stopping: Stopping) -> None:
        """Keep the listening socket for the successor and start the restart deadline; once."""
        if self.fd is not None:
            return
        # A duplicate of the listening socket survives uvicorn closing its own and the exec: connections wait in its
        # backlog until the new process accepts them, so the tab sees a slow answer, never a refused connection.
        os_ = _head().os
        self.fd = os_.dup(self.sock.fileno())
        os_.set_inheritable(self.fd, True)  # noqa: FBT003 - os API
        restart_deadline(self.take_over, self.pending, stopping)

    def take_over(self) -> None:
        """Replace this process with `hz` run again, resuming the socket and the token."""
        with self.taken:  # a successful exec never returns, so the other path never gets past here
            with contextlib.suppress(Exception):  # what goes wrong there keeps no new version from starting
                self.let_go()
            self._replace()

    def _replace(self) -> None:
        _start_check.hold_until_it_starts()
        web = _head()
        executable = web.sys.executable
        command = [executable, "-m", "heinzel", *web.sys.argv[1:]]
        if not SUCCESSOR.is_file():
            # An older version would take the pipe's number for a token, and its own port, still open, for busy. So the
            # socket closes with this process, and that version starts a fresh session on the port at once.
            web.os.set_inheritable(cast("int", self.fd), False)  # noqa: FBT003 - os API
            self.execute(executable, command, {**web.os.environ})
            return
        # The desktop app does not start the new process, so its bridge token travels with the socket and the token:
        # through a pipe, since any program of this user can read the environment a process started with.
        links = self.sign_ins
        token = self.token if links is None else links.current()
        resume, reader = offer(
            cast("int", self.fd), token, self.bridge(), links.handover() if links is not None else ()
        )
        try:
            self.execute(executable, command, {**web.os.environ, web.RESUME: resume})
        except BaseException:
            web.os.close(reader)
            raise


def _share_servers(kernel: "HeadKernel") -> None:
    """Hold the person's MCP servers here, for the chats and for every run of a job (ADR 0162).

    One hz has never seen is asked beside what it offers, so that no question has to start it for that (ADR 0215).
    """
    if kernel.provides(FoundMcpServers):
        servers = kernel.resolve(FoundMcpServers)
        servers.share()
        threading.Thread(target=servers.look_beside, name="mcp-found-lists", daemon=True).start()


def _hear_outside_agents(kernel: "HeadKernel") -> None:
    """Answer the small MCP servers that outside agents start; without the line they say that hz is not there."""
    try:
        if kernel.provides(OutsideCrew):
            kernel.resolve(OutsideCrew).share()
    except (HeinzelError, OSError) as exc:
        log_event(log, "web.outside_agents", level=logging.WARNING, error=broke(exc))


def _withdraw(publication: "WebPublication", kernel: "HeadKernel") -> None:
    """Take away what told others where this server is."""
    publication.close()
    _leave_outside_agents(kernel)


def _leave_outside_agents(kernel: "HeadKernel") -> None:
    """Take the line away as this process ends, or a dead socket stays where the small servers look."""
    with contextlib.suppress(Exception):  # nothing of it keeps hz from ending
        if kernel.provides(OutsideCrew):
            kernel.resolve(OutsideCrew).close()


def _end_servers(kernel: "HeadKernel") -> None:
    """End the MCP servers this process runs: one that ignores the end of its input would go on with its keys."""
    _leave_outside_agents(kernel)
    if kernel.provides(FoundMcpServers):
        kernel.resolve(FoundMcpServers).stop_all()


def serve(  # noqa: PLR0913 - the options of `hz ui serve`, one lifecycle
    kernel: HeadKernel,
    *,
    port: int,
    browser: bool,
    announce: Callable[[str], None],
    static: Path | None,
    base: str | None,
    restartable: bool,
    execute: Callable[[str, list[str], dict[str, str]], object],
    supervised: str | None,
    waiting: Callable[[str], None],
) -> None:
    """Serve the web head on localhost until Ctrl-C stops it; a restart replaces the process instead.

    Raises:
        HeinzelError: If the app isn't built.
    """
    import uvicorn  # noqa: PLC0415 - only needed when serving

    web = _head()
    os = web.os
    if static is not None and not (static / "index.html").is_file():
        raise web.HeinzelError(web.NOT_BUILT)  # before binding a port, so nothing is left open
    # Read and removed at once, so nothing this process starts inherits a token.
    handed: list[Handed] = []
    resume, bridge_token = accept(os.environ.pop(web.RESUME, None), os.environ.pop(web.BROWSER_BRIDGE, None), handed)
    sock, token, resumed = web._session(resume, port, waiting)  # noqa: SLF001
    devices, tokens = web.devices_for_user(), web.tokens_for_user()
    sign_ins = SignIns(token, devices, handed=handed if handed or not resumed else None)
    token = sign_ins.token  # another one when an older hz handed its own on
    bridge = web._browser_bridge.BridgeSlots(  # noqa: SLF001
        token,
        bridge_token,
        same_port=resumed or resume is None,  # without a handover, whoever starts this server made the token for it
    )
    browser = browser and not resumed
    bound = int(sock.getsockname()[1])
    handover = _Handover(
        sock,
        token,
        bridge.current,
        execute,
        pending=lambda: (
            supervised is not None and installation_mutation_pending(Path(web.sys.prefix), kernel.settings.state_dir)
        ),
    )
    handover.sign_ins, handover.let_go = sign_ins, lambda: _end_servers(kernel)

    def restart() -> None:
        _start_check.require()  # whoever asked: never into an hz that doesn't start
        handover.prepare(stopping)
        server.should_exit = True

    restart_server = web.restart_when_settled(
        restart,
        prefix=Path(web.sys.prefix),
        state=kernel.settings.state_dir,
        supervised=supervised is not None,
    )
    stopping = web.Stopping()
    try:
        app = web.build(
            kernel,
            port=bound,
            token=token,
            static=static,
            restart=restart_server if restartable else None,
            stopping=stopping,
            bridge_token=bridge,
            devices=devices,
            mcp_tokens=tokens,
            sign_ins=sign_ins,
        )
    except BaseException:
        sock.close()
        raise
    config = uvicorn.Config(
        app,
        log_level="warning",
        access_log=False,  # a loopback OAuth redirect carries a one-time authorization code
        lifespan="off",
        timeout_graceful_shutdown=web.GRACE_SECONDS,
        timeout_keep_alive=web.KEEP_ALIVE_SECONDS,
    )
    server = web.stopping_server(config, stopping)
    lifecycle = app.state.lifecycle
    publication = web.WebPublication(
        web.Config.load(Path.home()).settings(web.Settings, web.KERNEL_SECTION).state_dir / "ui",
        supervised,
        bound,
        lifecycle.instance,
        lifecycle.version,
        lambda: web.session_url(bound, sign_ins.current(), base),
        restart_after_answering(restart_server),
        lambda: setattr(server, "should_exit", True),
        register_bridge=bridge.register,
        check_schedule=lambda: app.state.auto_update.check_schedule(),  # noqa: PLW0108 - read when asked, not here
        verbs=_verbs(app),
        new_url=lambda: web.session_url(bound, sign_ins.new(), base),
        web_origins=lambda: sorted(kernel.resolve(web.LocalWebRuntime).loaded_origins),
    )

    def when_started() -> None:
        while not server.started and not server.should_exit:
            web.threading.Event().wait(0.05)
        if server.started:
            _publish(publication, kernel, supervised, announce=announce, browser=browser)

    updater: AutoUpdater = app.state.auto_update
    web.threading.Thread(target=updater.holding(when_started, "what waited for the start"), daemon=True).start()
    updater.start()
    try:
        # A long-lived process: it shows where its CPU time goes, unless that is switched off (ADR 0184).
        with (
            sampling("web", kernel.settings.state_dir, enabled=kernel.settings.activity_sampling),
            healing(lambda: heal_command(kernel), lambda: bool(server.started), lambda: change_left(kernel)),
            web.ending_unused(kernel, web.device_access(devices, tokens), sign_ins),
            visiting(kernel, lambda: bool(server.started)),
            web.telling_widgets(kernel),
        ):
            server.run(sockets=[sock])
    finally:
        updater.stop()
        _withdraw(publication, kernel)
        sock.close()
    if handover.fd is not None and not stopping.interrupted:  # Ctrl-C while restarting stops it
        handover.take_over()


def _verbs(app: "FastAPI") -> "dict[str, Callable[[str], dict[str, JsonValue]]]":
    """The control socket's further commands: plugin releases (`UpdaterLooks`) and pictures (`PictureSessions`)."""

    def looks(command: str) -> "dict[str, JsonValue]":
        updates: AutoUpdater = app.state.auto_update  # read when asked, not here
        return {"looks": updates.plugin_looks(command)}

    def ends(token: str) -> "dict[str, JsonValue]":
        pictures: Pictures = app.state.pictures
        pictures.end(token)
        return {}

    def opens(_nothing: str) -> "dict[str, JsonValue]":
        pictures: Pictures = app.state.pictures
        return {OPEN: pictures.open()}

    return {READ: lambda _nothing: looks(READ), ASK: lambda _nothing: looks(ASK), OPEN: opens, END: ends}


def listening_on_loopback(sock: socket.socket) -> bool:
    """Whether a handed-over socket is what `hz ui serve` listens on: TCP on 127.0.0.1, accepting connections."""
    try:
        if sock.family != socket.AF_INET or sock.type != socket.SOCK_STREAM or sock.getsockname()[0] != _head().HOST:
            return False
    except OSError:
        return False
    try:
        return bool(sock.getsockopt(socket.SOL_SOCKET, socket.SO_ACCEPTCONN))
    except OSError:  # macOS has no SO_ACCEPTCONN; a listening socket is at least not connected to a peer
        try:
            sock.getpeername()
        except OSError:
            return True
        return False


def session(
    handed_over: str | None, port: int, waiting: Callable[[str], None] = print
) -> tuple[socket.socket, str, bool]:
    """The listening socket and token: those a restarting `hz ui serve` handed over, else new ones; and whether resumed.

    A socket handed over without a token (`_resume.accept`) is kept with a new token: a fresh session on its port.

    Raises:
        HeinzelError: If a fixed port stays busy after the bounded wait.
        OSError: If binding fails for another reason.
    """
    web = _head()
    fd, _, token = (handed_over or "").partition(":")
    if fd.isdigit() and (not token or web.TOKEN_PATTERN.match(token)):
        try:
            sock: socket.socket = web.socket.socket(fileno=int(fd))
        except OSError:
            pass  # not a socket after all: start a fresh session
        else:
            if web._listening_on_loopback(sock):  # noqa: SLF001 - historical hook
                web.os.set_inheritable(sock.fileno(), False)  # noqa: FBT003 - os API; a restart hands it on explicitly
                return sock, token or web.secrets.token_urlsafe(32), bool(token)
            sock.detach()  # not ours to close: whatever handed it over keeps it
    fresh: socket.socket = web.wait_for_port(lambda: web.free_socket(web.HOST, port), port, waiting)
    return fresh, web.secrets.token_urlsafe(32), False
