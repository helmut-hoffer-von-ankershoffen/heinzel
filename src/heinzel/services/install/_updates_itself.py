"""Whether hz and its desktop app follow new releases by themselves: what a check may promise about it."""

from typing import Protocol


class _Settings(Protocol):
    @property
    def update_check(self) -> bool: ...
    @property
    def auto_update(self) -> bool: ...
    @property
    def update_channel(self) -> str: ...


def updates_itself(settings: _Settings) -> bool:
    """Whether automatic updates are on for a channel that has them."""
    return settings.update_check and settings.auto_update and settings.update_channel != "main"


__all__ = ["updates_itself"]
