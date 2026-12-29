"""How hz names a connector of the person's Claude account.

A file of its own, which no published hz has loaded (ADR 0180): `_chat_services` of an older hz, still
in memory after an update, lacks it.
"""

from typing import Final

ACCOUNT_SERVER: Final = "account:"
"""How the id of a connector of the person's Claude account begins (ADR 0216)."""
