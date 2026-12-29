"""What a paired device's record holds about its widget: the reading credential's digest, and the fence it is under."""

import hmac
from datetime import datetime
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from heinzel.kernel import HeinzelError

HEX_64_PATTERN = r"^[0-9a-f]{64}$"
HEX_32_PATTERN = r"^[0-9a-f]{32}$"


class ReplacedCredential(BaseModel):
    """The credential a renewal replaced; it reads until the new one was used once, or until its own end."""

    sha256: str = Field(pattern=HEX_64_PATTERN)
    expires: AwareDatetime


class WidgetCredential(BaseModel):
    """A single expiring widget credential belonging to this device."""

    sha256: str = Field(pattern=HEX_64_PATTERN)
    owner: str = Field(min_length=1, max_length=128)
    workspace: str = Field(pattern=HEX_64_PATTERN)
    expires: AwareDatetime
    replaced: ReplacedCredential | None = None

    def opened_by(self, sha256: str, now: datetime) -> bool:
        """Whether this is the digest of a credential that reads now: this one, or the one it replaced."""
        return any(
            now < key.expires and hmac.compare_digest(key.sha256, sha256) for key in (self, self.replaced) if key
        )


class WidgetNotOpenedError(HeinzelError):
    """The device's page was not open for `RENEWED_UNOPENED`: only opening it gives the widget a credential again."""


class WidgetReceipt(BaseModel):
    """The last committed fenced operation, with no raw credential."""

    model_config = ConfigDict(extra="forbid")
    attempt: str = Field(pattern=HEX_32_PATTERN)
    operation: Literal["issue", "revoke"]
    previous_revision: str = Field(pattern=HEX_32_PATTERN)
    commitment: str | None = Field(default=None, pattern=HEX_64_PATTERN)
    revision: str = Field(pattern=HEX_32_PATTERN)
    expires: AwareDatetime | None = None


class WidgetFence(BaseModel):
    """Durable pairing incarnation and operation receipt."""

    model_config = ConfigDict(extra="forbid")
    epoch: str = Field(pattern=HEX_32_PATTERN)
    revision: str = Field(pattern=HEX_32_PATTERN)
    initial_revision: str = Field(pattern=HEX_32_PATTERN)
    owner: str = Field(min_length=1, max_length=128)
    workspace: str = Field(pattern=HEX_64_PATTERN)
    receipt: WidgetReceipt | None = None
