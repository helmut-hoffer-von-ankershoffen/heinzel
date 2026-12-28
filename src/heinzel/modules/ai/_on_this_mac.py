"""The small models on this Mac as the ai module offers them: switch, download and how each one stands (ADR 0235).

A file of its own, which no published hz has loaded (ADR 0180).
"""

import time
from typing import Final

from pydantic import Field
from rich.console import RenderableType
from rich.filesize import decimal
from rich.text import Text

from heinzel import Check, HeinzelError, Kernel, Progress, Status
from heinzel.modules.ai._usage import AiSettings
from heinzel.services.ai._local_mind import APPLE_ALONE, LocalMind
from heinzel.services.ai._local_ways import APPLE, TITLES, open_way
from heinzel.spec._local_model import LocalModel, LocalModelNow
from heinzel.spec._model import BaseModel

_UNDER_WAY: Final = frozenset({"fetching", "waiting", "checking"})
_LOOK: Final = 0.5
"""Seconds between two looks at a download the terminal waits for."""


class AppleModelNow(BaseModel):
    """How the model that macOS brings along stands."""

    title: str = Field(description="What people call it.")
    ready: bool = Field(description="Whether it answers now.")
    says: str = Field(description="Why it doesn't answer and what to do; empty when the first sentence says it.")
    model: str = Field(default="", description="What macOS calls it.")


class OnThisMac(BaseModel):
    """Whether headings and topics come from a model on this Mac, and which ones there are."""

    on: bool = Field(description="Whether you have it switched on (`[ai] on_this_mac`).")
    ready: bool = Field(description="Whether a model answers now; if not, simple rules do.")
    says: str = Field(description="That in one sentence, and why when none does.")
    apple: AppleModelNow | None = Field(description="Apple's model.")
    open: LocalModelNow | None = Field(description="The small open model; none without a plugin that brings one.")


class SwitchedMind(LocalMind):
    """The service, held to the person's settings."""

    def __init__(self, settings: AiSettings, kernel: Kernel) -> None:
        """Built anew when a setting changes; the open model comes first, for it did the test's tasks best."""
        super().__init__(
            on=lambda: settings.on_this_mac,
            ways=lambda: (*open_way(kernel.local_model()), APPLE),
            choice=lambda: settings.model_on_this_mac,
        )


def on_this_mac(kernel: Kernel, mind: LocalMind, settings: AiSettings) -> OnThisMac:
    """How it stands now; asks no network."""
    state, source = mind.state(), kernel.local_model()
    apple = next((each for each in mind.states() if each.way == "apple"), None)
    # The first sentence may be about Apple's model already; nothing is said twice.
    alone = "" if apple is None or state.way == "apple" else APPLE_ALONE.get(apple.reason, "")
    return OnThisMac(
        on=settings.on_this_mac,
        ready=state.ready,
        says=state.says,
        apple=AppleModelNow(title=TITLES["apple"], ready=apple.ready, says=alone, model=apple.model)
        if apple is not None
        else None,
        open=source.adapter.now() if source is not None else None,
    )


def the_open_model(kernel: Kernel) -> LocalModel:
    """The open model of a plugin.

    Raises:
        HeinzelError: If there is none.
    """
    if (source := kernel.local_model()) is None:
        msg = "There is no small open model here. Add the plugin first: hz system plugin add heinzel-on-this-mac"
        raise HeinzelError(msg)
    return source.adapter


def fetch_and_wait(model: LocalModel, progress: Progress, *, metered: bool = False) -> LocalModelNow:
    """Download it while the terminal shows how far it is; what is here already is kept when the person stops it.

    Raises:
        HeinzelError: If it can't be made ready, with why.
    """
    now = model.fetch(metered=metered)
    if now.stage == "absent" and now.metered:
        msg = f"This Mac is on a phone's connection. To download {decimal(now.size)} anyway: hz ai get-model --metered"
        raise HeinzelError(msg)
    with progress.task(f"Downloading {now.model}", total=float(now.size)) as advance:
        seen = 0
        while now.stage in _UNDER_WAY:
            advance(float(now.got - seen))
            seen = now.got
            time.sleep(_LOOK)
            now = model.now()
        advance(float(now.got - seen))
    if now.stage != "ready":
        raise HeinzelError(now.problem or "The download did not finish")
    return now


def render_on_this_mac(result: OnThisMac) -> RenderableType:
    """The sentence about it, then a line for each model."""
    lines = [result.says]
    if result.apple is not None:
        lines.append(f"{result.apple.title}: {'ready' if result.apple.ready else 'not ready'}.")
    if (model := result.open) is not None:
        far = f"{decimal(model.got)} of {decimal(model.size)}"
        told = {"ready": "ready", "absent": f"not downloaded, {decimal(model.size)}: hz ai get-model"}
        lines.append(f"{model.title} ({model.model}): {told.get(model.stage, f'{model.stage}, {far}')}.")
        if model.problem:
            lines.append(model.problem)
    return Text("\n".join(lines))


def check(mind: LocalMind) -> Check:
    """What doctor says about it: never a fault, because the rules do the same work."""
    return Check(name="on this Mac", status=Status.UP, detail=mind.state().says)


__all__ = [
    "AppleModelNow",
    "OnThisMac",
    "SwitchedMind",
    "check",
    "fetch_and_wait",
    "on_this_mac",
    "render_on_this_mac",
    "the_open_model",
]
