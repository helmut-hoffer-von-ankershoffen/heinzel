"""The pages a widget card may open (its detail page), and the rule that gives every card with a page its Open button.

A widget's detail page is the one it declares (`WidgetLet.detail`), else its own module's page: the sidebar entry the
module declares (`NavLet.sidebar`, a page in the main area or a panel beside it), else the module's page view. So a
plugin whose widget and page come together needs no extra declaration for the card to open the page (owner report of
2026-12-09: the weather card had no Open button although the weather page exists).
"""

from collections.abc import Iterable
from urllib.parse import parse_qs, urlsplit

from heinzel import Navigate, NavLet, ViewLet

CORE_PAGES = frozenset(
    {
        "/",
        "/settings",
        "/notifications",
        "/heinzel",
        "/heinzel/week",
        "/heinzel/notes",
        "/heinzel/topics",
        "/heinzel/skills",
        "/contracts",
        "/graph",
        "/org",
        "/team",
        "/inventory/types",
        "/inventory/assets",
        "/doctor",
        "/doctor/activity",
        "/bookmarks",
        "/profile",
    }
)
"""The web app's own fixed routes (`web/src/App.tsx`; a test keeps both in step)."""
CORE_PAGE_PREFIXES = (
    "/heinzel/",
    "/heinzel/note/",
    "/heinzel/topic/",
    "/heinzel/skill/",
    "/contracts/",
    "/contracts/source/",
)
"""The web app's routes with a parameter: `/heinzel/:id`, `/heinzel/note/:id`, `/heinzel/topic/:topic`,
`/heinzel/skill/:name`, `/contracts/:name`, `/contracts/source/:workspace/:session/:kind/:record/:started?`."""
CORE_PANELS = frozenset({"notifications", "changelog", "help"})
"""The panels the shell opens from `/?panel=<id>` itself; a module's panel view is `<module>:<view>`."""


def own_page(navs: Iterable[NavLet], views: Iterable[ViewLet]) -> Navigate | None:
    """A module's own page: its sidebar entry's destination, else its first page view; none when it has neither."""
    for nav in navs:
        if isinstance(nav.sidebar, Navigate):
            return nav.sidebar
    pages = sorted((view for view in views if view.slot == "page" and view.route), key=lambda view: view.order)
    return Navigate(path=pages[0].route) if pages and pages[0].route else None


def page_problem(path: str, routes: Iterable[str], panels: Iterable[str]) -> str | None:
    """Why `path` opens no page, or none when it does: a core route, a module's page route or a known panel.

    `routes` are the modules' page views' routes; `panels` the ids of their panel views (`<module>:<view>`).
    """
    parts = urlsplit(path)
    query = parse_qs(parts.query)
    if parts.path == "/" and "panel" in query:
        panel = query["panel"][0]
        if panel in CORE_PANELS or panel in set(panels):
            return None
        return f"its detail page {path!r} names no panel"
    page = parts.path.rstrip("/") or "/"
    if page in CORE_PAGES or page.startswith(CORE_PAGE_PREFIXES) or page in set(routes):
        return None
    return f"its detail page {path!r} is no page of the app"
