"""Chrome's profiles and sites as the signed Mac app lists them, checked (ADR 0189).

macOS 27 keeps every program out of Chrome's folder until the person allows it by name, and hz's service, a Python that
launchd started, has no name that could be allowed. The Mac app has one. So it lists the profiles (`cookies_profiles`)
and a profile's sites (`cookies_sites`): folder names and the names the person gave them, sites and how many cookies
each has. An answer with any other field, a site that is none, a second line for one site or a number out of bounds is
refused whole, as the import's answer is. Where the app has no list it says in one word why, and hz has the sentence.

A file of its own: a published hz that has replaced its files still holds its old `_wire` and `_chrome` in memory.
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
PROFILES_LIMIT: Final = 100
LISTED_SITES_LIMIT: Final = 10_000

SETTING: Final = "System Settings, Privacy & Security, Files & Folders"
"""Where macOS keeps this choice: macOS 27 lists there what asked for "files, folders, and other app data"."""
OPEN_APP: Final = (
    "macOS keeps hz out of Chrome's data. Open the Heinzel Mac app on this Mac, then try again: "
    "the app is what you can allow in macOS."
)
UPDATE_APP: Final = (
    "macOS keeps hz out of Chrome's data, and the open Heinzel Mac app is too old to read it instead. "
    "Update the app, then try again."
)
REFUSED_LIST: Final = "The Mac app's list from Chrome is not profiles, sites and counts alone, so it is not used."
WHY_NOT: Final = {
    "blocked": f"macOS keeps Heinzel out of Chrome's data: allow it in {SETTING}, then try again.",
    "waiting": (
        "macOS has not let Heinzel use Chrome's data yet: answer its question, "
        f"or allow it in {SETTING}, then try again."
    ),
    "unreadable": "The Heinzel Mac app cannot read Chrome's data on this Mac. Update Chrome, then try again.",
}
"""The person's sentence for each word of the app but `missing`, which depends on what was asked."""
NO_CHROME: Final = "Google Chrome is not set up for you on this Mac: there is no Chrome profile to import from."

Ask = Callable[[str, dict[str, JsonValue]], dict[str, JsonValue]]


class NoChromeError(HeinzelError):
    """Chrome is not set up for this person, so there is nothing to import on this computer."""


class ProfilesRequest(BaseModel):
    """`cookies_profiles`: it asks for nothing in particular."""

    model_config = ConfigDict(extra="forbid", strict=True)


class SitesRequest(BaseModel):
    """`cookies_sites`: the sites of one profile."""

    model_config = ConfigDict(extra="forbid", strict=True)

    profile: Annotated[str, Field(pattern=PROFILE)]


class ListedProfile(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    id: Annotated[str, Field(pattern=PROFILE)]
    name: Annotated[str, Field(pattern=r"^[^\x00-\x1f\x7f]{1,80}$")]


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

    state: Literal["blocked", "waiting", "missing", "unreadable"]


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
    missing = HeinzelError(f"Chrome has no profile {profile!r} with cookies here.")
    answer = _listed(ask("cookies_sites", {"profile": profile}), SitesAnswer, missing)
    counts = {item.site: item.cookies for item in answer.sites}
    if len(counts) != len(answer.sites) or any(site_of(site) != site for site in counts):
        raise HeinzelError(REFUSED_LIST)
    return counts, answer.skipped
