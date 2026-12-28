"""How a Heinzel is set besides its look, its words and its jobs, and where its person changes that (ADR 0220).

Its AI, the limits, what it may read or alert to, its folders, what is switched off for it: it had to guess these, or
it heard them only when a call was refused. Now `heinzel_read` tells each of them as it is, with the place where it is
changed. This only looks: what only the person may decide stays with them, and no value in here is a yes.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._about_itself",
    "heinzel.modules.heinzel._alerts",
    "heinzel.modules.heinzel._chat_places",
    "heinzel.modules.heinzel._data_hour",
    "heinzel.modules.heinzel._data_journal",
    "heinzel.modules.heinzel._given_folders",
    "heinzel.modules.heinzel._key_limit",
    "heinzel.modules.heinzel._models",
    "heinzel.modules.heinzel._note_tools",
    "heinzel.modules.heinzel._skill_shelf",
    "heinzel.modules.heinzel._talk_length",
    "heinzel.modules.heinzel._topics",
]

from pathlib import Path
from typing import TYPE_CHECKING, Any, Final

from heinzel import Config, NoticeKind, Notifications
from heinzel.modules.heinzel._about_itself import LEFT_OUT
from heinzel.modules.heinzel._alerts import Alerts
from heinzel.modules.heinzel._chat_places import off_here, servers_of
from heinzel.modules.heinzel._data_hour import clock_words, hours, until
from heinzel.modules.heinzel._data_journal import WORDS, always_since
from heinzel.modules.heinzel._given_folders import folders_of
from heinzel.modules.heinzel._key_limit import costs_so_far
from heinzel.modules.heinzel._models import HeinzelSettings
from heinzel.modules.heinzel._note_tools import or_none
from heinzel.modules.heinzel._skill_shelf import SkillShelf
from heinzel.modules.heinzel._talk_length import chosen_length
from heinzel.modules.heinzel._topics import Topics

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from heinzel import Kernel, SessionEvent
    from heinzel.modules.heinzel._session_crud import SessionCrud

_MEANS: Final = (
    "How you are set, as it is now. Asked about it, say the value. `changed` is where: only your person changes what "
    "stands there, so tell them where, and never say that you did."
)
_UNREAD: Final = "can't be read now, so say that you don't know"
_SETTINGS: Final = "in Settings, where the search finds each by its name here"
_PAGE: Final = "on your page, under what you "
UNSAID: Final = "none"

type _Part = dict[str, Any]


def _title(setting: str) -> str:
    """What Settings call it."""
    return HeinzelSettings.model_fields[setting].title or setting


def _ai(crud: "SessionCrud", session: str) -> _Part:
    """The AI its page says; what an answer runs on stands beside it (`think_change`)."""
    chosen, _ = crud.intelligence(session)
    return {
        "thinks": "as hard as hz finds right" if chosen.level == "auto" else chosen.level,
        "ai": chosen.provider or "the one hz uses for everybody",
        "exact_model": chosen.model or "none chosen, so it goes by how hard you think",
        "changed": f"{_PAGE}think with; for this talk alone think_change does it",
    }


def _limits(crud: "SessionCrud", events: "Sequence[SessionEvent]") -> _Part:
    """What hz lets it use, by the names in Settings; the day of its jobs has an entry of its own (`a_day`)."""
    costs = costs_so_far(crud.costs(), events, crud.clock())
    now = Config.load(Path.home()).settings(HeinzelSettings, "heinzel")
    return {
        _title("session_max_usd"): f"${costs.session_max_usd:.2f}, ${costs.spent_usd:.2f} of it used",
        _title("all_month_max_usd"): f"${costs.all_month_max_usd:.2f}",
        _title("message_max_usd"): f"${costs.message_max_usd:.2f}",
        _title("searches_month_max"): f"{now.searches_month_max}, for all Heinzels together",
        _title("chat_requests"): now.chat_requests,
        _title("chat_minutes"): f"{now.chat_minutes} minutes",
        "with_a_subscription": "what it covers counts into none of the limits in dollars",
        "changed": _SETTINGS,
    }


def _data(crud: "SessionCrud", events: "Sequence[SessionEvent]") -> _Part:
    """The kinds of the person's data it may read here without asking."""
    now = {WORDS[kind]: "always" for kind in always_since(events)}
    for kind, pressed in hours(events, crud.clock()).items():
        if (ends := until(pressed.data)) is not None:
            now.setdefault(WORDS[kind], f"until {clock_words(ends)}")
    return {
        "without_asking": now or UNSAID,
        "else": "a card asks them when you want to read it",
        "changed": f"{_PAGE}may look at; stop_reading ends what has a time",
    }


def _folders(crud: "SessionCrud", session: str) -> _Part:
    """The folders it was given, and what it may do there."""
    given = [
        {"name": each.name, "may": "look and change" if each.change else "look"}
        | ({"closed_now": each.why} if each.why else {})
        for each in folders_of(crud, session)
    ]
    return {"now": given or UNSAID, "changed": f"{_PAGE}may look at; a new one comes with the plus of this chat"}


def _topics(kernel: "Kernel", session: str) -> _Part:
    """The topics it hears of by itself."""
    topics = Topics(kernel)
    awake = topics.at_once(session)
    now = [f"#{each}{', at once' if each in awake else ''}" for each in topics.follows(session)]
    return {"now": now or UNSAID, "changed": "you do it, with tag_follow"}


def _alerts(kernel: "Kernel", crud: "SessionCrud", session: str, *, hears_all: bool) -> _Part:
    """What it may bring up on the screen; the words may repeat what it had read."""
    rights = Alerts(kernel, crud).allowed(session)
    now = [f"{each.what if hears_all else LEFT_OUT}{', also at night' if each.at_night else ''}" for each in rights]
    return {"now": now or UNSAID, "changed": f"{_PAGE}alert to; a new one begins when they say “alert me”"}


def _notices(kernel: "Kernel") -> _Part:
    """Whether what it tells reaches its person at all."""
    notices = kernel.resolve(Notifications)
    phone = {True: "yes", False: "no"}.get(notices.reaches_a_phone(), "not known")  # type: ignore[arg-type]
    return {
        "now": "switched off, so nothing you tell pops up" if notices.switched_off(NoticeKind.HEINZEL) else "on",
        "on_iphone_or_ipad": phone,
        "changed": "in Settings, under Notifications",
    }


def _off(kernel: "Kernel", session: str, events: "Sequence[SessionEvent]") -> _Part:
    """What is there and switched off for it: without this it would say that there is no such thing."""
    places, shelf = off_here(events), SkillShelf(kernel)
    kept = shelf.off()
    skills = [each.name for each in shelf.all() if each.state == "on" and session in kept.get(each.id, ())]
    return {
        "connectors_in_this_chat": sorted(servers_of(kernel, places) or places) or UNSAID,
        "skills": skills or UNSAID,
        "changed": "a connector beside this chat, under its tools; a skill on your page, under your skills",
    }


def _calendar(kernel: "Kernel", session: str) -> _Part:
    """Whether it is the one that counts down to the meetings."""
    # Imported here: a published process finishing its update on this tree may not have the name yet.
    from heinzel import CalendarHeinzel  # noqa: PLC0415

    speaker = kernel.resolve(CalendarHeinzel).speaker()
    who = "nobody" if speaker is None else "you" if speaker.session == session else speaker.name
    return {"now": who, "changed": "in a terminal, with hz heinzel calendar-heinzel-choose"}


def _summary(events: "Sequence[SessionEvent]") -> _Part:
    """How long this talk may get before its older part is only a summary to it."""
    chosen = chosen_length(events)
    usual = Config.load(Path.home()).settings(HeinzelSettings, "heinzel").chat_history_kb
    return {
        "now": f"at {chosen} kB, chosen for this chat" if chosen else f"by itself, at {usual} kB",
        "changed": "beside this chat, where it says how full your memory of it is",
    }


def what_holds(
    kernel: "Kernel | None", crud: "SessionCrud", session: str, events: "Sequence[SessionEvent]", *, hears_all: bool
) -> dict[str, Any]:
    """Each of these as it is now, for the Heinzel itself; one that can't be read says so and hides none of the others.

    `hears_all`: its chat may hear what repeats private data.
    """
    parts: dict[str, Callable[[], _Part]] = {
        "your_ai": lambda: _ai(crud, session),
        "limits": lambda: _limits(crud, events),
        "data_you_may_read_here": lambda: _data(crud, events),
        "folders_you_were_given": lambda: _folders(crud, session),
        "this_talk_is_summed_up": lambda: _summary(events),
    }
    if kernel is not None:
        parts |= {
            "topics_you_follow": lambda: _topics(kernel, session),
            "you_may_alert_them_to": lambda: _alerts(kernel, crud, session, hears_all=hears_all),
            "notifications": lambda: _notices(kernel),
            "switched_off_for_you": lambda: _off(kernel, session, events),
            "who_speaks_for_the_calendar": lambda: _calendar(kernel, session),
        }
    return {"what_this_means": _MEANS} | {name: or_none(part) or _UNREAD for name, part in parts.items()}


__all__ = ["what_holds"]
