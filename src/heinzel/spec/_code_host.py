"""Code-host read contracts shared by workflows and adapters (ADR 0028)."""

from datetime import datetime
from typing import Protocol

from pydantic import Field

from heinzel.spec._model import BaseModel
from heinzel.spec._window import Window


class PullRequest(BaseModel):
    """A merged pull request (or merge request) on a code host."""

    __module__ = "heinzel.kernel._protocols"

    repository: str = Field(description="Repository it belongs to, in the code host's notation, e.g. `org/app`.")
    number: int = Field(description="Number of the pull request within the repository.")
    title: str = Field(description="Title of the pull request.")
    url: str = Field(description="Where people open it.")
    author: str | None = Field(default=None, description="Login of the author; none if the host doesn't say.")
    merged_at: datetime = Field(description="When it was merged.")
    labels: list[str] = Field(default_factory=list, description="Labels on the pull request.")


class CodeHost(Protocol):
    """A code host: repositories and their pull requests (capability `code-host`).

    Issues are the `tracker` capability, also when they live on the code host: its adapter provides both.
    """

    def merged_pull_requests(self, repository: str, window: Window) -> list[PullRequest]:
        """Pull requests of `repository` merged within `window`, oldest first. Mode: read."""
        ...


CodeHost.__module__ = "heinzel.kernel._protocols"
