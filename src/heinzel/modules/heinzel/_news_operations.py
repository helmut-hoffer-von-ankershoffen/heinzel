"""What the windows of the app ask when they have missed something, and what hz's own stream asks for them.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._news_models",
    "heinzel.modules.heinzel._news_rows",
    "heinzel.modules.heinzel._session_crud",
]

from typing import Annotated

from pydantic import Field

from heinzel import Kernel, Module
from heinzel.modules.heinzel._news_models import HeinzelNews
from heinzel.modules.heinzel._news_rows import news_since
from heinzel.modules.heinzel._session_crud import SessionCrud


def register_news_operations(module: Module) -> None:
    """Declare the one read of what changed. Only the app has it: an agent asks for what it wants to know."""

    @module.operation(private=True, heads={"web"})
    def news(
        service: SessionCrud,
        kernel: Kernel,
        since: Annotated[int, Field(ge=0, description="The number of the last news this window has.")] = 0,
    ) -> HeinzelNews:
        """Show every Heinzel that changed since a number, as it stands now."""
        return news_since(kernel, service, since)


__all__ = ["register_news_operations"]
