"""A Heinzel's private profile body: its name, look and level, kept out of spine metadata and the catalog."""

from pydantic import ConfigDict, Field, field_validator

from heinzel.modules.heinzel._levels import HeinzelIntelligence
from heinzel.modules.heinzel._session_models import HeinzelAppearance
from heinzel.spec._model import BaseModel


class PersonalProfile(BaseModel):
    """Private profile body, never sensitive display text in spine metadata or the creation catalog."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    name: str = Field(min_length=1, max_length=100)
    appearance: HeinzelAppearance = Field(default_factory=HeinzelAppearance)
    intelligence: HeinzelIntelligence = Field(
        default_factory=HeinzelIntelligence,
        # Left out at its default, so a profile saved before levels existed reads and hashes unchanged (ADR 0158).
        exclude_if=lambda value: value == HeinzelIntelligence(),
    )

    @field_validator("name")
    @classmethod
    def meaningful_name(cls, value: str) -> str:
        """Keep personal names readable.

        Raises:
            ValueError: If the name contains no visible text.
        """
        if not value.strip():
            msg = "Give this Heinzel a name"
            raise ValueError(msg)
        return value.strip()
