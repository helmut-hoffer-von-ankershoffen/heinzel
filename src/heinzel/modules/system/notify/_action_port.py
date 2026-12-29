"""The device-action part of `Notifications` (ADR 0181), over the service's `_device_action.DeviceActions`.

It also holds the notice actions `reply` and `decide` (`_notice_actions`): the grants a push carries, and the clear to
the other devices once a device acted, and the meeting countdown's pushes (ADR 0176).
"""

import logging
import threading
from collections.abc import Callable, Mapping
from datetime import datetime
from typing import TYPE_CHECKING

from pydantic import JsonValue

from heinzel import Kernel, Notice, NoticeKind, Notifications
from heinzel.kernel._logging import get_logger, log_event
from heinzel.modules.system.notify._device_action import PUSH_OFF, DeviceActions, signed_out
from heinzel.modules.system.notify._notice_actions import NoticeActions, NoticeDecider, kernel_replier
from heinzel.modules.system.notify._push import FEATURE as PUSH_FEATURE
from heinzel.modules.system.notify._push import PushDevice, Pusher, PushStatus
from heinzel.modules.system.notify._push_payload import GrantOffer
from heinzel.modules.system.notify._push_widgets import FEATURE as WIDGET_FEATURE
from heinzel.modules.system.notify._push_widgets import CardsNow, WidgetPushes
from heinzel.services.core._paired_devices import StillPaired, paired_in
from heinzel.services.core._user_features import users_feature_enabled

if TYPE_CHECKING:
    from heinzel.modules.system.notify._models import NotifySettings
    from heinzel.services.core._attention import CountdownAlert

_EVENTS = get_logger("system.notify")


class DeviceActionPort(Notifications):
    """What the web head asks about background actions; the checks themselves are in `_device_action`."""

    actions: DeviceActions
    """Background actions a device's action key signs (ADR 0181); `for_user` binds the paired devices."""
    notice_actions: NoticeActions
    """Reply and decide from a notice, with the grants its pushes carry (ADR 0176 as amended by 0181)."""
    pusher: Pusher
    push_feature: Callable[[], bool]
    widgets: WidgetPushes
    """Asks a device's widgets to look again (ADR 0249)."""
    push_in_background: bool
    _clock: Callable[[], datetime]

    def _push_settings(self) -> "NotifySettings | None":
        """The settings if pushes may go out now; None otherwise."""
        raise NotImplementedError

    def push_status(self) -> PushStatus:
        """How pushes stand."""
        raise NotImplementedError

    def push_unregister(self, device: str, *, own: bool = False) -> PushStatus:
        """Forget a device here and at the relay; unless it switched itself off, refuse it until allowed again."""
        self.pusher.unregister(device, own=own)
        return self.push_status()

    def countdown_push_ready(self) -> bool:
        """Push on, calendar reminders pushed, not quiet, and an iPhone or iPad registered. Never raises."""
        settings = self._push_settings()
        if settings is None or not settings.pushes(NoticeKind.CALENDAR):
            return False
        try:
            if not any(device.platform == "ios" for device in self.pusher.pushable()):
                return False
            self.pusher.forget_ahead(self._clock())
        except Exception as exc:  # noqa: BLE001 - isolation boundary: unreadable devices get nothing
            log_event(_EVENTS, "notify.push.unavailable", level=logging.WARNING, problem=type(exc).__name__)
            return False
        return True

    def push_countdown(self, alert: "CountdownAlert") -> int:
        """Push one step of the meeting countdown to the iPhones, once; kept out of the notice list."""
        if not self.countdown_push_ready():
            return 0
        self.sync_push()
        return self.pusher.send_countdown(alert, self._clock())

    def refresh_countdown(self) -> int:
        """Wake the iPhones silently, so an answer given anywhere ends the steps they scheduled themselves."""
        if not self.countdown_push_ready():
            return 0
        try:
            return self.pusher.wake_phones(self._clock())
        except Exception as exc:  # noqa: BLE001 - isolation boundary: the answer stands, the phone reads it later
            log_event(_EVENTS, "notify.push.unavailable", level=logging.WARNING, problem=type(exc).__name__)
            return 0

    def start_actions(self, notices: Callable[[], list[Notice]], clock: Callable[[], datetime]) -> None:
        """Make the notice actions and the check in front of every action; nothing is bound to a caller yet."""
        self.pusher.paired = paired_in(self.pusher.directory.parent.parent, clock)
        self.widgets = WidgetPushes(self.pusher, clock, lambda: self.widget_feature())  # noqa: PLW0108
        self.notice_actions = NoticeActions(self.pusher.directory, notices, clock, self._acted)
        actions = {**self.notice_actions.actions(), PUSH_OFF: signed_out(self.pusher)}
        self.actions = DeviceActions(self.pusher, lambda: self.push_feature(), clock, actions)  # noqa: PLW0108

    def bind_actions(self, kernel: Kernel) -> None:
        """Know the caller, and send a reply into its chat, through `kernel`."""
        self.actions.bind(kernel)
        self.notice_actions.replier = kernel_replier(kernel)

    def offer(self, notice: Notice, device: PushDevice) -> GrantOffer | None:
        """The grant `device`'s copy of `notice` carries, if any."""
        return self.notice_actions.offer(notice, device)

    def _acted(self, notice: str, device: str) -> None:
        """A device acted on `notice` from its notification: clear it from the others, like a notice shown elsewhere."""

        def clear() -> None:
            if self.pusher.on():
                self.pusher.clear_acted(notice, device, self.actions.clock())

        if self.push_in_background:
            threading.Thread(target=clear, name="hz-push-clear", daemon=True).start()
        else:
            clear()

    def trust_paired(self, paired: StillPaired) -> None:
        """Learn whether a paired device still stands, from the web head (ADR 0181)."""
        self.actions.paired = self.pusher.paired = paired

    def widget_feature(self) -> bool:
        """Whether widgets are switched on and notices are pushed, in the person's own files."""
        return users_feature_enabled(WIDGET_FEATURE) and users_feature_enabled(PUSH_FEATURE)

    def register_widgets(self, device: str, token: str, environment: str, topic: str) -> None:
        """Keep the token by which the widgets of a paired device are asked to look again."""
        self.widgets.register(device, token, environment, topic)

    def forget_widgets(self, device: str) -> bool:
        """Drop that token; whether there was one."""
        return self.widgets.forget(device)

    def widgets_look(self, cards: Callable[[], tuple[str, str]]) -> int:
        """Ask the devices whose cards changed to look again; how many."""
        return self.widgets.look(lambda: CardsNow(*cards()))

    def sync_push(self) -> None:
        """Bring the relay in line, and say so when a device's pushes ended because it isn't paired any more."""
        for device in self.pusher.sync():
            self.emit(
                NoticeKind.DOCTOR,
                f"{device.name} gets no more push notices",
                "It isn't paired with this computer any more. If you still use it, open Heinzel on it and pair it "
                "again; its push notices then come back.",
                route="/settings",
                command="hz system notify push",
                key=f"push-ended:{device.device}",
            )

    def device_unpaired(self, *, last: bool = False) -> list[str]:
        """End the pushes of the devices just unpaired, here and at the relay; the names of those linked to none.

        With `last`, nothing is paired any more, so a registration that names no paired device ends too.
        """
        try:
            self.pusher.forget_ended(unlinked=last)
            self.pusher.sync()
            return [device.name for device in self.pusher.pushable() if device.parent is None]
        except Exception as exc:  # noqa: BLE001 - the device is unpaired; whoever sends next asks again
            log_event(_EVENTS, "notify.push.unavailable", level=logging.WARNING, problem=type(exc).__name__)
            return []

    def add_device_action(
        self,
        name: str,
        scope: str,
        run: Callable[[str, bytes], tuple[int, dict[str, JsonValue]]],
        enabled: Callable[[], bool],
    ) -> None:
        """Connect the background action `name`: `run` gets the verified device's id and the signed body."""
        self.actions.add(name, scope, run, enabled)

    def action_parent(self, device: str) -> str | None:
        """The paired device behind one that signs actions, by its id for pushes."""
        found = self.pusher.action_device(device)
        return found.parent if found is not None else None

    def wake_apps(self) -> int:
        """Wake the apps of the paired iPhones and iPads without a word, so that they ask hz anew; how many."""
        try:
            return self.pusher.wake_phones(self._clock()) if self.push_feature() and self.pusher.on() else 0
        except Exception as exc:  # noqa: BLE001 - isolation boundary: the app asks by itself the next time it runs
            log_event(_EVENTS, "notify.push.unavailable", level=logging.WARNING, problem=type(exc).__name__)
            return 0

    def has_device_action(self, name: str) -> bool:
        """Whether the background action `name` exists and is on (ADR 0181)."""
        return self.actions.has(name)

    def device_action(self, name: str, headers: Mapping[str, str], body: bytes) -> tuple[int, dict[str, JsonValue]]:
        """Run a background action a device's action key signed (ADR 0181); refused unless every check holds."""
        return self.actions.run(name, headers, body)

    def add_notice_decider(self, key_prefix: str, decider: NoticeDecider) -> None:
        """Let notices whose key starts with `key_prefix` be decided from a notification, through `decider`."""
        self.notice_actions.deciders[key_prefix] = decider
