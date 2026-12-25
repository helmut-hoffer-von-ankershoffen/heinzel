"""The answer of a browser call that ran in the process with the desktop (ADR 0162).

`heinzel.kernel.session._chat_tools` stays the published path, as for `_chat_policy`. A file of its own, which no
published hz has loaded (ADR 0180).
"""

from collections.abc import Mapping
from typing import Any

from heinzel.services import _resident
from heinzel.services.core._browser import PageImage
from heinzel.spec._chat_tool_contracts import ChatToolError
from heinzel.spec._text import redact_emails


def _relayed(answer: Mapping[str, Any]) -> object:
    """What the process with the desktop answered: the tool's text or picture.

    Raises:
        ChatToolError: If it refused the call, or answered something else.
    """
    text, image = answer.get("text"), answer.get("image")
    if isinstance(text, str):
        return text
    if isinstance(image, dict):
        return PageImage.model_validate(image)
    error = answer.get("error")
    raise ChatToolError(redact_emails(error) if isinstance(error, str) else "The browser call failed in hz.")


_resident.publish(globals(), "heinzel.kernel.session._chat_tools")
