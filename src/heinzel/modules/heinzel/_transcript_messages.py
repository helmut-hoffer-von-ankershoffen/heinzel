"""What the Heinzels wrote to each other, for whoever looks up what was said (ADR 0217, 0222).

A Heinzel finds what it wrote itself and what one of its turns has read, no more: a message that still waits, or whose
words were kept from it because its AI is another company's, is not to be had this way. Another Heinzel's messages are
found too, but for those that may repeat the person's own data.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = ["heinzel.modules.heinzel._message_journal", "heinzel.modules.heinzel._transcript"]

from datetime import UTC
from typing import TYPE_CHECKING

from heinzel.modules.heinzel._message_journal import MessageFacts, MessageJournal, Written
from heinzel.modules.heinzel._transcript import Line

if TYPE_CHECKING:
    from heinzel.modules.heinzel._message_models import Address
    from heinzel.modules.heinzel._session_crud import SessionCrud
    from heinzel.spec._private_data import DataRead


def messages_of(crud: "SessionCrud", session: str, *, own: bool) -> list[Line]:
    """The messages this Heinzel wrote or has read, as lines of its talk; `own`: it asks for its own.

    Raises:
        HeinzelError: If the journal of the messages is damaged: a “no” would not be true then.
    """
    journal = MessageJournal(crud)
    born = crud.repository.control_read(session).events
    facts = journal.facts(born[0].ts.astimezone(UTC) if born else None)  # all there are, however old
    return [
        _line(journal, facts, each, session) for each in facts.about(("", session)) if _knows(facts, each, session, own)
    ]


def _knows(facts: MessageFacts, written: Written, session: str, own: bool) -> bool:
    if written.kind != "message" or (written.mark is not None and not own):
        return False
    read = facts.reached[written.key].get(("", session))
    return written.is_by(("", session)) or (read is not None and read.state == "read")


def _line(journal: MessageJournal, facts: MessageFacts, written: Written, session: str) -> Line:
    """The message as a line. Whatever another one wrote is somebody else's words to whoever reads it here."""
    mine = written.is_by(("", session))
    private: tuple[DataRead, ...] = () if written.mark is None else (*written.mark.kinds,) or ("heard",)
    return Line(
        written.event,
        "heinzel" if written.by is not None else "person",
        private=private,
        places=("",) if written.mark is not None and written.mark.connector else (),
        stranger=written.chain.outside or not (mine or written.by is None),
        message=written.key,
        between=f"from {_name(written.by)} to {', '.join(_name(each) for each in written.to)}",
        words=journal.message(facts, written).text or None,
    )


def _name(address: "Address | None") -> str:
    if address is None:
        return "your person"
    return f"{address.name} in {address.workspace_name}" if address.workspace_name else address.name


__all__ = ["messages_of"]
