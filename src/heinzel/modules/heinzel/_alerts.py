"""The port for alerts: the person's word for one thing, and the screen it lets a Heinzel bring up (ADR 0245).

hz itself calls `Alerts.alert`, without an AI turn: when a rule of a widget holds, when a followed topic has something
new. It is no tool of a Heinzel. The callers decide nothing: whether a key may interrupt is the right for it, which only
the person's own word makes, in a chat they watch and in a turn that holds no stranger's words, or their Yes on a card.
hz makes the key from the thing itself (`topic:mood`), never from words of an AI: a right is for this thing alone.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._job_journal",
    "heinzel.modules.heinzel._move_marks",
    "heinzel.modules.heinzel._notice_identity",
    "heinzel.modules.heinzel._notice_sender",
    "heinzel.modules.heinzel._session_bodies",
    "heinzel.modules.heinzel._session_crud",
]

import contextlib
import hashlib
import secrets
from collections.abc import Callable, Collection, Iterable
from datetime import UTC, datetime, timedelta, tzinfo
from typing import TYPE_CHECKING, ClassVar, Final, cast
from urllib.parse import quote

from pydantic import ValidationError

from heinzel import HeinzelError, Kernel, ModuleSettings, Notice, NoticeKind, Notifications, SessionEvent
from heinzel.modules.heinzel._alert_board import LATER, OLD, AlertBoard, Board, Up, joined
from heinzel.modules.heinzel._alert_controls import MAX_COUNT, AlertCounts, AlertScreenOptions, SnoozeMinutes
from heinzel.modules.heinzel._alert_models import (
    MAX_LINE,
    MAX_RIGHTS,
    MAX_TITLE,
    MAX_WHAT,
    Alert,
    AlertRight,
    AlertRights,
    AlertsUp,
    AlertView,
    Answer,
    Raised,
    StandingRight,
)
from heinzel.modules.heinzel._change_models import THE_PERSON, Author
from heinzel.modules.heinzel._job_journal import JobJournal
from heinzel.modules.heinzel._move_marks import MOVED
from heinzel.modules.heinzel._notice_identity import notice_helper
from heinzel.modules.heinzel._notice_sender import emitter
from heinzel.modules.heinzel._session_bodies import immutable_body
from heinzel.modules.heinzel._session_crud import SessionCrud, is_retired
from heinzel.spec._unseen import without_unseen

if TYPE_CHECKING:
    from pydantic import JsonValue

    from heinzel import SessionWriter

ALERT_ALLOWED: Final = "alert.allowed"
"""The person's word for one key, new or changed; the newest one counts."""
ALERT_ENDED: Final = "alert.ended"
AWAKE: Final = timedelta(hours=4)
"""So long after the person said "alert me" it comes up at any hour, but not into their night: they are there now."""
AT_LEAST: Final = timedelta(hours=1)
"""The same when they say it at night, or shortly before."""
NIGHT: Final = (22, 6)
"""The hours their night begins and ends, by the clock of this computer."""
AFTER_ALERT: Final = "after-alert:"
"""How the order of a notice begins that is there instead of a screen; `notify/_policy.py` knows it, too."""


class _Countdown(ModuleSettings):
    """The one switch of the countdown that the window for alerts keeps, too; a project's file can't set it."""

    ignored_in_project: ClassVar[frozenset[str]] = frozenset({"hide_titles"})

    hide_titles: bool = False


def _id(key: str) -> str:
    """A key in the record without its words: they stand in the body, as everything that may be private."""
    return hashlib.sha256(key.encode()).hexdigest()[:32]


right_id = _id
"""The same for the page that ends a right by its key."""


def _plain(text: str, most: int) -> str:
    """One line of plain text without characters nobody sees, cut to `most`."""
    text = " ".join(cast("str", without_unseen(text)).split())
    return text if len(text) <= most else f"{text[: most - 1].rstrip()}…"


def _inside(text: str) -> str:
    """The words of somebody else, without a quotation mark that could look like the end of theirs."""
    return text.translate({0x201C: "\u2018", 0x201D: "\u2019", 0x22: "'"})


def _layout(screen: AlertScreenOptions) -> str:
    """Changing the sound or snooze options does not change the counters."""
    return _id(screen.model_dump_json(include={"counters"}))


def _counts(each: Up, right: StandingRight) -> AlertCounts | None:
    if not right.screen or not right.screen.counters:
        return None
    if each.layout == _layout(right.screen) and each.counts is not None:
        return each.counts
    return AlertCounts(values=[counter.start for counter in right.screen.counters])


def _screen_id(each: Up, right: StandingRight) -> str:
    """An old screen cannot submit a choice to a replacement, a later round or a changed set of controls."""
    version = _id(f"{each.round}:{right.revision}:{each.alert.model_dump_json()}")
    return f"{each.alert_id}.{version}"


def standing_rights(events: Iterable[SessionEvent]) -> dict[str, SessionEvent]:
    """The newest record of each right that stands, the oldest first; none is left once the Heinzel moved."""
    found = dict[str, SessionEvent]()
    for event in events:
        if event.kind == MOVED:
            found.clear()
        of = event.data.get("right_id")
        if not isinstance(of, str):
            continue
        if event.kind == ALERT_ALLOWED:
            found[of] = event
        elif event.kind == ALERT_ENDED:
            found.pop(of, None)
    return found


class Alerts:
    """Keeps the rights of one owner's Heinzels and brings their alerts up."""

    def __init__(
        self,
        kernel: Kernel,
        crud: SessionCrud,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        zone: tzinfo | None = None,
    ) -> None:
        """Keep the workspace and the owner's session store; `zone` is where the person is, else this computer's."""
        self._clock, self._zone = clock, zone
        self._kernel, self._crud, self._marks = kernel, crud, JobJournal(crud).marks

    @property
    def board(self) -> AlertBoard:
        """The file of the person who is served now."""
        return AlertBoard(self._kernel.settings.state_dir, self._crud.repository.principal_id)

    # The person's word ------------------------------------------------------------------------------------------------

    def allowed(self, heinzel: str) -> list[AlertRight]:
        """What this Heinzel may bring up, the oldest first; nothing when it is retired."""
        return [AlertRight.model_validate(right.model_dump()) for right in self.rights(heinzel).rights]

    def rights(self, heinzel: str) -> AlertRights:
        """The same for the list of its jobs, with what takes each one back."""
        events, found = self._crud.repository.control_read(heinzel).events, list[StandingRight]()
        standing = {} if is_retired(events) else standing_rights(events)
        for of, event in standing.items():
            if (right := self._read(heinzel, event)) is not None:
                found.append(StandingRight(**right.model_dump(), right_id=of, since=event.ts, revision=event.seq))
        return AlertRights(session_id=heinzel, rights=found)

    def allow(  # noqa: PLR0913 - the thing, its words, and what makes it the person's own word
        self,
        heinzel: str,
        key: str,
        what: str,
        *,
        watched: bool,
        stranger: bool,
        at_night: bool = False,
        asks_now: bool = False,
        with_sound: bool | None = None,
        author: Author = THE_PERSON,
    ) -> AlertRight:
        """Keep the person's "alert me" for `key`; `what` names it for them. Said again, it is changed.

        `watched`: they typed it in the app, in a chat they see now. `stranger`: this turn holds words of somebody else,
        and the wish is not one the person typed in this very message (`_artifact_word`). Anything but a clear True and
        a clear False counts as no.
        A Yes on a card (`author.asked`) is their word in any turn. `author.turn` is where they said it.
        `asks_now`: the message this turn answers asks for this alert, in words the person typed (`_artifact_word`); not
        the text of a link, nor what hz writes at a press. Only that, or the Yes on a card, begins a time in which the
        quiet hours do not hold it (`awake_until`), or begins it anew: one asked for in the evening would else come up
        on the next working day. Without it a time that runs stays as it is.
        `with_sound`: whether they want a sound with it; None: as it is. The caller knows that this is their own word.

        Raises:
            HeinzelError: If it is not their own word, the Heinzel is retired, or it has too many.
        """
        yes = author.asked is True
        if watched is not True and not yes:
            msg = "Only your person can ask for alerts, in a chat with you; use a notice instead"
            raise HeinzelError(msg)
        if stranger is not False and not yes:
            msg = "This turn holds words of somebody else, so it can't start alerts; ask your person with a card"
            raise HeinzelError(msg)
        now = self._clock()
        right = _right(key, what, at_night=at_night)
        with self._crud.repository.control_writer(heinzel) as writer:
            events = self._crud.repository.control_read(heinzel).events
            if is_retired(events):
                msg = "This Heinzel is retired; restore it first"
                raise HeinzelError(msg)
            if right.key.startswith("timer:") and any(
                event.kind == ALERT_ENDED and event.data.get("right_id") == _id(right.key) for event in events
            ):
                msg = "This timer already ended"
                raise HeinzelError(msg)
            there = standing_rights(events)
            before = self._read(heinzel, there.get(_id(right.key)))
            until = before.awake_until if before is not None else None
            if yes or asks_now is True:
                new = _awake_until(now, self._zone)
                # A caller that tried again a moment later begins nothing anew.
                until = until if until is not None and timedelta(0) <= new - until < timedelta(minutes=1) else new
            loud = before is not None and before.with_sound if with_sound is None else with_sound is True
            right = right.model_copy(
                update={"awake_until": until, "with_sound": loud, "screen": before.screen if before else None}
            )
            if right == before:
                return right
            if _id(right.key) not in there and len(there) >= MAX_RIGHTS:
                msg = f"There are {MAX_RIGHTS} things it alerts for already; end one first"
                raise HeinzelError(msg)
            self._keep(writer, right, author)
        return right

    def _keep(self, writer: "SessionWriter", right: AlertRight, author: Author) -> None:
        body = immutable_body(writer, "alert-right", right.model_dump(mode="json"), control=True)
        data: dict[str, JsonValue] = {**body.model_dump(mode="json"), "right_id": _id(right.key)}
        writer.append(ALERT_ALLOWED, turn=author.turn, data={**data, **self._marks(writer, author)})

    def sound(self, heinzel: str, right_id: str, *, on: bool, author: Author = THE_PERSON) -> None:
        """Let what comes up for one right make a sound, or none again; everything else about it stays.

        Raises:
            HeinzelError: If there is no such right any more.
        """
        with self._crud.repository.control_writer(heinzel) as writer:
            events = self._crud.repository.control_read(heinzel).events
            right = None if is_retired(events) else self._read(heinzel, standing_rights(events).get(right_id))
            if right is None:
                msg = "This alert does not stand any more; look at the list again"
                raise HeinzelError(msg)
            if right.with_sound is not on:
                self._keep(writer, right.model_copy(update={"with_sound": on}), author)

    def screen_entries(self, heinzel: str) -> list[str]:
        """Only host identifiers, kinds and times reach the tool, never words from a right or another writer."""
        return [
            f"{right.right_id}.{_id(f'{heinzel}:{right.revision}')} "
            f"{'Timer' if right.key.startswith('timer:') else 'Alert'} ({right.since:%Y-%m-%d %H:%M %z})"
            for right in self.rights(heinzel).rights
        ]

    def set_screen(self, heinzel: str, entry: str, screen: AlertScreenOptions, author: Author) -> None:
        """Change only the presentation of a standing right in this session.

        Raises:
            HeinzelError: If the right has ended or belongs to a different Heinzel.
        """
        right_id, _, version = entry.partition(".")
        with self._crud.repository.control_writer(heinzel) as writer:
            events = self._crud.repository.control_read(heinzel).events
            event = standing_rights(events).get(right_id)
            right = None if is_retired(events) else self._read(heinzel, event)
            if right is None or event is None or version != _id(f"{heinzel}:{event.seq}"):
                msg = "This alert changed; list its screen again"
                raise HeinzelError(msg)
            if right.screen != screen:
                self._keep(writer, right.model_copy(update={"screen": screen}), author)

    def end(self, heinzel: str, key: str, author: Author = THE_PERSON) -> None:
        """Take the word back; one that is gone already changes nothing. Anybody may: it only makes things quieter."""
        self.end_right(heinzel, _id(key.strip()), author)

    def end_right(self, heinzel: str, right_id: str, author: Author = THE_PERSON) -> None:
        """The same by the right's own id. What is up for it goes, too."""
        with self._crud.repository.control_writer(heinzel) as writer:
            if right_id in standing_rights(self._crud.repository.control_read(heinzel).events):
                data: dict[str, JsonValue] = {"right_id": right_id, **self._marks(writer, author)}
                writer.append(ALERT_ENDED, turn=author.turn, data=data)
        with self.board.changed(self._clock()) as board:
            gone = board.drop(lambda up: (up.alert.session_id, _id(up.alert.key)) == (heinzel, right_id))
        self._withdraw(each.notice_key for each in gone)

    def forget(self, heinzel: str) -> None:
        """Take off all that is up in the name of a Heinzel that is deleted for good; it needs nothing of its record.

        Raises:
            HeinzelError: If the list of alerts can't be read or written now.
        """
        if not self.board.path.parent.is_dir():
            return
        with self.board.changed(self._clock()) as board:
            gone = board.drop(lambda up: up.alert.session_id == heinzel)
            self.board.sweep()
        self._withdraw(each.notice_key for each in gone)

    def _read(self, heinzel: str, event: SessionEvent | None) -> AlertRight | None:
        """The right a record holds; None when its text is damaged or is for another key: then nothing comes up."""
        if event is None:
            return None
        try:
            right = AlertRight.model_validate(self._crud.read_body(heinzel, event))
        except (HeinzelError, OSError, ValidationError):
            return None
        return right if _id(right.key) == event.data.get("right_id") else None

    # The screen -------------------------------------------------------------------------------------------------------

    def set_timer(  # noqa: PLR0913, PLR0917 - a single, typed request and the time it refers to
        self, session: str, turn: str, due: datetime, title: str, line: str, what: str
    ) -> None:
        """Keep exactly one deadline for this request, across retries and restarts.

        Raises:
            OSError: If its record could not be saved.
            HeinzelError: If the timer cannot be set or its owner already took it back.
        """
        key = f"timer:{_id(turn)}"
        profile = self._crud.snapshot(session, limit=1)
        alert = Alert(
            session_id=session,
            name=profile.name,
            appearance=profile.appearance,
            key=key,
            title=title,
            line=_plain(line, MAX_LINE),
            opens="chat",
            at=due,
        )
        # A specific elapsed duration is an instruction about this one moment, including across midnight.
        self.allow(session, key, what, watched=True, stranger=False, at_night=True, author=Author(turn=turn))
        try:
            with self.board.changed(self._clock()) as board:
                if any((item.alert.session_id, item.alert.key) == (session, key) for item in board.alerts):
                    return
                board.add_timer(alert)
        except (OSError, HeinzelError):
            self.end(session, key)
            raise

    def alert(  # noqa: PLR0913 - the contract's own arguments
        self,
        heinzel: str,
        *,
        title: str,
        line: str,
        opens: str,
        key: str,
        at: datetime | None = None,
        writer: str | None = None,
        outside: bool = False,
    ) -> Raised:
        """Bring something up on the person's screen, if they asked this Heinzel to alert them to `key`.

        The same key again changes what is up and never opens a second screen. The words are shown as plain text, and
        those of `writer` in quotes under that name. They never leave hz: a phone's lock screen says only that there is
        something, and which Heinzel has it. `outside`: title and line are hz's own words with
        nothing private in them, so the notice for the phone says them too.

        Raises:
            HeinzelError: If there is no title, or `opens` is no place in hz.
        """
        if key.strip().startswith("timer:"):
            return "no right"  # only the original deadline, never another caller
        right = next((each for each in self.allowed(heinzel) if each.key == key.strip()), None)
        if right is None:
            return "no right"
        now = self._clock()
        at = min(at or now, now)
        if now - at > OLD:
            return "too old"
        profile = self._crud.snapshot(heinzel, limit=1)
        try:
            alert = Alert(
                session_id=heinzel,
                name=profile.name,
                appearance=profile.appearance,
                key=right.key,
                title=_plain(title, MAX_TITLE),
                line=_plain(line if writer is None else _inside(line), MAX_LINE),
                writer=None if writer is None else _plain(_inside(writer), 100) or "Somebody",
                opens=opens,
                at=at,
            )
        except ValidationError as exc:
            msg = "An alert needs a title and a place in hz that it opens, such as `chat`"
            raise HeinzelError(msg) from exc
        return self._bring_up(alert, right, outside=outside and writer is None)

    def _bring_up(self, alert: Alert, right: AlertRight, *, outside: bool) -> Raised:
        notices, now = self._kernel.resolve(Notifications), self._clock()
        if notices.switched_off(NoticeKind.HEINZEL):
            return "off"
        awake = not right.holds_at(now)
        with self.board.changed(now) as board:
            held = board.held(alert, now) if awake else None
            if held is not None:  # its person is there now, so what waits for the morning comes with it
                alert = joined(alert, held.alert)
            entry, how = board.place(alert, now, at_night=awake)
        self._withdraw([held.notice_key] if held is not None else [])
        if entry is None:
            key = f"heinzel-alert:{secrets.token_hex(10)}"
            self._tell(alert, key, order=f"{AFTER_ALERT}{_thing(alert)}", outside=outside)
            return "notice"
        if how == "new":
            return self._settle(entry, now, outside=outside)
        return "up" if entry.settled and entry.comes <= now else "waits"

    def _settle(self, entry: Up, now: datetime, *, outside: bool) -> Raised:
        """Record its notice; the one policy for notices says when it may come up."""
        notice = self._tell(entry.alert, entry.notice_key, order=_order(entry), outside=outside)
        shows = notice is not None and notice.popup
        with self.board.changed(now) as board:
            if notice is None or not shows:
                board.drop(lambda each: each.alert_id == entry.alert_id)
                return "notice"
            board.settle(entry.alert_id, notice.due, notice.id)
        return "up" if notice.due <= now else "waits"

    def _tell(self, alert: Alert, key: str, *, order: str | None, outside: bool = False) -> Notice | None:
        """The notice beside the screen, for the phone and for when no page is open: hz's own words only."""
        notices = self._kernel.resolve(Notifications)
        place = "both" if alert.key.startswith("timer:") else None
        emitter(notices, order=order, with_sound=self._rings(alert), where=place)(
            NoticeKind.HEINZEL,
            alert.title if outside else alert.name,
            alert.line if outside else f"{alert.name} has something for you.",
            route=route_of(alert),
            command="hz heinzel alerts",
            key=key,
            helper=notice_helper(self._crud, alert.session_id, "an alert you asked for"),
        )
        return next((each for each in notices.recent(50) if each.key == key), None)

    def _rings(self, alert: Alert) -> bool:
        """Whether its person wants a sound with it, as the right stands now: taken back, the next one makes none."""
        with contextlib.suppress(HeinzelError, OSError):
            return any(each.key == alert.key and each.with_sound for each in self.allowed(alert.session_id))
        return False

    def up(self) -> AlertsUp:
        """What stands on the screen now; nothing for a right that is gone."""
        now, board = self._clock(), self.board.read()
        rights = {each.alert.session_id: list[StandingRight]() for each in board.up(now)}
        for heinzel in rights:
            with contextlib.suppress(HeinzelError, OSError):  # one that is gone must not hide the others
                rights[heinzel] = self.rights(heinzel).rights
        found = list[AlertView]()
        for each in board.up(now):
            right = next((right for right in rights[each.alert.session_id] if right.key == each.alert.key), None)
            if right is not None:
                more = {"route": route_of(each.alert), "notice": each.notice}
                named = {
                    "alert_id": _screen_id(each, right),
                    "right_id": right.right_id,
                    "what": right.what,
                    "screen": right.screen,
                    "counts": _counts(each, right),
                }
                found.append(AlertView.model_validate(each.alert.model_dump() | named | more))
        return AlertsUp(up=found, next=board.next_look(now), hide_titles=self._hides_titles())

    def _hides_titles(self) -> bool:
        """Served with the alerts, so the window knows it before it shows a word, with the countdown off, too."""
        try:
            return self._kernel.config.reread().settings(_Countdown, "org.countdown").hide_titles
        except (HeinzelError, OSError, ValueError):
            return True  # not known: say only who has something

    def press(self, identity: str, counter: int, button: int, version: int) -> AlertsUp:
        """Press a visible counter button once. Keep the alert and its notice up.

        Raises:
            HeinzelError: If the displayed alert, controls or values are stale or the button is unavailable.
        """
        now = self._clock()
        with self.board.changed(now) as board:
            each = next((item for item in board.up(now) if item.alert_id == identity.partition(".")[0]), None)
            if each is None:
                msg = "This alert changed; look again"
                raise HeinzelError(msg)
            right = self._check_press(each, identity, None)
            counts = _counts(each, right)
            if (
                counts is None
                or counts.version != version
                or not right.screen
                or not 0 <= counter < len(right.screen.counters)
                or not 0 <= button < len(right.screen.counters[counter].buttons)
            ):
                msg = "This counter changed; look again"
                raise HeinzelError(msg)
            selected = right.screen.counters[counter].buttons[button]
            value = (counts.values[counter] if selected.mode == "add" else 0) + selected.by
            if abs(value) > MAX_COUNT:
                msg = "That number would be too large"
                raise HeinzelError(msg)
            values = counts.values.copy()
            values[counter] = value
            each.counts = AlertCounts(values=values, version=version + 1)
            each.layout = _layout(right.screen)
        return self.up()

    def _check_press(self, each: Up, identity: str, minutes: SnoozeMinutes | None) -> StandingRight:
        right = next((r for r in self.rights(each.alert.session_id).rights if r.key == each.alert.key), None)
        if right is None or identity != _screen_id(each, right):
            msg = "This alert changed; look again"
            raise HeinzelError(msg)
        if minutes is not None and not (right.screen and right.screen.choose_snooze):
            msg = "This alert has no snooze selector"
            raise HeinzelError(msg)
        return right

    def _pressed(
        self, visible: list[Up], actions: dict[str, Answer], minutes: SnoozeMinutes | None
    ) -> list[tuple[Up, Answer]]:
        """Resolve the entire displayed selection under the board lock before changing any item.

        Raises:
            HeinzelError: If any requested alert has gone or changed.
        """
        by_id = {each.alert_id: each for each in visible}
        selection = list[tuple[Up, Answer]]()
        for identity, action in actions.items():
            each = by_id.get(identity.partition(".")[0])
            if each is None:
                msg = "This alert changed; look again"
                raise HeinzelError(msg)
            self._check_press(each, identity, minutes)
            selection.append((each, action))
        return selection

    def answer(
        self,
        ids: Collection[str],
        answer: Answer,
        minutes: SnoozeMinutes | None = None,
        *,
        also_later: Collection[str] = (),
    ) -> AlertsUp:
        """Take alerts off the screen or put them off for the selected duration (ten minutes by default).

        Raises:
            HeinzelError: If a displayed alert is stale or the requested action was not offered.
        """
        if minutes is not None and (len(ids) != 1 or answer != "later" or minutes not in (5, 10, 15, 30)):
            msg = "Choose a snooze duration on one alert"
            raise HeinzelError(msg)
        actions: dict[str, Answer] = dict.fromkeys(ids, answer)
        actions.update((identity, "later") for identity in also_later)
        if (
            (not ids and answer == "open")
            or len(actions) != len(ids) + len(also_later)
            or (also_later and (len(ids) != 1 or answer != "open"))
        ):
            msg = "Open one alert and put only its displayed siblings off"
            raise HeinzelError(msg)
        now, keys = self._clock(), list[str]()
        ended = list[Alert]()
        with self.board.changed(now) as board:
            for each, action in self._pressed(board.up(now), actions, minutes):
                keys.append(each.notice_key)
                if action == "later":
                    each.comes, each.round, each.notice = (
                        now + (timedelta(minutes=minutes) if minutes else LATER),
                        each.round + 1,
                        None,
                    )
                    if each.timer:
                        each.settled = False  # even a snooze must still be allowed at the new deadline
                else:
                    each.answered = now
                    if each.timer:
                        ended.append(each.alert)
        self._withdraw(keys)
        for alert in ended:
            self.end(alert.session_id, alert.key)
        return self.up()

    def come_back(self) -> int:
        """Record the notice of what was put off and is due again, for a phone or a Mac without an open page.

        What is over, or has no right any more, leaves the file here, too: nobody has to open a page for that.
        """
        now = self._clock()
        if not self.board.path.exists():
            return 0
        waiting = self.board.read().waiting()
        ended = {each.alert_id for each in waiting if self._has_ended(each.alert)}
        with self.board.changed(now) as board:
            gone = board.drop(lambda each: each.alert_id in ended)
            expired = board.drop(lambda item: item.timer and now - item.comes > OLD)
            finished = [item.alert for item in expired]
            fired = self._start_due(board, now, finished)
            due = [each for each in board.up(now) if each.notice is None]
        self._withdraw(each.notice_key for each in gone)
        for alert in finished:
            self.end(alert.session_id, alert.key)
        for each in due:
            notice = self._tell(each.alert, each.notice_key, order=_order(each))
            with self.board.changed(now) as board:
                for back in board.up(now):
                    if (back.alert_id, back.round) == (each.alert_id, each.round):
                        back.notice, back.shown_from = notice.id if notice is not None else "", now
        return fired + len(due)

    def _start_due(self, board: Board, now: datetime, finished: list[Alert]) -> int:
        """Activate timers once under the board lock, keeping the original identifier across a crash."""
        fired = 0
        for item in board.waiting():
            if not item.timer or item.settled or item.comes > now:
                continue
            # Settle once under the board lock. The stable notice key also covers a crash before the save.
            if not any(r.key == item.alert.key for r in self.allowed(item.alert.session_id)):
                board.alerts.remove(item)
                continue
            notices = self._kernel.resolve(Notifications)
            if not notices.enabled(NoticeKind.HEINZEL):
                if not notices.switched_off(NoticeKind.HEINZEL):
                    continue  # unreadable settings authorize nothing; retry on the next tick
                board.alerts.remove(item)
                finished.append(item.alert)
                continue
            notice = self._tell(item.alert, item.notice_key, order=_order(item))
            if notice is None:
                continue  # interrupted write or unavailable read; the stable key deduplicates retries
            if not notice.popup:
                board.alerts.remove(item)
                finished.append(item.alert)
                continue
            board.settle(item.alert_id, notice.due, notice.id)
            fired += 1
        return fired

    def _has_ended(self, alert: Alert) -> bool:
        """Whether the right it came up with is gone; not when that can't be read now."""
        try:
            return all(right.key != alert.key for right in self.rights(alert.session_id).rights)
        except (HeinzelError, OSError):
            return False

    def _withdraw(self, keys: Iterable[str]) -> None:
        notices = self._kernel.resolve(Notifications)
        for key in keys:
            notices.withdraw(key)


def _order(entry: Up) -> str:
    """What its person ordered the notice for: it takes the place of the one before, and only quiet mode holds it.

    One that begins with `alert:` waits for the end of the quiet hours, too, unless the person wants it at night or put
    it off themselves.
    """
    return f"{'alert-at-night:' if entry.at_night or entry.round else 'alert:'}{_thing(entry.alert)}"


def _thing(alert: Alert) -> str:
    return f"{alert.session_id}:{_id(alert.key)}"


def route_of(alert: Alert) -> str:
    """The place in the app that Open leads to; hz makes the path from the id."""
    kind, _, of = alert.opens.partition(":")
    if kind == "topic":
        return f"/heinzel/topic/{quote(of, safe='')}"
    if kind == "entry":
        return f"/heinzel/{alert.session_id}"
    return f"/heinzel?chat={alert.session_id}"


def _awake_until(now: datetime, zone: tzinfo | None) -> datetime:
    """Until when it may come up at any hour, asked for now: some hours, but only a short while into the night."""
    here, (begins, ends) = now.astimezone(zone), NIGHT
    if not ends <= here.hour < begins:
        return now + AT_LEAST
    return max(min(now + AWAKE, here.replace(hour=begins, minute=0, second=0, microsecond=0)), now + AT_LEAST)


def _right(key: str, what: str, *, at_night: bool) -> AlertRight:
    try:
        return AlertRight(key=key, what=_plain(what, MAX_WHAT), at_night=at_night)
    except ValidationError as exc:
        msg = "Say in a few words what the alerts are for"
        raise HeinzelError(msg) from exc


__all__ = ["Alerts", "route_of", "standing_rights"]
