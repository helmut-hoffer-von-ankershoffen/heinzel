"""What a suggestion says, where it goes and what came of it."""

from collections.abc import Mapping
from typing import ClassVar, Literal

from pydantic import AwareDatetime, ConfigDict, Field

from heinzel import ModuleSettings
from heinzel.spec._model import BaseModel

Kind = Literal["wish", "bug"]
TITLE_LENGTH = 80


class SuggestSettings(ModuleSettings):
    """Where suggestions go (`[suggest]`, `HZ_SUGGEST__*`)."""

    section_title: ClassVar[str | None] = "Suggest a change"

    ignored_in_project: ClassVar[frozenset[str]] = frozenset({"project", "tracker"})
    """A repository never says where the person's own words and pictures go."""

    own_adapters: ClassVar[Mapping[str, str]] = {"tracker": "tracker"}
    """What a person says about Heinzel goes to `tracker` below, never to the tracker their work is in."""

    tracker: str | None = Field(
        default=None,
        max_length=200,
        title="Tracker",
        description="The connector that takes what you suggest about Heinzel. Your work tracker is used only if you "
        "choose it; while none is chosen, Suggest a change asks for one first.",
        json_schema_extra={"x-live": True, "x-options": {"source": "provider", "free": False}},
    )
    project: str = Field(
        default="heinzel",
        min_length=1,
        max_length=200,
        pattern=r"^\S(?:.*\S)?$",
        title="Project",
        description="The project in that tracker that gets what you suggest about Heinzel, by the tracker's own name.",
        json_schema_extra={"x-live": True},
    )


class Place(BaseModel):
    """What goes along with a suggestion: where it was pointed at, and how the app looked there."""

    model_config = ConfigDict(frozen=True)

    page: str | None = Field(default=None, description="The page by its plain name, e.g. `Today`.")
    element: str | None = Field(default=None, description="The element, by the name a person sees.")
    window: str | None = Field(default=None, description="The window's size, e.g. `1440 x 900`.")
    theme: str | None = Field(default=None, description="The look of the app, e.g. `dark`.")


class Suggested(BaseModel):
    """The issue a suggestion became."""

    key: str = Field(description="The issue's key in your tracker, e.g. `APP-123`.")
    title: str = Field(description="Its title.")
    url: str = Field(description="Where you open it, as the tracker names it.")
    picture: Literal["none", "attached", "missing"] = Field(
        description="`attached`: the issue has the picture; `missing`: the tracker did not take it; `none`: none given."
    )
    problem: str | None = Field(default=None, description="Why the picture is missing; none if nothing went wrong.")
    followed: bool = Field(
        default=False, description="Whether it stands in the list of your suggestions, so you hear when it is done."
    )


class Followed(BaseModel):
    """A suggestion you sent, and how it stands in your tracker."""

    model_config = ConfigDict(frozen=True)

    key: str = Field(description="The issue's key in your tracker, e.g. `APP-123`.")
    title: str = Field(description="Its title.")
    url: str = Field(description="Where you open it, as the tracker names it.")
    kind: Kind = Field(description="A wish, or a bug.")
    sent_at: AwareDatetime = Field(description="When you sent it.")
    state: str = Field(description="Where it stands, in the tracker's own words, e.g. `open`.")
    closed_at: AwareDatetime | None = Field(default=None, description="When it was closed; none while it is open.")
    done: bool = Field(
        default=False,
        description="Whether it was closed as done; one closed for another reason says which in `state`.",
    )
    released_in: str | None = Field(default=None, description="The first release it is in, e.g. `1.4.0`; none yet.")
    outcome: str | None = Field(
        default=None, description="What was done, or why not, as the tracker says it; none while it is open."
    )
    unfollowed: Literal["moved", "older"] | None = Field(
        default=None,
        description="Why it is shown as it last stood and nobody looks after it: `moved`, it went to another tracker "
        "than the one chosen now; `older`, an older hz sent it and the tracker chosen now does not have it.",
    )


class SuggestionList(BaseModel):
    """What you suggested from this computer, and how each one stands."""

    suggestions: list[Followed] = Field(description="Newest first, at most the last 200.")
    problem: str | None = Field(
        default=None, description="Why some are shown as they stood before, in whole sentences; none if all are new."
    )


class TrackerChoice(BaseModel):
    """A tracker that can take suggestions, for the person to choose."""

    name: str = Field(description="Its name in `suggest.tracker`, e.g. `issues`.")
    label: str = Field(description="The name people see; it says so when the person's work is in it.")


class Readiness(BaseModel):
    """Whether a suggestion can be sent now."""

    ready: bool = Field(description="It is switched on and the tracker you chose takes new issues.")
    reason: str | None = Field(default=None, description="What is missing; none when it is ready.")
    settings: str | None = Field(
        default=None,
        description="The page of Settings that puts it right, e.g. `suggest`; none if no page does or it is switched "
        "off. With one, the app offers Suggest a change all the same and asks who gets it.",
    )
    choices: list[TrackerChoice] = Field(
        default_factory=list[TrackerChoice],
        description="While it is not ready: the trackers to choose from, none of them chosen.",
    )
    unusable: str | None = Field(
        default=None, description="Why the tracker chosen before can't take it, in one sentence; none if none was."
    )
    tracker: str | None = Field(default=None, description="Who takes it, by the name people see, e.g. `Issues`.")
    adapter: str | None = Field(
        default=None,
        description="The same by its name in `suggest.tracker`, for Send to say where the page said it goes.",
    )
    project: str | None = Field(default=None, description="The project there that gets it.")
