"""The way to the AI a Heinzel is on, and the models it brings.

A file of its own, which no published hz has loaded (ADR 0180): `_talk_operations` of an older hz, still
in memory after an update, lacks it.
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._chat_access",
    "heinzel.modules.heinzel._talk_model",
]

from heinzel.kernel.ai._ai_models import ModelOffer, list_offers
from heinzel.modules.heinzel._chat_access import CLAUDE_CODE
from heinzel.modules.heinzel._talk_model import claude_offers
from heinzel.modules.heinzel._user_chat import UserChatService

_FIRST = {None: 0, "high": 1, "medium": 2, "low": 3}
"""The order to show: the one beyond the levels, then the strongest first."""


def way_of(chat: UserChatService, session: str | None) -> tuple[str | None, str, list[ModelOffer]]:
    """The way to the AI the Heinzel is on, whose models it brings, and these."""
    access = chat.access_of(session)
    if access == CLAUDE_CODE:
        return access, "Anthropic", claude_offers(chat.names_kept)
    if access is None or (source := chat.source_of(access)) is None:
        return access, "", []
    offers, _note = list_offers(source)
    offers = sorted((each for each in offers), key=lambda each: _FIRST[each.level])
    return access, source.goes_to or "", offers
