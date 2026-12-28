"""What the person has on the screen of a reply that is still being written; whoever reads the words tells it.

The words go out as `Progress` events: `text` with `{"text": delta}`, and with the whole text and `"replace": true` when
the reply starts over or leaves the screen. Nothing here is persisted (ADR 0122), and a relay that fails is logged,
never a failed turn.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import logging
from dataclasses import dataclass, field

from pydantic_ai.capabilities import AbstractCapability

from heinzel.kernel import Emit
from heinzel.kernel._logging import log_event
from heinzel.modules.heinzel._engine import TurnDeps

logger = logging.getLogger(__name__)


@dataclass
class ReplyShown(AbstractCapability[TurnDeps]):
    """The reply of one turn on the screen, as far as it is written."""

    emit: Emit
    _sent: str = field(default="", init=False)

    @property
    def text(self) -> str:
        """What the person has read so far of an answer that was cut off."""
        return self._sent

    def show(self, text: str) -> None:
        """Bring the screen to this text: with what is new in it, or as a whole when it starts over."""
        if text == self._sent:
            return
        data: dict[str, object] = (
            {"text": text[len(self._sent) :]}
            if text and text.startswith(self._sent)
            else {"text": text, "replace": True}
        )
        self._sent = text
        try:
            self.emit("text", data)
        except Exception as exc:  # noqa: BLE001 - a relay that fails never fails the turn: the final message shows
            log_event(logger, "heinzel.reply_stream.failed", level=logging.WARNING, error=type(exc).__name__)


__all__ = ["ReplyShown"]
