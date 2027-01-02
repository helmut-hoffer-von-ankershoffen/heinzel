"""What is on the person's screen now, or comes back to it: one small file for each person (ADR 0245).

One screen holds everything that is up. A new alert joins it. One with the same key takes the place of the one before,
but what people wrote stays: the pieces of a topic stand together under its key. When nothing is up, one more opens the
screen: at most six times an hour, and at most once in ten minutes for a key. An alert is `settled` when its notice was
recorded and it is known whether the quiet hours hold it.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import fcntl
import hashlib
import os
import secrets
from collections.abc import Callable, Generator
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Final, Literal

from pydantic import AwareDatetime, ConfigDict, Field

from heinzel import HeinzelError
from heinzel.modules.heinzel._alert_controls import AlertCounts
from heinzel.modules.heinzel._alert_models import MAX_PIECES, Alert, Piece
from heinzel.services.core._durable_state import load, lock_exclusive
from heinzel.services.core._heinzel_news import tell
from heinzel.spec._model import BaseModel

WHAT: Final = "The list of alerts"
FOLDER: Final = "alerts"
OLD: Final = timedelta(hours=24)
"""What nobody answered for so long goes; it stands where it belongs anyway."""
SAME: Final = timedelta(minutes=10)
"""So long after a screen for a key there is no other one for it."""
LATER: Final = timedelta(minutes=10)
AN_HOUR: Final = timedelta(hours=1)
MOST_AN_HOUR: Final = 6
MOST_UP: Final = 20
"""How many stand on the screen at most; more become a notice."""
_UNSETTLED: Final = timedelta(seconds=2)
_LEFT: Final = timedelta(minutes=1)
"""An alert that is not settled after so long was left by an hz that ended in between."""


class Up(BaseModel):
    """One alert in the file."""

    model_config = ConfigDict(extra="ignore")

    alert_id: str
    alert: Alert
    comes: AwareDatetime
    """When it comes up: at once, at the end of the quiet hours, or ten minutes after Later."""
    at_night: bool = False
    settled: bool = False
    round: int = 0
    """How often it was put off."""
    notice: str | None = None
    """The notice of this round; none after Later, until it is due again."""
    shown_from: AwareDatetime | None = None
    """When it last came up, for the ten minutes of its key."""
    answered: AwareDatetime | None = None
    counts: AlertCounts | None = None
    layout: str = ""
    """Which counter definitions the numbers belong to. A new layout starts afresh."""

    @property
    def timer(self) -> bool:
        """A personal timer starts as a future alert. Only the daemon settles it at its deadline."""
        return self.alert.key.startswith("timer:")

    @property
    def notice_key(self) -> str:
        """What the notice of this round is recorded under."""
        return f"heinzel-alert:{self.alert_id}:{self.round}"


class Board(BaseModel):
    """The file."""

    model_config = ConfigDict(extra="ignore")

    alerts: list[Up] = Field(default_factory=list[Up])
    opened: list[AwareDatetime] = Field(default_factory=list[AwareDatetime])
    """When a screen opened, in the last hour."""

    def waiting(self) -> list[Up]:
        """What nobody has answered, the newest first."""
        return sorted((each for each in self.alerts if each.answered is None), key=lambda each: each.alert.at)[::-1]

    def up(self, now: datetime) -> list[Up]:
        """What stands on the screen now, the newest first; what is over does not, also when nobody tidied since."""
        return [each for each in self.waiting() if each.settled and each.comes <= now <= each.comes + OLD]

    def next_look(self, now: datetime) -> datetime | None:
        """When to look again without being told: something comes back, or is just being recorded."""
        looks = (
            each.comes if each.settled or (each.timer and each.comes > now) else now + _UNSETTLED
            for each in self.waiting()
        )
        return min((at for at in looks if at > now), default=None)

    def tidy(self, now: datetime) -> None:
        """Forget what is over; an answered one stays as long as its key counts."""
        self.opened = [at for at in self.opened if now - AN_HOUR < at]
        self.alerts = [
            each
            for each in self.alerts
            if (each.answered is None and (each.timer or now - each.comes <= (OLD if each.settled else _LEFT)))
            or (each.answered is not None and now - (each.shown_from or each.answered) < SAME)
        ]

    def place(self, alert: Alert, now: datetime, *, at_night: bool) -> "tuple[Up | None, Literal['new', 'same', 'no']]":
        """Take an alert in: as a new one, in the place of the one with its key, or not, when there were too many."""
        same = [
            each for each in self.alerts if (each.alert.session_id, each.alert.key) == (alert.session_id, alert.key)
        ]
        standing = next((each for each in same if each.answered is None), None)
        if standing is not None:
            standing.alert = joined(alert, standing.alert)
            return standing, "same"
        up = self.up(now)
        if same or len(self.waiting()) >= MOST_UP or (not up and sum(at <= now for at in self.opened) >= MOST_AN_HOUR):
            return None, "no"
        new = Up(alert_id=f"alert-{secrets.token_hex(10)}", alert=alert, comes=now, at_night=at_night)
        self.alerts.append(new)
        return new, "new"

    def add_timer(self, alert: Alert) -> None:
        """Reserve a place but no popup before the deadline.

        Raises:
            HeinzelError: If no room is left.
        """
        if len(self.waiting()) >= MOST_UP:
            msg = "There are too many alerts waiting"
            raise HeinzelError(msg)
        self.alerts.append(Up(alert_id=f"alert-{secrets.token_hex(10)}", alert=alert, comes=alert.at, at_night=True))

    def held(self, alert: Alert, now: datetime) -> Up | None:
        """Take off what waits for the end of the quiet hours under the same key, for it can come up now."""
        waits = [
            each
            for each in self.waiting()
            if (each.alert.session_id, each.alert.key) == (alert.session_id, alert.key)
            and each.settled
            and not each.at_night
            and not each.round
            and each.comes > now
        ]
        self.drop(lambda each: each in waits)
        return waits[0] if waits else None

    def settle(self, alert_id: str, comes: datetime, notice: str | None) -> None:
        """Its notice was recorded, so it is known when it comes up. One screen opens for all of one moment."""
        for each in self.alerts:
            if each.alert_id != alert_id or each.settled:
                continue
            if not self.up(comes):
                self.opened.append(comes)
            each.settled, each.comes, each.notice, each.shown_from = True, comes, notice, comes

    def drop(self, wanted: Callable[[Up], bool]) -> list[Up]:
        """Take some off, as if they had never come; those that were there."""
        gone = [each for each in self.alerts if wanted(each)]
        self.alerts = [each for each in self.alerts if not wanted(each)]
        return gone


def joined(alert: Alert, standing: Alert) -> Alert:
    """The alert with what stands there: with a writer the pieces before stay, the newest first; else it is replaced."""
    if alert.writer is None or standing.writer is None:
        return alert
    pieces = [Piece(writer=each.writer, line=each.line, at=each.at) for each in (alert, standing) if each.writer]
    if pieces[0] in [*pieces[1:], *standing.before]:  # said twice: a caller that tried again
        return standing
    pieces += standing.before
    newest, *before = sorted(pieces, key=lambda piece: piece.at, reverse=True)
    more = standing.more + max(0, len(pieces) - MAX_PIECES)
    return alert.model_copy(update={**dict(newest), "before": before[: MAX_PIECES - 1], "more": more})


class AlertBoard:
    """The file of one person, changed under a lock and replaced whole."""

    def __init__(self, state_dir: Path, principal: str) -> None:
        """Keep it below `state_dir`."""
        self.path = state_dir / FOLDER / f"{hashlib.sha256(principal.encode()).hexdigest()[:16]}.json"

    def read(self) -> Board:
        """The alerts as they were last written.

        Raises:
            StateUnreadableError: If the file is there but can't be read.
        """
        return load(self.path, WHAT, Board.model_validate_json, Board)

    @contextmanager
    def changed(self, now: datetime) -> Generator[Board]:
        """Hold the alerts to change them; they are written when the block ends, without what is over.

        Yields:
            The board.
        """
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        descriptor = os.open(self.path.with_suffix(".lock"), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        with os.fdopen(descriptor, "a") as handle:
            lock_exclusive(handle, WHAT)
            try:
                board = self.read()
                before = board.model_dump_json()
                board.tidy(now)
                yield board
                if board == Board():
                    self.path.unlink(missing_ok=True)  # so the minute that looks for alerts has nothing to do
                else:
                    self._write(board)
            finally:
                fcntl.flock(handle, fcntl.LOCK_UN)
        if board.model_dump_json() != before:
            tell(self.path.parent.parent, "", "alerts")  # every screen puts it up, or away

    def sweep(self) -> None:
        """Remove what hz was writing when it ended. Whoever calls holds the alerts to change them."""
        for each in self.path.parent.glob(f".{self.path.name}-*.tmp"):
            each.unlink(missing_ok=True)

    def _write(self, board: Board) -> None:
        temporary = self.path.with_name(f".{self.path.name}-{secrets.token_hex(4)}.tmp")
        try:
            descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(descriptor, "w", encoding="utf-8") as file:
                file.write(board.model_dump_json())
            temporary.replace(self.path)
        finally:
            temporary.unlink(missing_ok=True)
