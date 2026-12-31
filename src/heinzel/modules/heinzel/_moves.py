"""A Heinzel moves to another workspace of its person: one step at a time, on both sides (ADR 0225).

One rule stands above all others: it never works in two places. So it stands still here before anything of it goes over,
and from then on there is one point at which the decision passes to the other side. Before that point this side may let
it go on by itself. After it, only the signed last word of the other side counts: `here` or `never`. The other side
writes that word down before it acts on it and never changes it. While the word is missing, the Heinzel works nowhere,
and this side asks until it knows.

What is done to the Heinzel itself is behind `Goes` and `Arrives`, and each of those acts can be done twice.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import base64
import binascii
import logging
import secrets
import time
from collections.abc import Callable
from functools import partial
from typing import Final, Protocol

from heinzel import HeinzelError
from heinzel.kernel._logging import get_logger, log_event
from heinzel.modules.heinzel._move_models import MOST_LUGGAGE, PIECE, MoveAsk, MoveWord
from heinzel.modules.heinzel._move_store import Comes, Coming, Leaves, MoveStore

PATIENCE: Final = 600.0
"""Seconds a Heinzel stands still for a workspace that does not answer, as long as this side may still decide."""
FRESH: Final = 8.0
"""Seconds after an answer in which the question that follows it lets a Heinzel begin. Whoever asks waits longer than
that for the word (`_between_call.TIMEOUT`), and nobody can take it back there while the question waits."""
GONE_BY: Final = 14 * 86_400.0
"""Seconds after which one that never came whole will never come."""

_EVENTS: Final = get_logger("heinzel.moves")

type Ask = Callable[[MoveAsk], MoveWord]
"""Asks the other side, signed there and back; it raises when nobody answers."""


class NobodyWaitsError(HeinzelError):
    """Nobody waits for this word any more, so its person may have taken it back by now."""

    def __init__(self) -> None:
        """Say so."""
        super().__init__("The old home of this Heinzel does not wait for the word any more")


class Goes(Protocol):
    """What is done to a Heinzel of this workspace that leaves; each of it any number of times."""

    def stand_still(self, heinzel: str, move: str) -> bool:
        """Let it begin nothing any more; False while it still does something, and then nothing has changed."""
        ...

    def pack(self, heinzel: str, move: str) -> tuple[str, int]:
        """Put all its things into one file: its hash and its size."""
        ...

    def piece(self, move: str, at: int, most: int) -> bytes:
        """Some of that file."""
        ...

    def goes_on(self, heinzel: str, move: str) -> None:
        """It works here again, as if nothing had been."""
        ...

    def lives(self, heinzel: str, move: str, connection: str, there: str) -> str:
        """It is retired here and lives there: what comes for it is sent on. What its person should know of that."""
        ...

    def unpack(self, move: str) -> None:
        """Take that file away."""
        ...


class Arrives(Protocol):
    """What is done to a Heinzel that comes; each of it any number of times."""

    def room(self, size: int) -> bool:
        """Whether there is room for its things."""
        ...

    def have(self, move: str) -> int:
        """How much of them is here."""
        ...

    def add(self, move: str, at: int, piece: bytes) -> None:
        """Keep some more of them."""
        ...

    def make(self, move: str, sealed: str, connection: str) -> str:
        """Check all its things as a whole and make the Heinzel of them, standing still; what it is called here.

        Raises:
            HeinzelError: If anything of them is not as it should be. Then nothing of it is here.
        """
        ...

    def begin(self, heinzel: str, move: str, may: Callable[[], bool]) -> None:
        """Let it work: from here on it lives here. One that works already only gets the rest of its things.

        `may`: whether it may begin at this very moment; asked right before it does.

        Raises:
            NobodyWaitsError: If it may not any more. All its things stay as they are, for another time.
        """
        ...

    def works(self, heinzel: str, move: str) -> bool:
        """Whether that has come so far that it does work here."""
        ...

    def drop(self, move: str) -> None:
        """Take away what came of it, but not a Heinzel that lives here."""
        ...


class Going:
    """The side a Heinzel leaves."""

    def __init__(
        self,
        store: MoveStore,
        goes: Goes,
        clock: Callable[[], float] = time.time,
        *,
        departed: Callable[[str], None] | None = None,
    ) -> None:
        """Keep what a step needs."""
        self._store, self._goes, self._clock = store, goes, clock
        self._departed = departed

    def begin(self, heinzel: str, connection: str, name: str, home: str) -> Leaves:
        """Let it go as soon as it is free; one that is on its way already stays on that way."""
        return self._store.leave(
            f"move-{secrets.token_hex(16)}", heinzel, connection, name or "A Heinzel", home, self._clock()
        )

    def stay(self, move: str) -> None:
        """It should stay after all; whether it still can is known after the next step.

        Raises:
            HeinzelError: If it is not on its way.
        """
        if not self._store.want_back(move, self._clock()):
            msg = "This Heinzel is not on its way"
            raise HeinzelError(msg)

    def step(self, move: str, ask: Ask) -> Leaves | None:
        """Go as far as it goes now; how it stands then. It raises when the other side does not answer."""
        with self._store.alone(move):
            one = self._store.leaving(move)
            while one is not None and not one.over:
                before = one.state
                self._once(one, ask)
                one = self._store.leaving(move)
                if one is not None and one.state == before:
                    break
            return one

    def _once(self, one: Leaves, ask: Ask) -> None:
        if one.back and one.state != "settling":
            self._stays(one, "")
        elif one.state == "asked":
            self._packs(one)
        elif one.state == "packed":
            word = ask(_about(one, "offer"))
            if word.word == "never":
                self._stays(one, word.why)
            elif word.word == "here" or word.have == one.size:
                self._store.let_decide(one.move, self._clock())
        else:
            last = _about(one, "end" if one.back else "settle")
            word = ask(last)
            if word.word == "wait" and word.told is not None:
                word = ask(last.model_copy(update={"told": word.told}))
            if word.word == "never":
                self._stays(one, word.why)
            elif word.word == "here" and word.heinzel is not None:
                told = self._goes.lives(one.heinzel, one.move, one.connection, word.heinzel)
                gone = self._store.step(one.move, "settling", self._clock(), state="gone", there=word.heinzel, why=told)
                if gone and self._departed is not None:
                    self._departed(one.move)
                self._goes.unpack(one.move)

    def _packs(self, one: Leaves) -> None:
        """Let it stand still and pack its things; if that can't be done, it goes on here and says why."""
        try:
            if not self._goes.stand_still(one.heinzel, one.move):
                return
            sealed, size = self._goes.pack(one.heinzel, one.move)
        except HeinzelError as exc:
            self._stays(one, str(exc)[:300])
            return
        except OSError:
            self._stays(one, "Its things could not be packed on this computer")
            return
        if 0 < size <= MOST_LUGGAGE:
            self._store.step(one.move, "asked", self._clock(), state="packed", sealed=sealed, size=size)
        else:
            self._stays(one, "It has too much to bring along")

    def _stays(self, one: Leaves, why: str) -> None:
        """Only where this side may decide, or the other one said `never`."""
        self._store.want_back(one.move, self._clock())  # first, so that a step after a crash does not send it off
        self._goes.goes_on(one.heinzel, one.move)
        self._store.step(one.move, one.state, self._clock(), state="stays", why=why)
        self._goes.unpack(one.move)

    def nobody_there(self, move: str) -> None:
        """The other side did not answer: after a while it goes on here, if this side may still decide that."""
        with self._store.alone(move):
            one = self._store.leaving(move)
            if one is None or one.over or one.state == "settling":
                return
            if one.back or (one.state == "packed" and self._clock() - one.changed > PATIENCE):
                self._stays(one, "" if one.back else "The other workspace did not answer")

    def cut(self, connection: str) -> None:
        """The connection is gone: whoever this side may still decide about goes on here."""
        for one in self._store.all_leaving():
            if one.connection == connection and not one.over:
                with self._store.alone(one.move):
                    now = self._store.leaving(one.move)
                    if now is not None and now.state in {"asked", "packed"}:
                        self._stays(now, "The connection was cut")

    def take_back(self, move: str) -> None:
        """The person says that it does not live there, for the connection is cut and nobody else can tell.

        Raises:
            HeinzelError: If there is nothing to decide.
        """
        with self._store.alone(move):
            one = self._store.leaving(move)
            if one is None or one.state != "settling":
                msg = "This Heinzel does not wait for a word from there"
                raise HeinzelError(msg)
            self._stays(one, "You took it back")

    def bring(self, connection: str, asked: MoveAsk) -> MoveWord:
        """Give the other side some of its things, as long as it is on its way there."""
        one = self._store.leaving(asked.move)
        if one is None or one.connection != connection or one.heinzel != asked.heinzel or one.over:
            return MoveWord(word="never", why="It is not on its way any more")
        if one.back or one.state == "asked" or one.size is None or asked.at >= one.size:
            return MoveWord(word="wait")
        piece = self._goes.piece(one.move, asked.at, min(PIECE, one.size - asked.at))
        return MoveWord(word="wait", have=asked.at, piece=base64.b64encode(piece).decode())


class ComingIn:
    """The side a Heinzel comes to."""

    def __init__(
        self,
        store: MoveStore,
        arrives: Arrives,
        clock: Callable[[], float] = time.time,
        stands: Callable[[str], bool] = lambda _: True,
    ) -> None:
        """Keep what a step needs. `clock` goes on while the computer sleeps; `stands`: whether a connection does."""
        self._store, self._arrives, self._clock, self._stands = store, arrives, clock, stands

    def answer(self, connection: str, asked: MoveAsk) -> MoveWord:
        """What the side it leaves hears; it has shown that it is this connection."""
        with self._store.alone(asked.move):
            one = self._known(connection, asked)
            if one.connection != connection or one.heinzel != asked.heinzel:
                return MoveWord(word="never", why="Another Heinzel moves by this name")
            if one.state == "fetching":
                if asked.step == "end":
                    self._never(one, "It should not come any more")
                elif (one.sealed, one.size) != (asked.sealed, asked.size):
                    self._never(one, "Its things are not the ones it came with")
                elif not self._arrives.room((one.size or 0) - self._arrives.have(one.move)):
                    self._never(one, "There is no room for it on that computer")
                elif asked.step == "settle" and self._arrives.have(one.move) == one.size:
                    self._decide(one)
            elif one.state == "here" and not one.begun and one.here is not None and asked.told is not None:
                self._tries(one.move, one.here, partial(self._waits, connection, asked.told))
            return self._word(asked.move)

    def _waits(self, connection: str, told: float) -> bool:
        """Whether the old home still waits for this very answer: as long as it does, nobody can take it back there.

        A question may come late, and this computer may stall or sleep in the middle of it.
        """
        return 0 <= self._clock() - told < FRESH and self._stands(connection)

    def _known(self, connection: str, asked: MoveAsk) -> Comes:
        now, whole = self._clock(), asked.sealed is not None and asked.size is not None
        state: Coming = "fetching" if whole and asked.step != "end" else "never"
        return self._store.come(
            Comes(
                move=asked.move,
                connection=connection,
                heinzel=asked.heinzel,
                name=asked.name,
                state=state,
                sealed=asked.sealed,
                size=asked.size,
                here=None,
                begun=False,
                why="" if state == "fetching" else "It never came",
                began=now,
                changed=now,
            )
        )

    def _word(self, move: str) -> MoveWord:
        one = self._store.coming(move)
        if one is None or one.state == "fetching":
            return MoveWord(word="wait", have=self._arrives.have(move))
        if one.state == "never":
            return MoveWord(word="never", why=one.why[:300])
        if not one.begun:  # decided, but not all of it is done: until then the other side keeps what it packed
            return MoveWord(word="wait", have=one.size or 0, told=self._clock())
        return MoveWord(word="here", heinzel=one.here)

    def _decide(self, one: Comes) -> None:
        try:
            here = self._arrives.make(one.move, one.sealed or "", one.connection)
        except HeinzelError as exc:
            self._never(one, str(exc)[:300])
            return
        # The word stands before it works, and it begins only at the next question: all this may have taken too long.
        self._store.decide(one.move, "here", self._clock(), here=here)

    def _tries(self, move: str, here: str, may: Callable[[], bool]) -> None:
        """Let it work, or finish that; what can't be done now is tried again, and `here` is said no sooner."""
        try:
            self._begin(move, here, may)
        except (HeinzelError, OSError) as exc:
            log_event(_EVENTS, "move.begin.failed", level=logging.WARNING, problem=type(exc).__name__)

    def _begin(self, move: str, here: str, may: Callable[[], bool]) -> None:
        self._arrives.begin(here, move, may)
        self._store.started(move, self._clock())
        self._arrives.drop(move)

    def _never(self, one: Comes, why: str) -> None:
        self._store.decide(one.move, "never", self._clock(), why=why)
        self._arrives.drop(one.move)

    def go_on(self) -> None:
        """Finish those who work here but miss some of their things, and give up those who never came whole.

        One that is decided and does not work yet waits until its old home asks again (`answer`). Its person may have
        cut the connection there and taken it back, and nobody here would know: begun now, it would work in two places.
        """
        for each in self._store.all_coming():
            if (each.state == "here" and not each.begun) or self._too_old(each):
                try:
                    self._goes_on(each.move)
                except (HeinzelError, OSError) as exc:  # the others go on all the same, and this one is tried again
                    log_event(_EVENTS, "move.begin.failed", level=logging.WARNING, problem=type(exc).__name__)

    def _goes_on(self, move: str) -> None:
        with self._store.alone(move):
            now = self._store.coming(move)
            if now is not None and now.state == "here" and now.here is not None and not now.begun:
                if self._arrives.works(now.here, now.move):
                    self._begin(now.move, now.here, _only_the_rest)
            elif now is not None and self._too_old(now):
                self._never(now, "It did not come within two weeks")

    def _too_old(self, one: Comes) -> bool:
        return one.state == "fetching" and self._clock() - one.changed > GONE_BY

    def fetch(self, connection: str, ask: Ask) -> bool:
        """Fetch what is missing of those that come from there; whether one is whole now that was not before."""
        whole = False
        for each in self._store.all_coming():
            if each.connection == connection and each.state == "fetching" and each.size is not None:
                whole |= self._all_of(each, each.size, ask)
        return whole

    def _all_of(self, one: Comes, size: int, ask: Ask) -> bool:
        while True:
            have = self._arrives.have(one.move)
            word = ask(MoveAsk(step="bring", move=one.move, heinzel=one.heinzel, at=have))
            if word.word == "never":
                with self._store.alone(one.move):
                    self._never(one, "It is not on its way any more")
                return False
            if have >= size:
                return False  # it was whole before, and is still on its way
            try:
                piece = base64.b64decode(word.piece, validate=True)
            except (binascii.Error, ValueError):
                return False
            if not piece or len(piece) > size - have:
                return False
            with self._store.alone(one.move):
                now = self._store.coming(one.move)
                if now is None or now.state != "fetching":
                    return False
                self._arrives.add(one.move, have, piece)
            if have + len(piece) == size:
                return True

    def cut(self, connection: str) -> None:
        """The connection is gone: who did not come yet never will; who lives here stays.

        One that is decided and does not work yet never will either: nobody heard that word, and its person may have
        taken it back where it was. Begun now, it would work in two places.
        """
        for each in self._store.all_coming():
            if each.connection != connection or each.begun or each.state == "never":
                continue
            with self._store.alone(each.move):
                now = self._store.coming(each.move)
                if now is None or now.begun or now.state == "never":
                    continue
                if now.state == "here" and now.here is not None and self._arrives.works(now.here, now.move):
                    self._tries(now.move, now.here, _only_the_rest)
                    continue
                self._store.give_up(now.move, "The connection was cut", self._clock())
                self._arrives.drop(now.move)


def _only_the_rest() -> bool:
    """It lives here already, and only some of its things are missing: nobody asked, so nothing begins."""
    return False


def _about(one: Leaves, step: str) -> MoveAsk:
    return MoveAsk.model_validate(
        {
            "step": step,
            "move": one.move,
            "heinzel": one.heinzel,
            "name": one.name[:64] or "A Heinzel",
            "sealed": one.sealed,
            "size": one.size,
        }
    )


__all__ = ["Arrives", "Ask", "ComingIn", "Goes", "Going", "NobodyWaitsError"]
