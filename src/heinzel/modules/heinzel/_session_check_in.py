"""The one local check-in a Heinzelmännchen may propose: its fixed contract, its saved state, the person's no to it."""

from typing import Literal, Self
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import ConfigDict, Field, JsonValue, ValidationError

from heinzel import HeinzelError, SessionEvent
from heinzel.modules.heinzel._session_models import ContractVersion, RequestId, SessionId
from heinzel.spec._model import BaseModel

CHECK_IN_CRON = "*/5 * * * *"
CHECK_IN_TITLE = "Five-minute check-in"
CHECK_IN_CONTRACT = (
    "At each explicitly approved five-minute schedule slot, create one local check-in notification for the owner. "
    "Do not call a model, use external services, or perform other effects."
)
DECLINED = "check-in.declined"
"""The person's no to a proposed check-in.

Not a `schedule.` kind: a Heinzelmännchen from before it reads each of those as a schedule, and would refuse the whole
journal instead of showing the proposal once more.
"""
MAX_TIMEZONE_LENGTH = 128


class ScheduleState(BaseModel):
    """What the journal keeps of the check-in's schedule."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    contract_version: int = Field(ge=1)
    cron: str
    timezone: str
    status: Literal["proposed", "active", "paused"]
    preview_hash: str


class CheckInRecord(BaseModel):
    """A proposed or activated check-in: its contract and its schedule."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    contract: ContractVersion
    schedule: ScheduleState


class CheckInNo(BaseModel):
    """A no to activating one exact proposal."""

    model_config = ConfigDict(extra="ignore", strict=True, frozen=True)
    action: Literal["activate"]
    session_id: SessionId
    request_id: RequestId
    expected_revision: int
    expected_contract_version: int
    expected_preview_hash: str

    @classmethod
    def of(cls, module: str, operation: str, arguments: dict[str, JsonValue]) -> Self | None:
        """The no to a check-in in a declined operation, or none: a declined pause or resume asks nothing more."""
        if module != "heinzel" or operation != "schedule-control":
            return None
        try:
            return cls.model_validate(arguments)
        except ValidationError:
            return None

    def answers(self, state: ScheduleState | None, revision: int) -> bool:
        """Whether that proposal still stands, unchanged."""
        return (
            state is not None
            and state.status == "proposed"
            and revision == self.expected_revision
            and state.contract_version == self.expected_contract_version
            and state.preview_hash == self.expected_preview_hash
        )


def validate_schedule_state(state: ScheduleState, contracts: list[ContractVersion]) -> ScheduleState:
    """The state, when it is a schedule of this check-in under a contract that exists.

    Raises:
        ValueError: If it is not.
    """
    if state.cron != CHECK_IN_CRON:
        raise ValueError
    ZoneInfo(state.timezone)
    if not any(item.version == state.contract_version for item in contracts):
        raise ValueError
    return state


def standing(events: list[SessionEvent]) -> SessionEvent | None:
    """The last thing the journal says about the check-in; none before a proposal and after a no to it."""
    said = (e for e in reversed(events) if e.kind in {"contract.proposed", DECLINED} or e.kind.startswith("schedule."))
    last = next(said, None)
    return None if last is None or last.kind == DECLINED else last


def check_timezone(timezone: str) -> None:
    """Refuse a time zone no schedule can have.

    Raises:
        HeinzelError: If it is empty, too long or unknown.
    """
    if len(timezone) > MAX_TIMEZONE_LENGTH or not timezone.strip():
        msg = "Choose an IANA time zone for this schedule"
        raise HeinzelError(msg)
    try:
        ZoneInfo(timezone)
    except (ValueError, ZoneInfoNotFoundError):
        msg = f"Unknown IANA time zone {timezone!r}"
        raise HeinzelError(msg) from None
