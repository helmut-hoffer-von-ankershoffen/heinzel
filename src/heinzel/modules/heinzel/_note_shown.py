"""The notes as their person sees them in the app: a list, one of them with its links, and all as a graph (ADR 0218).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._note_files",
    "heinzel.modules.heinzel._note_folder",
    "heinzel.modules.heinzel._note_head",
    "heinzel.modules.heinzel._note_index",
    "heinzel.modules.heinzel._note_profile",
    "heinzel.modules.heinzel._note_text",
]

from collections import Counter
from typing import TYPE_CHECKING, Final

from heinzel import HeinzelError
from heinzel.modules.heinzel._note_files import files_of
from heinzel.modules.heinzel._note_folder import TRASH
from heinzel.modules.heinzel._note_head import by_hand, facts_in, said_beside
from heinzel.modules.heinzel._note_index import PERSON, Leads
from heinzel.modules.heinzel._note_models import (
    Note,
    NoteEdge,
    NoteGraph,
    NoteLink,
    NoteList,
    NoteNode,
    NotePlace,
    NoteRow,
    NoteTag,
    TagJoin,
)
from heinzel.modules.heinzel._note_profile import in_parts
from heinzel.modules.heinzel._note_standing import NoteCheck, NoteSource, NoteStanding
from heinzel.modules.heinzel._note_text import key_of, words_of

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from datetime import datetime

    from heinzel.modules.heinzel._note_book import NoteBook, Open
    from heinzel.modules.heinzel._note_index import Indexed, Look

MISSING: Final = "missing:"
"""In front of the title of a note in the graph that nobody has written yet."""


def row(book: "NoteBook", note: "Indexed", links: int, away: bool = False) -> NoteRow:
    """A note in a list."""
    return NoteRow(
        note=note.note,
        kind=note.kind,
        title=note.title,
        workspace=note.workspace,
        mine=note.workspace == book.folder.own,
        file=note.path,
        begins=note.begins,
        tags=note.tags,
        by=note.by,
        at=note.at,
        links=links,
        mark=note.mark,
        heinzel=note.about if note.about not in {"", PERSON} else None,
        away=note.at if away else None,
    )


def listed(  # noqa: PLR0913 - each is one way to ask for less
    book: "NoteBook",
    *,
    words: str = "",
    tag: str = "",
    kind: str = "",
    workspace: str = "",
    turn: str = "",
    away: bool = False,
    offset: int = 0,
    limit: int = 50,
    joins: "Sequence[TagJoin]" = (),
) -> NoteList:
    """The notes that fit, or what lies in the trash; `joins`: the tags that were made one."""
    with book.looking() as look:
        asked = words_of(words) or words.casefold().split()
        if away:
            there = [each.note for _, each in book.trash()]
            there = [note for note in there if all(word in _said(note) for word in asked)]
            found, notes, links = len(there), there[offset : offset + limit], dict[int, int]()
        else:
            found, hits = look.search(
                asked,
                tag=tag.casefold().lstrip("#"),
                kind=kind,
                workspace=workspace,
                turn=turn,
                begin=offset,
                limit=limit,
            )
            notes = [hit.note for hit in hits]
            links = look.how_many_links(notes)
        return NoteList(
            folder=str(book.folder.root),
            workspace=book.folder.own,
            kept=look.kept,
            found=found,
            notes=[row(book, note, links.get(note.id, 0), away) for note in notes],
            tags=[NoteTag(tag=tag, notes=len(its), by=_writers(its)) for tag, its in look.tags().items()],
            workspaces=[NotePlace(workspace=name, notes=count) for name, count in look.workspaces()],
            unread=look.unread(),
            called_as_lists=look.called_as_lists(by_hand=True),
            joins=[*joins],
        )


def _said(note: "Indexed") -> str:
    return f"{note.title} {' '.join(note.tags)} {note.begins}".casefold()


def _writers(notes: "Sequence[Indexed]") -> list[str]:
    from heinzel.modules.heinzel._note_said import who  # noqa: PLC0415 - the tools and the app name them alike

    return who(notes)


def shown(book: "NoteBook", note: str, number: int | None = None) -> Note:
    """One note, also one in the trash; `number`: with the text of an older version.

    Raises:
        HeinzelError: If there is none, or no such version.
    """
    with book.looking() as look:
        there = look.by_id(note) or look.titled(note)
        if there is None:
            gone = next((each for _, each in book.trash() if note in {each.note.note, each.note.title}), None)
            if gone is None:
                msg = "There is no such note any more"
                raise HeinzelError(msg)
            return _whole(book, look, gone, number, away=True)
        return _whole(book, look, book.opened(there), number, away=False)


def _whole(book: "NoteBook", look: "Look", opened: "Open", number: int | None, *, away: bool) -> Note:
    note = opened.note
    to, back = ([], []) if away else (look.links_to(note), look.linked_from(note))
    kept = book.versions.all(note.note) if note.workspace == book.folder.own else []
    text = opened.text
    if number is not None:
        old = next((each for each in kept if each.number == number), None)
        if old is None:
            msg = f"There is no version {number} of this note any more"
            raise HeinzelError(msg)
        text = old.text
    gone = {key_of(each.note.title): each.note.at for _, each in reversed(book.trash())} if to else {}
    mine = note.workspace == book.folder.own and not away
    return Note(
        row=row(book, note, len(to) + len(back), away),
        version=opened.version,
        text=text,
        head=said_beside(opened.head),
        standing=_standing(look, opened),
        links_to=[_link(each).model_copy(update={"deleted": _deleted(each, gone)}) for each in to],
        files=files_of(
            book.kernel,
            book.folder.root,
            text,
            note.folder.removeprefix(f"{TRASH}/"),
            mine=note.workspace == book.folder.own,
        ),
        linked_from=[_link(each) for each in back],
        versions=[each.seen() for each in reversed(kept)],
        sections=in_parts(text) if note.about not in {"", PERSON} else [],
        can_undo=mine and bool(kept) and not by_hand(opened.head, opened.text) and _takes_back(book, look, note),
        shown=number,
    )


def _takes_back(book: "NoteBook", look: "Look", note: "Indexed") -> bool:
    """Whether its last change can be taken back here; that of the profile may be one of another Mac."""
    if note.about != PERSON:
        return True
    from heinzel.modules.heinzel._person_profile import last_change  # noqa: PLC0415 - only for this one note

    return last_change(book, look) is not None


def _standing(look: "Look", opened: "Open") -> NoteStanding:
    """How far a note holds, worked out by the rules of the format."""
    note, head = opened.note, opened.head
    facts = facts_in(head, note.at if by_hand(head, opened.text) else None)
    current, instead = set(facts.current), look.instead(note)
    checks = sorted(
        ((at, each) for each in facts.checks if (at := each.moment)), key=lambda each: each[0], reverse=True
    )
    return NoteStanding(
        status=facts.status,
        fresh=facts.fresh(),
        stale_after=facts.stale_after,
        instead=_link(Leads(instead.title, instead, "")) if instead is not None else None,
        tier=facts.tier,
        checks=[NoteCheck(by=each.by, person=each.human, at=at, current=each in current) for at, each in checks],
        sources=[
            NoteSource(
                resource=each.resource,
                id=each.id,
                title=each.title,
                author=each.author,
                last_modified=each.last_modified,
            )
            for each in facts.sources
        ],
    )


def _deleted(link: "Leads", gone: "Mapping[str, datetime]") -> "datetime | None":
    return gone.get(key_of(link.title)) if link.note is None else None


def _link(link: "Leads") -> NoteLink:
    note = link.note
    return NoteLink(
        title=note.title if note is not None else link.title,
        note=note.note if note is not None else None,
        workspace=note.workspace if note is not None else "",
        around=link.around,
    )


def graph(  # noqa: PLR0913 - each is one way to ask for less
    book: "NoteBook", *, note: str = "", steps: int = 2, workspace: str = "", tag: str = "", limit: int = 300
) -> NoteGraph:
    """The notes and their links: all of them, or those around one; the ones with the most links have room first."""
    with book.looking() as look:
        middle = book.open(look, note).note if note else None
        away = look.around(middle, steps) if middle is not None else None
        notes = {each.id: each for each in look.all()}
        fits = {
            each.id
            for each in notes.values()
            if (away is None or each.id in away or each is notes.get(middle.id if middle else 0))
            and (not workspace or each.workspace == workspace)
            and (not tag or tag in each.tags)
        }
        edges = [(start, end, title) for start, end, title in look.edges() if start.id in fits]
    count = Counter[int]()
    for start, end, _ in edges:
        count[start.id] += 1
        if end is not None:
            count[end.id] += 1
    first = middle.id if middle is not None else 0
    order = sorted(fits, key=lambda each: (each != first, -count[each], -notes[each].at.timestamp()))
    kept = set(order[:limit])
    nodes = [
        NoteNode(
            id=notes[each].note,
            title=notes[each].title,
            kind=notes[each].kind,
            workspace=notes[each].workspace,
            tags=notes[each].tags,
            links=count[each],
            steps=None if away is None else 0 if each == first else away[each][1],
        )
        for each in order[:limit]
    ]
    lines, missing = dict[tuple[str, str], None](), Counter[str]()
    titles = dict[str, str]()
    for start, end, title in edges:
        if start.id in kept and (end is None or end.id in kept):
            target = end.note if end is not None else f"{MISSING}{key_of(title)}"
            lines[start.note, target] = None
            if end is None:
                missing[target] += 1
                titles.setdefault(target, title)
    nodes += [NoteNode(id=key, title=titles[key], missing=True, links=times) for key, times in missing.items()]
    return NoteGraph(
        nodes=nodes,
        edges=[NoteEdge(source=source, target=target) for source, target in lines],
        kept=len(notes),
        left_out=len(fits) - len(kept),
    )
