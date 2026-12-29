"""What hz writes down about a turn's tools, and whose turn it is: names and outcomes, never arguments or results.

Beside a name stands the id the model gave the call (`_call_id`); what went in is only in the copy of the turn.
Of what a step made it writes the name only (`_turn_done`).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._call_id",
    "heinzel.modules.heinzel._not_done",
    "heinzel.modules.heinzel._turn_done",
]

from typing import TYPE_CHECKING, Final

from pydantic import JsonValue, TypeAdapter

from heinzel import HeinzelError
from heinzel.modules.heinzel._call_id import call_id
from heinzel.modules.heinzel._job_tools import JobTools
from heinzel.modules.heinzel._not_done import reason
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._turn_done import subject_of

if TYPE_CHECKING:
    from heinzel.modules.heinzel._search import TurnSearch

_JSON = TypeAdapter(dict[str, JsonValue])
_PAGE: Final = "web:fetch"
_FOUND: Final = {"message:send": "written_to", "run": "changed"}
"""Where a turn's tools keep whom a message went to and which files a command changed."""


class TurnRecords:
    """The part of a turn that keeps its tool events in the control journal of the owner."""

    def __init__(self, crud: SessionCrud, search: "TurnSearch | None" = None) -> None:
        """`search`: what the turn may look up in the web (ADR 0213)."""
        self._crud, self._search = crud, search
        self._owner = crud.repository.principal_id

    def _searched(self) -> bool:
        """Whether results of a search are in the talk by now: nobody may keep those, so no copy of it is (ADR 0226)."""
        return self._search is not None and bool(self._search.searched)

    def _check_owner(self) -> None:
        if self._crud.repository.principal_id != self._owner:
            msg = "This turn belongs to a different authenticated owner"
            raise HeinzelError(msg)

    def _job_step(  # noqa: PLR0913, PLR0917 - whose turn, and the call
        self, session: str, turn: str, call: int, tools: JobTools, name: str, arguments: dict[str, JsonValue]
    ) -> str:
        """One call of a job's tool; what is wrong with it is about the model's own words, so it hears that."""
        site, begun = _begins(tools, name, arguments)
        self._event(session, turn, call, name, "requested", site, more=call_id() | begun)
        found = _FOUND.get(name.replace("_", ":", 1), "")
        if found:  # what the call before did is not what this one does, which may do nothing
            setattr(tools, found, [])
        _on_a_card(tools)  # what the call before did is not what this one does
        try:
            result = tools.dispatch(name, _JSON.validate_python(arguments, strict=True))
        except HeinzelError as exc:
            self._event(session, turn, call, name, "denied", _where(tools, name), more=reason(exc))
            return f"Not done: {exc}"
        # What counted at once is called so in the record: it does not wait on a card (`_crew_tools`).
        done = getattr(tools, "recorded", {}).get(name, name)
        known: list[str] = getattr(tools, found, []) if found else []
        about = _where(tools, name) or subject_of(name, arguments, result, known)
        more: dict[str, JsonValue] = {"proposed": True} if _on_a_card(tools) else {}
        more |= getattr(tools, "went", {}) if _runs(name) else {}
        self._event(session, turn, call, done, "completed", about, more=more)
        return result

    def _direct_event(  # noqa: PLR0913, PLR0917 - one record's own fields
        self, session: str, turn: str, call: int, name: str, status: str, about: str = "", *, looks: bool = False
    ) -> None:
        """Record one direct tool call's activity name and outcome, never its arguments or result (ADR 0162).

        `about` is what a tool search was for, or which server's tool was used, in a few words (ADR 0215).
        `looks`: the tool says of itself that it only reads, so nothing happens twice when the turn goes on (ADR 0157).
        """
        self._check_owner()
        # What only waits for approval has the status every version knows, and says so beside it.
        data: dict[str, JsonValue] = {"tool": name, "status": status, **call_id()}
        if status == "proposed":
            data |= {"status": "completed", "proposed": True}
        if about:
            data["about"] = about
        if looks:
            data["looks"] = True
        with self._crud.repository.control_writer(session) as writer:
            writer.append(
                "interactive.tool",
                key=f"{turn}-direct-{call}-{'completed' if status == 'proposed' else status}",
                turn=turn,
                data=data,
            )

    def _event(  # noqa: PLR0913, PLR0917 - one record's own fields
        self,
        session: str,
        turn: str,
        call: int,
        name: str,
        status: str,
        about: str = "",
        *,
        more: "dict[str, JsonValue] | None" = None,
    ) -> None:
        """Record only host-selected tool name and disposition, never arguments or results.

        `about`: the site read, or the name of what was made. `more`: the call's id, how its commands went, or why
        nothing was changed.
        """
        self._check_owner()
        with self._crud.repository.control_writer(session) as writer:
            data: dict[str, JsonValue] = {
                "tool": name,
                "status": status,
                **({"about": about} if about else {}),
                **(more or {}),
            }
            writer.append("interactive.tool", key=f"{turn}-{call}-{status}", turn=turn, data=data)


def _where(tools: "JobTools", name: str) -> str:
    """The site a page was asked for at, also when it was not read."""
    return getattr(tools, "read_where", str)() if name == _PAGE else ""


def _on_a_card(tools: "JobTools") -> bool:
    """Whether the call that has just ended only put something on a card, where it waits for a press."""
    return getattr(tools, "went_on_card", bool)()


def _runs(name: str) -> bool:
    return name == "run"


def _begins(tools: "JobTools", name: str, arguments: dict[str, JsonValue]) -> "tuple[str, dict[str, JsonValue]]":
    """What the line of now can say while the call runs: the site of a page, and how many commands there are."""
    if name.replace("_", ":", 1) == _PAGE:
        ahead = getattr(tools, "reads_next", None)
        return ahead(arguments.get("address")) if ahead is not None else "", {}
    commands = arguments.get("commands") if _runs(name) else None
    return "", {"commands": len(commands)} if isinstance(commands, list) and len(commands) > 1 else {}
