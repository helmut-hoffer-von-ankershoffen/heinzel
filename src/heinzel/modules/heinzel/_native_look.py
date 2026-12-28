"""A press that has hz look again: the readings of a card that have a yes to be repeated, each once (ADR 0249).

It is the same call the background service repeats, with the same checks and no rights of a turn; no rule is looked at,
and nobody is told anything.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._artifact_journal",
    "heinzel.modules.heinzel._artifact_memory",
    "heinzel.modules.heinzel._artifact_reading",
    "heinzel.modules.heinzel._session_crud",
]

from datetime import UTC, datetime
from typing import TYPE_CHECKING

from heinzel.modules.heinzel._artifact_journal import ArtifactJournal, Kept
from heinzel.modules.heinzel._artifact_memory import Remembered, failed, recall, remember
from heinzel.modules.heinzel._artifact_models import Page, Read
from heinzel.modules.heinzel._artifact_reading import NotReadError, Reading, digest
from heinzel.modules.heinzel._session_crud import SessionCrud

if TYPE_CHECKING:
    from heinzel.kernel import Kernel


def look_again(kernel: "Kernel", crud: SessionCrud, session: str, kept: Kept) -> None:
    """Read again what may be repeated, and keep what came; a look that fails leaves the last values with their time."""
    page, state = kept.artifact.shows, kernel.settings.state_dir
    if not isinstance(page, Page):
        return
    before, looks = recall(state, kept.artifact.artifact_id).values, dict[str, Remembered]()
    for each in page.data:
        if each.read is not None and each.read.every is not None and not each.read.asks:
            looks[each.name] = _look(kernel, crud, session, each.read, before.get(each.name))
    with crud.repository.control_writer(session):  # it took a while: what was changed meanwhile keeps its own values
        still = next(
            (e for e in ArtifactJournal(crud).kept(session) if e.artifact.artifact_id == kept.artifact.artifact_id),
            None,
        )
        if still is None or not isinstance(now := still.artifact.shows, Page):
            return
        same = {each.name: digest(each.read) for each in now.data if each.read is not None}
        memory = recall(state, kept.artifact.artifact_id)
        fresh = {name: each for name, each in looks.items() if each.digest == same.get(name)}
        remember(state, kept.artifact.artifact_id, memory.model_copy(update={"values": memory.values | fresh}))


def _look(kernel: "Kernel", crud: SessionCrud, session: str, read: Read, before: Remembered | None) -> Remembered:
    now = datetime.now(UTC)
    try:
        got = Reading(kernel, crud, session).now(read, again=True)
    except NotReadError as exc:
        return failed(before, digest(read), str(exc), now)
    return Remembered(
        rows=got.rows,
        as_of=got.as_of,
        digest=digest(read),
        whole=got.whole,
        private=got.private,
        foreign=got.foreign,
        looked=now,
    )


__all__ = ["look_again"]
