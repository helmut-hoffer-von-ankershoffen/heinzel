"""Chrome's profiles and sites as the signed Mac app lists them, after the person's press there, checked (ADR 0189).

macOS 27 keeps every program out of Chrome's folder until the person allows it by name, and hz's service, a Python that
launchd started, has no name that could be allowed. The Mac app has one. So it lists the profiles (`cookies_profiles`)
and a profile's sites (`cookies_sites`): folder names and the names the person gave them, sites and how many cookies
each has. An answer with any other field, a site that is none, a second line for one site or a number out of bounds is
refused whole, as the import's answer is. Where the app has no list it says in one word why, and hz has the sentence.

The person allows the app, not every program that can reach hz. So the app lists only for the grant of a press in its
own window, on every version of macOS (`Listing`). That grant goes back to whoever asked, in the answer; hz neither
keeps nor logs it, so the next one who asks meets the question too. hz itself never looks at Chrome's folder: nobody
could press anything there.

A file of its own: a published hz that has replaced its files still holds its old `_wire` in memory.
"""

__lazy_modules__ = ["heinzel.modules.ui.browser.cookie._sites"]

from collections.abc import Callable
from typing import Annotated, Final, Literal

from pydantic import ConfigDict, Field, JsonValue, ValidationError

from heinzel.kernel import HeinzelError
from heinzel.modules.ui.browser.cookie._sites import site_of
from heinzel.spec._model import BaseModel

PROFILE: Final = r"^(Default|Profile [1-9][0-9]{0,2})$"
SITE: Final = r"^[a-z0-9.-]{1,253}$"
NAME: Final = r"^[^\x00-\x1f\x7f-\x9f\u061c\u200e\u200f\u2028-\u202e\u2066-\u2069]{1,80}$"
"""One line without the characters a terminal acts on or that turn the reading direction."""
PROFILES_LIMIT: Final = 100
LISTED_SITES_LIMIT: Final = 10_000

SHOW_SECONDS: Final = 100
"""How long the app's window waits for the person, as `CONSENT_SECONDS` of `_wire` says for an import."""
GRANT: Final = r"^[A-Za-z0-9_-]{43}$"

SETTING: Final = "System Settings, Privacy & Security, Files & Folders"
"""Where macOS keeps this choice: macOS 27 lists there what asked for "files, folders, and other app data"."""
OPEN_APP: Final = (
    "Only the Heinzel Mac app shows Chrome's sites, and only after you press Show in its own window. "
    "Open the app on this Mac, then try again."
)
UPDATE_APP: Final = "The open Heinzel Mac app is too old to show Chrome's sites. Update the app, then try again."
NO_TERMINAL: Final = (
    "Chrome's profiles and sites are shown only to a person at a terminal, not to a script, a pipe or with --json. "
    "Run this yourself in a terminal window, or open Settings, Browser."
)
NOT_SHOWN: Final = "Nothing was shown: you did not allow it in the Heinzel Mac app's window."
REFUSED_LIST: Final = "The Mac app's list from Chrome is not profiles, sites and counts alone, so it is not used."
WHY_NOT: Final = {
    "blocked": f"macOS keeps Heinzel out of Chrome's data: allow it in {SETTING}, then try again.",
    "waiting": (
        "macOS has not let Heinzel use Chrome's data yet: answer its question, "
        f"or allow it in {SETTING}, then try again."
    ),
    "unreadable": "Heinzel could not read Chrome's data just now. Open Chrome, quit it, then try again.",
    "ungranted": "The five minutes in which Heinzel may show Chrome's sites are over. Try again.",
}
"""The person's sentence for each word of the app but `missing`, which depends on what was asked."""
NO_CHROME: Final = "Google Chrome is not set up for you on this Mac: there is no Chrome profile to import from."

Ask = Callable[[str, dict[str, JsonValue]], dict[str, JsonValue]]


class NoChromeError(HeinzelError):
    """Chrome is not set up for this person, so there is nothing to import on this computer."""


class ShowRequest(BaseModel):
    """`cookies_consent` for lists: the app asks the person whether it may show them; its answer is the grant."""

    model_config = ConfigDict(extra="forbid", strict=True)

    purpose: Literal["list"]
    seconds: Annotated[int, Field(ge=1, le=SHOW_SECONDS)]


class Pressed(BaseModel):
    """The app's answer after the person pressed Show; anything else is a no."""

    model_config = ConfigDict(extra="forbid", strict=True)

    allowed: Literal[True]
    grant: Annotated[str, Field(pattern=GRANT)]


class ProfilesRequest(BaseModel):
    """`cookies_profiles`: Chrome's profiles, for the grant of a press."""

    model_config = ConfigDict(extra="forbid", strict=True)

    grant: Annotated[str, Field(pattern=GRANT)]


class SitesRequest(ProfilesRequest):
    """`cookies_sites`: the sites of one profile."""

    profile: Annotated[str, Field(pattern=PROFILE)]


class ListedProfile(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    id: Annotated[str, Field(pattern=PROFILE)]
    name: Annotated[str, Field(pattern=NAME)]


class ProfilesAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    state: Literal["listed"]
    profiles: Annotated[list[ListedProfile], Field(max_length=PROFILES_LIMIT)]


class ListedSite(BaseModel):
    """A site and how many cookies an import would bring, never a cookie's name or value."""

    model_config = ConfigDict(extra="forbid", strict=True)

    site: Annotated[str, Field(pattern=SITE)]
    cookies: Annotated[int, Field(ge=1, le=100_000)]


class SitesAnswer(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    state: Literal["listed"]
    sites: Annotated[list[ListedSite], Field(max_length=LISTED_SITES_LIMIT)]
    skipped: Annotated[int, Field(ge=0, le=1_000_000)]


class NotListed(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    state: Literal["blocked", "waiting", "missing", "unreadable", "ungranted"]


class NotShownError(HeinzelError):
    """The person did not allow the lists in the app's window."""


class Listing:
    """What one caller may be shown: under the grant they brought, or the one the person gives now.

    An `Ask` for `app_profiles` and `app_sites`. `grant` is then the one that is good, for the caller to bring again.
    That holds too where the app has no list to show: nobody presses again only because macOS has yet to be told.
    """

    def __init__(self, ask: Ask, grant: str | None, tell: Callable[[], None] | None = None) -> None:
        """`ask` sends one request to the app, `grant` is what the caller brought, `tell` says that a window waits."""
        self._ask = ask
        self._tell = tell
        self.grant = grant

    def __call__(self, action: str, arguments: dict[str, JsonValue]) -> dict[str, JsonValue]:
        """One list. Without a grant that is still good, the app asks the person first.

        Raises:
            NotShownError: If the person did not allow it.
        """
        if self.grant is not None:
            answer = self._ask(action, {"grant": self.grant, **arguments})
            if answer != {"state": "ungranted"}:
                return answer
        self.grant = None
        if self._tell is not None:
            self._tell()
        answer = self._ask("cookies_consent", {"purpose": "list", "seconds": SHOW_SECONDS})
        try:
            self.grant = Pressed.model_validate(answer).grant
        except ValidationError:
            raise NotShownError(NOT_SHOWN) from None
        return self._ask(action, {"grant": self.grant, **arguments})


def _listed[Answer: BaseModel](answer: dict[str, JsonValue], shape: type[Answer], missing: HeinzelError) -> Answer:
    """The checked list, or why there is none.

    Raises:
        HeinzelError: In the person's words, if the app has no list, or its answer has any other shape.
    """
    try:
        return shape.model_validate(answer)
    except ValidationError:
        pass
    try:
        state = NotListed.model_validate(answer).state
    except ValidationError:
        raise HeinzelError(REFUSED_LIST) from None
    raise missing if state == "missing" else HeinzelError(WHY_NOT[state])


def app_profiles(ask: Ask) -> list[tuple[str, str]]:
    """Each Chrome profile's folder name and the name the person gave it, as the app lists them.

    Raises:
        NoChromeError: If there is no Chrome for this person.
        HeinzelError: If the app may not or cannot read Chrome's data, or its answer is not a list of profiles alone.
    """
    listed = _listed(ask("cookies_profiles", {}), ProfilesAnswer, NoChromeError(NO_CHROME)).profiles
    if len({item.id for item in listed}) != len(listed):
        raise HeinzelError(REFUSED_LIST)
    return [(item.id, item.name) for item in listed]


def app_sites(ask: Ask, profile: str) -> tuple[dict[str, int], int]:
    """The profile's sites with their cookie counts, and how many cookies are never imported, as the app lists them.

    Raises:
        HeinzelError: If the app may not or cannot read Chrome's data, or its answer is not sites and counts alone.
    """
    missing = HeinzelError(f"Chrome has no profile {profile!r} here; `hz ui browser cookie profiles` lists them.")
    answer = _listed(ask("cookies_sites", {"profile": profile}), SitesAnswer, missing)
    counts = {item.site: item.cookies for item in answer.sites}
    if len(counts) != len(answer.sites) or any(site_of(site) != site for site in counts):
        raise HeinzelError(REFUSED_LIST)
    return counts, answer.skipped
