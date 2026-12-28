"""The contract of an open model that runs on the person's own computer (ADR 0235): text in, a text of a form out.

A plugin brings the model: it says what it is and how large, fetches it once the person pressed Download, runs it
without a network and takes it away again. hz has the questions, the forms and the sentences, and works without it.

A file of its own, which no published hz has loaded (ADR 0180).
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, Literal, Protocol

from pydantic import Field

from heinzel.spec._model import BaseModel

LocalModelStage = Literal["absent", "fetching", "waiting", "checking", "ready", "failed", "unfit"]
"""`waiting`: the download goes on by itself as soon as it can. `unfit`: this computer can't run it."""


class LocalModelNow(BaseModel):
    """What a model on this computer is, and how far it is; told without asking the model or the network."""

    title: str = Field(min_length=1, max_length=60, description="What people call it, e.g. `Small open model`.")
    model: str = Field(min_length=1, max_length=80, description="The model's own name, e.g. `Larch 2B`.")
    good_for: str = Field(max_length=300, description="What it is good at, in one sentence.")
    licence: str = Field(max_length=60, description="The licence of the model, e.g. `Apache-2.0`.")
    page: str = Field(max_length=300, pattern=r"^https://", description="Its maker's page, https.")
    size: int = Field(ge=0, description="Bytes to download in all.")
    stage: LocalModelStage = Field(description="How far it is.")
    got: int = Field(default=0, ge=0, description="Bytes that are here already.")
    seconds_left: int | None = Field(default=None, ge=0, description="About how long the download still takes.")
    problem: str = Field(default="", max_length=300, description="What is wrong, in one sentence; empty if nothing is.")
    metered: bool = Field(default=False, description="Whether this Mac is on a connection that should be spared.")
    at_once: int = Field(default=1, ge=1, le=16, description="How many questions it takes at the same time now.")
    letters: int = Field(default=6000, ge=0, description="How long a question may be, in letters.")


@dataclass(frozen=True, slots=True)
class LocalModelAnswer:
    """What it answered: a text, or one word for why there is none."""

    text: str = ""
    problem: str = ""
    """Empty, or `busy`, `slow`, `stopped`, `too-long`, `not-ready`, `failed`."""
    tokens_in: int = 0
    tokens_out: int = 0


@dataclass(frozen=True, slots=True)
class LocalModelSource:
    """The bound model with where it comes from: only hz's own trusted code holds it, never a requester."""

    distribution: str
    """The plugin's distribution, e.g. `heinzel-on-this-mac`."""
    adapter: "LocalModel"


class LocalModel(Protocol):
    """An open model on this computer (capability `local-model`)."""

    def now(self) -> LocalModelNow:
        """What it is and how far it is; quick, and without a network. Mode: read.

        A download that was cut off, by a restart too, goes on from here.
        """
        ...

    def ask(  # noqa: PLR0913 - orders, material, form and bounds
        self,
        how: str,
        text: str,
        shape: Mapping[str, Any] | None,
        most: int,
        *,
        seconds: float,
        stopped: Callable[[], bool],
    ) -> LocalModelAnswer:
        """Ask once: `how` are hz's orders, `text` the material. Never raises for a missing answer. Mode: read.

        With `shape`, a JSON schema, the text is JSON of exactly that form. `most` is how many tokens it may have.
        Safe from several threads at once.
        """
        ...

    def fetch(self, *, metered: bool = False) -> LocalModelNow:
        """Begin the download, or go on with it; returns at once. Only after the person's own press. Mode: write.

        On a phone's connection it does nothing and says so in `metered`, until it is called with `metered=True`: the
        person said yes to that too.
        """
        ...

    def remove(self) -> LocalModelNow:
        """Stop the download, end the model and delete what was fetched. Mode: write."""
        ...


__all__ = ["LocalModel", "LocalModelAnswer", "LocalModelNow", "LocalModelSource", "LocalModelStage"]
