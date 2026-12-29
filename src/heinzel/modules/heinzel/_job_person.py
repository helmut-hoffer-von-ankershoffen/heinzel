"""A folder needs the person themself: whether it can be asked for, what they confirm, what they hear (ADR 0199).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._commands",
    "heinzel.modules.heinzel._folder_records",
    "heinzel.modules.heinzel._folder_space",
    "heinzel.modules.heinzel._job_folder",
    "heinzel.modules.heinzel._job_journal",
    "heinzel.modules.heinzel._job_seen",
    "heinzel.modules.heinzel._job_setup",
    "heinzel.modules.heinzel._notice_identity",
    "heinzel.modules.heinzel._notice_sender",
    "heinzel.modules.heinzel._shared_space",
]

import hashlib
import json
from pathlib import Path
from typing import Final

from heinzel import HeinzelError, Kernel, NoticeKind, Notifications
from heinzel.modules.heinzel._commands import FLAG, NETWORK, Commands
from heinzel.modules.heinzel._folder_records import BY_MACOS, FOLDER_TOLD
from heinzel.modules.heinzel._folder_space import problem
from heinzel.modules.heinzel._job_folder import folder_asked, folder_of
from heinzel.modules.heinzel._job_journal import JobJournal
from heinzel.modules.heinzel._job_models import Access, HeinzelAsk, HeinzelJob, MayFolder
from heinzel.modules.heinzel._job_seen import placed
from heinzel.modules.heinzel._job_setup import setup_lines, setup_of
from heinzel.modules.heinzel._notice_identity import notice_helper
from heinzel.modules.heinzel._notice_sender import emitter
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._shared_space import shared_folder
from heinzel.services.core._person_here import PersonHere
from heinzel.services.core._user_features import users_feature_enabled

_TOLD_HERE: Final = (
    "New here: this Heinzel {does}. No notification went out, so it stands in this report. If you "
    "did not want this, take the folder back on its page."
)
_NAME: Final = 40
_FOLDER: Final = 90
_QUOTES: Final = dict.fromkeys(map(ord, '“”„‟"«»'))
_LIES: Final = (
    "The name of this folder has quotes or invisible signs in it, so it could say something else than where the folder "
    "is; rename it first"
)
OFF: Final = (
    "Commands are switched off on this Mac; switch them on in Settings, Heinzels, and a Heinzel can use a folder"
)
OFFLINE: Final = "Web access for commands is switched off on this Mac, so a Heinzel can only rehearse in a folder"


def short_folder(folder: str) -> str:
    """The folder as its person knows it, with `~` for home; a very long one keeps its beginning and its end."""
    home = str(Path.home())
    said = f"~{folder.removeprefix(home)}" if folder == home or folder.startswith(f"{home}/") else folder
    return said if len(said) <= _FOLDER else f"{said[: _FOLDER // 2]} … {said[-_FOLDER // 2 :]}"


def _lies(folder: str) -> bool:
    """Whether a folder's name could end its quotes, or hold signs that hide, turn or break the words after it."""
    return not folder.isprintable() or folder != folder.translate(_QUOTES)


def sentence(name: str, may: MayFolder) -> str:
    """What the Mac says after "is trying to": hz's own words, in which no name can close its quotes and go on.

    Raises:
        HeinzelError: If the folder's name could say something else than where it is. It is not shown in another way,
            for the person confirms this one folder.
    """
    if _lies(may.folder):
        raise HeinzelError(_LIES)
    seen = "".join(sign for sign in " ".join(name.translate(_QUOTES).split()) if sign.isprintable())
    called = " ".join(seen.split())
    called = called if len(called) <= _NAME else f"{called[:_NAME]} …"
    how = "rehearse by itself in a copy of" if may.rehearsal else "work by itself, with your rights and internet, in"
    return f"let “{called}” {how} the folder “{short_folder(may.folder)}”"


def folders_here(kernel: Kernel) -> bool:
    """Whether a Heinzel can work in a folder here: commands are on, there is a fence, and the person can be asked."""
    if not (kernel.provides(SessionCrud) and kernel.provides(PersonHere)):
        return False
    return Commands.able(kernel, kernel.resolve(SessionCrud)) and not kernel.resolve(PersonHere).missing()


def unable_now(kernel: Kernel, may: MayFolder) -> str:
    """Why no Heinzel can work in this folder now, in plain words; empty when one can. Each run asks it again."""
    if not users_feature_enabled(FLAG):
        return OFF
    if not may.rehearsal and not users_feature_enabled(NETWORK):
        return OFFLINE
    if not Commands.possible(kernel, kernel.resolve(SessionCrud)):
        return "Commands need the fence of macOS, and the owner of this hz"
    settings = kernel.settings
    return problem(may.folder, (settings.state_dir, settings.data_dir, shared_folder(settings)))


def folder_unable(kernel: Kernel, may: MayFolder) -> str:
    """Why no Heinzel can be given this folder here now, in plain words; empty when one can.

    It looks at the real place a link leads to, for that is what the person will read and approve.
    """
    place = folder_of(placed(Access(may=[may]))) or may
    return _LIES if _lies(place.folder) else kernel.resolve(PersonHere).missing() or unable_now(kernel, place)


def ask_yourself(crud: SessionCrud, person: PersonHere, session: str, ask_id: str, digest: str) -> str:
    """Ask the person themself when this yes lets a Heinzel work in a folder; how they were asked, else nothing.

    A question that is answered already is not asked again: `JobJournal.answer` only finishes what that yes began.

    Raises:
        HeinzelError: If they did not confirm it or can't be asked, or the question is not open or has another text.
    """
    journal = JobJournal(crud)
    if journal.answered(session, ask_id):
        return ""
    ask = journal.open_ask(session, ask_id, digest)
    if (may := folder_asked(ask)) is None:
        return ""
    name = ask.heinzel.name if ask.heinzel is not None else crud.snapshot(session, limit=1).name
    person.confirm(sentence(name, may))
    return BY_MACOS


def problem_of(ask: HeinzelAsk, person: PersonHere) -> str | None:
    """Why nobody could confirm this question here, on the card before the press."""
    return f"{why}, and a folder needs that" if folder_asked(ask) and (why := person.missing()) else None


def tell_of_folder(  # noqa: PLR0913, PLR0917 - whose run it is, and what it may do
    crud: SessionCrud, notifications: Notifications, session: str, job: HeinzelJob, may: MayFolder, yes: str
) -> str:
    """Tell the person once that this Heinzel works in a folder now: for each yes, and for all new words a run hears.

    The process of the run says it, not the one that took the yes, so that a yes or an order nobody gave is seen. It
    comes at once, also at night. When no notification goes out, the answer is what the run's report says instead.
    """
    fixed = setup_lines(setup_of(job))  # also orders: the command asked first runs in the folder
    heard = json.dumps([yes, JobJournal(crud).standing(session).role, job.job_id, job.title, job.task, *fixed])
    order = hashlib.sha256(heard.encode()).hexdigest()[:32]
    if any(e.kind == FOLDER_TOLD and e.key == order for e in crud.repository.control_read(session).events):
        return ""
    helper = notice_helper(crud, session, "it works in a folder")
    called, folder = helper.name if helper is not None else "A Heinzel", short_folder(may.folder)
    does, rights = f"works by itself in {folder}", "It has your rights there, and internet"
    if may.rehearsal:
        does, rights = f"rehearses in a copy of {folder}", "The folder stays as it is"
    sent = emitter(notifications, order=f"{session}:{order}")(
        NoticeKind.HEINZEL,
        f"{called} {'rehearses in a copy of a folder' if may.rehearsal else 'works in a folder by itself'}",
        f"“{job.title}” in {folder}. {rights}. If you did not want this, take the folder back on its page.",
        route=f"/heinzel?chat={session}",
        command="hz heinzel sessions",
        key=f"heinzel-folder:{order}",
        helper=helper,
    )
    with crud.repository.control_writer(session) as writer:
        writer.append(FOLDER_TOLD, key=order, data={"job_id": job.job_id, "sent": bool(sent)})
    return "" if sent else _TOLD_HERE.format(does=does)


__all__ = [
    "ask_yourself",
    "folder_unable",
    "folders_here",
    "problem_of",
    "sentence",
    "short_folder",
    "tell_of_folder",
    "unable_now",
]
