"""Point at something in Heinzel and say what should be different: it becomes an issue in the tracker you choose.

The web app's "Suggest a change" sends what it pointed at with a picture; `hz suggest send` files the same from a
terminal. Core knows no tracker: the issue goes to the connector named in `suggest.tracker` (ADR 0141), and nowhere
else. The tracker bound for your work is not asked, and while the setting is empty nothing is sent.
What was sent stands in a list (`hz suggest list`), and a notice says when one is done or closed otherwise.
On for everybody; the setting `hz.point_at_it` switches it off (ADR 0115).
"""

__lazy_modules__ = ["heinzel.modules.suggest._service"]

from datetime import UTC, datetime
from inspect import signature
from typing import Annotated, NamedTuple, Protocol, TypedDict, runtime_checkable

from pydantic import Field, JsonValue
from rich.console import RenderableType

import heinzel  # NothingDue: an older hz that updates itself finds this module in the new files and lacks the name
from heinzel import CurrentUser, HeinzelError, JobInactive, Kernel, Module, Notifications, Settings, Tracker
from heinzel.kernel import NO_ADAPTER, CapabilityView, ProviderLet, Requirement, SettingsLet
from heinzel.kernel._text import display_name
from heinzel.modules.suggest._followed import (
    Look,
    Suggestions,
    closed_key,
    followed,
    left_behind,
    listed,
    listed_now,
    look,
    next_look,
    opened,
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
    TrackerChoice,
)
from heinzel.modules.suggest._picture import ENCODED_LIMIT, decoded_picture, picture_file
from heinzel.modules.suggest._service import body_of, file_suggestion, one_line, title_of
from heinzel.services.core._user_features import users_feature_enabled

FEATURE = "point_at_it"
OFF_IN_THE_APP = "Suggesting a change is switched off. Switch on “Suggest a change” under System in Settings."
OFF = f"{OFF_IN_THE_APP[:-1]}, or run `hz system config set hz.{FEATURE} true`."
TRACKER_READ = Requirement.parse("tracker:read")
TRACKER_WRITE = Requirement.parse("tracker:write")
TEXT_LENGTH = 8000
BODY_LIMIT = ENCODED_LIMIT + 64 * 1024
"""The largest request: the picture in base64, and room for the words."""

module = Module("suggest", "Suggest a change to Heinzel: it becomes an issue in the tracker you choose for it.")
module.settings(SuggestSettings)


class _Switched(TypedDict, total=False):
    health_feature: str


# A computer without a tracker is no Doctor finding: the app asks for one when it is first needed. An hz from before
# 0.9.72 that updates itself loads this new file while its own `operation`, still in memory, lacks the argument.
SWITCHED: _Switched = {"health_feature": FEATURE} if "health_feature" in signature(module.operation).parameters else {}
# An hz from before `suggest.tracker` that updates itself would hand out the tracker bound for the person's work.
OWN_TRACKER = "module" in signature(CapabilityView.serves).parameters
RESTART = "Heinzel was updated: restart it, then suggest a change."
CHANGED = "Another tracker was chosen for your suggestions just now: look again."
UNSAID = "This page is from before an update. Load it again, then open Suggest a change: your words are still there."
AS_BEFORE = "This is how they stood before."


class _Missing(NamedTuple):
    """Why no tracker takes a suggestion, in one sentence with what to do about it."""

    terminal: str
    app: str
    settings: str | None = None
    """The page of Settings that puts it right."""
    unusable: str | None = None
    """What is wrong with the one that was chosen, alone; none if none was."""


def _taker(view: CapabilityView, settings: SuggestSettings, need: Requirement) -> str | _Missing:
    """The tracker `suggest.tracker` names, or why there is none."""
    if not OWN_TRACKER:
        return _Missing(RESTART, RESTART)
    adapter, problem = view.serves(need, module.name)
    if adapter is not None and problem is None:
        return adapter
    why = problem or "no tracker is chosen"
    terminal = f"{why[:1].upper()}{why[1:]}: {view.fix(need.capability, module.name)}."
    page = "suggest" if view.takers(module.name, need.capability) else "plugins"
    do = "Choose one in Settings." if page == "suggest" else "Add a plugin in Settings that takes new issues."
    name = settings.tracker
    if name in {None, "", NO_ADAPTER}:
        return _Missing(terminal, f"No tracker is chosen for your suggestions. {do}", page)
    if adapter is not None:
        why = "can only be read" if "write" in need.modes else "can't be read"
    else:
        why = "comes from several plugins" if name in view.installed(need.capability) else "is not installed"
    unusable = f"The tracker chosen for your suggestions, {name}, {why}."
    return _Missing(terminal, f"{unusable} {do}", page, unusable)


def _asked(view: CapabilityView, settings: SuggestSettings) -> str | _Missing:
    """The tracker an injected `Tracker` asks: `settings` were read before it, so none was chosen in between."""
    adapter = _taker(view, settings, TRACKER_READ)
    return adapter if isinstance(adapter, _Missing) or adapter == settings.tracker else _Missing(CHANGED, CHANGED)


def _shown_name(kernel: Kernel, adapter: str) -> str:
    """The name people see for the tracker `adapter`, e.g. `Issues`."""
    names = (
        display_name(adapter, record.module.summary)
        for record, provider in kernel.lets(ProviderLet)
        if provider.capability == TRACKER_WRITE.capability and provider.adapter == adapter
    )
    return one_line(next(names, display_name(adapter)))


@runtime_checkable
class _AdapterSettings(Protocol):
    """A connector may still need setup even after it was chosen (ADR 0141)."""

    def adapter_configured(self, capability: str, adapter: str) -> bool:
        """Check the settings alone, without contacting the tracker."""
        ...


def _needs_setup(kernel: Kernel, adapter: str) -> _Missing | None:
    """Ask only the chosen provider's own settings. Checking must never build a tracker or ask the work tracker."""
    for record, provider in kernel.lets(ProviderLet):
        if provider.capability != TRACKER_WRITE.capability or provider.adapter != adapter:
            continue
        for let in record.module.lets:
            if not isinstance(let, SettingsLet) or not issubclass(let.model, _AdapterSettings):
                continue
            try:
                configured = kernel.resolve(let.model).adapter_configured(provider.capability, adapter)
            except Exception:  # noqa: BLE001 - a plugin's error may include private settings
                configured = False
            if configured is not True:
                name = _shown_name(kernel, adapter)
                why = f"Set up {name} in Settings before sending suggestions."
                return _Missing(why, why, record.qualname)
    return None


@module.options("suggest.tracker")
def _trackers(kernel: Kernel, view: CapabilityView) -> dict[str, str]:
    """The installed trackers that take new issues, for Settings to offer; it says which one the person's work is in."""
    capability = TRACKER_WRITE.capability
    return {
        adapter: _shown_name(kernel, adapter) + (" (your work is in it)" if adapter == view.bound(capability) else "")
        for adapter in view.takers(module.name, capability)
    }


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
        return Readiness(ready=False, reason=OFF_IN_THE_APP)
    adapter = _taker(view, settings, TRACKER_WRITE)
    if isinstance(adapter, _Missing):
        # An older hz in memory names no page of Settings: its view can't say either which trackers take one.
        offered = _trackers(kernel, view) if adapter.settings else {}
        return Readiness(
            ready=False,
            reason=adapter.app,
            settings=adapter.settings,
            choices=[TrackerChoice(name=name, label=label) for name, label in offered.items()],
            unusable=adapter.unusable,
        )
    if setup := _needs_setup(kernel, adapter):
        return Readiness(ready=False, reason=setup.app, settings=setup.settings, tracker=_shown_name(kernel, adapter))
    return Readiness(ready=True, tracker=_shown_name(kernel, adapter), adapter=adapter, project=settings.project)


# The person's own click on Send confirms it, after they saw all that goes along. Never an agent: the issue is filed
# in the owner's name.
@module.operation(
    read_only=False,
    private=True,
    heads={"cli", "web"},
    agents="never",
    requires=["tracker:write"],
    **SWITCHED,
    request_body_limit=BODY_LIMIT,
)
def send(  # noqa: PLR0913, PLR0917 - the injected lets, then what the person sends
    settings: SuggestSettings,  # before the tracker they name: `_stays` compares them with what is chosen after it
    tracker: Tracker,
    kernel: Kernel,
    view: CapabilityView,
    user: CurrentUser,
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
    to_tracker: Annotated[
        str | None,
        Field(max_length=200, description="Send it only if this is the tracker it goes to, e.g. `issues`."),
    ] = None,
    to_project: Annotated[
        str | None, Field(max_length=200, description="Send it only if this is the project it goes to.")
    ] = None,
) -> Suggested:
    """File a suggestion about Heinzel as an issue in the tracker you chose, with its place and a picture.

    Raises:
        HeinzelError: If it is switched off, no tracker is chosen, it would go elsewhere than the page said, the text
            or the picture can't be used, or the tracker refused the issue.
    """
    caller = user.context()
    terminal = caller.authentication == "cli"
    if not users_feature_enabled(FEATURE):
        raise HeinzelError(OFF if terminal else OFF_IN_THE_APP)
    adapter = _taker(view, settings, TRACKER_WRITE)
    if isinstance(adapter, _Missing):  # the kernel refuses most of these before; the app then shows what `ready` says
        raise HeinzelError(adapter.terminal)
    if not terminal and not (to_tracker and to_project):
        raise HeinzelError(UNSAID)
    goes = (adapter, kernel.resolve(SuggestSettings).project)
    # `tracker` is the one of `settings`; the page may have shown an earlier choice.
    if {(settings.tracker, settings.project), (to_tracker or goes[0], to_project or goes[1])} != {goes}:
        where = adapter if terminal else _shown_name(kernel, adapter)  # `--to-tracker` takes the adapter's name
        again = "" if terminal else " Press Send again and it goes there."
        msg = f"It would go to {where}, project {goes[1]}, now.{again}"
        raise HeinzelError(msg)
    if setup := _needs_setup(kernel, adapter):
        raise HeinzelError(setup.app)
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
    **SWITCHED,
    render=render_list,
)
def list_(  # noqa: PLR0913, PLR0917 - the injected lets
    settings: SuggestSettings,  # before the tracker they name (`_asked`)
    tracker: Tracker,
    kernel: Kernel,
    view: CapabilityView,
    user: CurrentUser,
    suggestions: Suggestions,
) -> SuggestionList:
    """Show what you suggested from this computer and how each one stands now in the tracker that got it."""
    book = suggestions.read()
    if not followed(book, now := datetime.now(UTC)):
        return listed(book)
    adapter = _asked(view, settings)
    if isinstance(adapter, _Missing):
        why = adapter.terminal if user.context().authentication == "cli" else adapter.app
        return listed(book, f"{why} {AS_BEFORE}")
    looked = look(tracker, adapter, opened(sent_to(adapter, book), now), now)
    before = "Some are shown as they stood before." if looked.seen else AS_BEFORE
    away = f"{before} Your tracker did not answer now: {looked.problem.rstrip('.')}." if looked.problem else ""
    moved = [kept.tracker for kept in left_behind(adapter, book, now) if kept.tracker is not None]
    said = " ".join(filter(None, [away, _moved(kernel, moved)]))
    return listed_now(book, adapter, looked, now, said or None)


def _moved(kernel: Kernel, trackers: list[str]) -> str:
    """How many suggestions went to other `trackers` than the one chosen now, one name for each suggestion."""
    if not trackers:
        return ""
    names = " and ".join(_shown_name(kernel, adapter) for adapter in dict.fromkeys(trackers))
    stands = "it stood" if len(trackers) == 1 else "they stood"
    are = "is" if len(set(trackers)) == 1 else "are"
    return f"{len(trackers)} of these went to {names}, which {are} not chosen any more: this is how {stands} before."


@module.operation(name="look", private=True, heads=set(), requires=["tracker:read"], optional=True, **SWITCHED)
def look_now(
    settings: SuggestSettings,  # before the tracker they name (`_asked`)
    tracker: Tracker,
    view: CapabilityView,
    suggestions: Suggestions,
) -> Look:
    """How your suggestions stand now in the tracker that got them, for the background job.

    Raises:
        HeinzelError: If no tracker is chosen.
    """
    adapter = _asked(view, settings)
    if isinstance(adapter, _Missing):
        raise HeinzelError(adapter.terminal)
    now = datetime.now(UTC)
    return look(tracker, adapter, waiting(sent_to(adapter, suggestions.read()), now), now)


# While nothing you sent is open it rests until the list changes or a closed one has its daily look (ADR 0169); a
# changed setting, such as another tracker, wakes it too.
@module.job(every="10m", name="progress", timeout="2m")
def progress(
    kernel: Kernel,
    settings: SuggestSettings,
    suggestions: Suggestions,
    notifications: Notifications,
    view: CapabilityView,
) -> JsonValue | JobInactive | heinzel.NothingDue:
    """Look how your suggestions stand where they were sent, and tell you when one is done or closed otherwise."""
    if not users_feature_enabled(FEATURE):
        return heinzel.NothingDue(result=JobInactive(reason=OFF))
    now = datetime.now(UTC)
    book, left = suggestions.read(), 0
    if followed(book, now):
        adapter = _taker(view, settings, TRACKER_READ)
        if isinstance(adapter, _Missing):
            return JobInactive(reason=adapter.terminal)
        left = len(left_behind(adapter, book, now))
        book = sent_to(adapter, book)
    if not waiting(book, now):
        old = sum(kept.tracker is None for kept in followed(book, now))
        others = ", ".join(
            f"{many} from before {'is' if many == 1 else 'are'} {how}"
            for many, how in ((old, "looked for once a day"), (left, "not followed any more"))
            if many
        )
        there = f" in the tracker chosen now; {others}" if others else ""
        nobody = JobInactive(reason=f"No suggestion is open{there}.")
        return heinzel.NothingDue(result=nobody, until=next_look(book, now), unless=(suggestions.path,))
    try:
        looked = kernel.call(look_now)
    except HeinzelError as exc:  # no tracker is chosen any more: the next run says so
        return {"told": 0, "problem": one_line(str(exc))}
    told = suggestions.settle(looked, lambda shown: tell_closed(notifications, shown))
    if told:
        notifications.forget_completed({closed_key(shown) for shown in told})
    result: dict[str, JsonValue] = {"told": len(told)}
    if left:
        result["not_followed"] = left
    if looked.problem:  # a tracker that is away is no fault of this job: the next look finds it again
        result["problem"] = looked.problem
    return result


__all__ = ["Followed", "Readiness", "SuggestSettings", "Suggested", "SuggestionList", "module"]
