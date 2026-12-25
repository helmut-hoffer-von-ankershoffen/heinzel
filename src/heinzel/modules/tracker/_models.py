"""A work item as people read it, and which projects it may come from."""

from typing import Annotated, ClassVar, Literal

from pydantic import AwareDatetime, Field

from heinzel import Issue, ModuleSettings, clean_text
from heinzel.spec._model import BaseModel

Kind = Literal["task", "wish", "bug"]
Which = Literal["open", "closed", "all"]
TITLE_LENGTH = 200
TEXT_LENGTH = 20_000
MAX_DAYS = 3650


def one_line(text: str) -> str:
    """`text` on one line, without control and invisible characters."""
    return " ".join(clean_text(text).split())


class TrackerSettings(ModuleSettings):
    """Which projects of your tracker `hz tracker` works with (`[tracker]`, `HZ_TRACKER__*`)."""

    ignored_in_project: ClassVar[frozenset[str]] = frozenset({"projects"})
    """A repository never says what of the person's tracker is read, or where something is filed."""

    projects: list[Annotated[str, Field(min_length=1, max_length=200, pattern=r"^\S(?:.*\S)?$")]] = Field(
        default=["heinzel"],
        min_length=1,
        max_length=20,
        title="Projects",
        description=(
            "The projects in your tracker that are read and filed into, by the tracker's own names; "
            "the first one gets a new work item that names none."
        ),
    )


class WorkItem(BaseModel):
    """A work item as it stands in your tracker."""

    key: str = Field(description="Its key in your tracker, e.g. `APP-123`.")
    title: str = Field(description="Its title.")
    project: str = Field(description="The project it is in, by the tracker's own name.")
    state: str = Field(description="Where it stands, in the tracker's own words, e.g. `In Progress`.")
    url: str = Field(description="Where you open it, as the tracker names it.")
    updated_at: AwareDatetime = Field(description="When it last changed.")
    created_at: AwareDatetime | None = Field(default=None, description="When it was created; none if not said.")
    closed_at: AwareDatetime | None = Field(default=None, description="When it was closed; none while it is open.")
    assignee: str | None = Field(default=None, description="Who works on it; none if nobody is assigned.")
    reporter: str | None = Field(default=None, description="Who asked for it; none if not said.")
    labels: list[str] = Field(default_factory=list, description="Its labels.")
    released_in: str | None = Field(default=None, description="The first release with it, e.g. `1.4.0`; none yet.")

    @classmethod
    def of(cls, issue: Issue, project: str) -> "WorkItem":
        """The work item an adapter's `issue` of `project` is, its words on one line each."""
        return cls(
            key=one_line(issue.key),
            title=one_line(issue.title),
            project=project,
            state=one_line(issue.state),
            url=one_line(issue.url),
            updated_at=issue.updated_at,
            created_at=issue.created_at,
            closed_at=issue.closed_at,
            assignee=one_line(issue.assignee) if issue.assignee else None,
            reporter=one_line(issue.reporter) if issue.reporter else None,
            labels=[one_line(label) for label in issue.labels],
            released_in=one_line(issue.released_in) if issue.released_in else None,
        )


class Unread(BaseModel):
    """A project the tracker gave nothing for, and why."""

    project: str = Field(description="The project, by the name your settings have.")
    problem: str = Field(description="What the tracker said.")


class WorkItems(BaseModel):
    """What changed in your projects lately."""

    items: list[WorkItem] = Field(description="The work items, the one that changed last first.")
    since: AwareDatetime = Field(description="What has not changed since then is not in the list.")
    left_out: int = Field(default=0, description="How many more there are than the list shows.")
    unread: list[Unread] = Field(
        default_factory=list[Unread], description="The projects that could not be read, each with its reason."
    )


__all__ = ["Kind", "TrackerSettings", "Unread", "Which", "WorkItem", "WorkItems", "one_line"]
