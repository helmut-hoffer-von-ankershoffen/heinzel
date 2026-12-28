"""The two models that can work on the person's own computer, behind one way of asking (ADR 0235).

Apple's comes with macOS and is asked through hz's own small program. The open one comes with a plugin, once the person
has downloaded it. Both get the same questions and are held to the same forms.

A file of its own, which no published hz has loaded (ADR 0180).
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Final, Literal, Protocol

from heinzel.services.ai._local_mind_program import THE_PROGRAM, Answer, missing
from heinzel.services.ai._local_shape import schema_of
from heinzel.spec._local_model import LocalModelSource

type WayName = Literal["apple", "open"]
OWN_PLUGIN: Final = "heinzel-on-this-mac"
"""hz's own plugin with an open model; only of this one hz itself says that nothing leaves the Mac."""
TITLES: Final[dict[WayName, str]] = {"apple": "Apple's model", "open": "Small open model"}


class Program(Protocol):
    """What is asked."""

    def ask(self, op: str, *, seconds: float, **what: Any) -> Answer:  # noqa: ANN401 - one line of JSON
        """Ask one thing; `stopped` in `what` is asked now and then whether to give up."""
        ...


@dataclass(frozen=True, slots=True)
class Way:
    """One model on this computer."""

    name: WayName
    program: Program
    missing: Callable[[], str] = lambda: ""
    """One word for why it can't even be asked; empty when it can."""
    plugin: str = ""
    """Whose it is; empty for Apple's."""


class OpenProgram:
    """A plugin's open model, asked as hz's own program is."""

    def __init__(self, source: LocalModelSource) -> None:
        """The bound adapter; it says itself how far it is."""
        self._model = source.adapter

    def ask(self, op: str, *, seconds: float, **what: Any) -> Answer:  # noqa: ANN401 - one line of JSON
        """`state`, or `ask` with `how`, `text`, `most` and perhaps `shape` and `stopped`; never raises."""
        try:
            if op == "state":
                now = self._model.now()
                return {"problem": "" if now.stage == "ready" else now.stage, "model": now.model, "atOnce": now.at_once}
            shape = what.get("shape")
            said = self._model.ask(
                what["how"],
                what["text"],
                schema_of(shape) if shape is not None else None,
                what["most"],
                seconds=seconds,
                stopped=what.get("stopped") or (lambda: False),
            )
        except Exception:  # noqa: BLE001 - a plugin's fault is no answer, and its words may hold the person's text
            return {"problem": "failed"}
        return {
            "problem": said.problem,
            "text": said.text,
            "tokensIn": said.tokens_in,
            "tokensOut": said.tokens_out,
        }


APPLE: Final = Way("apple", THE_PROGRAM, missing)


def open_way(source: LocalModelSource | None) -> tuple[Way, ...]:
    """The open model as a way; none without a plugin that brings one."""
    return (Way("open", OpenProgram(source), plugin=source.distribution),) if source is not None else ()


__all__ = ["APPLE", "OWN_PLUGIN", "TITLES", "OpenProgram", "Program", "Way", "WayName", "open_way"]
