"""Where numbers come from: the few plain lines a card, chart, pane or page shows behind a small (i) (ADR 0056).

A file of its own, which no published hz has loaded (ADR 0180).
"""

from typing import Annotated, Self

from pydantic import AwareDatetime, BeforeValidator, ConfigDict, Field, model_validator

from heinzel.spec._model import BaseModel
from heinzel.spec._text import clean_text

MAX_ABOUT = 100
"""The longest line of `About`: one short sentence."""
ABOUT = "Where its numbers come from, behind a small (i); leave it out where the title already says it all."
"""What the field `about` says of itself wherever it stands."""


def _line(value: object) -> object:
    """A string cleaned for display on one line; anything else unchanged, for the model to refuse."""
    return " ".join(clean_text(value).split()) if isinstance(value, str) else value


AboutLine = Annotated[str, BeforeValidator(_line), Field(min_length=1, max_length=MAX_ABOUT)]
"""One short sentence of at most 100 characters, plain text."""
_ABOUT_LABELS = {
    "where": "Where from",
    "what": "What is counted",
    "how": "How it was worked out",
    "missing": "What is missing",
}
"""The words before each line, the same as in the app (`contrib.about.*`)."""


class About(BaseModel):
    """Where the numbers of a card, chart, table, pane or page come from; the app shows it behind a small (i)."""

    model_config = ConfigDict(frozen=True, extra="forbid", revalidate_instances="always")

    where: AboutLine | None = Field(
        default=None,
        description="Where from: who measured or keeps it, e.g. `The shop's own order list, read through its API.`",
    )
    what: AboutLine | None = Field(
        default=None,
        description="What is counted, and over which time, e.g. `Every paid order since midnight, refunds left out.`",
    )
    how: AboutLine | None = Field(
        default=None,
        description="How it was worked out, e.g. `The sum of the orders, each at the rate of its day.`",
    )
    missing: AboutLine | None = Field(
        default=None, description="What is not in it, e.g. `Orders of the last ten minutes may not be there yet.`"
    )
    read_at: AwareDatetime | None = Field(
        default=None, description="When the numbers were last read at their source, with the offset."
    )

    @model_validator(mode="after")
    def _says_something(self) -> Self:
        if all(getattr(self, name) is None for name in type(self).model_fields):
            msg = "about needs at least one of `where`, `what`, `how`, `missing` or `read_at`; leave it out otherwise"
            raise ValueError(msg)
        return self

    def lines(self) -> list[str]:
        """What it says for a terminal: `Where from: ...` and so on, one line for each thing it names."""
        said = [f"{label}: {text}" for name, label in _ABOUT_LABELS.items() if (text := getattr(self, name))]
        return said if self.read_at is None else [*said, f"Last read: {self.read_at.astimezone():%Y-%m-%d %H:%M}"]


__all__ = ["ABOUT", "MAX_ABOUT", "About"]
