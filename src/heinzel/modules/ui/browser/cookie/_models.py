"""What the cookie import returns: sites, counts and categories, never a cookie's name or value (ADR 0173)."""

from datetime import datetime

from pydantic import ConfigDict, Field

from heinzel.modules.ui.browser.cookie._sites import Category
from heinzel.spec._model import BaseModel


class ChromeProfileInfo(BaseModel):
    """A Chrome profile to import from."""

    model_config = ConfigDict(use_attribute_docstrings=True)

    id: str
    """Chrome's folder name, such as `Default` or `Profile 1`."""
    name: str
    """The name the person gave the profile in Chrome."""


class ChromeStatus(BaseModel):
    """Whether sign-ins from Chrome can be imported here, as far as it shows without a look at Chrome."""

    model_config = ConfigDict(use_attribute_docstrings=True)

    supported: bool
    """False on a computer with no supported way to import."""
    reason: str | None = None
    """Why not, when `supported` is false."""
    desktop: bool = False
    """Whether the Heinzel Mac app is connected, which alone imports."""


class ChromeProfiles(BaseModel):
    """Whether this computer can import from Chrome, and from which profiles."""

    model_config = ConfigDict(use_attribute_docstrings=True)

    supported: bool
    """False only where nothing can be imported: a computer with no supported way, or without Chrome."""
    reason: str | None = None
    """Why there are no profiles, such as macOS not allowing it, and what to do about it."""
    profiles: list[ChromeProfileInfo] = Field(default_factory=list[ChromeProfileInfo])
    """Chrome's profiles on this computer."""
    desktop: bool = False
    """Whether the Heinzel Mac app is connected, which alone imports; without it an import fails."""
    grant: str | None = None
    """For the page that asked, never at a terminal: what it brings along to be shown more for five minutes."""


class CookieSite(BaseModel):
    """One site with cookies in the Chrome profile."""

    model_config = ConfigDict(use_attribute_docstrings=True)

    site: str
    """The registrable domain, such as `example.org`."""
    cookies: int
    """How many of its cookies would be imported."""
    category: Category | None = None
    """`email`, `money` or `sign-in` for a site whose session reaches more than itself; such sites start unchosen."""
    imported: bool = False
    """Whether cookies of this site were imported before."""


class CookieSites(BaseModel):
    """A dry run: the sites an import from this profile could bring in. Nothing was read from the Keychain."""

    model_config = ConfigDict(use_attribute_docstrings=True)

    profile: str
    """The Chrome profile."""
    sites: list[CookieSite] = Field(default_factory=list[CookieSite])
    """Its sites, by name."""
    skipped: int = 0
    """Cookies that are never imported: expired, or kept per embedding site (partitioned)."""
    grant: str | None = None
    """For the page that asked, never at a terminal: what it brings along to be shown more for five minutes."""


class SiteImport(BaseModel):
    """What came in for one site."""

    model_config = ConfigDict(use_attribute_docstrings=True)

    site: str
    """The registrable domain."""
    imported: int
    """Cookies now in the built-in browser."""
    skipped: int = 0
    """Cookies left out: expired, partitioned, unreadable or refused by the browser."""


class CookieImportResult(BaseModel):
    """An import into the built-in browser; undo a site with `remove`."""

    model_config = ConfigDict(use_attribute_docstrings=True)

    profile: str
    """The Chrome profile imported from."""
    sites: list[SiteImport] = Field(default_factory=list[SiteImport])
    """Each chosen site."""
    imported: int = 0
    """Cookies imported in all."""
    skipped: int = 0
    """Cookies left out in all."""


class ImportedSite(BaseModel):
    """A site whose Chrome cookies are in the built-in browser."""

    model_config = ConfigDict(use_attribute_docstrings=True)

    site: str
    """The registrable domain."""
    cookies: int
    """How many cookies were imported for it."""
    profile: str
    """The Chrome profile they came from."""
    at: datetime
    """When they were imported."""


class ImportedSites(BaseModel):
    """The sites imported from Chrome, each removable on its own."""

    model_config = ConfigDict(use_attribute_docstrings=True)

    sites: list[ImportedSite] = Field(default_factory=list[ImportedSite])
    """By name."""


class CookieRemoval(BaseModel):
    """Imported cookies taken out of the built-in browser again."""

    model_config = ConfigDict(use_attribute_docstrings=True)

    sites: list[str] = Field(default_factory=list[str])
    """The sites removed."""
    cookies: int = 0
    """Cookies removed."""
