"""Point at something in Heinzel and say what should be different: it becomes an issue in the tracker you choose.

The web app's "Suggest a change" sends what it pointed at with a picture; `hz suggest send` files the same from a
terminal. Core knows no tracker: the issue goes to the connector named in `suggest.tracker` (ADR 0141), and nowhere
else. The tracker bound for your work is not asked, and while the setting is empty nothing is sent.
What was sent stands in a list (`hz suggest list`), and a notice says when one is done or closed otherwise.
Preview, off until the feature `point_at_it` is switched on (ADR 0115).
"""

__lazy_modules__ = ["heinzel.modules.suggest._service"]

from datetime import UTC, datetime
from inspect import signature
from typing import Annotated, TypedDict

from pydantic import Field, JsonValue
from rich.console import RenderableType

import heinzel  # NothingDue: an older hz that updates itself finds this module in the new files and lacks the name
from heinzel import CurrentUser, HeinzelError, JobInactive, Kernel, Module, Notifications, Settings, Tracker
from heinzel.kernel import CapabilityView, ProviderLet, Requirement
from heinzel.kernel._text import display_name
from heinzel.modules.suggest._followed import (
    Kept,
    Suggestions,
    closed_key,
    followed,
    listed,
    look,
    next_look,
    sent_to,
    tell_closed,
    waiting,
)
from heinzel.modules.suggest._models import (
    TITLE_LENGTH,
    Followed,
    Kind,
    Place,
    Readiness,
    Suggested,
    SuggestionList,
    SuggestSettings,
)
from heinzel.modules.suggest._picture import ENCODED_LIMIT, decoded_picture, picture_file
from heinzel.modules.suggest._service import body_of, file_suggestion, one_line, title_of
from heinzel.services.core._user_features import users_feature_enabled

FEATURE = "point_at_it"
OFF = (
    f"Suggesting a change is a preview and switched off. Add {FEATURE} to Preview features in Settings, or run "
    f"`hz system config set hz.features '[\"{FEATURE}\"]'`."
)
TRACKER_READ = Requirement.parse("tracker:read")
TRACKER_WRITE = Requirement.parse("tracker:write")
TEXT_LENGTH = 8000
BODY_LIMIT = ENCODED_LIMIT + 64 * 1024
"""The largest request: the picture in base64, and room for the words."""

module = Module("suggest", "Suggest a change to Heinzel: it becomes an issue in the tracker you choose for it.")
module.settings(SuggestSettings)


class _Preview(TypedDict, total=False):
    health_feature: str


# A computer without a tracker is no Doctor finding: the app then offers no "Suggest a change". An hz from before
# 0.9.72 that updates itself loads this new file while its own `operation`, still in memory, lacks the argument.
PREVIEW: _Preview = {"health_feature": FEATURE} if "health_feature" in signature(module.operation).parameters else {}
# An hz from before `suggest.tracker` that updates itself would hand out the tracker bound for the person's work.
OWN_TRACKER = "module" in signature(CapabilityView.serves).parameters
RESTART = "Heinzel was updated: restart it, then suggest a change."


def _taker(view: CapabilityView, need: Requirement) -> tuple[str | None, str]:
    """The tracker `suggest.tracker` names, or none and in one sentence what to choose and how."""
    if not OWN_TRACKER:
        return None, RESTART
    adapter, problem = view.serves(need, module.name)
    if adapter is not None and problem is None:
        return adapter, ""
    why = problem or "no tracker is chosen"
    return None, f"{why[:1].upper()}{why[1:]}: {view.fix(need.capability, module.name)}."


def _shown_name(kernel: Kernel, adapter: str) -> str:
    """The name people see for the tracker `adapter`, e.g. `Issues`."""
    names = (
        display_name(adapter, record.module.summary)
        for record, provider in kernel.lets(ProviderLet)
        if provider.capability == TRACKER_WRITE.capability and provider.adapter == adapter
    )
    return one_line(next(names, display_name(adapter)))


@module.options("suggest.tracker")
def _trackers(kernel: Kernel, view: CapabilityView) -> dict[str, str]:
    """The installed trackers that take new issues, for Settings to offer."""
    return {adapter: _shown_name(kernel, adapter) for adapter in view.takers(module.name, TRACKER_WRITE.capability)}


def _suggestions(settings: Settings) -> Suggestions:
    return Suggestions(settings.state_dir)


module.service(Suggestions, _suggestions)


def render_list(result: SuggestionList) -> RenderableType:
    """One row per suggestion: how it stands, since when, and where to open it."""
    from heinzel.modules.suggest._render import render_list  # noqa: PLC0415 - CLI presentation is loaded only when rendered

    return render_list(result)


@module.operation(private=True, heads={"web"})
def ready(kernel: Kernel, view: CapabilityView, settings: SuggestSettings) -> Readiness:
    """Say whether a suggestion can be sent now, and where it goes."""
    if not users_feature_enabled(FEATURE):
        return Readiness(ready=False, reason=OFF)
    adapter, reason = _taker(view, TRACKER_WRITE)
    if adapter is None:
        return Readiness(ready=False, reason=reason)
    return Readiness(ready=True, tracker=_shown_name(kernel, adapter), project=settings.project)


# The person's own click on Send confirms it, after they saw all that goes along. Never an agent: the issue is filed
# in the owner's name.
@module.operation(
    read_only=False,
    private=True,
    heads={"cli", "web"},
    agents="never",
    requires=["tracker:write"],
    **PREVIEW,
    request_body_limit=BODY_LIMIT,
)
def send(  # noqa: PLR0913, PLR0917 - the injected lets, then what the person sends
    tracker: Tracker,
    view: CapabilityView,
    user: CurrentUser,
    settings: SuggestSettings,
    suggestions: Suggestions,
    text: Annotated[str, Field(min_length=1, max_length=TEXT_LENGTH, description="What should be different.")],
    title: Annotated[
        str | None, Field(max_length=TITLE_LENGTH, description="The issue's title; your first sentence if left out.")
    ] = None,
    kind: Annotated[Kind, Field(description="A wish, or a bug: something that is broken.")] = "wish",
    page: Annotated[str | None, Field(max_length=300, description="The page it is about, e.g. `Today`.")] = None,
    element: Annotated[
        str | None, Field(max_length=300, description="The element it is about, by the name you see.")
    ] = None,
    window: Annotated[str | None, Field(max_length=100, description="The window's size, e.g. `1440 x 900`.")] = None,
    theme: Annotated[str | None, Field(max_length=100, description="The app's look, e.g. `dark`.")] = None,
    picture: Annotated[
        str | None,
        Field(
            max_length=ENCODED_LIMIT,
            description="A PNG or JPEG of at most 3 MB: the path of the file; the app sends it as base64.",
        ),
    ] = None,
) -> Suggested:
    """File a suggestion about Heinzel as an issue in the tracker you chose for it, with its place and a picture.

    Raises:
        HeinzelError: If the preview is off, no tracker is chosen, the text or the picture can't be used, or the
            tracker refused the issue.
    """
    if not users_feature_enabled(FEATURE):
        raise HeinzelError(OFF)
    adapter, reason = _taker(view, TRACKER_WRITE)
    if adapter is None:
        raise HeinzelError(reason)
    caller = user.context()
    data = None
    if picture:
        # Only the person's own terminal names a file: a path from the network could be any file of this computer.
        data = picture_file(picture) if caller.authentication == "cli" else decoded_picture(picture)
    place = Place(page=page, element=element, window=window, theme=theme)
    issue, sent = file_suggestion(
        tracker,
        settings.project,
        caller.principal.id,
        kind,
        title_of(title) if title and one_line(title) else title_of(text),
        body_of(text, place),
        data,
    )
    followed = suggestions.follow(adapter, settings.project, issue, kind, datetime.now(UTC))
    return sent.model_copy(update={"followed": followed})


@module.operation(
    name="list",
    private=True,
    heads={"cli", "web"},
    requires=["tracker:read"],
    optional=True,
    **PREVIEW,
    render=render_list,
)
def list_(tracker: Tracker, view: CapabilityView, suggestions: Suggestions) -> SuggestionList:
    """Show what you suggested from this computer and how each one stands now in the tracker that got it."""
    book = suggestions.read()
    if not followed(book, now := datetime.now(UTC)):
        return listed(book)
    adapter, reason = _taker(view, TRACKER_READ)
    if adapter is None:
        return listed(book, problem=reason)
    try:
        return listed(book, look(tracker, followed(sent_to(adapter, book), now), now))
    except HeinzelError as exc:
        return listed(book, problem=one_line(str(exc)))


@module.operation(name="look", private=True, heads=set(), requires=["tracker:read"], optional=True, **PREVIEW)
def look_now(tracker: Tracker, view: CapabilityView, suggestions: Suggestions) -> list[Kept]:
    """How your suggestions stand now in the tracker that got them, for the background job.

    Raises:
        HeinzelError: If no tracker is chosen, or it can't be asked.
    """
    adapter, reason = _taker(view, TRACKER_READ)
    if adapter is None:
        raise HeinzelError(reason)
    now = datetime.now(UTC)
    return look(tracker, waiting(sent_to(adapter, suggestions.read()), now), now)


# While nothing you sent is open it rests until the list changes or a closed one has its daily look (ADR 0169); a
# changed setting, such as another tracker, wakes it too.
@module.job(every="10m", name="progress", timeout="2m")
def progress(
    kernel: Kernel, suggestions: Suggestions, notifications: Notifications, view: CapabilityView
) -> JsonValue | JobInactive | heinzel.NothingDue:
    """Look how your suggestions stand where they were sent, and tell you when one is done or closed otherwise."""
    if not users_feature_enabled(FEATURE):
        return heinzel.NothingDue(result=JobInactive(reason=OFF))
    now = datetime.now(UTC)
    book = suggestions.read()
    if waiting(book, now):
        adapter, reason = _taker(view, TRACKER_READ)
        if adapter is None:
            return JobInactive(reason=reason)
        book = sent_to(adapter, book)
    if not waiting(book, now):
        nobody = JobInactive(reason="No suggestion is open.")
        return heinzel.NothingDue(result=nobody, until=next_look(book, now), unless=(suggestions.path,))
    try:
        looked = kernel.call(look_now)
    except HeinzelError as exc:  # a tracker that is away is no fault of this job: the next look finds it again
        return {"told": 0, "problem": one_line(str(exc))}
    told = suggestions.settle(looked, lambda shown: tell_closed(notifications, shown))
    if told:
        notifications.forget_completed({closed_key(shown) for shown in told})
    return {"told": len(told)}


__all__ = ["Followed", "Readiness", "SuggestSettings", "Suggested", "SuggestionList", "module"]
