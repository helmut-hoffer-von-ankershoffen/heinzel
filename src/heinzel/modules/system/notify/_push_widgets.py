"""Asking a device to look at its Heinzel widgets again, once a card on it changed (ADR 0249, over ADR 0176's relay).

The push says "look again" and nothing else: no card, no count, no name, no ciphertext. So the relay and Apple learn
when something on a device changed, and no more. What it is, the widget reads from hz itself.

A device has one such token, registered over its paired connection and kept in a file of its own beside the notices'.
It counts only while that device still gets pushes at all: unpaired, signed out, removed, dropped by the relay, or with
"push" switched off, it ends with them. It also ends once the app was not opened for `UNOPENED`, like the widget's own
reading.

At most one push a minute goes to a device, and what changes meanwhile goes with the next. Where only private cards
changed, it waits for the next quarter of an hour by the clock, so its time doesn't tell when an appointment or a mail
came. A push the relay refused is tried again later; the widget looks by itself anyway.
"""

import json
import logging
import re
import secrets
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Literal, NamedTuple

from pydantic import AwareDatetime, Field, ValidationError

from heinzel import HeinzelError
from heinzel.kernel._logging import get_logger, log_event
from heinzel.kernel.session._self_chat import SelfChatLedger
from heinzel.modules.system.notify._push import Pusher
from heinzel.modules.system.notify._push_relay import RelayAnswer, WidgetRelay
from heinzel.services.core._paired_devices import last_used_in
from heinzel.spec._model import BaseModel

_EVENTS = get_logger("system.notify")

FEATURE = "native_widgets"
UNOPENED = timedelta(days=14)
"""The app must have been open on the device within this time."""
BETWEEN = timedelta(minutes=1)
"""At most one push to a device in this time."""
QUARTER = timedelta(minutes=15)
"""Changes of private cards alone go out on these quarters of the hour."""
AFTER_LIMIT = timedelta(minutes=15)
AFTER_FAILURE = timedelta(minutes=5)
TOPIC = re.compile(r"^[A-Za-z0-9.-]{3,130}\.push-type\.widgets$")


class WidgetToken(BaseModel):
    """What Apple gave a device's widgets to be reached by; it never leaves this machine but to the relay."""

    parent: str = Field(min_length=1, max_length=64)
    """The paired device whose widgets these are."""
    token: str = Field(pattern=r"^[0-9a-f]{64,200}$")
    environment: Literal["production", "sandbox"]
    topic: str = Field(pattern=TOPIC.pattern)
    route: str = Field(pattern=r"^[A-Za-z0-9_-]{16,64}$")
    registered: AwareDatetime


class CardsNow(NamedTuple):
    """How the cards on the devices stand: a digest of those anybody may know of, and one of the private ones."""

    open: str
    private: str


class _Told(BaseModel):
    """What a device's widgets were last told, and when they may be told again."""

    open: str
    private: str
    after: AwareDatetime
    private_since: AwareDatetime | None = None
    """When it was first seen that only private cards differ."""


def _quarter(at: datetime) -> int:
    return int(at.timestamp() // QUARTER.total_seconds())


class WidgetPushes:
    """The widgets' tokens of the paired devices, and what each was told."""

    def __init__(self, pusher: Pusher, clock: Callable[[], datetime], feature: Callable[[], bool]) -> None:
        """Share the notices' relay, key and switch; nothing is written until a device registers."""
        self._pusher, self._clock, self._feature = pusher, clock, feature
        self.ledger = SelfChatLedger(pusher.directory, "widgets", ("tokens", "routes", "told"))
        self.last_used: Callable[[str], datetime | None] = last_used_in(pusher.directory.parent.parent)

    def on(self) -> bool:
        """Whether the feature and the person's own switch for pushes are both on."""
        return self._feature() and self._pusher.on()

    def register(self, parent: str, token: str, environment: str, topic: str) -> None:
        """Keep the token of a paired device's widgets in place of the one before; the route stays the same.

        Raises:
            HeinzelError: If the switch is off, the token is malformed, or this device gets no pushes.
        """
        if not self.on():
            msg = "Pushes to widgets are off"
            raise HeinzelError(msg)
        held = self._tokens().get(parent)
        try:
            kept = WidgetToken.model_validate(
                {
                    "parent": parent,
                    "token": token,
                    "environment": environment,
                    "topic": topic,
                    "route": held.route if held else secrets.token_urlsafe(18),
                    "registered": self._clock(),
                }
            )
        except ValidationError as error:
            msg = f"The registration is invalid: {error.errors()[0]['loc'][0]}"
            raise HeinzelError(msg) from None
        if not self._stands(kept):
            msg = "This device gets no pushes, so its widgets get none"
            raise HeinzelError(msg)
        with self.ledger.locked(change=True) as state:
            state["tokens"][parent] = kept.model_dump_json()

    def forget(self, parent: str) -> bool:
        """Drop a device's token here, and its route at the relay with the next look; whether it had one."""
        if not self.ledger.path.exists():
            return False
        with self.ledger.locked(change=True) as state:
            state["told"].pop(parent, None)
            return state["tokens"].pop(parent, None) is not None

    def waiting(self) -> bool:
        """Whether a look is worth it: a device to tell, or a route to take back at the relay."""
        if not self.ledger.path.exists():
            return False
        with self.ledger.locked() as state:
            return bool(state["tokens"] or state["routes"])

    def look(self, cards: Callable[[], CardsNow]) -> int:
        """Bring the relay in line, then tell every device whose cards changed; how many were told. Never raises.

        `cards` is asked only while a device is there to tell.
        """
        try:
            if not self.waiting():
                return 0
            standing = self._kept_up()
            if not standing:
                return 0
            now = cards()
            return sum(self._tell(each, now) for each in standing)
        except Exception as exc:  # noqa: BLE001 - isolation boundary: the widgets look by themselves anyway
            log_event(_EVENTS, "notify.widgets.failed", level=logging.WARNING, problem=type(exc).__name__)
            return 0

    # The pieces of a look --------------------------------------------------------------------------------------------

    def _relay(self) -> WidgetRelay:
        relay = self._pusher.relay()
        if not isinstance(relay, WidgetRelay):
            msg = "This relay has no pushes for widgets"
            raise HeinzelError(msg)
        return relay

    def _tokens(self) -> dict[str, WidgetToken]:
        if not self.ledger.path.exists():
            return {}
        with self.ledger.locked() as state:
            texts = list(state["tokens"].values())
        found = dict[str, WidgetToken]()
        for text in texts:
            try:
                kept = WidgetToken.model_validate_json(text)
            except ValidationError:
                continue
            found[kept.parent] = kept
        return found

    def _stands(self, kept: WidgetToken) -> bool:
        """Whether this device may be told anything still.

        Raises:
            HeinzelError: If nobody can tell now; then nothing is sent and nothing is forgotten.
        """
        used = self.last_used(kept.parent)
        return (
            used is not None
            and self._clock() - used < UNOPENED
            and self._pusher.paired(kept.parent, kept.registered)
            and any(device.parent == kept.parent for device in self._pusher.devices())
        )

    def _kept_up(self) -> list[WidgetToken]:
        """Forget who ended, and make the relay hold a route for the others and for nobody else."""
        on, tokens = self.on(), self._tokens()
        standing = {parent: kept for parent, kept in tokens.items() if self._stands(kept)}
        with self.ledger.locked() as state:
            for parent in tokens.keys() - standing.keys():
                if state["tokens"].get(parent) == tokens[parent].model_dump_json():  # not registered again since
                    state["tokens"].pop(parent)
                    state["told"].pop(parent, None)
            routes = dict(state["routes"])
        wanted = {kept.route: kept for kept in standing.values()} if on else {}
        for route in routes.keys() - wanted.keys():
            if self._relay().delete_route(route) is RelayAnswer.SENT:
                with self.ledger.locked() as state:
                    state["routes"].pop(route, None)
        return [kept for kept in wanted.values() if self._routed(kept, routes.get(kept.route))]

    def _routed(self, kept: WidgetToken, held: str | None) -> bool:
        """Whether the relay knows this token; a new one is told to it once."""
        mark = json.dumps([kept.token, kept.environment, kept.topic])
        if held == mark:
            return True
        answer = self._relay().put_route(kept.route, kept.token, kept.environment, kept.topic)
        if answer is not RelayAnswer.SENT:
            return False
        with self.ledger.locked() as state:
            state["routes"][kept.route] = mark
        return True

    def _tell(self, kept: WidgetToken, cards: CardsNow) -> bool:
        """Ask one device to look again if it has to; whether it was asked."""
        if not self._claimed(kept.parent, cards):
            return False
        answer = self._relay().look_again(kept.route)
        if answer is RelayAnswer.SENT:
            return True
        with self.ledger.locked() as state:
            if answer is RelayAnswer.GONE:  # the relay took the route itself
                for part, key in (("tokens", kept.parent), ("told", kept.parent), ("routes", kept.route)):
                    state[part].pop(key, None)
            else:  # told nothing: the same change goes again, later
                wait = AFTER_LIMIT if answer is RelayAnswer.LIMITED else AFTER_FAILURE
                again = _Told(open="", private="", after=self._clock() + wait)
                state["told"][kept.parent] = again.model_dump_json()
        return False

    def _claimed(self, parent: str, cards: CardsNow) -> bool:
        """Whether it is this device's turn now; written down before the relay is asked, so nobody else asks too."""
        now = self._clock()
        with self.ledger.locked(change=True) as state:
            told = self._told(state["told"].get(parent))
            if told is None:  # just registered: its app has read the cards a moment ago
                state["told"][parent] = _Told(**cards._asdict(), after=now).model_dump_json()
                return False
            # A clock that was ahead must not silence a device for long.
            waits = now < told.after <= now + AFTER_LIMIT
            only_private = told.open == cards.open
            if only_private and told.private == cards.private:
                if told.private_since is not None:
                    state["told"][parent] = told.model_copy(update={"private_since": None}).model_dump_json()
                return False
            if only_private and told.private_since is None:
                state["told"][parent] = told.model_copy(update={"private_since": now}).model_dump_json()
                return False
            if waits or (told.private_since and only_private and _quarter(told.private_since) == _quarter(now)):
                return False
            state["told"][parent] = _Told(**cards._asdict(), after=now + BETWEEN).model_dump_json()
            return True

    @staticmethod
    def _told(text: str | None) -> _Told | None:
        try:
            return _Told.model_validate_json(text) if text is not None else None
        except ValidationError:
            return None


__all__ = ["FEATURE", "CardsNow", "WidgetPushes", "WidgetToken"]
