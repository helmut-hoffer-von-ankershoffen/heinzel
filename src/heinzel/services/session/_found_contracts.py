"""Which module serves the found-MCP contracts beneath a published process (ADR 0045).

`heinzel.kernel.session._chat_services` re-exports the chat service contracts from the flat
`heinzel.kernel._chat_services`, which a published process may hold from before a wheel swap. Through 0.9.15 that
module held only the original four contracts; the found-MCP ones then come from this tree's service module, which
reuses whatever resident classes it finds. Imported only when needed, so an older process that holds them all loads
no second definition.
"""

from types import ModuleType


def found_contracts(flat: ModuleType) -> ModuleType:
    """`flat` when it holds the found-MCP contracts, else this tree's service module."""
    if hasattr(flat, "FoundMcpServers"):
        return flat
    from heinzel.services.session import _chat_services  # noqa: PLC0415 - post-upgrade definitions on .14/.15

    return _chat_services


__all__ = ["found_contracts"]
