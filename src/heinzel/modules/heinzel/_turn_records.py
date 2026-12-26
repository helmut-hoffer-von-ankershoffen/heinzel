"""What hz writes down about a turn's tools, and whose turn it is: names and outcomes, never arguments or results.

A file of its own, which no published hz has loaded (ADR 0180).
"""

from pydantic import JsonValue, TypeAdapter

from heinzel import HeinzelError
from heinzel.modules.heinzel._job_tools import JobTools
from heinzel.modules.heinzel._session_crud import SessionCrud

_JSON = TypeAdapter(dict[str, JsonValue])


class TurnRecords:
    """The part of a turn that keeps its tool events in the control journal of the owner."""

    def __init__(self, crud: SessionCrud) -> None:
        self._crud = crud
        self._owner = crud.repository.principal_id

    def _check_owner(self) -> None:
        if self._crud.repository.principal_id != self._owner:
            msg = "This turn belongs to a different authenticated owner"
            raise HeinzelError(msg)

    def _job_step(  # noqa: PLR0913, PLR0917 - whose turn, and the call
        self, session: str, turn: str, call: int, tools: JobTools, name: str, arguments: dict[str, JsonValue]
    ) -> str:
        """One call of a job's tool; what is wrong with it is about the model's own words, so it hears that."""
        self._event(session, turn, call, name, "requested")
        try:
            result = tools.dispatch(name, _JSON.validate_python(arguments, strict=True))
        except HeinzelError as exc:
            self._event(session, turn, call, name, "denied")
            return f"Not done: {exc}"
        self._event(session, turn, call, name, "completed")
        return result

    def _direct_event(self, session: str, turn: str, call: int, name: str, status: str) -> None:
        """Record one direct tool call's activity name and outcome, never its arguments or result (ADR 0162)."""
        self._check_owner()
        with self._crud.repository.control_writer(session) as writer:
            writer.append(
                "interactive.tool",
                key=f"{turn}-direct-{call}-{'completed' if status == 'proposed' else status}",
                turn=turn,
                # What only waits for approval has the status every version knows, and says so beside it.
                data={"tool": name, "status": "completed", "proposed": True}
                if status == "proposed"
                else {"tool": name, "status": status},
            )

    def _event(self, session: str, turn: str, call: int, name: str, status: str) -> None:
        """Record only host-selected tool name and disposition, never arguments or results."""
        self._check_owner()
        with self._crud.repository.control_writer(session) as writer:
            writer.append(
                "interactive.tool", key=f"{turn}-{call}-{status}", turn=turn, data={"tool": name, "status": status}
            )
