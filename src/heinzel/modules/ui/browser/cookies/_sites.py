"""Which site a cookie belongs to, and whether that site is a sensitive one (ADR 0172).

A site is a registrable domain: the public suffix and one label before it (`mail.example.co.uk` is
`example.co.uk`). hz carries no full Public Suffix List; `SUFFIXES` holds the multi-label suffixes people meet most
(country second levels and shared hosting). An unknown multi-label suffix falls back to the last two labels, so a
site there can come out wider than the list would make it; the dry run shows every site before anything is
imported, and the person picks.
"""

import contextlib
import ipaddress
from typing import Final, Literal

Category = Literal["email", "money", "sign-in"]

SUFFIXES: Final = frozenset(
    {
        *(f"{second}.{country}" for country in ("uk",) for second in ("co", "org", "ac", "gov", "me", "net", "ltd")),
        *(f"{second}.au" for second in ("com", "net", "org", "edu", "gov", "id")),
        *(f"{second}.nz" for second in ("co", "net", "org", "govt", "ac")),
        *(f"{second}.jp" for second in ("co", "ne", "or", "ac", "go")),
        *(f"{second}.kr" for second in ("co", "or", "ne", "go")),
        *(f"{second}.za" for second in ("co", "org", "gov")),
        *(f"{second}.in" for second in ("co", "net", "org", "gov")),
        *(
            f"com.{country}"
            for country in ("br", "cn", "mx", "tr", "tw", "sg", "hk", "ar", "my", "ph", "pk", "ua", "pl", "es", "co")
        ),
        *("co.at", "or.at", "co.il", "org.il", "co.id", "or.id", "com.de", "co.th", "in.th"),
        *(
            "github.io",
            "githubusercontent.com",
            "gitlab.io",
            "herokuapp.com",
            "vercel.app",
            "netlify.app",
            "pages.dev",
            "workers.dev",
            "web.app",
            "firebaseapp.com",
            "appspot.com",
            "blogspot.com",
            "azurewebsites.net",
            "cloudfront.net",
            "s3.amazonaws.com",
            "fly.dev",
            "onrender.com",
            "glitch.me",
            "repl.co",
        ),
    }
)
"""Multi-label public suffixes; a site directly below one of them is three labels long."""

SENSITIVE: Final[dict[str, Category]] = {
    "gmail.com": "email",
    "outlook.com": "email",
    "live.com": "email",
    "yahoo.com": "email",
    "icloud.com": "email",
    "proton.me": "email",
    "protonmail.com": "email",
    "fastmail.com": "email",
    "gmx.de": "email",
    "gmx.net": "email",
    "web.de": "email",
    "posteo.de": "email",
    "mailbox.org": "email",
    "tutanota.com": "email",
    "paypal.com": "money",
    "stripe.com": "money",
    "wise.com": "money",
    "revolut.com": "money",
    "n26.com": "money",
    "klarna.com": "money",
    "coinbase.com": "money",
    "kraken.com": "money",
    "binance.com": "money",
    "google.com": "sign-in",
    "apple.com": "sign-in",
    "microsoft.com": "sign-in",
    "microsoftonline.com": "sign-in",
    "okta.com": "sign-in",
    "auth0.com": "sign-in",
    "github.com": "sign-in",
    "facebook.com": "sign-in",
    "amazon.com": "sign-in",
}
"""Sites whose session reaches mail, money or other accounts; they start unchecked in the picker."""

_MONEY_WORDS: Final = ("bank", "sparkasse", "volksbank", "paypal", "broker", "invest", "wallet", "card")


def site_of(host: str) -> str | None:
    """The registrable domain of a cookie's host, lower case; None for a host that is no site name.

    An address or a single label (`localhost`) is its own site.
    """
    name = host.strip().lstrip(".").lower().rstrip(".")
    if not name or len(name) > 253 or any(not part for part in name.split(".")):  # noqa: PLR2004 - DNS name limit
        return None
    if not all(char.isalnum() or char in "-._" for char in name):
        return None
    with contextlib.suppress(ValueError):
        return str(ipaddress.ip_address(name))
    labels = name.split(".")
    length = 2  # a label and its top-level domain
    if ".".join(labels[-2:]) in SUFFIXES:
        length = 3
    elif ".".join(labels[-3:]) in SUFFIXES:
        length = 4
    return ".".join(labels[-length:])


def category_of(site: str) -> Category | None:
    """Email, money or sign-in for a site whose session reaches more than itself; None for any other."""
    known = SENSITIVE.get(site)
    if known is not None:
        return known
    first = site.split(".", 1)[0]
    return "money" if any(word in first for word in _MONEY_WORDS) else None


def host_in_site(host: str, site: str) -> bool:
    """Whether a cookie's host belongs to `site`."""
    return site_of(host) == site
