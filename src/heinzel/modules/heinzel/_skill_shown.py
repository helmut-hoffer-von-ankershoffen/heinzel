"""The skills as their person sees them in the app: the list, who uses which, and one with all it says (ADR 0237).

From 0.9.99rc88 on, an hz whose files are replaced beneath it may hold an older one of this file in memory (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._job_journal",
    "heinzel.modules.heinzel._other_heinzels",
    "heinzel.modules.heinzel._own_journal",
    "heinzel.modules.heinzel._skill_between",
    "heinzel.modules.heinzel._skill_learn",
    "heinzel.modules.heinzel._skill_made",
    "heinzel.modules.heinzel._skill_text",
]

import contextlib
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from heinzel import HeinzelError
from heinzel.modules.heinzel._job_journal import JobJournal
from heinzel.modules.heinzel._other_heinzels import Others
from heinzel.modules.heinzel._own_journal import OwnJournal
from heinzel.modules.heinzel._skill_between import SkillsBetween
from heinzel.modules.heinzel._skill_learn import learns
from heinzel.modules.heinzel._skill_made import Places
from heinzel.modules.heinzel._skill_models import HeinzelSkills, SkillRow, SkillShown, SkillUse, SkillUser
from heinzel.modules.heinzel._skill_shelf import IN_TRASH, Known, SkillShelf
from heinzel.modules.heinzel._skill_text import needs_in, taken_apart, title_of
from heinzel.spec._skill_declarations import SKILL_FILE, Skills

if TYPE_CHECKING:
    from heinzel import Kernel
    from heinzel.modules.heinzel._other_heinzels import Living
    from heinzel.modules.heinzel._session_crud import SessionCrud
    from heinzel.modules.heinzel._skill_folder import Contents
    from heinzel.modules.heinzel._skill_models import Learns

    type JobsOf = Callable[[Living], list[tuple[str, str]]]

_LAST: int = 20
"""So many uses stand on the page of a skill."""


def _jobs_of(crud: "SessionCrud", shelf: SkillShelf) -> "JobsOf":
    """What of a Heinzel names a skill, with the name of it today: its jobs, and what it set itself."""
    today, own = shelf.now_called(), OwnJournal(crud)

    def of(one: "Living") -> list[tuple[str, str]]:
        named: list[tuple[str, str | None]] = [(each.job.title, getattr(each.job, "skill", None)) for each in one.jobs]
        with contextlib.suppress(HeinzelError, OSError):
            now = datetime.now(UTC)
            going = [each.entry for each in own.kept(one.session) if not each.over(now)]
            named += [(entry.as_job.title, entry.skill) for entry in going]
        return [(title, today.get(skill, skill)) for title, skill in named if skill is not None]

    return of


def _users(
    name: str, uses: Sequence[SkillUse], off: set[str], living: "Sequence[Living]", of: "JobsOf"
) -> list[SkillUser]:
    """Who used a skill, has a job that names it, or is kept from it."""
    found = list[SkillUser]()
    for one in living:
        mine = [each for each in uses if each.heinzel == one.session]
        jobs = [title for title, skill in of(one) if skill == name]
        if mine or jobs or one.session in off:
            last = mine[0].at if mine else None
            runs = [each.went for each in mine if each.job]
            user = SkillUser(
                heinzel=one.session,
                name=one.name,
                times=len(mine),
                last=last,
                jobs=jobs,
                off=one.session in off,
                well=runs.count("well"),
                wrong=runs.count("wrong"),
            )
            found.append(user)
    return found


def _row(known: Known, uses: Sequence[SkillUse], off: set[str], living: "Sequence[Living]", of: "JobsOf") -> SkillRow:
    went = [each.went for each in uses]
    return SkillRow(
        name=known.name,
        title=title_of(known.name),
        description=known.description,
        state=known.state,
        source=known.source,
        workspace=getattr(known, "came", ""),  # as in `_leaving`
        after_reading=known.after_reading,
        by=known.by,
        at=known.at,
        version=known.version,
        files=list(known.files),
        needs=list(known.needs),
        users=_users(known.name, uses, off, living, of),
        times=len(uses),
        well=went.count("well"),
        wrong=went.count("wrong"),
        last=uses[0] if uses else None,
        goes=known.gone + IN_TRASH if known.gone is not None else None,
    )


def _knows_makers() -> bool:
    """Whether the skills in memory can say who made one.

    An hz since 0.9.99rc88 loads this file only when its person opens the page. If its files were replaced before, it
    still holds its older shelf, records and models, and shows what it did until it restarts (ADR 0180).
    """
    return hasattr(SkillShelf, "first_and_last")


def _with_makers(row: SkillRow, shelf: SkillShelf, known: Known, places: Places) -> SkillRow:
    """The same with who made it and who wrote what counts."""
    if not _knows_makers():
        return row
    first, last = shelf.first_and_last(known)
    made = places.of(first) if first is not None else None
    now = made if known.version == 1 else places.of(last) if last is not None else None
    return row.model_copy(update={"made": made, "now": now})


def _leaving(kernel: "Kernel") -> dict[str, str]:
    """What was deleted on another Mac and waits here; an older shelf in memory knows no other Mac (ADR 0180)."""
    return SkillsBetween(kernel).leaving() if hasattr(Known, "came") else {}


def _learns(crud: "SessionCrud", heinzel: str) -> "Learns":
    try:
        return learns(crud, heinzel)
    except (HeinzelError, OSError, ValueError):
        return learns(crud, "")


def listed(kernel: "Kernel", crud: "SessionCrud", shelf: SkillShelf, *, away: bool, heinzel: str) -> HeinzelSkills:
    """All skills, those that wait first; or those in the trash. `heinzel`: for this one, with what it is told."""
    every = [each for each in shelf.all() if (each.state == "retired") is away]
    uses, off = (shelf.uses(), shelf.off()) if every else (dict[str, list[SkillUse]](), dict[str, set[str]]())
    living = Others(JobJournal(crud), "").living() if every else []
    of = _jobs_of(crud, shelf)
    places = Places(crud)
    rows = [
        _with_makers(_row(each, uses.get(each.id, ()), off.get(each.id, set()), living, of), shelf, each, places)
        for each in every
    ]
    if not away and kernel.provides(Skills):
        rows += _comes_with(kernel.resolve(Skills), {each.name for each in rows})
    if not away and (leaving := _leaving(kernel)):
        macs = {each.name: leaving[each.id] for each in every if each.id in leaving}
        rows = [each.model_copy(update={"leaving": macs.get(each.name, "")}) for each in rows]
    rows.sort(key=lambda each: (each.state != "waits", each.name))
    return HeinzelSkills(
        skills=rows,
        folder=str(shelf.folder.root),
        problems=[] if away else shelf.problems(),
        learns=_learns(crud, heinzel),
    )


def _comes_with(service: Skills, hidden: set[str]) -> list[SkillRow]:
    """Those a plugin, a team or the person's own skill folder brings, which are only read here."""
    return [
        SkillRow(
            name=each.name,
            title=title_of(each.name),
            description=each.description,
            state="on",
            comes_with="personal" if each.source == "personal" else (each.module or "").partition(".")[0] or "hz",
            files=each.files,
        )
        for each in service.index(service.chat_allowed())
        if each.source != "core" and each.name not in hidden
    ]


def shown(crud: "SessionCrud", shelf: SkillShelf, known: Known, number: int | None = None) -> SkillShown:
    """One skill with all it says; `number`: with the text of that version."""
    opened = shelf.open(known) if number is None else shelf.open_version(known, number)
    uses = shelf.uses([known.id]).get(known.id, [])
    row = _row(
        known, uses, shelf.off().get(known.id, set()), Others(JobJournal(crud), "").living(), _jobs_of(crud, shelf)
    )
    places = Places(crud)
    return SkillShown(
        **_with_makers(row, shelf, known, places).model_dump(exclude={"description"}),
        description=opened.text.description,
        text=opened.text.body,
        head=opened.text.shown(),
        texts=opened.texts,
        left_out=list(known.left_out),
        versions=[places.of(each) if _knows_makers() else each.seen() for each in shelf.versions(known)],
        uses=uses[:_LAST],
        print=known.print,
        folder=str(shelf.folder.root / known.name),
    )


def before_it_comes(name: str, contents: "Contents", source: str, seen: str) -> SkillShown:
    """A skill somebody would bring in, whole, as nothing of it is here yet."""
    text = taken_apart(contents.texts[SKILL_FILE])
    texts = {path: each for path, each in sorted(contents.texts.items()) if path != SKILL_FILE}
    return SkillShown(
        name=name,
        title=title_of(name),
        description=text.description,
        state="waits",
        source=source,
        files=list(texts),
        needs=needs_in(text.head, list(texts)),
        text=text.body,
        head=text.shown(),
        texts=texts,
        left_out=contents.left_out,
        print=seen,
    )


__all__ = ["before_it_comes", "listed", "shown"]
