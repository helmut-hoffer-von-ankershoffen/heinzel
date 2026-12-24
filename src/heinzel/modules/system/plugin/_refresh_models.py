"""The answer of updating one plugin from its local checkout or folder (ADR 0116, amended)."""

from typing import Literal

from pydantic import Field

from heinzel.spec._model import BaseModel


class PluginRefresh(BaseModel):
    """What updating one plugin from its checkout or folder would do, or did (ADR 0116, amended)."""

    distribution: str = Field(description="The installed distribution.")
    state: Literal["ready", "blocked", "current", "updated"] = Field(
        description="ready: an update would run (preview); blocked: it can't, see reason and fix; current: the "
        "checkout has nothing newer; updated: installed again from the checkout."
    )
    source: Literal["git", "folder", "other"] = Field(
        description="Where it is installed from: a git checkout on this machine, a folder, or something else."
    )
    message: str = Field(description="One plain sentence about the state.")
    reason: str | None = Field(default=None, description="Why it can't be updated, when blocked.")
    fix: str | None = Field(default=None, description="What to do about that, when blocked.")
    installed: str | None = Field(default=None, description="The commit installed before, shortened.")
    available: str | None = Field(default=None, description="The commit installed now or ready to install, shortened.")
    restart_required: bool = Field(default=False, description="Whether running servers load it after a restart.")
