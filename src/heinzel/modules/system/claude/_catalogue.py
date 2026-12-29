"""The places hz knows by itself: MCP servers people connect in other apps, and what each one needs (ADR 0216).

Many makers let in only the apps they know. Claude is one of them, so those places work through the person's own Claude
account (`claude`), and `without` says what a person can do who has none.

This is a list to choose from, nothing more: hz asks none of them anything before the person presses Connect or switches
one on. What each one needs was tried with hz's own client, or read in its maker's documents; ADR 0216 has the table.

A file of its own, which no published hz has loaded (ADR 0180).
"""

from dataclasses import dataclass
from typing import Final
from urllib.parse import urlsplit

THROUGH: Final = "Works through your Claude account."
"""How the line of each place begins that lets in only the apps its maker knows, and Claude is one of them."""
CONNECT: Final = "https://claude.ai/customize/connectors"
"""Where the person connects a place in their Claude account."""


@dataclass(frozen=True, slots=True)
class Offer:
    """One place hz knows, by the address where it is reached."""

    name: str
    about: str
    address: str = ""
    letter: str = ""
    signs_in: bool = False
    """Whether it needs the person's sign-in, which hz can run."""
    claude: bool = False
    """Whether hz can use it only through the person's Claude account."""
    without: str = ""
    """What a person without a Claude account can do instead, as a sentence; empty where there is nothing."""
    listed: bool = False
    """Whether its maker tells everybody, without a sign-in, what its tools are for."""
    unsaid: bool = False
    """Its maker doesn't say that it checks the proof of PKCE, and hz signs in there all the same (ADR 0216)."""
    bare: bool = False
    """Its maker's document names the bare host, where the server names a path below it (ADR 0216)."""


def _claude(name: str, about: str, address: str, without: str = "", *, listed: bool = False) -> Offer:
    return Offer(name, about, address, claude=True, without=without, listed=listed)


_GOOGLE: Final = "Connect Google in Settings with your own key."

OFFERS = (
    Offer("PubMed", "Finds medical papers and reads what they say.", "https://pubmed.mcp.claude.com/mcp"),
    Offer("bioRxiv", "Finds new papers in biology and medicine.", "https://hcls.mcp.claude.com/biorxiv/mcp"),
    Offer("ChEMBL", "Looks up substances and what they act on.", "https://hcls.mcp.claude.com/chembl/mcp"),
    Offer(
        "Clinical Trials",
        "Finds studies with patients, by illness and place.",
        "https://hcls.mcp.claude.com/clinical_trials/mcp",
        letter="CT",
    ),
    Offer("Claude Manual", "Looks things up in the manual of Claude.", "https://platform.claude.com/docs/mcp"),
    Offer("Cloudflare Docs", "Looks things up in the manual of Cloudflare.", "https://docs.mcp.cloudflare.com/mcp"),
    Offer(
        "alphaXiv",
        "Finds scientific papers and answers questions about them.",
        "https://api.alphaxiv.org/mcp/v1",
        signs_in=True,
    ),
    Offer(
        "Atlassian",
        "Finds and changes tickets and pages in Jira and Confluence.",
        "https://mcp.atlassian.com/v2/mcp",
        signs_in=True,
    ),
    Offer(
        "Brevo",
        "Your newsletters, their contacts and how they did.",
        "https://mcp.brevo.com/v1/brevo/mcp",
        signs_in=True,
    ),
    Offer(
        "Zapier",
        "Works in the many other apps you connected to Zapier.",
        "https://mcp.zapier.com/api/v1/connect",
        signs_in=True,
    ),
    Offer("Canva", "Makes and finds your designs.", "https://mcp.canva.com/mcp", signs_in=True),
    Offer("Linear", "Your team's issues and projects.", "https://mcp.linear.app/mcp", signs_in=True),
    Offer("Miro", "Reads and draws on your boards.", "https://mcp.miro.com", signs_in=True),
    Offer("Notion", "Finds and writes your pages.", "https://mcp.notion.com/mcp", signs_in=True),
    Offer("Suno", "Makes songs.", "https://api.suno.com/mcp", signs_in=True),
    Offer(
        "Wispr Flow",
        "What you dictated, and notes of your meetings.",
        "https://api.wisprflow.ai/connect/mcp",
        signs_in=True,
    ),
    _claude("Audible", "Recommends audiobooks in English.", "https://mcp.audible.com/mcp"),
    _claude("Booking.com", "Finds places to stay.", "https://demandapi-mcp.booking.com/v1/mcp/8132308"),
    _claude("Docusign", "Sends papers to be signed.", "https://mcp.docusign.com/mcp"),
    _claude(
        "GitHub",
        "Reads and changes code, issues and pull requests.",
        "https://api.githubcopilot.com/mcp",
        "Add the GitHub plugin in Settings.",
    ),
    _claude(
        "Gmail", "Reads and writes your mail at Google.", "https://gmailmcp.googleapis.com/mcp/v1", _GOOGLE, listed=True
    ),
    _claude(
        "Google Calendar",
        "Reads and changes your calendar at Google.",
        "https://calendarmcp.googleapis.com/mcp/v1",
        _GOOGLE,
        listed=True,
    ),
    _claude(
        "Google Docs", "Reads and writes your documents.", "https://docsmcp.googleapis.com/mcp/v1", _GOOGLE, listed=True
    ),
    _claude(
        "Google Drive", "Finds your files at Google.", "https://drivemcp.googleapis.com/mcp/v1", _GOOGLE, listed=True
    ),
    _claude(
        "Google Sheets", "Reads and fills your tables.", "https://sheetsmcp.googleapis.com/mcp/v1", _GOOGLE, listed=True
    ),
    _claude(
        "Google Slides", "Reads and makes your slides.", "https://slidesmcp.googleapis.com/mcp/v1", _GOOGLE, listed=True
    ),
    _claude(
        "Slack",
        "Reads and writes in your channels.",
        "https://mcp.slack.com/mcp",
        "Add the Slack plugin in Settings with an app of your own.",
    ),
    Offer(
        "Strava",
        "Your runs, rides and how your training goes.",
        "https://mcp.strava.com/mcp",
        claude=True,  # it does not let hz register itself, and its help names Claude as an app it lets in
        unsaid=True,
        bare=True,
    ),
    _claude("Uber", "Shows rides and what they cost.", "https://mcp.uber.com"),
    _claude(
        "Zoom",
        "Your meetings, recordings and their summaries.",
        "https://mcp.zoom.us/mcp/zoom/streamable",
        "Add the Zoom plugin in Settings; it reads the summaries Zoom mails you.",
    ),
)


def closed(offer: Offer, *, account: bool) -> str:
    """Why hz itself can't sign in at a place that lets in Claude, and what to do; `account`: hz may use Claude's."""
    if account:
        return f"{THROUGH} Without Claude: {offer.without}" if offer.without else THROUGH
    first = f"{offer.name} lets in only apps it knows; hz isn't one yet."
    return f"{first} {offer.without or 'Use it in the Claude app.'}"


def canonical(address: str) -> str:
    """An address as it is compared: a slash at its end makes no other place."""
    return address.strip().rstrip("/")


def offer_at(address: str) -> Offer | None:
    """What hz knows of `address`."""
    return next((each for each in OFFERS if each.address and canonical(each.address) == canonical(address)), None)


def host_of(address: str) -> str:
    """`https://host` of an address."""
    return f"https://{urlsplit(address).hostname}"


def offer_of(place: str, host: str) -> Offer | None:
    """What hz knows of a connector in the Claude account: by its address, or by a host only one has."""
    from heinzel.modules.system.claude._sign_in_notes import place_of  # noqa: PLC0415 - it imports this module

    found = next((each for each in OFFERS if each.address and place_of(each.address) == place), None)
    beside = [each for each in OFFERS if each.address and host_of(each.address) == host]
    return found or (beside[0] if len(beside) == 1 else None)


_PUBLIC: Final = frozenset(
    f"https://{host}"
    for host in (
        "demandapi-mcp.booking.com",
        "econ-index.mcp.claude.com",
        "hcls.mcp.claude.com",
        "mcp.audible.com",
        "pubmed.mcp.claude.com",
    )
)
"""Where nothing of the person's stands: PubMed, bioRxiv, ChEMBL, Clinical Trials, the Economic Index, Audible and
Booking.com. What any other connector of the account answers counts as private."""


def is_public(host: str) -> bool:
    """Whether a connector of the account at `host` has only what everybody may read."""
    return host in _PUBLIC


def open_list_of(place: str) -> str:
    """The address where the maker of a place tells everybody what its tools are for; empty where none does."""
    offer = offer_of(place, "")
    return offer.address if offer is not None and offer.listed else ""


def of_one_house(here: str, there: str, *, known: bool) -> bool:
    """Whether two hosts belong to one maker as far as their names say it: the same, or one below the other.

    Two beside each other, such as `api.words.example` and `login.words.example`, count only for a place hz knows: many
    hosts of strangers stand beside each other under the name of a company that lets them.
    """
    here, there = here.removeprefix("www."), there.removeprefix("www.")
    if here == there or here.endswith(f".{there}") or there.endswith(f".{here}"):
        return True
    return known and here.split(".")[-2:] == there.split(".")[-2:]


__all__ = [
    "CONNECT",
    "OFFERS",
    "THROUGH",
    "Offer",
    "canonical",
    "closed",
    "host_of",
    "is_public",
    "of_one_house",
    "offer_at",
    "offer_of",
    "open_list_of",
]
