"""The places hz knows by itself: MCP servers people connect in other apps, and what each one needs (ADR 0216).

This is a list to choose from, nothing more: hz asks none of them anything before the person presses Connect or switches
one on. What each one needs was tried with hz's own client, or read in its maker's documents; ADR 0216 has the table.

A file of its own, which no published hz has loaded (ADR 0180).
"""

from dataclasses import dataclass

ONLY_KNOWN_APPS = "{name} lets in only apps it knows; hz isn't one yet."
NO_ADDRESS = "Its maker names no address that other apps can use."


@dataclass(frozen=True, slots=True)
class Offer:
    """One place hz knows: `address` is empty where it has none, and then `why` says so."""

    name: str
    about: str
    address: str = ""
    letter: str = ""
    signs_in: bool = False
    """Whether it needs the person's sign-in, which hz can run."""
    why: str = ""
    """Why it can't be used from hz; empty if it can."""
    unsaid: bool = False
    """Its maker doesn't say that it checks the proof of PKCE, and hz signs in there all the same (ADR 0216)."""
    bare: bool = False
    """Its maker's document names the bare host, where the server names a path below it (ADR 0216)."""


def _closed(name: str, about: str, address: str = "", why: str = ONLY_KNOWN_APPS) -> Offer:
    return Offer(name, about, address, why=why.format(name=name))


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
    Offer("Claude Docs", "Looks things up in the manual of Claude.", "https://platform.claude.com/docs/mcp"),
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
        "Strava",
        "Your runs, rides and how your training goes.",
        "https://mcp.strava.com/mcp",
        signs_in=True,
        unsaid=True,
        bare=True,
    ),
    Offer(
        "Zapier",
        "Works in the many other apps you connected to Zapier.",
        "https://mcp.zapier.com/api/v1/connect",
        signs_in=True,
    ),
    _closed("Audible", "Recommends audiobooks in English.", "https://mcp.audible.com/mcp"),
    _closed("Booking.com", "Finds places to stay.", "https://demandapi-mcp.booking.com/v1/mcp/8132308"),
    _closed("Docusign", "Sends papers to be signed.", "https://mcp.docusign.com/mcp"),
    _closed("GitHub", "Reads and changes code, issues and pull requests.", "https://api.githubcopilot.com/mcp"),
    _closed(
        "Gmail",
        "Reads and writes your mail at Google.",
        "https://gmailmcp.googleapis.com/mcp/v1",
        "Google lets in only apps it knows. Connect Google in Settings instead: then a Heinzel reads your mail there.",
    ),
    _closed(
        "Google Calendar",
        "Reads and changes your calendar at Google.",
        "https://calendarmcp.googleapis.com/mcp/v1",
        "Google lets in only apps it knows. Connect Google in Settings instead: then a Heinzel reads your calendar.",
    ),
    _closed(
        "Google Docs",
        "Reads and writes your documents.",
        "https://docsmcp.googleapis.com/mcp/v1",
        "Google lets in only apps it knows; hz isn't one yet.",
    ),
    _closed(
        "Google Drive",
        "Finds your files at Google.",
        "https://drivemcp.googleapis.com/mcp/v1",
        "Google lets in only apps it knows; hz isn't one yet.",
    ),
    _closed(
        "Google Sheets",
        "Reads and fills your tables.",
        "https://sheetsmcp.googleapis.com/mcp/v1",
        "Google lets in only apps it knows; hz isn't one yet.",
    ),
    _closed(
        "Google Slides",
        "Reads and makes your slides.",
        "https://slidesmcp.googleapis.com/mcp/v1",
        "Google lets in only apps it knows; hz isn't one yet.",
    ),
    _closed("Slack", "Reads and writes in your channels.", "https://mcp.slack.com/mcp"),
    _closed("Suno", "Makes songs.", why=NO_ADDRESS),
    _closed("Uber", "Shows rides and what they cost.", why=NO_ADDRESS),
    _closed(
        "Wispr Flow",
        "What you dictated, and notes of your meetings.",
        why="Wispr Flow shows its address in its own settings, under Connectors. Copy it there and add it here.",
    ),
    _closed("Zoom", "Your meetings, recordings and their summaries.", "https://mcp.zoom.us/mcp/zoom/streamable"),
)


def canonical(address: str) -> str:
    """An address as it is compared: a slash at its end makes no other place."""
    return address.strip().rstrip("/")


def offer_at(address: str) -> Offer | None:
    """What hz knows of `address`."""
    return next((each for each in OFFERS if each.address and canonical(each.address) == canonical(address)), None)


def of_one_house(here: str, there: str, *, known: bool) -> bool:
    """Whether two hosts belong to one maker as far as their names say it: the same, or one below the other.

    Two beside each other, such as `api.words.example` and `login.words.example`, count only for a place hz knows: many
    hosts of strangers stand beside each other under the name of a company that lets them.
    """
    here, there = here.removeprefix("www."), there.removeprefix("www.")
    if here == there or here.endswith(f".{there}") or there.endswith(f".{here}"):
        return True
    return known and here.split(".")[-2:] == there.split(".")[-2:]


__all__ = ["OFFERS", "Offer", "canonical", "of_one_house", "offer_at"]
