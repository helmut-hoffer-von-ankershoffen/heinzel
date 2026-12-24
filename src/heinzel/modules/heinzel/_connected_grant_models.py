"""The private connected-read grant terms: an exact or rolling-window proposal, the options and the recorded state."""

from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import ConfigDict, Field, JsonValue, model_validator

from heinzel import ConnectedReadReview
from heinzel.modules.heinzel._session_models import RequestId, SessionId
from heinzel.spec._model import BaseModel


class ConnectedGrantProposal(BaseModel):
    """One private exact capability/source/account/window proposal; no access until trusted approval."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    request_id: RequestId = Field(description="The exact connected-read proposal request.")
    revision: int = Field(description="The owner-scoped proposal revision.")
    capability: str = Field(description="The selected capability requiring human review.")
    method: str = Field(description="The selected read-only capability method.")
    binding_sha256: str = Field(description="Digest of selected source registration and read schema.")
    review: ConnectedReadReview = Field(description="Exact private provider, account, scope and fixed-argument terms.")


class RollingWindowPolicy(BaseModel):
    """Explicit elapsed-time window around a single trusted UTC instant."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    parameter: str = Field(min_length=1, max_length=128, description="The unique direct Window argument.")
    lookback_seconds: int = Field(strict=True, ge=0, le=2678400, description="Elapsed seconds before each read.")
    lookahead_seconds: int = Field(strict=True, ge=0, le=2678400, description="Elapsed seconds after each read.")
    timezone: str = Field(min_length=1, max_length=128, description="IANA display timezone; elapsed bounds use UTC.")

    @model_validator(mode="after")
    def validate_window(self) -> "RollingWindowPolicy":
        """Require a positive span no longer than 31 days and a valid display timezone.

        Raises:
            ValueError: If the span or timezone is invalid.
        """
        if not 0 < self.lookback_seconds + self.lookahead_seconds <= 31 * 86400:
            msg = "The rolling window span must be between one second and 31 days"
            raise ValueError(msg)
        try:
            ZoneInfo(self.timezone)
        except (ZoneInfoNotFoundError, ValueError):
            msg = "The rolling window timezone is invalid"
            raise ValueError(msg) from None
        return self


class RollingConnectedGrantProposal(ConnectedGrantProposal):
    """A distinct reviewed rolling-window grant, never an implicit upgrade of a fixed grant."""

    kind: Literal["rolling-window"] = Field(description="Explicit rolling window grant variant.")
    window_policy: RollingWindowPolicy = Field(description="Exact separately reviewed rolling window policy.")


ConnectedGrant = ConnectedGrantProposal | RollingConnectedGrantProposal


class ConnectedReadOption(BaseModel):
    """Host-selected registered capability description; this conveys no read authority."""

    capability: str = Field(description="Selected capability name.")
    method: str = Field(description="Selected read method.")
    provider: str = Field(description="Selected adapter name.")
    source: str = Field(description="Registered module and distribution identity, not publisher verification.")
    input_schema: dict[str, JsonValue] = Field(description="Exact read method argument schema.")
    window_parameter: str | None = Field(
        default=None, description="Unique direct Window parameter eligible for explicit rolling policy, if any."
    )


class ConnectedReadState(BaseModel):
    """Latest owner-scoped proposal and recorded status, without querying the provider."""

    session_id: SessionId = Field(description="Owner-bound personal session.")
    proposal: ConnectedGrant | None = Field(description="Latest recorded proposal, if any.")
    status: Literal["none", "proposed", "approved", "revoked", "stale"] = Field(
        description="Recorded state; source and account are revalidated before each read."
    )
    descriptor: ConnectedReadOption | None = Field(description="Currently selected matching schema, if available.")
