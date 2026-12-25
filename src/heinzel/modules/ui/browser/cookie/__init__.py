"""Bring your Chrome sign-ins into the built-in browser, one site at a time, and take them out again (ADR 0173).

Only you start it: in Settings > Browser of the web app, or on your own terminal; no Heinzel, MCP client, token or
paired device can, and the operations are on no MCP head. A dry run lists the sites first. Every import and removal
is then decided in the app's own dialog, which binds it to the sites shown there. The import is the Heinzel Mac app's
alone (ADR 0189): it asks you in its own window before it shows any site, asks macOS for Chrome's Safe Storage password
in macOS's own dialog and writes the chosen sites' cookies, with Chrome's attributes, into its built-in browser.
Heinzels and other agents that use the built-in browser can then act as you on those sites. hz reads no key and no
value. Works on macOS with the Mac app open.
"""

__lazy_modules__ = ["heinzel.modules.ui.browser.cookie._sites"]

from collections.abc import Callable
from functools import partial
from typing import Annotated

from pydantic import Field
from rich.console import RenderableType
from rich.table import Table
from rich.text import Text

from heinzel import Kernel, Module
from heinzel.kernel import Prompter
from heinzel.modules.ui.browser.cookie._app_list import GRANT
from heinzel.modules.ui.browser.cookie._models import (
    ChromeProfiles,
    ChromeStatus,
    CookieImportResult,
    CookieRemoval,
    CookieSites,
    ImportedSites,
)
from heinzel.modules.ui.browser.cookie._service import AGENTS_ACT, REMOVE_PYTHON, CookieImport
from heinzel.modules.ui.browser.cookie._sites import category_of

module = Module("cookie", "Bring your Chrome sign-ins into the built-in browser, one site at a time.")


def _service(kernel: Kernel) -> CookieImport:
    return CookieImport(kernel)


module.service(CookieImport, _service)

ANSWER_THERE = "The Heinzel Mac app now asks you in its own window whether it may show Chrome's sites."

PERSON = frozenset({"cli", "web"})
"""The terminal and the web app; never MCP, so no agent sees these as tools. The service refuses other callers."""

Profile = Annotated[
    str,
    Field(
        description="Chrome's profile folder, such as Default or Profile 1.",
        pattern=r"^(Default|Profile [1-9][0-9]{0,2})$",
    ),
]
Sites = Annotated[
    list[str],
    Field(
        description="A site as the dry run lists it, such as example.org; repeat for each.",
        min_length=1,
        max_length=200,
    ),
]

Shown = Annotated[
    str | None,
    Field(
        description="What an earlier answer to the same page said to bring along; a terminal has none.",
        pattern=GRANT,
        json_schema_extra={"hidden": True},
    ),
]
"""The grant of a press in the app's window. In the body of a request only, never in an address or a history."""

SHOW_LIMIT = 4096
"""Bytes of a request for a list."""

CATEGORY_WORDS = {"email": "email", "money": "bank or payments", "sign-in": "sign-in provider"}


def consent_list(sites: list[str]) -> str:
    """The sites for a consent question, each sensitive one marked with its kind: `mybank.de (bank or payments)`."""
    marked: list[str] = []
    for site in sites:
        kind = CATEGORY_WORDS.get(category_of(site) or "")
        marked.append(f"{site} ({kind})" if kind else site)
    return ", ".join(marked)


def render_sites(result: CookieSites) -> RenderableType:
    """A row per site: name, cookies, kind; sensitive kinds named."""
    if not result.sites:
        return Text("This Chrome profile has no cookies to import.")
    table = Table(box=None, pad_edge=False)
    for column in ("Site", "Cookies", "Kind", ""):
        table.add_column(column, overflow="fold")
    for site in result.sites:
        kind = CATEGORY_WORDS.get(site.category or "", "")
        table.add_row(Text(site.site), str(site.cookies), kind, "imported" if site.imported else "")
    return table


def render_imported(result: ImportedSites) -> RenderableType:
    """A row per imported site."""
    if not result.sites:
        return Text("No cookies imported from Chrome.")
    table = Table(box=None, pad_edge=False)
    for column in ("Site", "Cookies", "From", "When"):
        table.add_column(column, overflow="fold")
    for site in result.sites:
        table.add_row(
            Text(site.site), str(site.cookies), Text(site.profile), site.at.astimezone().strftime("%Y-%m-%d %H:%M")
        )
    return table


@module.operation(heads=PERSON, private=True)
def status(service: CookieImport) -> ChromeStatus:
    """Say whether sign-ins from Chrome can be imported here, without looking at Chrome."""
    return service.status()


def _told(prompter: Prompter) -> Callable[[], None] | None:
    """How to tell the person at the terminal that the app's window waits; None where nobody is there."""
    return partial(prompter.say, ANSWER_THERE) if prompter.interactive else None


# Both bring the app's window up, so neither is a read that anything may repeat or run at once: `read_only` is false.
@module.operation(heads=PERSON, private=True, read_only=False, agents="never", request_body_limit=SHOW_LIMIT)
def profiles(service: CookieImport, prompter: Prompter, grant: Shown = None) -> ChromeProfiles:
    """List the Chrome profiles on this Mac you can import sign-ins from.

    The Heinzel Mac app asks you first, in its own window. macOS may ask you too.
    """
    return service.profiles(grant, _told(prompter))


@module.operation(
    heads=PERSON, private=True, read_only=False, agents="never", request_body_limit=SHOW_LIMIT, render=render_sites
)
def preview(
    service: CookieImport, prompter: Prompter, profile: Profile = "Default", grant: Shown = None
) -> CookieSites:
    """Show which sites a Chrome profile has cookies for, never a cookie; nothing is imported.

    The Heinzel Mac app asks you first, in its own window. macOS may ask you too.
    """
    return service.preview(profile, grant, _told(prompter))


@module.operation(name="import", heads=PERSON, private=True, read_only=False, agents="never")
def import_(
    service: CookieImport, prompter: Prompter, site: Sites, profile: Profile = "Default", grant: Shown = None
) -> CookieImportResult:
    """Import the chosen sites' Chrome cookies into the Mac app's browser; it asks you first."""

    def confirm(chosen: list[str]) -> bool:
        if not prompter.interactive:
            return False
        prompter.say(
            f"Import Chrome's cookies for {len(chosen)} sites into the built-in browser: {consent_list(chosen)}."
        )
        prompter.say(f"You are then signed in there as in Chrome. {AGENTS_ACT}")
        prompter.say(
            "The Heinzel Mac app asks you twice in its own window: whether it may look which sites Chrome has, "
            f"then for the import. {REMOVE_PYTHON}"
        )
        return prompter.confirm("Import them?", default=False)

    return service.import_sites(profile, site, confirm, grant=grant)


@module.operation(heads=PERSON, private=True, render=render_imported)
def imported(service: CookieImport) -> ImportedSites:
    """List the sites whose Chrome cookies are in the built-in browser."""
    return service.imported()


@module.operation(heads=PERSON, private=True, read_only=False, agents="never")
def remove(
    service: CookieImport,
    site: Annotated[
        list[str] | None, Field(description="An imported site to take out again; repeat for each.", max_length=200)
    ] = None,
    every: Annotated[bool, Field(description="Remove the imported cookies of every site.")] = False,
) -> CookieRemoval:
    """Take a site's imported cookies out of the built-in browser again; its app asks you first."""
    return service.remove(site or [], everything=every)


__all__ = ["module"]
