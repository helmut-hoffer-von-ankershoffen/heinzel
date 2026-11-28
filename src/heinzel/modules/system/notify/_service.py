"""Service of the notify module: the `Notifications` the kernel injects, with the policy and the local store (ADR 0043).

Modules call `emit`; the policy decides whether and when the notice pops up; the store keeps it for the web app's
list. Whoever shows it first marks it as shown: the web app while it is open (it says so every few seconds through
`watched`), else the daemon at the end of every tick (`post_native`). So a notice pops up once, wherever you are.

The service reads only user-scope configuration, as the daemon does: a project's `hz.toml` can't decide what
interrupts you or where notices are kept.
"""

__lazy_modules__ = [
    "heinzel.modules.system.notify",
    "heinzel.modules.system.notify._channels",
    "heinzel.modules.system.notify._macos",
    "heinzel.modules.system.notify._models",
    "heinzel.modules.system.notify._native",
    "heinzel.modules.system.notify._store",
    "heinzel.modules.system.notify._watch",
]

import logging
import os
import re
import secrets
import shutil
import subprocess
import sys
import threading
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path

from heinzel import (
    Check,
    Config,
    Delivery,
    HeinzelError,
    Kernel,
    Notice,
    NoticeHelper,
    NoticeKind,
    Notifications,
    ResolveWhen,
    Settings,
    Status,
    clean_text,
)
from heinzel.kernel import KERNEL_SECTION, feature_enabled
from heinzel.kernel._logging import get_logger, log_event
from heinzel.kernel.session._self_chat import STATE, SelfChat
from heinzel.modules.system.notify import _chat, _push, _resolve
from heinzel.modules.system.notify import _policy as policy
from heinzel.modules.system.notify._channels import (
    SHOWN,
    DaemonState,
    daemon_channel,
    native_channel,
    pops_up,
    web_channel,
)
from heinzel.modules.system.notify._macos import QUARANTINE, STALE_AFTER, NotifierApp
from heinzel.modules.system.notify._models import (
    Cleaned,
    Delivered,
    Installed,
    NoticeList,
    NotifySettings,
    Opened,
    Recovered,
    SelfChatStatus,
    SelfChatUse,
    Tested,
)
from heinzel.modules.system.notify._native import ALLOW, DENIED_DETAIL, DENIED_FIX, HEINZEL, ICON_CACHE, Native, native
from heinzel.modules.system.notify._store import INTEGRITY_LEGACY, Store, recover
from heinzel.modules.system.notify._watch import calendar_keys as _calendar_keys
from heinzel.modules.system.notify._watch import daemon_state, doctor_problems, watch

logger = logging.getLogger(__name__)
_EVENTS = get_logger("system.notify")
MODULE_SECTION = "system.notify"
WATCHED_FOR = timedelta(seconds=30)
"""After a head last said it shows notices, the daemon holds back this long: the web app says so every few seconds."""
ROUTE = re.compile(r"/(?:[A-Za-z0-9._~%!$&'()*+,;=:@?-][A-Za-z0-9._~%!$&'()*+,;=:@/?-]*)?")
"""A path of the web app: one leading slash, then only URL characters; no `//host`, backslash or whitespace."""
LOOK_EVERY = timedelta(hours=1)
"""How often the daemon runs doctor to look for problems no one asked about."""
SETTINGS_URL = "x-apple.systempreferences:com.apple.Notifications-Settings.extension"
"""macOS's System Settings > Notifications."""
STRAY_EVERY = timedelta(days=1)
"""How often the daemon asks macOS to forget copies of Heinzel Notifier it met at other paths (it takes seconds)."""
STALE = timedelta(hours=12)
"""A notice that waited longer than this to be shown doesn't pop up any more; it stays in the list."""
MAX_LOG_PROBLEM = 280


class NotifyService(Notifications):
    """Records notices under the policy, and shows the due ones natively when no web app shows them."""

    def __init__(  # noqa: PLR0913 - the seams tests replace, all but the first three defaulted
        self,
        settings: Settings,
        notify: NotifySettings,
        org: Mapping[str, object],
        *,
        clock: Callable[[], datetime] | None = None,
        notifier: Native | None = None,
        ui_url: Callable[[str], str | None] | None = None,
    ) -> None:
        """Create the service; `for_user` builds it for the kernel, tests pass the rest.

        Args:
            settings: Kernel settings: where notices are kept (`state_dir`).
            notify: The policy's settings.
            org: The profile's `[org]` table, for your working hours and time zone.
            clock: The current time, timezone-aware.
            notifier: The native notifier; this machine's by default.
            ui_url: The web app's address of a route, for a click to open; None while it has no stable address.
        """
        self.settings = notify
        self.store = Store(settings.state_dir / "notify")
        self._clock = clock or (lambda: datetime.now(UTC))
        self.hours = policy.working_hours(org, policy.local_zone())
        self._notifier = notifier
        self._ui_url: Callable[[str], str | None] = ui_url or _no_url
        self.watcher: Callable[[], int] | None = None
        """What `look` runs once an hour; set by `for_user`."""
        self.daemon: Callable[[], DaemonState | None] = lambda: None
        """How the daemon stands, for a test; set by `for_user`."""
        self.opener: Callable[[list[str]], None] = _open
        """Starts a program and doesn't wait (`open` on macOS); tests replace it so nothing opens."""
        self.platform = sys.platform
        self.calendar_valid: Callable[[datetime], set[str]] | None = None
        self._refresh_settings: Callable[[], NotifySettings] = lambda: self.settings
        self._refresh_chat_settings: Callable[[], NotifySettings] | None = None
        self.installed: Callable[[], str] = _resolve.installed_version
        """The hz installed on this machine, read from disk each time; tests replace it."""
        self.capability: _resolve.CapabilityProbe | None = None
        """Asks a capability's state for a notice's condition; set by `for_user`, None asks nothing."""
        self.problems: _resolve.ProblemsProbe | None = None
        """The health checks that aren't up, for a notice's `checks_up`; set by `for_user`, None asks nothing."""
        self._health_resolved_at: datetime | None = None
        self._refresh_hours: Callable[[], policy.Hours] = lambda: self.hours
        self.self_chat: Callable[[], SelfChat | None] = lambda: None
        """The bound chat adapter's self channel (ADR 0160); set by `for_user`, None sends nothing to chat."""
        self.chat_ledger = _chat.notice_ledger(settings.state_dir / STATE)
        self._chat_busy = threading.Lock()
        self._chat_again = threading.Event()
        self.pusher = _push.Pusher(settings.state_dir / "notify" / "push")
        """The devices that get pushes, and what went to them (ADR 0176)."""
        self.push_feature: Callable[[], bool] = lambda: feature_enabled(settings, _push.FEATURE)
        """Whether the preview feature `push_notices` is on; `for_user` reads the person's files afresh."""
        self.push_in_background = True
        """Whether recording a notice pushes it in a thread; tests switch it off and call `post_push`."""
        self._push_busy = threading.Lock()
        self._push_again = threading.Event()

    @classmethod
    def for_user(cls, kernel: Kernel) -> "NotifyService":
        """The service with user-scope settings, looking for doctor's findings through `kernel`."""
        config = Config.load(Path.home())  # as the daemon does: user scope, never the project's
        settings = config.settings(Settings, KERNEL_SECTION)
        service = cls(
            settings,
            config.settings(NotifySettings, MODULE_SECTION),
            config.section("org"),
            ui_url=lambda route: f"http://127.0.0.1:{settings.ui_port}{route}",  # `hz ui serve`'s fixed port (ADR 0046)
        )
        service.watcher = lambda: watch(kernel, service, service.wanted)
        service.calendar_valid = lambda now: _calendar_keys(kernel, now)

        def refresh_settings() -> NotifySettings:
            current = Config.load(Path.home())
            service.hours = policy.working_hours(current.section("org"), policy.local_zone())
            return current.settings(NotifySettings, MODULE_SECTION)

        service._refresh_settings = refresh_settings
        service._refresh_chat_settings = lambda: Config.load(Path.home()).settings(NotifySettings, MODULE_SECTION)
        service.daemon = lambda: daemon_state(kernel)
        service.capability = _resolve.kernel_probe(kernel)
        service.problems = lambda: doctor_problems(kernel)
        service.self_chat = kernel.self_chat
        service.push_feature = _user_push_feature
        return service

    @property
    def wanted(self) -> set[NoticeKind]:
        """The kinds of notices that are recorded."""
        return {kind for kind in NoticeKind if self.settings.wants(kind)}

    def look(self) -> int:
        """Run the watcher once an hour (doctor's findings, a newer release); how many notices it reported.

        Its failure is logged, never raised: it must not stop due notices from popping up.
        """
        if self.watcher is None:
            return 0
        now = self._clock()
        last = self.store.looked_at()
        if last is not None and now - LOOK_EVERY < last <= now:
            return 0
        self.store.looked(now)
        try:
            return self.watcher()
        except Exception:
            logger.exception("looking for doctor's findings failed")
            return 0

    @property
    def notifier(self) -> Native:
        """This machine's native notifier, looked up once."""
        if self._notifier is None:
            self._notifier = native(sys.platform, shutil.which, os.environ)
        return self._notifier

    # What modules call -----------------------------------------------------------------------------------------------

    def enabled(self, kind: NoticeKind) -> bool:
        """Read current user consent; configuration failures fail closed."""
        try:
            self.settings = self._refresh_settings()
            self.hours = self._refresh_hours()
            return self.settings.wants(kind)
        except Exception:  # noqa: BLE001 - unreadable consent cannot authorize a background read
            logger.warning("notification settings unavailable")
            return False

    def emit(  # noqa: PLR0913 - what a notice is, all by keyword
        self,
        kind: NoticeKind,
        title: str,
        body: str = "",
        *,
        route: str,
        command: str,
        key: str,
        urgent: bool = False,
        helper: NoticeHelper | None = None,
        resolve_when: ResolveWhen | None = None,
        replaces: str | None = None,
    ) -> Notice | None:
        """Record a notice under the policy; the earlier one when it repeats; None if its kind is off or it failed.

        A notice whose `resolve_when` already holds is not recorded: it would only disappear again.
        """
        if not self.settings.wants(kind):
            return None
        if resolve_when is not None and _resolve.holds(resolve_when, self.installed(), self.capability) is not None:
            return None
        now = self._clock()
        window = timedelta(hours=self.settings.repeat_hours)
        notice_route = route if ROUTE.fullmatch(route) else "/"
        producer = self._current_producer() if replaces else None
        replacement = replaces if producer else None

        def record(notices: list[Notice]) -> Notice:
            stream, repeats = policy.replacement_history(notices, producer, replacement, (kind, notice_route, command))
            if (
                earlier := policy.repeated(repeats, key, now, window, include_resolved=replacement is not None)
            ) is not None:
                return earlier
            decision = policy.decide(self.settings, self.hours, now, urgent=urgent, recent=notices)
            notice = Notice(
                id=f"{now.astimezone(UTC):%Y%m%dT%H%M%S%fZ}-{secrets.token_hex(3)}",
                kind=kind,
                title=title,
                body=body,
                route=notice_route,
                command=command,
                key=key,
                replaces=replacement,
                producer=producer,
                urgent=urgent,
                at=now,
                due=decision.due,
                popup=decision.popup,
                held=decision.held,
                helper=helper,
                resolve_when=resolve_when,
            )
            policy.resolve_replaced(notices, stream, now)
            notices.append(notice)
            return notice

        try:
            recorded = self.store.change(now, record)
        except OSError:
            log_event(
                _EVENTS,
                "notify.store.record_failed",
                level=logging.WARNING,
                exc_info=True,
                directory=str(self.store.directory),
            )
            return None
        self.kick_chat()
        self.kick_push()
        return recorded

    def emit_once(  # noqa: PLR0913 - the notice fields match emit
        self,
        kind: NoticeKind,
        title: str,
        body: str,
        *,
        route: str,
        command: str,
        key: str,
        helper: NoticeHelper | None = None,
        expires: datetime | None = None,
    ) -> bool:
        """Persist a notice and replay key together, independent of repeat policy and display retention."""
        if not (self.enabled(kind) if kind is NoticeKind.CALENDAR else self.settings.wants(kind)):
            return False
        if expires is not None and (expires.tzinfo is None or expires.utcoffset() is None):
            return False
        now = self._clock()

        def record(notices: list[Notice]) -> None:
            decision = policy.decide(self.settings, self.hours, now, urgent=False, recent=notices)
            notices.append(
                Notice(
                    id=f"{now.astimezone(UTC):%Y%m%dT%H%M%S%fZ}-{secrets.token_hex(3)}",
                    kind=kind,
                    title=title,
                    body=body,
                    route=route if ROUTE.fullmatch(route) else "/",
                    command=command,
                    key=key,
                    at=now,
                    due=decision.due,
                    expires=expires,
                    popup=decision.popup,
                    held=decision.held,
                    helper=helper,
                )
            )

        try:
            recorded = self.store.change_once(now, key, record, expires=expires)
        except OSError:
            log_event(
                _EVENTS,
                "notify.store.record_once_failed",
                level=logging.WARNING,
                exc_info=True,
                directory=str(self.store.directory),
            )
            return False
        self.kick_chat()
        self.kick_push()
        return recorded

    def withdraw(self, key: str) -> bool:
        """Suppress pending matching notices atomically while retaining their replay keys."""

        def suppress(notices: list[Notice]) -> None:
            for index, notice in enumerate(notices):
                if notice.key == key and notice.delivered_by is None:
                    notices[index] = notice.model_copy(update={"popup": False, "held": "withdrawn"})

        try:
            self.store.change(self._clock(), suppress)
        except OSError:
            log_event(
                _EVENTS,
                "notify.store.withdraw_failed",
                level=logging.WARNING,
                exc_info=True,
                directory=str(self.store.directory),
            )
            return False
        return True

    def forget_once(self, key: str) -> bool:
        """Remove a completed outbox receipt while preserving its display notice."""
        return self.forget_completed({key})

    def forget_chats(self, listed: Callable[[], set[str]]) -> int:
        """Forget the chat threads of Heinzel chats `listed()` no longer lists; never raises for the ledger."""
        try:
            return _chat.forget_chats(self.chat_ledger, listed)
        except OSError:
            return 0

    def forget_completed(self, keys: set[str]) -> bool:
        """Remove completed outbox receipts in one write, retaining unresolved keys and visible notices."""
        try:
            return self.store.forget_completed(self._clock(), keys)
        except OSError:
            log_event(
                _EVENTS,
                "notify.store.compact_failed",
                level=logging.WARNING,
                exc_info=True,
                directory=str(self.store.directory),
            )
            return False

    def has_once(self, key: str) -> bool | None:
        """Check whether an uncertain outbox key was already recorded, failing closed on store errors."""
        try:
            return self.store.has_once(key)
        except OSError:
            log_event(
                _EVENTS,
                "notify.store.inspect_failed",
                level=logging.WARNING,
                exc_info=True,
                directory=str(self.store.directory),
            )
            return None

    # What heads call -------------------------------------------------------------------------------------------------

    def recent(self, limit: int = 50) -> list[Notice]:
        """The latest notices that are still shown, newest first: resolved ones have disappeared."""
        return self._shown(list(reversed(self.store.read())))[:limit]

    def _shown(self, notices: list[Notice]) -> list[Notice]:
        """`notices` without resolved ones or conditions already met by installed metadata.

        Capability and doctor checks run at resolution time. A read never runs another module's operation.
        """
        installed = self.installed()
        return [
            notice
            for notice in notices
            if notice.resolved_at is None
            and not (
                (when := _resolve.condition(notice)) is not None
                and _resolve.at_read(when)
                and _resolve.holds(when, installed, None) is not None
            )
        ]

    def _resolvable(self, notices: list[Notice], *, check_health: bool = True) -> dict[str, str]:
        """The ids of shown notices whose condition holds now, each with why."""
        installed = self.installed()
        probe = _resolve.cached(self.capability) if self.capability is not None else None
        problems = _resolve.once(self.problems) if check_health and self.problems is not None else None
        found: dict[str, str] = {}
        for notice in notices:
            when = _resolve.condition(notice) if notice.resolved_at is None else None
            if when is not None and (why := _resolve.holds(when, installed, probe, problems)) is not None:
                found[notice.id] = why
        return found

    def resolve(self, *, check_health: bool = True) -> int:
        """Resolve the shown notices whose condition holds now; how many. Never touches whether one was read.

        Capabilities are asked outside the store's lock; the write then marks only notices still unresolved.
        """
        try:
            found = self._resolvable(self.store.read(), check_health=check_health)
        except OSError:
            return 0
        if not found:
            return 0
        now = self._clock()

        marked: list[str] = []

        def mark(notices: list[Notice]) -> int:
            marked.clear()
            for index, notice in enumerate(notices):
                if notice.id in found and notice.resolved_at is None:
                    notices[index] = notice.model_copy(update={"resolved_at": now, "resolved": found[notice.id]})
                    marked.append(notice.id)
            return len(marked)

        try:
            resolved = self.store.change(now, mark)
        except OSError:
            log_event(
                _EVENTS,
                "notify.store.resolve_failed",
                level=logging.WARNING,
                exc_info=True,
                directory=str(self.store.directory),
            )
            return 0
        for notice_id in marked:
            log_event(
                _EVENTS,
                "notify.resolve.notice",
                operation="system.notify:resolve",
                outcome="ok",
                notice=notice_id,
                reason=found[notice_id],
            )
        return resolved

    def due(self, now: datetime | None = None) -> list[Notice]:
        """Notices to pop up now, oldest first: not shown, their time come, not stale, within the hour's rate limit.

        The limit counts what was shown in the last hour too, so notices held overnight don't all pop up at nine.
        """
        now = now or self._clock()
        notices = self.store.read()
        visible = {notice.id for notice in self._shown(notices)}
        shown = sum(
            1 for n in notices if n.delivered_at is not None and now - policy.RATE_WINDOW < n.delivered_at <= now
        )
        waiting = [
            n
            for n in notices
            if n.popup
            and n.id in visible
            and n.delivered_by is None
            and n.due <= now
            and now - n.due <= STALE
            and (n.expires is None or now < n.expires)
        ]
        waiting = self._valid_calendars(waiting, now)
        instant = self._clock()
        waiting = [n for n in waiting if n.expires is None or instant < n.expires]
        return waiting[: max(0, self.settings.per_hour - shown)]

    def _valid_calendars(self, notices: list[Notice], now: datetime) -> list[Notice]:
        """Refresh the provider before a calendar notice is offered or claimed, failing closed."""
        calendar = [notice for notice in notices if notice.kind is NoticeKind.CALENDAR]
        if not calendar:
            return notices
        valid: set[str] = set()
        if self.enabled(NoticeKind.CALENDAR) and self.calendar_valid is not None:
            try:
                valid = self.calendar_valid(now)
            except Exception:
                logger.warning("calendar reminder validation failed", exc_info=True)
        # Provider reads can block across expiry or a settings edit. Recheck after they return.
        permitted = self._calendar_permitted()
        instant = self._clock()
        return [
            notice
            for notice in notices
            if notice.kind is not NoticeKind.CALENDAR
            or (notice.key in valid and permitted and (notice.expires is None or instant < notice.expires))
        ]

    def _calendar_permitted(self, by: Delivery | None = None) -> bool:
        """Refresh consent and the policy at a presentation boundary, failing closed."""
        if not self.enabled(NoticeKind.CALENDAR):
            return False
        return (
            not self.settings.quiet
            and (not self.settings.working_hours or policy.next_start(self.hours, self._clock()) is None)
            and (by is not Delivery.DAEMON or self.settings.native)
        )

    def deliver(self, ids: Sequence[str], by: Delivery) -> list[Notice]:
        """Mark notices as shown by `by`; the ones that weren't shown before."""
        wanted, now = set(ids), self._clock()
        candidates = [notice for notice in self.store.read() if notice.id in wanted]
        wanted = {notice.id for notice in self._valid_calendars(candidates, now)}
        if by is Delivery.DAEMON and not self.settings.native:
            wanted -= {notice.id for notice in candidates if notice.kind is NoticeKind.CALENDAR}
        now = self._clock()

        def mark(notices: list[Notice]) -> list[Notice]:
            calendar_allowed = self._calendar_permitted(by)
            instant = self._clock()
            marked: list[Notice] = []
            for index, notice in enumerate(notices):
                if (
                    notice.id in wanted
                    and notice.delivered_by is None
                    and notice.popup
                    and (notice.kind is not NoticeKind.CALENDAR or calendar_allowed)
                    and (notice.expires is None or instant < notice.expires)
                ):
                    notices[index] = notice.model_copy(update={"delivered_by": by, "delivered_at": instant})
                    marked.append(notices[index])
            return marked

        return self.store.change(now, mark)

    def watched(self) -> None:
        """A head shows notices right now; the daemon holds back for `WATCHED_FOR`."""
        self.store.watched(self._clock())

    def is_watched(self) -> bool:
        """Whether a head said it shows notices within the last `WATCHED_FOR`."""
        at = self.store.watched_at()
        return at is not None and self._clock() - WATCHED_FOR < at <= self._clock()

    def post_native(self) -> int:
        """Pop up the due notices natively unless a web app shows them or the setting is off; how many were posted.

        A notice the notifier refused stays due and is tried again at the next tick, until it is stale. First, once
        an hour, it looks for doctor's findings and a newer release (`look`), so they pop up in the same tick.
        """
        self.enabled(NoticeKind.CALENDAR)  # refresh native, quiet and profile policy before any presentation
        if self.settings.native:
            self._end_leftover_instances()
        self.look()
        now = self._clock()
        last = self._health_resolved_at
        check_health = self.settings.wants(NoticeKind.DOCTOR) and (last is None or not now - LOOK_EVERY < last <= now)
        if check_health:
            self._health_resolved_at = now
        self.resolve(check_health=check_health)
        try:
            return self._post_due_natively()
        finally:
            self.kick_chat()  # after the pop-ups, in the background: a slow chat never holds them or the tick
            self.kick_push()

    def _post_due_natively(self) -> int:
        if not self.settings.native or self.is_watched() or self.notifier.name is None:
            return 0
        # Claimed before they pop up, under the store's lock, so a web app can't show the same ones meanwhile.
        claimed = self.deliver([notice.id for notice in self.due()], Delivery.DAEMON)
        posted = 0
        problem: str | None = None
        for index, notice in enumerate(claimed):
            url = self._ui_url(event_route(notice)) if self.notifier.clicks else None
            body = notice.body if url is not None else _with_command(notice.body, notice.command)
            if notice.kind is NoticeKind.CALENDAR and (
                not self._calendar_permitted(Delivery.DAEMON)
                or (notice.expires is not None and self._clock() >= notice.expires)
            ):
                self._release([notice])
                continue
            if (
                problem := self.notifier.post(
                    notice.title,
                    body,
                    url=url,
                    helper=notice.helper,
                    sound=self.settings.sound,
                    ident=notice.id,
                    thread=notice.route,
                )
            ) is not None:
                log_event(
                    logger,
                    "notify.native.post",
                    level=logging.WARNING,
                    outcome="error",
                    notice_id=notice.id,
                    problem=" ".join(clean_text(problem).split())[:MAX_LOG_PROBLEM],
                )
                self._release(claimed[index:])  # the next would fail the same way; they wait for the next tick
                break
            posted += 1
        if claimed:
            self.store.native_result(self._clock(), problem)
        return posted

    # Chat as an extra place (ADR 0160) -------------------------------------------------------------------------------

    def _channel(self) -> SelfChat | None:
        """The self channel if notices go there and it can carry them; None otherwise, also when it can't be built.

        Reads the switch afresh, so switching it on or off needs no restart.
        """
        try:
            settings = (self._refresh_chat_settings or self._refresh_settings)()
            if not settings.chat_notifications:
                return None
            channel = self.self_chat()
        except Exception as exc:  # noqa: BLE001 - isolation boundary: chat never costs a notice
            log_event(_EVENTS, "notify.chat.unavailable", level=logging.WARNING, problem=type(exc).__name__)
            return None
        return channel if channel is not None and channel.notifies else None

    def post_chat(self) -> int:
        """Send the due notices to your own direct messages too, if switched on; how many went. Never raises."""
        channel = self._channel()
        if channel is None:
            return 0
        try:
            notices = sorted(self.store.read(), key=lambda notice: notice.id)
        except (OSError, ValueError):
            return 0
        url: Callable[[Notice], str | None] = lambda notice: self._ui_url(event_route(notice))  # noqa: E731 - one use
        return _chat.send(notices, channel, self.chat_ledger, self._clock(), url)

    def kick_chat(self) -> None:
        """Send due notices to chat in the background, so recording a notice never waits for the chat adapter.

        One sender runs at a time per process; a kick while it runs makes it look once more when it is done.
        """
        self._chat_again.set()
        if not self._chat_busy.acquire(blocking=False):
            return

        def run() -> None:
            try:
                while self._chat_again.is_set():
                    self._chat_again.clear()
                    self.post_chat()
            finally:
                self._chat_busy.release()

        threading.Thread(target=run, name="hz-notify-chat", daemon=True).start()

    def chat_status(self) -> SelfChatStatus:
        """Whether notices and questions also reach you in chat, and through which connector."""
        self.settings = self._refresh_settings()
        try:
            channel = self.self_chat()
            problem = None
        except HeinzelError as exc:
            channel, problem = None, str(exc)
        if channel is None:
            detail = problem or (
                "No chat connector that can message you is set up: install one that can, such as heinzel-slack, "
                "and bind it under Connectors."
            )
        else:
            serves = [use for use in ("notifications", "questions") if channel.serves(use)]
            detail = f"{channel.adapter} can carry {' and '.join(serves)}."
        return SelfChatStatus(
            adapter=channel.adapter if channel is not None else None,
            notifications=SelfChatUse(
                supported=channel is not None and channel.notifies, on=self.settings.chat_notifications
            ),
            questions=SelfChatUse(supported=channel is not None and channel.asks, on=self.settings.chat_questions),
            wait_minutes=self.settings.chat_wait_minutes,
            detail=detail,
        )

    # Pushes to your devices (ADR 0176) ------------------------------------------------------------------------------

    def _push_settings(self) -> NotifySettings | None:
        """The settings if pushes may go out now (feature and switch on, not quiet); None otherwise. Never raises."""
        try:
            if not self.push_feature():
                return None
            settings = (self._refresh_chat_settings or self._refresh_settings)()
        except Exception as exc:  # noqa: BLE001 - isolation boundary: a push never costs a notice
            log_event(_EVENTS, "notify.push.unavailable", level=logging.WARNING, problem=type(exc).__name__)
            return None
        return settings if settings.enabled and settings.push and not settings.quiet else None

    def post_push(self) -> int:
        """Push the due notices to the registered devices, and clear the ones shown since; how many pushes went."""
        settings = self._push_settings()
        if settings is None:
            return 0
        try:
            notices = sorted(self.store.read(), key=lambda notice: notice.id)
        except (OSError, ValueError):
            return 0
        self.pusher.clear(notices, lambda notice: notice.delivered_by is Delivery.WEB, self._clock())
        if self.is_watched():
            return 0  # the open web app shows them
        pushed, to_mac = self.pusher.send(notices, settings.pushes, event_route, self._clock())
        if to_mac:
            self.deliver(to_mac, Delivery.DAEMON)  # the Mac app showed it: the daemon's notifier doesn't again
        return pushed

    def kick_push(self) -> None:
        """Push in the background, so recording a notice never waits for the relay; one sender at a time."""
        if not self.push_in_background:
            return
        self._push_again.set()
        if not self._push_busy.acquire(blocking=False):
            return

        def run() -> None:
            try:
                while self._push_again.is_set():
                    self._push_again.clear()
                    self.post_push()
            finally:
                self._push_busy.release()

        threading.Thread(target=run, name="hz-notify-push", daemon=True).start()

    def push_status(self) -> _push.PushStatus:
        """Whether notices are pushed, which kinds, to which devices; never a token or key."""
        feature = self.push_feature()
        settings = (self._refresh_chat_settings or self._refresh_settings)()
        kinds = {kind.value: settings.pushes(kind) for kind in NoticeKind if kind is not NoticeKind.TEST}
        devices = [
            _push.PushDeviceView(device=d.device, name=d.name, platform=d.platform, registered=d.registered)
            for d in self.pusher.devices()
        ]
        if not feature:
            detail = _push.NEEDS_FEATURE
        elif not settings.push:
            detail = "Push is off: switch it on in Settings > Notifications, then turn it on in the app on each device."
        elif not devices:
            detail = "No device is registered: turn on push in the Heinzel app on your iPhone, iPad or Mac."
        else:
            detail = f"Notices are pushed to {len(devices)} device{'s' if len(devices) != 1 else ''}."
        return _push.PushStatus(feature=feature, on=settings.push, kinds=kinds, devices=devices, detail=detail)

    def push_register(self, **values: str) -> _push.PushStatus:
        """Register a device for pushes, or rotate its token.

        Raises:
            HeinzelError: If the feature is off, or the registration is malformed or refused.
        """
        if not self.push_feature():
            raise HeinzelError(_push.NEEDS_FEATURE)
        self.pusher.register(values, self._clock())
        return self.push_status()

    def push_unregister(self, device: str) -> _push.PushStatus:
        """Forget a device here and at the relay."""
        self.pusher.unregister(device)
        return self.push_status()

    def _end_leftover_instances(self, *, install: bool = True) -> None:
        """End Heinzel Notifier processes that outlived any notification: a build that couldn't end itself, or a hang.

        Every tick with native delivery enabled does it, so an installation heals itself after it is updated.
        Its failure is logged.
        """
        notifier = self.notifier
        if notifier.name != HEINZEL or notifier.app is None:
            return
        try:
            if install:  # missing or an older build: put the bundled one in place, no command to type
                installed = notifier.app.ensure()
                if installed.state in {"outdated", "missing"} and installed.detail:
                    log_event(
                        _EVENTS,
                        "notify.notifier.install_incomplete",
                        level=logging.WARNING,
                        state=installed.state,
                        detail=installed.detail,
                    )
            ended = notifier.app.clean()
        except Exception:
            logger.exception("looking after Heinzel Notifier failed")
            return
        if ended:
            log_event(_EVENTS, "notify.notifier.ended_leftovers", level=logging.WARNING, count=ended)
        self._forget_stray_copies(notifier.app)

    def _forget_stray_copies(self, app: NotifierApp) -> int:
        """Make macOS forget copies of the app it met elsewhere (a test, a worktree), at most once a day.

        macOS lists every path an app was launched from, under one name, in System Settings > Notifications.
        """
        marker = self.store.directory / "strays-forgotten-at"
        now = self._clock()
        try:
            if now - STRAY_EVERY < datetime.fromisoformat(marker.read_text(encoding="utf-8")) <= now:
                return 0
        except (OSError, ValueError):
            pass
        try:
            self.store.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
            marker.write_text(now.isoformat(), encoding="utf-8")
            forgotten = app.unregister_strays()
        except Exception:
            logger.exception("making macOS forget stray Heinzel Notifier copies failed")
            return 0
        if forgotten:
            log_event(_EVENTS, "notify.notifier.forgot_strays", level=logging.WARNING, count=forgotten)
        return forgotten

    def recover(self, *, apply: bool) -> Recovered:
        """Archive and restart a durable store a legacy writer overwrote; refuse every other shape untouched.

        On a store that verifies (afterwards), it also finds the notices whose condition holds, such as a stale "hz X
        is available" once X is installed, and with `apply` resolves them, so they disappear with a reason.
        """
        result = recover(self.store, self._clock(), apply=apply)
        if result.state not in {"healthy", "recovered"}:
            return result
        resolved = self.resolve() if apply else len(self._resolvable(self.store.read()))
        if not resolved:
            return result
        verb = "Resolved" if apply else "Run again with --apply to resolve"
        return result.model_copy(
            update={
                "resolved": resolved,
                "detail": f"{result.detail} {verb} {resolved} notice(s) whose condition holds.",
            }
        )

    def clean(self) -> Cleaned:
        """End every leftover Heinzel Notifier process (ones that ran longer than five minutes)."""
        notifier = self.notifier
        if notifier.name != HEINZEL or notifier.app is None:
            return Cleaned(ended=0, running=0, unregistered=0)
        ended = notifier.app.clean()
        return Cleaned(
            ended=ended, running=len(notifier.app.instances()), unregistered=notifier.app.unregister_strays()
        )

    def _release(self, notices: Sequence[Notice]) -> None:
        """Hand claimed notices back, so they are due again."""
        ids = {notice.id for notice in notices}

        def release(stored: list[Notice]) -> None:
            for index, notice in enumerate(stored):
                if notice.id in ids and notice.delivered_by is Delivery.DAEMON:
                    stored[index] = notice.model_copy(update={"delivered_by": None, "delivered_at": None})

        self.store.change(self._clock(), release)

    # What operations call --------------------------------------------------------------------------------------------

    def test(self, *, native: bool) -> Tested:
        """Record an urgent test notice; with `native`, pop it up natively now too, for the web app's test button.

        Raises:
            HeinzelError: If notifications are off, or quiet mode keeps it from popping up.
        """
        notice = self.emit(
            NoticeKind.TEST,
            "Notifications work",
            "This is how hz tells you that a draft is ready or a run failed.",
            route="/notifications",
            command="hz system notify list",
            key=f"test:{secrets.token_hex(4)}",  # never a repeat
            urgent=True,
        )
        if notice is None:
            msg = "Notifications are off: hz system config set system.notify.enabled true"
            raise HeinzelError(msg)
        if not notice.popup:
            msg = f"Recorded, but it won't pop up: {notice.held}"
            raise HeinzelError(msg)
        result = self._post_test(notice) if native else None
        channels = [
            web_channel(watched=self.is_watched()),
            native_channel(self.settings, self.notifier, result),
            daemon_channel(self.daemon()),
        ]
        return Tested(notice=notice, native=result, channels=channels, pops_up=pops_up(channels))

    def _post_test(self, notice: Notice) -> str:
        """Pop the test up natively now: `shown`, or why not."""
        notifier = self.notifier
        if notifier.name is None:
            return notifier.detail
        url = self._ui_url(event_route(notice)) if notifier.clicks else None
        body = notice.body if url is not None else _with_command(notice.body, notice.command)
        problem = notifier.post(notice.title, body, url=url, asking=True)  # someone pressed the button
        self.store.native_result(self._clock(), problem)
        if problem is None:
            self.deliver([notice.id], Delivery.DAEMON)
        return problem or SHOWN

    def open_settings(self) -> Opened:
        """Open the system's notification settings, where a person allows Heinzel Notifier's pop-ups.

        Raises:
            HeinzelError: If macOS's `open` isn't there.
        """
        if self.platform != "darwin":
            return Opened(opened=False, message="Open your desktop's notification settings and allow hz there.")
        self.opener(["open", SETTINGS_URL])
        return Opened(
            opened=True, message="System Settings > Notifications is open: allow Heinzel Notifier's notifications."
        )

    def install(self) -> Installed:
        """Install the native notifier where that is needed and pop up a test now, bypassing the policy.

        Raises:
            HeinzelError: If Heinzel Notifier can't be copied into ~/Applications.
        """
        notifier = self.notifier
        self._end_leftover_instances(install=False)  # install() reports what it replaced, so it must see the old state
        if notifier.name is None:
            fixes = [notifier.fix] if notifier.fix else []
            return Installed(notifier=None, shown=False, problem=notifier.detail, next=fixes)
        path = state = previous = detail = None
        steps: list[str] = []
        if notifier.name == HEINZEL and notifier.app is not None:
            previous = notifier.app.inspect().state
            failed = notifier.app.rebuild()  # a source checkout: the bundled app may predate its sources
            try:
                installed = notifier.app.ensure() if failed is None else None
            except OSError as exc:
                msg = f"Heinzel Notifier can't be installed in {notifier.app.path}: {exc.strerror or exc}"
                raise HeinzelError(msg) from exc
            if installed is None:  # never copy a bundle the rebuild could not bring up to date
                path, state = str(notifier.app.path), "outdated" if previous != "missing" else "missing"
                detail = f"building it failed ({failed}); install the Xcode Command Line Tools: xcode-select --install"
            else:
                path, state, detail = str(installed.path), installed.state, installed.detail or None
        problem = notifier.post("Notifications work", "This is how hz tells you that a draft is ready.", asking=True)
        self.store.native_result(self._clock(), problem)
        if problem is not None:
            steps.append(ALLOW)
        if state == "installed" and previous == "outdated":
            steps.append(ICON_CACHE)
        if problem is None and notifier.fix:
            steps.append(notifier.fix)
        return Installed(
            notifier=notifier.name,
            path=path,
            state=state,
            previous=previous,
            detail=detail,
            shown=problem is None,
            problem=problem,
            next=steps,
        )

    def listing(self, limit: int, *, before: str | None = None, resolved: bool = False) -> NoticeList:
        """The latest notices (older than `before`, an id, for paging) and how they reach you.

        Resolved notices have disappeared; `resolved` keeps them, for their history.
        """
        kept = list(reversed(self.store.read()))
        if not resolved:
            kept = self._shown(kept)
        if before is not None:
            kept = [notice for notice in kept if notice.id < before]
        notices = kept[:limit]
        waiting = sum(1 for n in notices if n.popup and n.delivered_by is None)
        return NoticeList(notices=notices, waiting=waiting, native=self.notifier.detail)

    def ack(self, ids: Sequence[str]) -> Delivered:
        """Mark notices as shown by the web app; they are then cleared from the devices they were pushed to."""
        delivered = Delivered(delivered=[notice.id for notice in self.deliver(ids, Delivery.WEB)])
        if delivered.delivered:
            self.kick_push()
        return delivered

    def health(self) -> list[Check]:
        """Report durable store integrity and how notices reach you, without changing notification state."""
        if problem := self.store.integrity_problem():
            fix = (
                "Preserve the store for recovery review; "
                "use a coherent trusted backup if replay evidence is damaged. "
                "Do not delete its marker or rebuild replay keys."
            )
            if problem == INTEGRITY_LEGACY:
                fix = (
                    "Restore a coherent trusted backup if you have one; otherwise run "
                    "`hz system notify recover --apply` in your own terminal, which archives the store with a receipt "
                    "and starts a new replay-key set. Do not delete its marker or rebuild replay keys by hand."
                )
            return [Check(name="notification store", status=Status.DOWN, detail=problem, fix=fix)]
        settings = self.settings
        if not settings.enabled:
            return [Check(name="notifications", status=Status.UP, detail="off ([system.notify] enabled = false)")]
        notifier = self.notifier
        if not settings.native:
            detail = "the web app only; the daemon pops up nothing ([system.notify] native = false)"
        else:
            detail = f"the web app while it is open; otherwise {notifier.detail}"
        if settings.quiet:
            detail += "; quiet mode is on"
        if settings.working_hours:
            hours = self.hours
            detail += f"; outside {hours.start:02d}-{hours.end:02d} Monday to Friday ({hours.zone}) only urgent ones"
        checks = [Check(name="notifications", status=Status.UP, detail=detail)]
        if settings.native and (problem := self.store.native_problem()) is not None:
            checks.append(
                Check(
                    name="native notifications",
                    status=Status.DEGRADED,
                    detail=f"the last pop-up failed: {problem}",
                    fix="Run `hz system notify install` in your own terminal; the next tick tries again",
                )
            )
        if settings.native and notifier.name == HEINZEL and notifier.app is not None:
            checks.extend(_app_checks(notifier.app))
        return checks


def _app_checks(app: NotifierApp) -> list[Check]:
    """Heinzel Notifier: installed and current, not quarantined, allowed by macOS."""
    installed = app.inspect()  # doctor reads; installing is what a notification or setup does
    if installed.state == "missing":
        return [
            Check(
                name="heinzel notifier",
                status=Status.UP,
                detail=installed.detail,
                fix="hz system notify install installs it now and sends a test",
            )
        ]
    if installed.state == "outdated":
        checks = [
            Check(
                name="heinzel notifier",
                status=Status.DEGRADED,
                detail=f"{app.path}: {installed.detail}; the next notification replaces it",
                fix="hz system notify install",
            )
        ]
    else:
        checks = [Check(name="heinzel notifier", status=Status.UP, detail=f"{app.path} ({installed.state})")]
    leftover = [instance for instance in app.instances() if instance.stale]
    if leftover:
        checks.append(
            Check(
                name="heinzel notifier processes",
                status=Status.DEGRADED,
                detail=f"{len(leftover)} Heinzel Notifier process(es) have run for over {STALE_AFTER // 60} minutes, "
                "though each should end within a minute; an older build left them running",
                fix="hz system notify clean",
            )
        )
    else:
        checks.append(Check(name="heinzel notifier processes", status=Status.UP, detail="none left running"))
    if app.quarantined():
        checks.append(
            Check(
                name="heinzel notifier quarantine",
                status=Status.DEGRADED,
                detail="the app carries macOS's quarantine flag, so Gatekeeper may stop it; hz installs it without one",
                fix=f'xattr -d {QUARANTINE} "{app.path}"',
            )
        )
    status = app.status()
    if status == "denied":
        checks.append(
            Check(name="heinzel notifier permission", status=Status.DEGRADED, detail=DENIED_DETAIL, fix=DENIED_FIX)
        )
    elif status == "not-determined":
        checks.append(
            Check(
                name="heinzel notifier permission",
                status=Status.UP,
                detail="macOS hasn't asked yet; it asks with the first notification",
                fix="hz system notify install",
            )
        )
    else:
        checks.append(Check(name="heinzel notifier permission", status=Status.UP, detail=status))
    return checks


def _user_push_feature() -> bool:
    """Whether the person's own files switch `push_notices` on; a project's hz.toml can't. Off when unreadable."""
    try:
        settings = Config.load(Path.home()).settings(Settings, KERNEL_SECTION)
    except (HeinzelError, OSError, ValueError):
        return False
    return feature_enabled(settings, _push.FEATURE)


def event_route(notice: Notice) -> str:
    """The notice's route with its id, so the app can open on the notice (`?event=<id>`)."""
    return f"{notice.route}{'&' if '?' in notice.route else '?'}event={notice.id}"


def _open(command: list[str]) -> None:
    """Start `command` (an argument list, no shell) without waiting for it.

    Raises:
        HeinzelError: If its program isn't on this machine's PATH.
    """
    executable = shutil.which(command[0])
    if executable is None:
        msg = f"{command[0]} isn't on this machine's PATH"
        raise HeinzelError(msg)
    subprocess.Popen([executable, *command[1:]], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)  # noqa: S603 - a fixed program and URL, no shell


def _no_url(route: str) -> str | None:  # noqa: ARG001 - the web app has no stable address yet
    return None


def _with_command(body: str, command: str) -> str:
    """The body, ending with the command that shows the notice, for notifiers whose click opens nothing useful."""
    return f"{body} Run: {command}".strip() if body else f"Run: {command}"
