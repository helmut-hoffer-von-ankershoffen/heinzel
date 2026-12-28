"""Publish a live web instance over local owner-only control without writing its bearer to disk or logs."""

import json
import logging
import os
import re
import secrets
import stat
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

from pydantic import JsonValue, TypeAdapter

from heinzel.kernel import (
    HeinzelError,
    PrivateControl,
    installation_mutation_pending,
    private_directory,
    private_read,
    private_socket_directory,
    private_write,
)
from heinzel.kernel._logging import log_event

logger = logging.getLogger(__name__)
_MAX_ERRNO = 4095
SUPERVISED_LOG = "web.err.log"
"""Where an OS-supervised web server's stderr goes, in `hz.log_dir`: the service manager discards it otherwise."""
SUPERVISED_LOG_LIMIT = 1024 * 1024
"""Past this size the log moves to `web.err.log.1` when the server starts, so a crash loop can't fill the disk."""


def redirect_supervised_log(log_dir: Path, flush: Callable[[], None]) -> Path | None:
    """Send this process's stderr (fd 2) to an owner-only log file; None, leaving stderr as it was, if unsafe.

    `flush` is called before the descriptor changes, so nothing buffered for the old stderr is lost (the head passes
    `sys.stderr.flush`).

    A supervised server never announces its session URL (`WebPublication`), so stderr holds only warnings, startup
    failures and tracebacks: what diagnosing a service that keeps exiting needs. The service manager itself still
    discards both streams, so no output reaches an unrotated OS log.
    """
    path = log_dir / SUPERVISED_LOG
    try:
        private_directory(log_dir)
        try:
            info = path.lstat()
        except FileNotFoundError:
            pass
        else:
            if stat.S_ISREG(info.st_mode) and info.st_size > SUPERVISED_LOG_LIMIT:
                path.replace(path.with_name(f"{SUPERVISED_LOG}.1"))
        descriptor = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
        try:
            info = os.fstat(descriptor)
            owned = stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and info.st_nlink == 1
            if not owned or info.st_mode & 0o077:
                return None
            flush()
            os.dup2(descriptor, 2)
        finally:
            os.close(descriptor)
    except (OSError, HeinzelError):
        return None
    return path


SCHEDULE_KEYS = ("next_update_check", "update_check_hold", "update_holds")
"""What `status` adds about automatic updates when the server runs them: read by `WebService.update_schedule`."""


def _schedule(check_schedule: Callable[[], dict[str, JsonValue]] | None) -> dict[str, JsonValue]:
    """The schedule keys of a status answer: none without a schedule, all of them none when it can't be read."""
    if check_schedule is None:
        return {}
    try:
        schedule = check_schedule()
    except Exception:  # noqa: BLE001 - a status answer never fails for the schedule; the CLI then says unknown
        schedule = {}
    return {key: schedule.get(key) for key in SCHEDULE_KEYS}


def _origins(web_origins: Callable[[], list[str]] | None) -> dict[str, JsonValue]:
    """The `origins` key of a status answer (`WebService.web_facts`): none without them or when they can't be read."""
    if web_origins is None:
        return {}
    try:
        return {"origins": [str(origin) for origin in web_origins()]}
    except Exception as exc:  # noqa: BLE001 - a status answer never fails for its origins; a CLI then reads no facts
        if not _ORIGINS_FAILED:  # once per process: a status poll must not fill the log
            _ORIGINS_FAILED.add(type(exc).__name__)
            log_event(logger, "web.status.origins_failed", level=logging.DEBUG, error_type=type(exc).__name__)
        return {}


_ORIGINS_FAILED: set[str] = set()
"""Whether a failing `web_origins` was logged already in this process (the first failure's type)."""


def _status(
    check_schedule: Callable[[], dict[str, JsonValue]] | None, web_origins: Callable[[], list[str]] | None
) -> dict[str, JsonValue]:
    """What `status` adds to the identity: the automatic updates' schedule and the loaded origins."""
    return {**_schedule(check_schedule), **_origins(web_origins)}


type Verbs = Mapping[str, Callable[[str], dict[str, JsonValue]]]
"""More commands of the control socket, each with what answers it; the words after the command are its argument."""


def _other(verb: str, argument: str, verbs: Verbs, identity: dict[str, JsonValue]) -> dict[str, JsonValue]:
    """The answer of one of `verbs`, with who says it; to every other command, that it is unknown."""
    if verb not in verbs:
        return {"error": "Unknown local web command."}
    return {**identity, **verbs[verb](argument)}


def _link(make: Callable[[], str]) -> dict[str, JsonValue]:
    """The sign-in link for the answer, or why there is none, in words."""
    try:
        return {"url": make()}
    except HeinzelError as exc:
        return {"error": "no-link", "problem": str(exc)}


class SupervisedWeb:
    """The live server's control lifetime, bound to its installed service generation and actual lifecycle."""

    def __init__(  # noqa: PLR0913 - explicit runtime identity and narrow callbacks
        self,
        directory: Path,
        *,
        generation: str,
        port: int,
        instance: str,
        version: str,
        url: Callable[[], str],
        restart: Callable[[], None],
        new_url: Callable[[], str] | None = None,
        register_bridge: Callable[[str], bool] | None = None,
        check_schedule: Callable[[], dict[str, JsonValue]] | None = None,
        web_origins: Callable[[], list[str]] | None = None,
        verbs: Verbs | None = None,
    ) -> None:
        """Publish only after the server starts and only for its exact owned installation.

        `url` is the sign-in link this computer's own app and commands use, asked each time; `new_url` makes one to
        hand on, with a token of its own.
        `check_schedule` adds the automatic updates' next check and holds to `status` (`AutoUpdater.check_schedule`),
        `web_origins` the origins this server's policy has loaded now (`LocalWebRuntime.loaded_origins`).
        `verbs` are more commands: what the updater knows of plugin releases, and a session for a picture of a page.

        Raises:
            HeinzelError: If the installed generation or port does not match.
        """
        record = TypeAdapter(dict[str, JsonValue]).validate_json(private_read(directory / "service.json"))
        if (
            re.fullmatch(r"[0-9a-f]{32}", generation) is None
            or record.get("generation") != generation
            or record.get("port") != port
        ):
            msg = "The running web service does not match its installed generation and port."
            raise HeinzelError(msg)
        prefix = record.get("prefix")
        if not isinstance(prefix, str) or not Path(prefix).is_absolute():
            msg = "The web service installation prefix could not be verified."
            raise HeinzelError(msg)
        self.directory = directory
        self.prefix = Path(prefix)
        name = f"ctl-{secrets.token_hex(6)}.sock"
        self.identity: dict[str, JsonValue] = {
            "pid": os.getpid(),
            "generation": generation,
            "port": port,
            "instance": instance,
        }
        self.record = json.dumps({"socket": name, **self.identity})

        links = {"open": url, "link": new_url or url}

        def handle(command: str) -> dict[str, JsonValue]:
            verb, _, argument = command.partition(" ")
            if verb == "bridge" and register_bridge is not None:
                # `hz ui attach` hands over the desktop app's browser-bridge token; the reply never echoes it.
                return {**self.identity, "version": version, "bridge": register_bridge(argument)}
            if command not in {"status", "restart", *links}:
                return _other(verb, argument, verbs or {}, self.identity)
            response = {
                **self.identity,
                "version": version,
                **(_status(check_schedule, web_origins) if command == "status" else {}),
            }
            if command in links:
                response |= _link(links[command])
            if command == "restart":
                if installation_mutation_pending(self.prefix, directory.parent):
                    response["error"] = "mutation-pending"
                    return response
                restart()
            return response

        self.control = PrivateControl(private_socket_directory(directory) / name, handle)
        try:
            private_write(directory / "runtime.json", self.record)
        except BaseException:
            self.control.close()
            raise

    def close(self) -> None:
        """Remove only this runtime's control endpoint and matching publication."""
        self.control.close()
        try:
            path = self.directory / "runtime.json"
            if private_read(path) == self.record:
                path.unlink()
        except (OSError, HeinzelError):
            pass


@dataclass(slots=True)
class WebPublication:
    """Select terminal announcement or private OS-service publication after the web listener starts."""

    directory: Path
    generation: str | None
    port: int
    instance: str
    version: str
    url: Callable[[], str]
    restart: Callable[[], None]
    failed: Callable[[], None]
    control: SupervisedWeb | None = None
    register_bridge: Callable[[str], bool] | None = None
    check_schedule: Callable[[], dict[str, JsonValue]] | None = None
    web_origins: Callable[[], list[str]] | None = None
    new_url: Callable[[], str] | None = None
    verbs: Verbs | None = None

    def publish(
        self, announce: Callable[[str], None], *, browser: bool, opener: Callable[[str], object] | None = None
    ) -> None:
        """Publish after readiness; a failed private publication stops rather than exposing a service URL.

        `opener` opens the URL in a browser when `browser` is asked for (the head passes `webbrowser.open`).
        """
        if self.generation is None:
            url = self.url()
            announce(url)
            if browser and opener is not None:
                opener(url)
            return
        try:
            self.control = SupervisedWeb(
                self.directory,
                generation=self.generation,
                port=self.port,
                instance=self.instance,
                version=self.version,
                url=self.url,
                restart=self.restart,
                new_url=self.new_url,
                register_bridge=self.register_bridge,
                check_schedule=self.check_schedule,
                web_origins=self.web_origins,
                verbs=self.verbs,
            )
        except (OSError, ValueError, HeinzelError) as exc:
            # Publication can contain a session bearer: log fixed categories, never exception text or paths.
            category = "os" if isinstance(exc, OSError) else "value" if isinstance(exc, ValueError) else "ownership"
            number = exc.errno if isinstance(exc, OSError) else None
            errno = str(number) if type(number) is int and 1 <= number <= _MAX_ERRNO else "none"
            log_event(logger, "web.publication.failed", level=logging.WARNING, category=category, errno=errno)
            self.failed()

    def close(self) -> None:
        """Close only the publication owned by this server instance."""
        if self.control is not None:
            self.control.close()


def restart_when_settled(
    restart: Callable[[], None], *, prefix: Path, state: Path, supervised: bool
) -> Callable[[], None]:
    """Sample pending mutation gates for every supervised restart route, including the existing web API."""

    def request() -> None:
        if supervised and installation_mutation_pending(prefix, state):
            msg = "An installation change requires completion or recovery before restarting the web service."
            raise HeinzelError(msg)
        restart()

    return request
