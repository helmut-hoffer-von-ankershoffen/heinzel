"""Automatic updates on the web head: the routes of the update plan and the middleware that marks work (ADR 0116).

The plan, its schedule and its state file live in the update context (`heinzel.modules.system.updater`). The head
serves them, hands them the client context's guarded state folder and refreshes the desktop app, which is a head's.
"""

import json
import logging
import logging.handlers
import os
import platform
import re
import sys
import threading
import weakref
from collections.abc import AsyncGenerator, AsyncIterable, Awaitable, Callable
from datetime import datetime
from pathlib import Path
from subprocess import SubprocessError
from typing import Any, ClassVar, cast, override

from fastapi import FastAPI, HTTPException, Response
from fastapi.responses import PlainTextResponse
from packaging.version import InvalidVersion, Version

from heinzel import HeinzelError
from heinzel.heads import _desktop_kept
from heinzel.heads._desktop_ahead import AppAhead
from heinzel.heads._desktop_behind import AppBehind, AppWord
from heinzel.heads._desktop_lifecycle import is_open
from heinzel.heads._stream import WORK
from heinzel.heads.web._updates import DESKTOP_UPDATE_PATH
from heinzel.kernel import Installation, ReleaseCache
from heinzel.kernel._desktop_app import desktop_app_here
from heinzel.kernel._desktop_isolation import desktop_isolated
from heinzel.kernel._desktop_update_failure import desktop_update_failure, desktop_update_succeeded
from heinzel.kernel._logging import JsonFormatter, log_event
from heinzel.modules.system.client import open_updater_file, private_directory
from heinzel.modules.system.updater.api import Activity, AutoUpdateStatus, Schedule, StateFiles
from heinzel.services.core._desktop_app import BUNDLE_NAME, SYSTEM_APPLICATIONS
from heinzel.services.core._desktop_update_failure import UPDATE_FAILED
from heinzel.services.core._desktop_update_settled import UPDATE_SETTLED, app_did_not_start, desktop_update_settled
from heinzel.services.core._error_kind import broke
from heinzel.services.install._channels import without_app

__all__ = [
    "AUTO_UPDATE_LOG",
    "AUTO_UPDATE_PATH",
    "STATE_FILES",
    "Activity",
    "AutoUpdater",
    "add_auto_update",
    "as_work",
    "counts_as_work",
    "held_until_sent",
]

log = logging.getLogger(__name__)
STATE_FILES = StateFiles(private_directory, open_updater_file)
"""The client context's checks on the state folder, which the plan's file and locks go through."""


APP_STAYS = (
    "The Mac app has stayed at {app} for more than three days, because nothing could restart it without getting in "
    "your way. The button updates it now; what is open in it is not kept."
)
APP_TOO_NEW = "{reason} So the Mac app stays at {app}. Heinzel in the browser goes on being updated: hz ui open."
APP_DID_NOT_START = "{reason} The app you had ({app}) is back. hz tries its next version by itself."
AUTO_UPDATE_LOG = "auto-update.log"
LOG_BYTES = 1024 * 1024
LOG_FILES = 3
LOG_TAIL_LINES = 200
LOG_TAIL_BYTES = 64 * 1024
"""The Logs dialog shows at most this many of the newest lines, and never more than this many bytes."""
_LOGGERS = ("heinzel.heads.web._auto_update", "heinzel.web.auto_update")
"""Where the plan, its release checks and its structured events log."""


def log_to_file(folder: Path) -> logging.Handler:
    """Write the updater's log at INFO to `folder/auto-update.log` (1 MB, 3 files), replacing an earlier file's.

    INFO is below the default level, and the desktop app drops the server's stderr: without the file a failed
    update leaves no trace (zeqvc). The terminal handler keeps its own level, so it shows no more than before.
    """
    handler = logging.handlers.RotatingFileHandler(
        folder / AUTO_UPDATE_LOG, maxBytes=LOG_BYTES, backupCount=LOG_FILES - 1, encoding="utf-8"
    )
    (folder / AUTO_UPDATE_LOG).chmod(0o600)
    handler.setLevel(logging.INFO)
    handler.setFormatter(JsonFormatter())
    for name in _LOGGERS:
        logger = logging.getLogger(name)
        for old in [h for h in logger.handlers if isinstance(h, logging.handlers.RotatingFileHandler)]:
            logger.removeHandler(old)
            old.close()
        logger.addHandler(handler)
        logger.setLevel(min(logger.getEffectiveLevel(), logging.INFO))
    return handler


def _readable(line: str) -> str:
    """One JSON log line as `at level event key=value ...`; any other line as it is."""
    try:
        fields = json.loads(line)
    except ValueError:
        return line
    if not isinstance(fields, dict):
        return line
    fields = cast("dict[str, object]", fields)
    head = [str(fields.pop(key, "")) for key in ("at", "level", "event")]
    fields.pop("logger", None)
    rest = [f"{key}={value}" for key, value in fields.items()]
    return " ".join(part for part in [*head, *rest] if part)


def log_tail(folder: Path) -> str:
    """The newest lines of `folder/auto-update.log`, readable; empty before the first line is written.

    Raises:
        HTTPException: 409 when the log is not a private regular file (a link is never followed).
    """
    try:
        with private_directory(folder) as directory:
            descriptor = open_updater_file(directory, AUTO_UPDATE_LOG, os.O_RDONLY)
            with os.fdopen(descriptor, "rb") as file:
                size = os.fstat(file.fileno()).st_size
                file.seek(max(0, size - 4 * LOG_TAIL_BYTES))
                raw = file.read(4 * LOG_TAIL_BYTES)
    except FileNotFoundError:
        return ""
    except (OSError, HeinzelError) as exc:
        raise HTTPException(status_code=409, detail="The update log can't be read.") from exc
    lines = raw.decode("utf-8", errors="replace").splitlines()
    if size > len(raw):
        lines = lines[1:]  # the first line was cut by the window
    shown = [_readable(line) for line in lines if line.strip()][-LOG_TAIL_LINES:]
    while shown and len("\n".join(shown).encode()) + 1 > LOG_TAIL_BYTES:
        shown.pop(0)
    return "".join(f"{line}\n" for line in shown)


def _stamp(path: Path) -> tuple[int, int] | None:
    """Which file lies at `path` and when it was written; None when there is none."""
    try:
        info = path.stat()
    except OSError:
        return None
    return info.st_ino, info.st_mtime_ns


class AutoUpdater(Schedule):
    """The update plan of one `hz ui serve` server, on the client context's guarded state folder."""

    files: ClassVar[StateFiles] = STATE_FILES

    @override
    def __init__(self, kernel: Any, **kwargs: Any) -> None:
        """Load the plan as `Schedule` does, and keep its log in the state folder."""
        folder = kernel.settings.state_dir / "web"
        try:
            with private_directory(folder):  # owner-only before the log file goes in
                log_to_file(folder)
        except (OSError, HeinzelError) as exc:
            log_event(log, "update.auto.log_file", level=logging.WARNING, outcome="error", error=broke(exc))
        super().__init__(kernel, **kwargs)
        self.log_folder = folder
        self._app_ahead = AppAhead()
        self._app_behind = AppBehind(folder)
        self._app_overdue: str | None = None
        """The version of the open app that stays behind for days, until a person has read that."""

    def holding(self, begins: Callable[[], None], what: str) -> Callable[[], None]:
        """`begins`, for a thread of its own: an update waits for the work it hands on (`WORK`), in the log `what`."""

        def run() -> None:
            WORK.set((lambda: self._activity.enter(what), lambda: self._activity.leave(what)))
            begins()

        return run

    def facts(self) -> object:
        """What the windows show of updates, only to compare: they ask again when it differs. Read every second.

        The plan as it is, and the files that `/update-status` reads, by their stamp: the installed tool, the Mac app,
        its new release and its last failed update.
        """
        home = Path.home()
        apps = [folder / BUNDLE_NAME / "Contents/Info.plist" for folder in (SYSTEM_APPLICATIONS, home / "Applications")]
        files = [Path(sys.prefix) / "uv-receipt.toml", *apps, _desktop_kept.record()]
        files += [home / UPDATE_FAILED, home / UPDATE_SETTLED]
        with self._lock:
            plan = (self.plan.applying, json.dumps(self.plan.to_json(), sort_keys=True))
        looked = None if self._looked is None else self._looked[1:]  # not when: that changes with every check
        said = (self._skips.get("off"), self._error, looked, self._app_overdue, self._stuck, self._stuck_read)
        latest = ReleaseCache(self._kernel.settings.cache_dir).latest
        return plan, said, latest, [_stamp(path) for path in files]

    def app_says(self, word: AppWord) -> None:
        """What of the app is in use, from its page or itself: the log's reason why the app stays."""
        self._app_behind.word = word
        if word == "cancelled":  # kept, for the app asks by itself once its window shows another computer
            self._app_behind.cancel(self._version)

    def app_follows(self) -> bool:
        """Whether the app may follow this hz by itself: automatic updates run here, and nobody cancelled that."""
        return self.reason() is None and not self._app_behind.cancelled(self._version)

    def _app_stays(self, version: str, now: datetime) -> None:
        """The open app at `version` waits for a quiet moment to restart: log why, and tell the person after days."""
        if self._app_behind.cancelled(self._version):  # the app itself does not know: it was said in a page
            self._app_behind.word = "cancelled"
        self._app_overdue = version if self._app_behind.overdue(version) else None
        if (why := self._app_behind.news(now)) is not None:
            log_event(log, "update.auto.desktop", status="deferred", before=version, reason=f"the app is open: {why}")

    def _app_message(self) -> tuple[str, bool] | None:
        """That the app here stays behind, or did not start, while it still is the one here; and if a button helps."""
        if self._app_overdue is None or (found := desktop_app_here()) is None:
            return None
        if found.version != self._app_overdue:  # it followed since the last look
            self._app_overdue = None
            return None
        if found.version == self._version:  # it did not start, and the app before is not back
            told = app_did_not_start(Path.home(), self._version)
            return (" ".join(told.splitlines()), False) if told else None
        if (settled := desktop_update_settled(Path.home(), self._version)) is not None:
            words = APP_DID_NOT_START if settled.macos is None else APP_TOO_NEW
            return words.format(app=found.version, reason=settled.reason), settled.macos is None
        words, failure = APP_STAYS.format(app=found.version), desktop_update_failure(Path.home(), self._version)
        if failure is not None and not failure.running:
            words = f"{words} The last try did not work: {failure.reason}"
        return words, True

    @override
    def status(self) -> AutoUpdateStatus:
        """The plan's status; when nothing else is to be said, that the Mac app stays behind."""
        found = super().status()
        if found.message is not None or found.development is not None or (told := self._app_message()) is None:
            return found
        return found.model_copy(update={"message": told[0], "update_app": told[1]})

    @override
    def dismiss(self) -> AutoUpdateStatus:
        """The message was read, in one window for all of them."""
        if (told := self._app_message()) is not None and self.status().message == told[0]:
            self._app_overdue = None
            self._app_behind.read()
        return super().dismiss()

    def app_waits(self) -> tuple[str, datetime | None] | None:
        """Why the open Mac app's countdown may not start yet, and when that is tried again; None when it may."""
        if self.reason() is not None:  # no automatic updates here: nothing is fetched, and no countdown starts
            return None
        return self._app_ahead.holds(self._version, self._clock())

    def _app_refreshes(self) -> bool:
        """Whether hz keeps a Mac app here at its version, and the last try to fetch it does not wait.

        An app that did not start here, or needs a newer macOS, is not tried again. The first is told for every version,
        the other once. If it is the one here and runs by now, somebody got it to: the installer looks, and forgets it.
        """
        if desktop_isolated() or platform.system() != "Darwin" or without_app(self._version):
            return False
        if (settled := desktop_update_settled(Path.home(), self._version)) is not None:
            app, failed = desktop_app_here(), "" if settled.macos else self._version
            self._app_overdue = None
            if app is None or app.version is None:
                return False
            if app.version != self._version or app_did_not_start(Path.home(), self._version):
                stays = self._app_behind.overdue(str(app.version), settled=True, failed=failed)
                self._app_overdue = app.version if stays else None
            return app.version == self._version and is_open(Path(app.path))
        receipt = Path.home() / ".config/heinzel/desktop-installation.json"
        return os.path.lexists(receipt) and not self._app_ahead.waits(self._version, self._clock())

    def _fetch_desktop(self) -> None:
        """Download the app of this hz while an update of hz or a plugin is pending; it is not installed now."""
        if not self._app_refreshes():
            return
        now = self._clock()
        try:
            found = desktop_app_here()
            if found is not None and found.version and Version(found.version) < Version(self._version):
                with self._app_ahead.trying(self._version, now):
                    self._app_ahead.fetch(self._version, now)
                if is_open(Path(found.path)):
                    self._app_stays(found.version, now)
        except (HeinzelError, OSError, SubprocessError, InvalidVersion) as exc:
            log_event(log, "update.auto.desktop", level=logging.WARNING, outcome="error", error=broke(exc))

    def _refresh_desktop(self) -> None:
        """Bring an already installed desktop app up to this running hz; a build of Dev has none, so nobody asks."""
        if not self._app_refreshes():
            return
        from heinzel.heads._desktop_installation import install_desktop  # noqa: PLC0415 - managed Mac app only

        now = self._clock()
        try:
            entries = self._kernel.resolve(Installation).tool_entrypoints()
            executable = next((entry for entry in entries if entry.name == "hz"), None)
            if executable is None:
                return
            with self._app_ahead.trying(self._version, now):
                status = install_desktop(self._version, executable, update_only=True)
                if status in {"updated", "current", "installed-pending"}:
                    desktop_update_succeeded(Path.home())
                    _desktop_kept.forget()
                    self._app_overdue = None
                if status in {"updated", "installed-pending"}:
                    log_event(log, "update.auto.desktop", status=status)
                if status == "deferred":  # open: have everything here, so the restart's install needs no network
                    self._app_ahead.fetch(self._version, now)
            if status == "deferred" and (found := desktop_app_here()) is not None:
                self._app_stays(found.version or "", now)
        except (HeinzelError, OSError, SubprocessError) as exc:
            log_event(log, "update.auto.desktop", level=logging.WARNING, outcome="error", error=broke(exc))


AUTO_UPDATE_PATH = "/auto-update"


def add_auto_update(app: FastAPI, updater: AutoUpdater | None) -> None:
    """`GET /auto-update` and `/auto-update/log`, `POST /auto-update/postpone` and `/dismiss` behind the token."""

    def require() -> AutoUpdater:
        if updater is None:
            raise HTTPException(status_code=409, detail="This server doesn't run automatic updates.")
        return updater

    refused: dict[int | str, dict[str, Any]] = {409: {"description": "This server doesn't run automatic updates."}}

    @app.get(AUTO_UPDATE_PATH, tags=["web"], responses=refused)
    def status(response: Response) -> AutoUpdateStatus:
        response.headers["Cache-Control"] = "no-store"
        return require().status()

    @app.post(f"{AUTO_UPDATE_PATH}/postpone", tags=["web"], responses=refused)
    def postpone_update(response: Response) -> AutoUpdateStatus:
        response.headers["Cache-Control"] = "no-store"
        return require().postpone()

    @app.post(f"{AUTO_UPDATE_PATH}/check", tags=["web"], responses=refused)
    def check_now(response: Response) -> AutoUpdateStatus:
        response.headers["Cache-Control"] = "no-store"
        return require().recheck()

    @app.get(f"{AUTO_UPDATE_PATH}/log", tags=["web"], responses=refused, response_class=PlainTextResponse)
    def update_log(response: Response) -> str:
        response.headers["Cache-Control"] = "no-store"
        return log_tail(require().log_folder)

    @app.post(f"{AUTO_UPDATE_PATH}/dismiss", tags=["web"], responses=refused)
    def dismiss_message(response: Response) -> AutoUpdateStatus:
        response.headers["Cache-Control"] = "no-store"
        return require().dismiss()


def held_until_sent(response: Response, leave: Callable[[], None]) -> Response:
    """`response`, calling `leave` once its body has been sent, the browser left, or the body was dropped unsent.

    A middleware's `call_next` returns when the headers go out; a streamed chat turn runs while its body streams, so
    the work it holds off an automatic update for ends only then.
    """
    body: AsyncIterable[Any] | None = getattr(response, "body_iterator", None)
    if body is None:
        leave()
        return response
    lock, left = threading.Lock(), [False]

    def done() -> None:
        with lock:
            if left[0]:
                return
            left[0] = True
        leave()

    async def held() -> AsyncGenerator[Any]:
        try:
            async for chunk in body:
                yield chunk
        finally:
            done()

    wrapped = held()
    weakref.finalize(wrapped, done)  # never iterated (the browser left before the first byte): still let go
    setattr(response, "body_iterator", wrapped)  # noqa: B010 - only streamed responses have it
    return response


async def as_work[R](activity: Activity, call_next: Callable[[R], Awaitable[Response]], request: R) -> Response:
    """Run a request that changes state as work: from its start until its response body has ended.

    A streamed chat turn runs while its body streams, and its operation's thread can outlive the stream when the
    browser leaves; `WORK` lets the stream hold the activity for that thread as well.
    """
    url = getattr(request, "url", None)
    what = f"{getattr(request, 'method', 'POST')} {getattr(url, 'path', '')}".strip()
    activity.enter(what)
    token = WORK.set((lambda: activity.enter(what), lambda: activity.leave(what)))
    try:
        response = await call_next(request)
    except BaseException:
        activity.leave(what)
        raise
    finally:
        WORK.reset(token)
    return held_until_sent(response, lambda: activity.leave(what))


ASKS = frozenset(
    {
        ("POST", "/api/stream/system/update", "preview=true"),  # what an update would do
        ("POST", "/api/system/channel", ""),  # which channel this is; a switch names one in its query
        ("PUT", "/api/_web/device", ""),  # which paired device this page is; POST pairs one, DELETE forgets it
        ("POST", "/api/system/plugin/look", ""),  # a look for plugin releases, which must not hold off what it finds
    }
)
"""What a page asks or says by itself as it opens, exactly so. As work it cancelled the countdown of every window."""


def counts_as_work(method: str, path: str, query: str = "") -> bool:
    """Whether a request to the web head's API changes state and so holds off an update while it runs."""
    if method in {"GET", "HEAD", "OPTIONS"}:
        return False
    # Keep writes and ambiguous combinations (including duplicate preview flags) busy.
    if (method, path, query) in ASKS or (
        (method, path) == ("POST", "/api/system/plugin/refresh")
        and re.fullmatch(r"distribution=[^&]+&preview=true", query)
    ):
        return False
    # The desktop restart checks existing activity itself; it must not count its own request.
    return path != f"/api{DESKTOP_UPDATE_PATH}" and not path.startswith(f"/api{AUTO_UPDATE_PATH}")
