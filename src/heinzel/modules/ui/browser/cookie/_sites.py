"""Which site a cookie belongs to, and whether that site is a sensitive one (ADR 0173).

A site is a registrable domain: the public suffix and one label before it (`mail.example.co.uk` is
`example.co.uk`, `www.kcb.co.ke` is `kcb.co.ke`). The public suffixes come from the Public Suffix List
(`public_suffix_list.dat`, publicsuffix.org, MPL 2.0, shipped with hz and read once), with its wildcard and exception
rules and its private section (shared hosting such as `github.io`), so one tick never covers two owners below one
generic second level. A host whose ending is on no rule falls back to the list's default rule `*`: its last label is
the suffix.
"""

import contextlib
import functools
import ipaddress
from importlib import resources
from typing import Final, Literal, NamedTuple

Category = Literal["email", "money", "sign-in"]

LIST: Final = "public_suffix_list.dat"


class _Rules(NamedTuple):
    exact: frozenset[str]
    wildcards: frozenset[str]
    """`*.ck` is kept as `ck`: every label below it is a suffix."""
    exceptions: frozenset[str]
    """`!www.ck` is kept as `www.ck`: a registrable domain although a wildcard covers it."""


def _ascii(rule: str) -> str | None:
    try:
        return ".".join(label.encode("idna").decode("ascii") for label in rule.split("."))
    except UnicodeError:
        return None


@functools.cache
def _rules() -> _Rules:
    exact: set[str] = set()
    wildcards: set[str] = set()
    exceptions: set[str] = set()
    text = resources.files(__package__).joinpath(LIST).read_text(encoding="utf-8")
    for line in text.splitlines():
        rule = line.strip().split(" ", 1)[0].lower()
        if not rule or rule.startswith("//"):
            continue
        target, name = (exceptions, rule[1:]) if rule.startswith("!") else (exact, rule)
        if name.startswith("*."):
            target, name = wildcards, name[2:]
        for form in {name, _ascii(name)}:
            if form:
                target.add(form)
    return _Rules(frozenset(exact), frozenset(wildcards), frozenset(exceptions))


def public_suffix(labels: list[str]) -> int:
    """How many of the trailing `labels` are the public suffix, by the list's rules (at least one)."""
    rules = _rules()
    longest = 1
    for count in range(1, len(labels) + 1):
        name = ".".join(labels[-count:])
        if name in rules.exceptions:
            return count - 1
        if name in rules.exact:
            longest = max(longest, count)
        if count < len(labels) and name in rules.wildcards:
            longest = max(longest, count + 1)
    return longest


SENSITIVE: Final[dict[str, Category]] = {
    **dict.fromkeys(
        (
            "gmail",
            "googlemail",
            "outlook",
            "hotmail",
            "live",
            "yahoo",
            "aol",
            "icloud",
            "proton",
            "protonmail",
            "fastmail",
            "gmx",
            "posteo",
            "tutanota",
            "tuta",
            "zoho",
            "t-online",
            "freenet",
            "mail",
        ),
        "email",
    ),
    **dict.fromkeys(
        (
            "paypal",
            "stripe",
            "wise",
            "revolut",
            "n26",
            "klarna",
            "coinbase",
            "kraken",
            "binance",
            "ing",
            "dkb",
            "comdirect",
            "consorsbank",
            "commerzbank",
            "postbank",
            "deutsche-bank",
            "db",
            "hypovereinsbank",
            "targobank",
            "santander",
            "barclays",
            "hsbc",
            "lloydsbank",
            "natwest",
            "monzo",
            "chase",
            "wellsfargo",
            "bankofamerica",
            "citi",
            "citibank",
            "capitalone",
            "americanexpress",
            "amex",
            "schwab",
            "fidelity",
            "vanguard",
            "robinhood",
            "traderepublic",
            "trade-republic",
            "elster",
            "venmo",
            "visa",
            "mastercard",
            "adyen",
            "sofort",
            "giropay",
            "bunq",
            "bitpanda",
        ),
        "money",
    ),
    **dict.fromkeys(
        (
            "google",
            "apple",
            "microsoft",
            "microsoftonline",
            "office",
            "office365",
            "okta",
            "auth0",
            "github",
            "gitlab",
            "bitbucket",
            "facebook",
            "instagram",
            "linkedin",
            "x",
            "twitter",
            "amazon",
            "aws",
            "1password",
            "bitwarden",
            "lastpass",
            "dropbox",
            "slack",
            "atlassian",
            "salesforce",
            "onelogin",
            "yubico",
        ),
        "sign-in",
    ),
}
"""Names whose session reaches mail, money or other accounts, on every ending (`google.de`, `amazon.co.uk`).

They get a badge in the picker and stay out of "Select all without a badge"; nothing starts ticked anyway.
"""

_MONEY_WORDS: Final = (
    "bank", "sparkasse", "volksbank", "raiffeisen", "paypal", "broker", "invest", "wallet", "card", "pay", "finanz",
    "finance", "credit", "kredit", "depot", "trading", "crypto", "versicherung", "insurance", "steuer",
)  # fmt: skip


def site_of(host: str) -> str | None:
    """The registrable domain of a cookie's host, lower case; None for a host that is no site name.

    An address and `localhost` are their own sites; a public suffix (`com`, `co.ke`) is none.
    """
    name = host.strip().lstrip(".").lower().rstrip(".")
    if not name or len(name) > 253 or any(not part for part in name.split(".")):  # noqa: PLR2004 - DNS name limit
        return None
    if not all(char.isalnum() or char in "-._" for char in name):
        return None
    with contextlib.suppress(ValueError):
        return str(ipaddress.ip_address(name))
    labels = name.split(".")
    suffix = public_suffix(labels)
    if suffix >= len(labels):
        return name if name == "localhost" else None  # a public suffix itself (`com`, `co.ke`) is nobody's site
    return ".".join(labels[-(suffix + 1) :])


def category_of(site: str) -> Category | None:
    """Email, money or sign-in for a site whose session reaches more than itself; None for any other.

    The name is the site's label before its public suffix, so `google.de` and `amazon.co.uk` count like `google.com`.
    """
    labels = site.split(".")
    suffix = public_suffix(labels)
    if suffix >= len(labels):
        return None
    name = labels[-(suffix + 1)]
    known = SENSITIVE.get(name)
    if known is not None:
        return known
    return "money" if any(word in name for word in _MONEY_WORDS) else None


def host_in_site(host: str, site: str) -> bool:
    """Whether a cookie's host belongs to `site`."""
    return site_of(host) == site
