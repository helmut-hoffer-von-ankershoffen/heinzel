"""What belongs to a chat, and who takes it away when its person deletes it for good (ADR 0148).

One list for all of hz: whoever keeps something of a chat outside its record adds a line here. A test goes through every
module that writes to the disk in the folders where hz handles chats, and fails for one that is neither here nor says
why it keeps nothing of a chat.

A file of its own, which no published hz has loaded (ADR 0180).
"""

from typing import TYPE_CHECKING, Final, NamedTuple

if TYPE_CHECKING:
    from collections.abc import Callable
    from datetime import datetime

    from heinzel.modules.heinzel._heinzel_delete import HeinzelDeletion


class Part(NamedTuple):
    """One thing hz keeps of a chat."""

    what: str
    """In plain words, for the person who asks why a deletion has not finished."""
    forget: "Callable[[HeinzelDeletion, str], object]"
    """Takes it away.

    The chat is marked and silent by then, and its record is still on the disk but can't be read any more. It has to be
    harmless to call it again, for a crash or a part that can't be removed now brings every part back. It raises a
    `HeinzelError` or an `OSError` when something of it stays: then the record stays as well, and hz tries again.
    """


def _runner(it: "HeinzelDeletion", chat: str) -> None:
    if it.chats is not None:
        it.chats.remove_personal(chat)


def _notices(it: "HeinzelDeletion", chat: str) -> None:
    if it.notifications is not None:
        it.notifications.forget_heinzel(chat)


def _files(it: "HeinzelDeletion", chat: str) -> None:
    from heinzel.modules.heinzel._thing_journal import ThingJournal  # noqa: PLC0415 - loads only when a chat goes

    ThingJournal(it.crud, chat).forget()


def _search(it: "HeinzelDeletion", chat: str) -> None:
    from heinzel.modules.heinzel import _history_fts  # noqa: PLC0415 - loads only when a chat goes

    _history_fts.forget(it.crud.repository.search_storage_id, it.crud.repository.principal_id, chat)


def _commands(it: "HeinzelDeletion", chat: str) -> None:
    from heinzel.modules.heinzel import _command_forget  # noqa: PLC0415 - loads only when a chat goes

    _command_forget.forget(it.crud, chat)


def _helpers(it: "HeinzelDeletion", chat: str) -> None:
    if it.kernel is not None:
        from heinzel.modules.heinzel import _helper_record  # noqa: PLC0415 - loads only when a chat goes

        _helper_record.forget(it.kernel.settings.state_dir, chat)


def _alerts(it: "HeinzelDeletion", chat: str) -> None:
    if it.kernel is not None:
        from heinzel.modules.heinzel._alerts import Alerts  # noqa: PLC0415 - loads only when a chat goes

        Alerts(it.kernel, it.crud).forget(chat)


def _values(it: "HeinzelDeletion", chat: str) -> None:
    """Which pages were its own only its record says, and that can't be read any more: so all go that are no other's.

    What the buttons of its cards counted lies under its own name.
    """
    if it.kernel is not None:
        from heinzel.modules.heinzel import _artifact_memory, _artifact_refresh, _native_memory  # noqa: PLC0415 - loads only then

        _native_memory.forget_all(it.kernel.settings.state_dir, chat)
        _artifact_memory.keep_only(it.kernel.settings.state_dir, lambda: _artifact_refresh.pages_there(it.crud))


def _notes(it: "HeinzelDeletion", chat: str) -> None:
    if it.kernel is not None:
        from heinzel.modules.heinzel import _dream_forget  # noqa: PLC0415 - loads only when a chat goes

        _dream_forget.forget(it.kernel, chat)


def _looks(it: "HeinzelDeletion", chat: str) -> None:
    """Pages and triggers. The second name is what a crash leaves while hz writes the first one."""
    if it.kernel is not None:
        for folder in ("own-looks", "own-rules"):
            for name in (f"{chat}.json", f"{chat}.new", f"{chat}.lock"):
                (it.kernel.settings.state_dir / folder / name).unlink(missing_ok=True)
            for damaged in (it.kernel.settings.state_dir / folder).glob(f"{chat}.json.damaged-*"):
                damaged.unlink(missing_ok=True)


def _usage(it: "HeinzelDeletion", chat: str) -> None:
    """Its numbers stay, so that the month's sum stays true. Of its sub-Heinzels as well: they count under its chat."""
    if it.kernel is not None:
        from heinzel.services.ai._usage_gone import forget_usage  # noqa: PLC0415 - loads only when a chat goes

        forget_usage(it.kernel.settings.state_dir, chat)


def _moves(it: "HeinzelDeletion", chat: str) -> None:
    from heinzel.modules.heinzel import _move_forget, _move_places  # noqa: PLC0415 - loads only when a chat goes

    if it.kernel is not None:
        _move_places.forget(it.kernel, chat)
    _move_forget.forget(it.crud, chat)


PARTS: Final[tuple[Part, ...]] = (
    Part("its commands and what they printed", _commands),
    Part("its sub-Heinzels", _helpers),
    Part("its alerts", _alerts),
    Part("what the AI remembered of it", _runner),
    Part("its notices", _notices),
    Part("its files and photos", _files),
    Part("what it was waiting for", _looks),
    Part("what its widgets show", _values),
    Part("its page and its diary", _notes),
    Part("its name beside what it used", _usage),
    Part("what its moves left", _moves),
)
"""All of it but the record itself, which goes after them: while it is there, hz knows that something is left."""


def _calls(it: "HeinzelDeletion", chat: str) -> None:
    from heinzel.modules.heinzel import _done_copies  # noqa: PLC0415 - loads only when a chat goes

    _done_copies.forget(it.crud.repository.search_storage_id, chat)


def _said(it: "HeinzelDeletion", chat: str) -> None:
    """Of all chats: what the others said is read anew at the next look."""
    del it, chat
    from heinzel.modules.heinzel import _transcript  # noqa: PLC0415 - loads only when a chat goes

    _transcript.forget()


def _printed(it: "HeinzelDeletion", chat: str) -> None:
    del it
    from heinzel.modules.heinzel import _command_kept  # noqa: PLC0415 - loads only when a chat goes

    _command_kept.forget(chat)


def _page_read(it: "HeinzelDeletion", chat: str) -> None:
    """Of all Heinzels, as with what was said."""
    del it, chat
    from heinzel.modules.heinzel import _note_profile  # noqa: PLC0415 - loads only when a chat goes

    _note_profile.forget_pages()


MEMORY: Final[tuple[Part, ...]] = (
    Part("what the search knows of it", _search),
    Part("what it did, as it was last looked at", _calls),
    Part("what was said, as it was last looked through", _said),
    Part("its commands, as they were last looked at", _printed),
    Part("its page, as it was last read", _page_read),
)
"""What this process holds of the record in memory. It goes after the record, which could fill it again before."""


class Copies(NamedTuple):
    """The person's other computers that have a copy of what went, by their names."""

    waits: list[str]
    """There it goes as well, as soon as they are reached."""
    stays: list[str]
    """There it stays: they are not connected any more."""


def _notes_elsewhere(it: "HeinzelDeletion", since: "datetime") -> Copies:
    from heinzel.modules.heinzel._between import Between  # noqa: PLC0415 - loads only when a chat goes
    from heinzel.modules.heinzel._note_erase import erased  # noqa: PLC0415 - loads only when a chat goes

    if it.kernel is None or not it.kernel.provides(Between):
        return Copies([], [])
    if not any(at >= since for at in erased(it.kernel).values()):
        return Copies([], [])  # it had neither a page nor a diary
    between = it.kernel.resolve(Between)
    waits = between.erase_waits(since)
    if waits:
        between.rounds.nudge()
    return Copies(waits, between.cut_with_copies())


ELSEWHERE: Final["tuple[Callable[[HeinzelDeletion, datetime], Copies], ...]"] = (_notes_elsewhere,)
"""Who can say that, for all that went since the deletion began. One that can't tell raises, and the person hears it."""


def _moving(it: "HeinzelDeletion", chat: str) -> str:
    from heinzel.modules.heinzel import _move_forget  # noqa: PLC0415 - loads only when a chat goes

    return _move_forget.moving(it.crud, chat)


def _runs(it: "HeinzelDeletion", chat: str) -> str:
    """One that began after the others were stopped, and may work in a folder already."""
    from heinzel.modules.heinzel._job_left import going  # noqa: PLC0415 - loads only when a chat goes

    begun = it.kernel is not None and going(it.kernel.settings.state_dir, chat)
    return "a job of it has just begun. Try again in a moment" if begun else ""


HOLDS: Final["tuple[Callable[[HeinzelDeletion, str], str], ...]"] = (_moving, _runs)
"""Who can say that it can't be deleted now, and what its person can do; empty words when it can.

Asked before anything goes, while nobody else writes to its record. A Heinzel on its way to another workspace is held.
"""


__all__ = ["ELSEWHERE", "HOLDS", "MEMORY", "PARTS", "Copies", "Part"]
