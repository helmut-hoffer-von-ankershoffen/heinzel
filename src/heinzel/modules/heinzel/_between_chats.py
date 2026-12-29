"""A person talks here with a Heinzel that lives on another computer of theirs (ADR 0243).

Nothing of that is there before the person presses once, in the workspace the Heinzel lives in: "Open my chats from
larch". From then on what they do in such a chat goes over as one signed request each, and what the Heinzel's own
workspace answers comes back part by part, each part signed. The Heinzel works there, with what it may use there; here
is a page that shows it, and nothing of it is kept.

What may be asked is a short list (`_between_reach.py`). What the person wrote while the other computer was away waits
here. It goes under the id it had from the first press on, and that workspace knows every id it had, so it counts once.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._between_call",
    "heinzel.modules.heinzel._between_lets",
]

import json
import logging
import time
from collections.abc import Callable, Iterator, Mapping
from contextlib import AbstractContextManager
from dataclasses import dataclass
from datetime import UTC, datetime
from http import HTTPStatus
from typing import Any, Final, cast, override

from pydantic import ValidationError

from heinzel import HeinzelError
from heinzel.kernel._logging import get_logger, log_event
from heinzel.modules.heinzel._between_call import NotThereError, Opened, Opener
from heinzel.modules.heinzel._between_doors import Doors
from heinzel.modules.heinzel._between_keys import (
    NONCE,
    SEAL_HEAD,
    Keys,
    Signer,
    answer_fits,
    seal,
    seal_fits,
    sign_request,
)
from heinzel.modules.heinzel._between_lets import lets_chats
from heinzel.modules.heinzel._between_models import MOST_BODY, Begins, Does, KeptMessage, KeptMessages
from heinzel.modules.heinzel._between_reach import ANSWER, CHAT, STREAM, Here, refusal
from heinzel.modules.heinzel._between_store import Connection, Kept, Store, opens_chats
from heinzel.spec._between import DoorAnswer
from heinzel.spec._between_chats import Came, Errand, WorkspaceChats

_EVENTS = get_logger("heinzel.between")
DOOR: Final = "chat"
MOST_PART: Final = 256 * 1024
"""The most bytes of one part of an answer."""
MOST_WHOLE: Final = 64 * 1024 * 1024
"""The most bytes of a long turn as it is written."""
MOST_AT_ONCE: Final = 24 * 1024 * 1024
"""The most bytes of an answer that is shown whole: a page of a large picture."""
LOOKS: Final = 0.5
"""Seconds between two looks whether chats are still open while an answer comes."""
BEGINS_WITHIN: Final = 600.0
"""Seconds until an answer has to begin; till then the other side may say that it is still at it."""
SHORT: Final = 60.0
"""The same for a look and for a message that is handed over, which nobody there has to think about; and until an answer
that is shown whole has come over."""
WAITS_AT_MOST: Final = 14 * 86_400.0
MOST_KEPT: Final = 200
"""Messages that can wait here for one workspace."""
CLOSED: Final = "Chats are not open from there"
NOT_HERE: Final = "This Heinzel does not live here any more"
TOO_LATE: Final = "It waited for 14 days"
NOT_THERE: Final = HTTPStatus.FAILED_DEPENDENCY
"""What the page gets while the other workspace is not there; a 503 would say that this one is gone."""
_JSON: Final = "application/json"
_LATER: Final = frozenset({"chats-closed", "not-now"})
_MOST_NO: Final = 8 * 1024
"""The most bytes of a refusal."""
_STREAM: Final = "text/event-stream"
_DONE: Final = frozenset({HTTPStatus.OK, HTTPStatus.CREATED, HTTPStatus.ACCEPTED})
_ABOUT_THIS_WINDOW: Final = frozenset({HTTPStatus.UNAUTHORIZED, HTTPStatus.FORBIDDEN})


def _may_say(status: int) -> bool:
    """Whether the page may hear this from there: it is done, or why it is not.

    Never that somebody has to sign in, which is about this window and this hz alone, nor to look at another place.
    """
    return status in _DONE or (status >= HTTPStatus.BAD_REQUEST and status not in _ABOUT_THIS_WINDOW)


@dataclass(frozen=True, slots=True)
class _Sender:
    """What one request needs: whom it goes to, and the key of this side."""

    to: Connection
    key: Signer


class _NoError(Exception):
    """What another workspace asks is not done, and it may know why."""

    def __init__(self, status: HTTPStatus, why: str) -> None:
        self.status = status
        super().__init__(why)


def _told(status: HTTPStatus, code: str, why: str, **more: str) -> Came:
    """An answer of this workspace, for the page; `code` is what the page goes by. A 400 says that nothing was done."""
    said = json.dumps({"error": why, "code": code, **more}, ensure_ascii=False).encode()
    return Came(status, _JSON, iter([said]))


class Chats(WorkspaceChats):
    """The chats between this workspace and the others, both ways."""

    def __init__(  # noqa: PLR0913 - what a chat over there touches here
        self,
        store: Store,
        keys: Keys,
        doors: Doors,
        opener: Opener,
        *,
        here: Here,
        lives_here: Callable[[str], bool],
        lives_there: Callable[[str, str], bool],
        as_owner: Callable[[str], AbstractContextManager[None]],
        nudge: Callable[[], None],
        clock: Callable[[], float] = time.time,
    ) -> None:
        """`here`: what only this workspace knows of its cards; `nudge`: has the other workspaces visited now.

        `lives_there`: whether a connection is where a Heinzel lives, and not this workspace or another one.
        """
        self._store, self._keys, self._doors, self._opener = store, keys, doors, opener
        self._lives_there = lives_there
        self._here, self._lives_here, self._as_owner, self._nudge = here, lives_here, as_owner, nudge
        self._clock = clock

    # The person's switches --------------------------------------------------------------------------------------------

    def let(self, connection: Connection, *, on: bool) -> None:
        """Let that workspace open the chats of this one, or end that at once.

        Raises:
            HeinzelError: If the two do not share everything.
        """
        if on and not (connection.joined and connection.shares == "everything"):
            msg = "Chats open only between workspaces of yours that are connected and share everything"
            raise HeinzelError(msg)
        self._store.set_chats(connection.id, lets=on)
        log_event(_EVENTS, "between.chats", outcome="ok", reason="opened" if on else "closed")
        self._nudge()

    def show(self, connection: Connection, *, on: bool) -> None:
        """Open the chats of that workspace here, or not; what still waited for it then never goes."""
        self._store.set_chats(connection.id, shut=not on)
        if not on:
            self._store.kept_no_more(connection.id)

    # Another workspace asks -------------------------------------------------------------------------------------------

    @override
    def has(self) -> bool:
        """Whether any other workspace may open chats here now."""
        return self._store.any_lets()

    def _lets(self, connection: str) -> bool:
        now = self._store.connection(connection)
        return now is not None and lets_chats(now, self._store.chats(connection))

    @override
    def knock(self, headers: Mapping[str, str], body: bytes) -> Errand | DoorAnswer:
        """Check what another workspace asks; nothing is done yet."""
        who = self._doors.visitor(DOOR, headers, body)
        if isinstance(who, DoorAnswer):
            return who
        connection, key = who
        try:
            asks = self._may(connection.id, body)
            self._store.set_chats(connection.id, used=self._clock())
        except _NoError as no:
            return self._doors.no(key, headers, DOOR, no.status, str(no))
        except (HeinzelError, OSError) as exc:  # what can't be checked is not done
            log_event(_EVENTS, "between.chat.unchecked", level=logging.WARNING, problem=type(exc).__name__)
            return self._doors.no(key, headers, DOOR, HTTPStatus.SERVICE_UNAVAILABLE, "Not now")
        nonce = headers[NONCE]
        return Errand(
            connection=connection.id,
            method=asks.method,
            path=asks.path,
            query=asks.query,
            body=asks.body.encode(),
            seal=lambda number, part, last: seal(key, connection.id, nonce, number, part, last=last),
            stands=lambda: self._lets(connection.id),
        )

    def _may(self, connection: str, body: bytes) -> Does:
        """What is asked, when it may be done.

        Raises:
            _NoError: If chats are closed from there, it can't be read, or it is not for a chat of that Heinzel.
        """
        if not self._lets(connection):
            raise _NoError(HTTPStatus.FORBIDDEN, CLOSED)
        try:
            asks = Does.model_validate_json(body)
        except ValidationError:
            raise _NoError(HTTPStatus.UNPROCESSABLE_ENTITY, "This can't be read") from None
        with self._as_owner(connection):
            if not self._lives_here(asks.heinzel):
                raise _NoError(HTTPStatus.NOT_FOUND, NOT_HERE)
            why = refusal(asks.heinzel, asks.method, asks.path, asks.query, asks.body.encode(), self._here)
        if why is not None:
            raise _NoError(HTTPStatus.CONFLICT, why)
        return asks

    # The person asks for something over there -------------------------------------------------------------------------

    def _opens(self, connection: str) -> bool:
        now = self._store.connection(connection)
        return now is not None and opens_chats(now, self._store.chats(connection))

    @staticmethod
    def _shut() -> Came:
        return _told(HTTPStatus.BAD_REQUEST, "chats-closed", "The chats of this workspace don't open here now")

    @override
    def ask(self, connection: str, heinzel: str, method: str, path: str, query: Mapping[str, str], body: bytes) -> Came:
        """Have something done in the chat of a Heinzel that lives in another workspace.

        A message for one that is not there is kept, and so is one after a kept one, or it would arrive first.
        """
        to = self._store.connection(connection)
        if to is None or not self._opens(connection):
            return self._shut()
        try:
            does = Does.model_validate(
                {"heinzel": heinzel, "method": method, "path": path, "query": dict(query), "body": body.decode()}
            )
            why = refusal(heinzel, method, path, query, body)
        except ValueError:
            why = "This can't be asked from here"
        else:
            if why is None and not self._lives_there(connection, heinzel):
                why = f"This Heinzel does not live on {to.name}"
            if why is None:
                return self._go(to, does)
        return _told(HTTPStatus.BAD_REQUEST, "only-there", why, workspace=to.name)

    def _go(self, to: Connection, does: Does) -> Came:
        """Ask there; what can't go now is kept or said."""
        says, waits = does.path == CHAT, self._waits(to.id, does.heinzel)
        if says and waits:
            return self._keep(to, does)
        try:
            came = self._send(to, does, SHORT if says or does.method == "GET" else BEGINS_WITHIN)
        except NotThereError:
            if not self._opens(to.id):  # switched off meanwhile: nothing is kept for it either
                return self._shut()
            self._store.change(to.id, "joined", there=0)
            if says:
                return self._keep(to, does)
            return _told(NOT_THERE, "away", f"{to.name} is not there now", workspace=to.name)
        if waits:
            self._nudge()  # it is back: what waited goes now, not at the next round
        return came

    def _send(self, to: Connection, does: Does, within: float) -> Came:
        """Ask, and bring back the beginning of the answer once it is sure who gives it; `within` so many seconds.

        Raises:
            NotThereError: If nobody answers, or somebody who can't sign for that workspace, or if the answer doesn't
                begin in time or before chats are switched off here.
        """
        if (key := self._keys.get(to.id)) is None:
            raise NotThereError
        body = does.model_dump_json().encode()
        if len(body) > MOST_BODY:
            return _told(HTTPStatus.BAD_REQUEST, "too-long", "This is too long to go there")
        asked = sign_request(key, to.id, DOOR, body, self._clock())
        opened = self._opener.open(to.address, DOOR, asked.headers, body, lambda: self._opens(to.id))
        came = False
        try:
            if opened.status != HTTPStatus.OK:
                return self._refused(to, opened, asked.nonce)
            first, last, number = self._first(to, opened, asked.nonce, within)
            try:
                begins = Begins.model_validate_json(first)
            except ValidationError:
                raise NotThereError from None
            self._store.heard(to.id, self._clock())
            if not _may_say(begins.status):
                return _told(HTTPStatus.BAD_GATEWAY, "only-there", f"{to.name} gave no answer that fits here")
            came = True
            whole = begins.media != _STREAM
            parts = iter(()) if last else self._parts(to, opened, asked.nonce, number, whole=whole)
            return Came(begins.status, begins.media, parts, opened.close)
        finally:
            if not came:
                opened.close()

    def _first(self, to: Connection, opened: Opened, nonce: str, within: float) -> tuple[bytes, bool, int]:
        """The first part that says something, whether it is the last, and the number of the next one.

        Raises:
            NotThereError: If it doesn't come `within` so many seconds, or before chats are switched off here.
        """
        first, last, number = b"", False, 0
        began = looked = time.monotonic()
        while not first and not last:  # an empty part says that it is still at it
            first, last = self._part(to, opened, nonce, number)
            number, now = number + 1, time.monotonic()
            if now - began > within:
                raise NotThereError
            if now - looked >= LOOKS:
                looked = now
                if not self._opens(to.id):
                    raise NotThereError
        return first, last, number

    @staticmethod
    def _part(to: Connection, opened: Opened, nonce: str, number: int) -> tuple[bytes, bool]:
        """One part, and whether it is the last.

        Raises:
            NotThereError: If it is cut off, too long, or not what that workspace said at this place.
        """
        head = opened.read(SEAL_HEAD)
        size, last = int.from_bytes(head[:4]), head[4] == 1
        if size > MOST_PART:
            raise NotThereError
        body = opened.read(size) if size else b""
        if not seal_fits(to.peer_key, head[5:], to.id, nonce, number, body, last=last):
            raise NotThereError
        return body, last

    def _parts(self, to: Connection, opened: Opened, nonce: str, number: int, *, whole: bool) -> Iterator[bytes]:
        """What follows, as long as chats are open here; what is shown `whole` has to come over in a short time.

        Yields:
            Each part once it is sure that it is from there, and at its place.

        Raises:
            NotThereError: If the end never came: whoever reads this must not take it for the whole.
        """
        came, began = 0, time.monotonic()
        looked, most = began, MOST_AT_ONCE if whole else MOST_WHOLE
        try:
            while True:
                body, last = self._part(to, opened, nonce, number)
                number, came, now = number + 1, came + len(body), time.monotonic()
                if now - looked >= LOOKS:
                    looked = now
                    if not self._opens(to.id):
                        raise NotThereError
                if came > most or (whole and now - began > SHORT):
                    raise NotThereError
                yield body
                if last:
                    return
        finally:
            opened.close()

    def _refused(self, to: Connection, opened: Opened, nonce: str) -> Came:
        """A no of that workspace, in its own words; `closed` when its person switched chats off there.

        Raises:
            NotThereError: If it is not signed: an hz from before, or somebody else at its address.
        """
        told = opened.rest(_MOST_NO)
        if not answer_fits(to.peer_key, opened.signature, to.id, DOOR, nonce, opened.status, told):
            raise NotThereError
        self._store.heard(to.id, self._clock())
        try:
            why = str(json.loads(told)["error"])[:300]
        except (ValueError, KeyError, TypeError):
            why = "It said no"
        if opened.status == HTTPStatus.FORBIDDEN:
            self._store.set_chats(to.id, there=False)
            return _told(HTTPStatus.BAD_REQUEST, "chats-closed", f"{to.name} says: {why}", workspace=to.name)
        if opened.status in {HTTPStatus.SERVICE_UNAVAILABLE, HTTPStatus.TOO_MANY_REQUESTS}:
            return _told(NOT_THERE, "not-now", f"{to.name} says: {why}", workspace=to.name)
        return _told(HTTPStatus.BAD_REQUEST, "only-there", f"{to.name} says: {why}", workspace=to.name)

    # What waits -------------------------------------------------------------------------------------------------------

    def _waits(self, connection: str, heinzel: str) -> bool:
        return any(each.heinzel == heinzel and not each.why for each in self._store.kept(connection))

    def _still_waiting(self, connection: str) -> set[str]:
        """The messages that may go over at this moment; none when chats don't open here."""
        if not self._opens(connection):
            return set()
        return {each.request for each in self._store.kept(connection) if not each.why}

    def _keep(self, to: Connection, does: Does) -> Came:
        """Keep a message until that workspace is there."""
        if len(self._store.kept(to.id)) >= MOST_KEPT:
            return _told(
                HTTPStatus.BAD_REQUEST, "too-many", f"{MOST_KEPT} messages wait for {to.name}; no more fit here"
            )
        request = str(json.loads(does.body).get("request_id", ""))
        self._store.keep(to.id, Kept(does.heinzel, request, does.model_dump_json(), self._clock(), ""))
        self._nudge()
        return _told(NOT_THERE, "kept", f"It goes to {to.name} when it is back", workspace=to.name)

    def kept(self, connection: str, heinzel: str) -> KeptMessages:
        """What waits here for one Heinzel."""
        return KeptMessages(
            messages=[
                KeptMessage(
                    request_id=each.request,
                    text=str(json.loads(json.loads(each.body)["body"]).get("message", "")),
                    at=datetime.fromtimestamp(each.at, UTC),
                    why=each.why,
                )
                for each in self._store.kept(connection)
                if each.heinzel == heinzel
            ]
        )

    def deliver(self, to: Connection) -> None:
        """Hand over what waits, in the order it was written, and have the first of each Heinzel answered.

        What follows is answered after that one, as when somebody writes on while an answer comes. A message leaves
        this list only after that workspace said that it has it; when its word was lost it goes again, under its id.
        The list is looked at again before each one: a press can come while the one before is on its way.

        Raises:
            NotThereError: If that workspace is not there.
        """
        arrived = dict[str, list[Kept]]()
        for each in [each for each in self._store.kept(to.id) if not each.why]:
            if each.request not in self._still_waiting(to.id):
                continue
            if self._clock() - each.at > WAITS_AT_MOST:
                self._store.kept_for_nothing(to.id, each.request, TOO_LATE)
                continue
            status, said = _whole(self._send(to, Does.model_validate_json(each.body), SHORT))
            if status == HTTPStatus.OK:
                arrived.setdefault(each.heinzel, []).append(each)
            elif said.get("code") in _LATER or status >= HTTPStatus.INTERNAL_SERVER_ERROR:
                break  # it waits on, and so does what comes after it
            else:
                self._store.kept_for_nothing(to.id, each.request, said.get("error") or "It was not taken there")
        for heinzel, messages in arrived.items():
            if self._still_waiting(to.id).isdisjoint(each.request for each in messages):
                continue  # taken back, or chats were switched off: what arrived only stands there
            begins = json.dumps({"session_id": heinzel, "request_id": messages[0].request})
            answer = self._send(to, Does(heinzel=heinzel, method="POST", path=STREAM + ANSWER, body=begins), SHORT)
            answer.close()  # it works on without anybody who listens; the chat reads it from the record
            for each in messages:
                self._store.kept_no_more(to.id, each.request)


def _whole(came: Came) -> tuple[int, dict[str, str]]:
    """A short answer in one piece.

    Raises:
        NotThereError: If its end never came.
    """
    try:
        said = json.loads(b"".join(came.parts))
    except ValueError:
        said = None
    finally:
        came.close()
    return came.status, cast("dict[str, Any]", said) if isinstance(said, dict) else {}


__all__ = ["CLOSED", "DOOR", "Chats"]
