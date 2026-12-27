"""A plugin's model for one turn, and its line to the AI, which opens while hz still gets the turn ready.

Opening a line takes about as long as the rest of what hz does before the first request, so both happen at once. A
plugin whose model can do that has `open_line()`: it opens the line and holds it until the request takes it. The line
belongs to the turn: its event loop ends this task with the turn, and the task then closes a line nobody took. So none
is left after a Stop, a change of the key or a move to another AI.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import asyncio
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING

from heinzel import HeinzelError
from heinzel.kernel.ai._ai_models import build_model

if TYPE_CHECKING:
    from pydantic_ai.models import Model

    from heinzel.modules.heinzel._plugin_choice import PluginTurnChoice

_OPENING: set[asyncio.Task[None]] = set()
"""The lines that are opened or held now; an event loop alone would forget its tasks."""


async def ready_model(plugin: "PluginTurnChoice", seconds: float) -> "Model":
    """The model the person chose, not asked yet, its line about to open.

    Raises:
        HeinzelError: If the plugin can't build it in `seconds`, or returns no Pydantic AI model.
    """
    try:
        model: Model = await asyncio.wait_for(asyncio.to_thread(build_model, plugin.source, plugin.offer), seconds)
    except TimeoutError:
        msg = f"The plugin {plugin.source.distribution} took longer than {seconds:g}s to build the model"
        raise HeinzelError(msg) from None
    if (opens := getattr(model, "open_line", None)) is not None:
        task = asyncio.create_task(_opened(opens))
        _OPENING.add(task)
        task.add_done_callback(_OPENING.discard)
    return model


async def _opened(opens: Callable[[], Awaitable[None]]) -> None:
    try:
        await opens()
    except Exception:  # noqa: BLE001 - the request opens its own line then, and says what is wrong
        return
