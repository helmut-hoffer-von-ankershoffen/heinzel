"""The skills as their person sees them in the app: the list, who uses which, and one with all it says (ADR 0237).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._job_journal",
    "heinzel.modules.heinzel._other_heinzels",
    "heinzel.modules.heinzel._own_journal",
    "heinzel.modules.heinzel._skill_between",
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
from heinzel.modules.heinzel._skill_models import HeinzelSkills, SkillRow, SkillShown, SkillUse, SkillUser
from heinzel.modules.heinzel._skill_shelf import IN_TRASH, Known, SkillShelf
from heinzel.modules.heinzel._skill_text import needs_in, taken_apart, title_of
from heinzel.spec._skill_declarations import SKILL_FILE, Skills

if TYPE_CHECKING:
    from heinzel import Kernel
    from heinzel.modules.heinzel._other_heinzels import Living
    from heinzel.modules.heinzel._session_crud import SessionCrud
    from heinzel.modules.heinzel._skill_folder import Contents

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
            is_off = one.session in off
            user = SkillUser(heinzel=one.session, name=one.name, times=len(mine), last=last, jobs=jobs, off=is_off)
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
        workspace=known.came,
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


def listed(kernel: "Kernel", crud: "SessionCrud", shelf: SkillShelf, *, away: bool, heinzel: str) -> HeinzelSkills:
    """All skills, those that wait first; or those in the trash. `heinzel`: only those this one can use or used."""
    every = [each for each in shelf.all() if (each.state == "retired") is away]
    uses, off = (shelf.uses(), shelf.off()) if every else (dict[str, list[SkillUse]](), dict[str, set[str]]())
    living = Others(JobJournal(crud), "").living() if every else []
    of = _jobs_of(crud, shelf)
    rows = [_row(each, uses.get(each.id, ()), off.get(each.id, set()), living, of) for each in every]
    if not away and kernel.provides(Skills):
        rows += _comes_with(kernel.resolve(Skills), {each.name for each in rows})
    if heinzel:
        rows = [each for each in rows if each.state == "on"]
    if not away and (leaving := SkillsBetween(kernel).leaving()):
        macs = {each.name: leaving[each.id] for each in every if each.id in leaving}
        rows = [each.model_copy(update={"leaving": macs.get(each.name, "")}) for each in rows]
    rows.sort(key=lambda each: (each.state != "waits", each.name))
    return HeinzelSkills(skills=rows, folder=str(shelf.folder.root), problems=[] if away else shelf.problems())


def _comes_with(service: Skills, hidden: set[str]) -> list[SkillRow]:
    """Those a plugin or a team brings, which are only read here."""
    return [
        SkillRow(
            name=each.name,
            title=title_of(each.name),
            description=each.description,
            state="on",
            comes_with=(each.module or "").partition(".")[0] or "hz",
            files=each.files,
        )
        for each in service.index(service.chat_allowed())
        if each.source not in {"core", "personal"} and each.name not in hidden
    ]


def shown(crud: "SessionCrud", shelf: SkillShelf, known: Known, number: int | None = None) -> SkillShown:
    """One skill with all it says; `number`: with the text of that version."""
    opened = shelf.open(known) if number is None else shelf.open_version(known, number)
    uses = shelf.uses([known.id]).get(known.id, [])
    row = _row(
        known, uses, shelf.off().get(known.id, set()), Others(JobJournal(crud), "").living(), _jobs_of(crud, shelf)
    )
    return SkillShown(
        **row.model_dump(exclude={"description"}),
        description=opened.text.description,
        text=opened.text.body,
        head=opened.text.shown(),
        texts=opened.texts,
        left_out=list(known.left_out),
        versions=[each.seen() for each in shelf.versions(known)],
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
