"""The messages a Heinzel wrote and got come along when it moves, the unread ones too (ADR 0225).

A message names people by the workspace they live in, as it is seen from where it stands. So on arrival every address is
turned round: who lived beside this Heinzel now lives in the other workspace, and who lived over there lives here.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = ["heinzel.modules.heinzel._message_journal"]

from pathlib import Path
from typing import TYPE_CHECKING

from pydantic import ValidationError

from heinzel import HeinzelError
from heinzel.modules.heinzel._message_journal import MessageJournal
from heinzel.modules.heinzel._message_models import Address, HeinzelMessage

if TYPE_CHECKING:
    from heinzel.modules.heinzel._session_crud import SessionCrud


class Letters:
    """What a Heinzel wrote to others and got from them."""

    def __init__(self, crud: "SessionCrud") -> None:
        """Keep the owner's messages."""
        self._journal = MessageJournal(crud)

    def of(self, heinzel: str) -> dict[str, bytes]:
        """All that is by it or for it, by the name each travels under."""
        facts = self._journal.facts()
        found = (self._journal.message(facts, each) for each in facts.written.values() if each.is_about(heinzel))
        return {f"{each.message_id}.json": each.model_dump_json().encode() for each in found}

    def check(self, heinzel: str, folder: Path) -> None:
        """Look at each before anything is kept.

        Raises:
            HeinzelError: If one is no message of this Heinzel.
        """
        for path, each in self._came(folder):
            ends = [*each.to, *([each.by] if each.by is not None else [])]
            if path.stem != each.message_id or ("", heinzel) not in {one.place for one in ends}:
                msg = "One of its messages is not what it should be"
                raise HeinzelError(msg)

    @staticmethod
    def _came(folder: Path) -> list[tuple[Path, HeinzelMessage]]:
        found = list[tuple[Path, HeinzelMessage]]()
        for path in sorted((folder / "message").glob("*.json")):
            try:
                found.append((path, HeinzelMessage.model_validate_json(path.read_bytes())))
            except ValidationError:
                msg = "One of its messages is not what it should be"
                raise HeinzelError(msg) from None
        return sorted(found, key=lambda each: (each[1].at, each[1].message_id))

    def bring(self, move: str, heinzel: str, connection: str, home: str, folder: Path) -> None:
        """Keep them here, seen from here. Done before, it changes nothing."""

        def seen(each: Address) -> Address:
            if each.heinzel == heinzel or each.workspace == connection:
                return each.model_copy(update={"workspace": "", "workspace_name": ""})
            return each.model_copy(update={"workspace": connection, "workspace_name": home}) if each.here else each

        def turned(each: HeinzelMessage) -> HeinzelMessage:
            reached = [
                one.model_copy(update={"to": (to := seen(one.to)), "state": _now(one.state, here=to.here)})
                for one in each.reached
            ]
            return each.model_copy(
                update={
                    "by": seen(each.by) if each.by is not None else None,
                    "to": [*map(seen, each.to)],
                    "reached": reached,
                    "written_in": connection,
                }
            )

        self._journal.moved(move, heinzel, connection, "", "")
        self._journal.bring_along(heinzel, [turned(each) for _, each in self._came(folder)])

    def leave(self, move: str, heinzel: str, connection: str, name: str) -> None:
        """Let what is by it or for it here lead to where it lives now."""
        self._journal.moved(move, heinzel, "", connection, name)


def _now(state: str, *, here: bool) -> str:
    """What waited to go to somebody who lives here has arrived with that."""
    return "arrived" if here and state in {"sent", "not-delivered-yet"} else state


__all__ = ["Letters"]
