"""The messages a cookie hand-over sends the desktop app: the consent its dialog shows, the cookies, the end."""

from typing import Annotated, Final, Literal

from pydantic import BaseModel, ConfigDict, Field

DIALOG_SITES: Final = 25
"""Sites one native dialog lists in full; a longer choice is asked in parts."""
VALUE_LIMIT: Final = 4096
CONSENT_SECONDS: Final = 100
"""How long the desktop's dialog waits for the person; with the bridge's slack below the relay's 180 seconds."""
GRANT: Final = r"^[A-Za-z0-9_-]{43}$"
SITE: Final = r"^[a-z0-9.-]{1,253}$"


class WireCookie(BaseModel):
    """A cookie as the desktop's `cookies.set` takes it."""

    model_config = ConfigDict(extra="forbid", strict=True)

    url: Annotated[str, Field(pattern=r"^https?://[a-z0-9.-]{1,253}/", max_length=2048)]
    name: Annotated[str, Field(max_length=VALUE_LIMIT)]
    value: Annotated[str, Field(max_length=VALUE_LIMIT)]
    path: Annotated[str, Field(pattern=r"^/", max_length=1024)]
    domain: Annotated[str, Field(pattern=r"^\.[a-z0-9.-]{1,253}$")] | None = None
    secure: bool
    httpOnly: bool  # noqa: N815 - Electron's name
    sameSite: Literal["unspecified", "no_restriction", "lax", "strict"]  # noqa: N815
    expirationDate: float | None = None  # noqa: N815


class ConsentSite(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    site: Annotated[str, Field(pattern=SITE)]
    cookies: Annotated[int, Field(ge=0, le=100_000)]
    kind: Literal["email", "money", "sign-in"] | None = None


class ConsentRequest(BaseModel):
    """What the desktop's dialog shows; its answer is the grant."""

    model_config = ConfigDict(extra="forbid", strict=True)

    purpose: Literal["import", "remove"]
    profile: Annotated[str, Field(pattern=r"^(Default|Profile [1-9][0-9]{0,2})$")] | None = None
    sites: Annotated[list[ConsentSite], Field(min_length=1, max_length=DIALOG_SITES)]
    seconds: Annotated[int, Field(ge=1, le=CONSENT_SECONDS)]


class EndRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    grant: Annotated[str, Field(pattern=GRANT)]


class WireRemoval(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    url: Annotated[str, Field(pattern=r"^https?://[a-z0-9.-]{1,253}/", max_length=2048)]
    name: Annotated[str, Field(max_length=VALUE_LIMIT)]


class SetRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    grant: Annotated[str, Field(pattern=GRANT)]
    cookies: Annotated[list[WireCookie], Field(min_length=1, max_length=500)]


class RemoveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    grant: Annotated[str, Field(pattern=GRANT)]
    cookies: Annotated[list[WireRemoval], Field(min_length=1, max_length=500)]


class ImportRequest(BaseModel):
    """`cookies_import` (bead ei58y): the signed Mac app reads, decrypts and writes these sites' cookies itself.

    Names sites only: whoever holds the bridge learns no more than Chrome's cookie file already shows.
    """

    model_config = ConfigDict(extra="forbid", strict=True)

    grant: Annotated[str, Field(pattern=GRANT)]
    profile: Annotated[str, Field(pattern=r"^(Default|Profile [1-9][0-9]{0,2})$")]
    sites: Annotated[list[Annotated[str, Field(pattern=SITE)]], Field(min_length=1, max_length=DIALOG_SITES)]


class LedgerEntry(BaseModel):
    """Where one cookie the app wrote is, to take it out again; a `value` key makes the whole answer refused."""

    model_config = ConfigDict(extra="forbid", strict=True)

    url: Annotated[str, Field(pattern=r"^https?://[a-z0-9.-]{1,253}/", max_length=2048)]
    name: Annotated[str, Field(max_length=VALUE_LIMIT)]
    domain: Annotated[str, Field(pattern=r"^\.?[a-z0-9.-]{1,253}$")]
    path: Annotated[str, Field(pattern=r"^/", max_length=1024)]


class ImportedCount(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    site: Annotated[str, Field(pattern=SITE)]
    imported: Annotated[int, Field(ge=0, le=100_000)]
    skipped: Annotated[int, Field(ge=0, le=100_000)]


class ImportAnswer(BaseModel):
    """The app's answer to `cookies_import`: counts and names, never a value."""

    model_config = ConfigDict(extra="forbid", strict=True)

    sites: Annotated[list[ImportedCount], Field(max_length=DIALOG_SITES)]
    ledger: Annotated[list[LedgerEntry], Field(max_length=100_000)]
