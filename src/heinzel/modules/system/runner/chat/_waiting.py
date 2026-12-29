"""Changes a Heinzel prepared while nobody watched don't pile up in its chat (ADR 0197).

A job that runs every hour could leave a card every hour. So a newer one of the same kind takes the place of the older
one, and one that nobody pressed for a week goes by itself. When the person takes back what the Heinzel may change
there, everything it had prepared there goes with it, for good: a new yes is none to an older card. Nothing is written
for it: it follows from the proposals, and the yes, each time they are read, so a press on a card that is gone is
refused in every process. When it went is a moment of the records, too, never the one of the look: who waits for news
would else find some at each look. A yes that was taken back before the week was over, or before a newer card came,
stays the reason. The same kind is the same job with the same operation; what one run prepares stands together. What a
task of an outside agent prepared goes when that task is stopped (`_task_cards.py`). For a week the chat says which one
nobody pressed.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.system.runner.chat._answered",
    "heinzel.modules.system.runner.chat._letter",
    "heinzel.modules.system.runner.chat._task_cards",
    "heinzel.modules.system.runner.chat._unsure",
]

import hashlib
from collections.abc import Mapping, Sequence
from dataclasses import replace
from datetime import datetime, timedelta
from typing import Final, TypedDict

from heinzel import HeinzelError, Kernel, clean_text
from heinzel.modules.system.runner.chat._answered import is_an_answer
from heinzel.modules.system.runner.chat._letter import but_for_its_text, with_text
from heinzel.modules.system.runner.chat._models import ChatAction, ChatSession
from heinzel.modules.system.runner.chat._second_look import ActionLook, look_of
from heinzel.modules.system.runner.chat._task_cards import TaskCards, require_known_task, task_cards
from heinzel.modules.system.runner.chat._unsure import open_end
from heinzel.services.session._says_it_changes import act_of
from heinzel.spec._helper_note import ASKED_BY
from heinzel.spec._mail_signs import mail_sign
from heinzel.spec._outside_cards import TASK_RUN
from heinzel.spec._run_changes import Card, CardState, FromRun, Look, RunYes, WaitingText
from heinzel.spec._session_contracts import ProposedCall
from heinzel.spec._unseen import show_unseen, without_unseen

WAITS: Final = timedelta(days=7)
LONGEST: Final = 20_000
"""Characters of a text a person is asked to read on a card."""
REPLACED: Final = "A newer one took its place."
TOO_OLD: Final = "Nobody pressed it for a week, so it is gone."
TAKEN_BACK: Final = "The yes it was prepared under does not stand any more, so it is gone. Nothing was done."
STOPPED: Final = "Its task was stopped before anybody pressed it, so it is gone. Nothing was done."
PREPARED: Final = "One of its jobs prepared this while nobody watched."
FOR_A_TASK: Final = "It prepared this while nobody watched."
"""For a change from a task of an outside agent (ADR 0247), which the note on the card names."""
FOR_SOMEBODY: Final = "It prepared this for a program outside while nobody watched."
"""The same for a card from before there was such a note."""
READ: Final = "It had read your {read} before, so words of yours may be in it."
REPLACES: Final = "It takes the place of an older one."
WRITTEN_ANEW: Final = "Its text was written anew."
SENT_BEFORE: Final = "The text before this one was already pressed, so this one is gone."
JOINED: Final = "There is a newer card, which holds this and what came after it."
JOINED_LATE: Final = "The card before this one was pressed meanwhile, so this one is gone. Ask for what is missing."
_JOINS: Final = "hands-together"
"""The operation of a card that holds what stood on the one before, and more (ADR 0248)."""
LOOKS_AGAIN: Final = "Afterwards hz looks there once more, with “{tool}”."
_BY_ITSELF: Final = frozenset({REPLACED, TOO_OLD, TAKEN_BACK, STOPPED, WRITTEN_ANEW, SENT_BEFORE, JOINED, JOINED_LATE})
_STATES: Final[dict[str, CardState]] = {
    "pending": "waits",
    "running": "pressed",
    "done": "done",
    "failed": "failed",
    "declined": "refused",
    "uncertain": "unknown",
}


class Origin(TypedDict, total=False):
    """What a card keeps of the run that prepared it."""

    run: str
    place: str
    stamp: str
    yes: int
    read: str
    look: ActionLook | None
    note: str
    instead: str


def origin(call: object) -> Origin:
    """Which run a proposal comes from, as its card keeps it, and which one it was written anew from."""
    made: FromRun | None = getattr(call, "run", None)
    before: str = getattr(call, "instead", "")
    anew: Origin = {"instead": before} if before else {}
    asked_by = ASKED_BY.get()
    if made is None:
        return anew | {"note": show_unseen(asked_by)} if asked_by else anew
    return anew | {
        "run": made.run,
        "place": made.place,
        "stamp": made.stamp,
        "yes": made.yes,
        "read": made.read,
        "look": look_of(made),
        "note": show_unseen(" ".join(filter(None, [asked_by, getattr(made, "note", "")]))),
    }


def _yes(chat: ChatSession, kernel: Kernel | None) -> Mapping[tuple[str, str], int] | None:
    """The number of the yes under which this chat's Heinzel prepares changes, for each place; None: nobody to ask."""
    waits = any(action.run and action.status == "pending" for action in chat.actions)
    if not waits or kernel is None or chat.personal_session_id is None or not kernel.provides(RunYes):
        return None
    try:
        return kernel.resolve(RunYes).standing(chat.personal_session_id)
    except HeinzelError:  # a yes that can't be read is none
        return {}


def _ended(chat: ChatSession, kernel: Kernel | None, action: ChatAction) -> datetime | None:
    """When the yes ended under which this was prepared; None when nobody can say it."""
    if kernel is None or chat.personal_session_id is None:
        return None
    ended = getattr(kernel.resolve(RunYes), "ended", None)  # an older hz in memory can't tell
    try:
        return ended(chat.personal_session_id, action.place, action.stamp, action.yes) if ended is not None else None
    except HeinzelError:
        return None


class _Newer:
    """Which cards of runs a newer one took the place of.

    A job does the same each time; what tasks ask for is another thing each time (`_task_cards.py`).
    """

    def __init__(self, of_runs: Sequence[ChatAction], tasks: TaskCards) -> None:
        self.tasks = tasks
        of_jobs = [action for action in of_runs if TASK_RUN not in action.run]
        self._newest = {self._kind(action): action for action in of_jobs}
        self._replaced = {self._kind(each) for each in of_jobs if each.run != self._newest[self._kind(each)].run}

    @staticmethod
    def _kind(action: ChatAction) -> tuple[str, ...]:
        # Two answers to two mails are two things; the same letter written again by a later run is one.
        return action.run.partition("/")[0], action.module, action.operation, but_for_its_text(action)

    def ends(self, action: ChatAction, at: datetime) -> list[tuple[datetime, str]]:
        """When it went for a newer one, with its task or for its age, and why; empty while it waits."""
        if TASK_RUN in action.run:
            ends = self.tasks.ends(action)
        else:
            newer = self._newest[self._kind(action)]
            ends = [(newer.proposed, REPLACED)] if action.run != newer.run else []
        old = action.proposed + WAITS
        return ends if at < old or any(why == REPLACED for _, why in ends) else [*ends, (old, TOO_OLD)]

    def replaces(self, action: ChatAction) -> bool:
        """Whether an older one went for it."""
        return self.tasks.took_a_place(action) if TASK_RUN in action.run else self._kind(action) in self._replaced


def put_in_order(chat: ChatSession, at: datetime, kernel: Kernel | None) -> None:
    """Let go of what a newer one replaced, of what waited too long and of what the person lets nobody do any more."""
    actions, yes = chat.actions, _yes(chat, kernel)
    ended = dict[tuple[str, str, int], datetime | None]()

    def taken_back(action: ChatAction) -> list[tuple[datetime, str]]:
        if yes is None or yes.get((action.place, action.stamp)) == action.yes:
            return []
        under = (action.place, action.stamp, action.yes)
        if under not in ended:  # many cards can stand under one yes
            ended[under] = _ended(chat, kernel, action)
        return [(max(ended[under] or action.proposed, action.proposed), TAKEN_BACK)]

    _written_anew(actions)
    of_runs = [action for action in actions if action.run]
    newer = _Newer(of_runs, task_cards(chat, kernel))
    for action in of_runs:
        if action.status == "pending":
            if went := [*newer.ends(action, at), *taken_back(action)]:
                action.status = "declined"
                action.decided, action.result = min(went)
            elif TASK_RUN in action.run:
                action.note = newer.tasks.note(action)
        action.lapsed = action.result == TOO_OLD and at < action.proposed + 2 * WAITS
        after = [READ.format(read=action.read)] if action.read else []
        said = [
            action.more,
            (FOR_A_TASK if action.note else FOR_SOMEBODY) if TASK_RUN in action.run else PREPARED,
            *after,
            *([REPLACES] if action.status == "pending" and newer.replaces(action) else []),
            *(
                [LOOKS_AGAIN.format(tool=_as_words(action.look.tool))]
                if action.look and action.status == "pending"
                else []
            ),
        ]
        action.more = " ".join(filter(None, said))


def _written_anew(actions: Sequence[ChatAction]) -> None:
    """Let each text that was written anew take the place of the one before, unless that was pressed meanwhile."""
    known, pressed = {action.id: action for action in actions}, dict[str, datetime]()
    for action in actions:  # the oldest first: what holds for one text holds for all that were written anew from it
        if action.status in {"running", "done", "uncertain"}:
            pressed[action.id] = action.decided or action.proposed
        if (before := known.get(action.instead)) is None or before is action:
            continue
        if before.status == "pending":
            why = JOINED if action.operation == _JOINS else WRITTEN_ANEW
            before.status, before.result, before.decided = "declined", why, action.proposed
        if (at := pressed.get(before.id)) is not None:
            pressed.setdefault(action.id, at)
            if action.status == "pending":
                why = JOINED_LATE if action.operation == _JOINS else SENT_BEFORE
                action.status, action.result, action.decided = "declined", why, at


def not_any_more(kernel: Kernel, heinzel: str | None, found: ChatAction) -> str | None:
    """Why a change that a run prepared is not made now: the yes to its place may be from before (ADR 0197).

    Raises:
        HeinzelError: If nobody can say now whether the task behind it still wants it; then the card stays.
    """
    if heinzel is None or not kernel.provides(RunYes):
        return "hz can't tell whether this Heinzel may still do it. Nothing was done."
    require_known_task(kernel, heinzel, found)
    return kernel.resolve(RunYes).refusal(heinzel, found.place, found.stamp, found.yes)


def gone(found: ChatAction) -> str:
    """Why a card does not wait any more, in hz's words; empty when a press ended it and hz knows how."""
    by_itself = found.status == "declined" and (found.run or found.result in _BY_ITSELF)
    return found.result if open_end(found) or by_itself else ""


def card_of(chat: ChatSession, action: ChatAction) -> Card:
    """What became of one card, as other parts of hz may know it."""
    by_itself = action.status == "declined" and action.result in _BY_ITSELF
    card = Card(
        card=f"{chat.id}/{action.id}",
        run=action.run,
        place=action.place,
        what=action.does or action.operation,
        act=act_of(action.operation),
        state="gone" if by_itself else _STATES[action.status],
        why=action.result if by_itself else "",
        proposed=action.proposed,
        decided=action.decided,
        about=_about(action),
        seen=action.look.seen if action.look is not None else None,
        differs=action.look.differs if action.look is not None else None,
        looked_with=action.look.tool if action.look is not None and action.look.seen is not None else "",
        module=action.module,
    )
    if TASK_RUN not in action.run or "letter" not in Card.__dataclass_fields__:  # an older hz in memory
        return card
    return replace(card, letter=_letter_sign(action))


def _letter_sign(action: ChatAction) -> str:
    """The same for two letters that differ only in their text, and nothing of what stands in them."""
    if not (letter := but_for_its_text(action)):
        return ""
    return hashlib.sha256(f"{action.module}\0{action.operation}\0{letter}".encode(errors="surrogatepass")).hexdigest()


def _as_words(tool: str) -> str:
    return " ".join(clean_text(tool).replace("_", " ").replace("-", " ").split())


def _about(action: ChatAction) -> str:
    """The sign of the mail it answers; empty when it answers none."""
    return mail_sign(str(action.arguments.get("message"))) if is_an_answer(action) else ""


def texts_of(chat: ChatSession) -> list[WaitingText]:
    """The texts in this chat that wait for a press."""
    return [
        WaitingText(
            card=f"{chat.id}/{action.id}",
            what=action.does,
            whom=tuple(letter.whom),
            subject=letter.subject,
            text=letter.text,
            about=_about(action),
            mailbox=letter.mailbox,
            note=action.note,
            shown=action.shown,
        )
        for action in chat.actions
        if (letter := action.letter) is not None and action.status == "pending"
    ]


def anew(chat: ChatSession, card: str, text: str) -> ProposedCall:
    """The same letter with another text, as a proposal of its own: what was pressed or seen stays as it was.

    Raises:
        HeinzelError: If that card does not wait any more, or holds no text.
    """
    text = str(without_unseen(text)).strip()
    found = next((each for each in chat.actions if f"{chat.id}/{each.id}" == card and each.status == "pending"), None)
    arguments = with_text(found, text) if found is not None else None
    if found is None or arguments is None:
        msg = "This text does not wait any more, so nothing was changed"
        raise HeinzelError(msg)
    if not 0 < len(text) <= LONGEST:
        msg = f"A text has 1 to {LONGEST} characters; this one has {len(text)}"
        raise HeinzelError(msg)
    look = Look(found.look.tool, found.look.arguments, found.look.sign) if found.look is not None else None
    made = (
        FromRun(found.run, found.place, found.stamp, found.yes, found.read, look, found.note) if found.place else None
    )
    return ProposedCall(
        session=chat.id,
        module=found.module,
        operation=found.operation,
        tool=found.tool,
        arguments=arguments,
        command=found.command,
        run=made,
        instead=found.id,
    )


__all__ = ["anew", "card_of", "gone", "not_any_more", "origin", "put_in_order", "texts_of"]
