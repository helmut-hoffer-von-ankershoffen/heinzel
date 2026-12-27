"""Which page of hz a picture is of: a path inside hz, never an address."""

import re
from collections.abc import Collection
from urllib.parse import parse_qsl, quote, unquote, urlencode, urlsplit

from heinzel import HeinzelError

PAGES = frozenset(
    {
        "bookmarks",
        "contracts",
        "doctor",
        "graph",
        "heinzel",
        "inventory",
        "notifications",
        "org",
        "profile",
        "settings",
        "team",
    }
)
"""What the paths of hz's own pages begin with (`routes` in web/src/App.tsx)."""
PLUGINS = "/plugins/"
"""What the paths of the plugins' pages begin with."""
NO_PANES = "No plugin here has a footer pane."


def page_path(page: str, plugins: Collection[str] = ()) -> str:
    """`page` as hz's own path; nothing or `/` is the start page.

    `plugins` are the paths of the plugins' pages, `/plugins/acme/board`: `acme/board` is enough for one.

    Raises:
        HeinzelError: If it is an address, leads out of hz or is no page here.
    """
    given = page.strip()
    refused = f"{page!r} is no page of hz. Give its path, such as `heinzel` or `doctor/activity`"
    try:
        parts = urlsplit(given)
    except ValueError as exc:
        msg = f"{refused}."
        raise HeinzelError(msg) from exc
    if parts.scheme or parts.netloc or given.startswith("//"):
        msg = f"{refused}; `hz shot PAGE` opens no other address."
        raise HeinzelError(msg)
    path = unquote(parts.path)
    if not given.isascii() or not path.isprintable() or "\\" in path or re.search(r"\s", given):
        msg = f"{refused}, with every other character written as in the address bar."
        raise HeinzelError(msg)
    steps = [step for step in path.split("/") if step]
    if "token" in parts.fragment or {".", ".."} & set(steps):
        msg = f"{refused}."
        raise HeinzelError(msg)
    rest, plain = given[len(parts.path) :], "/" + "/".join(steps)
    short = plain if plain.startswith(PLUGINS) else PLUGINS + plain[1:]
    if short in plugins:
        return short + rest
    if steps and steps[0] not in PAGES:
        names = PAGES | {path.removeprefix(PLUGINS) for path in plugins}
        known = ", ".join(f"`{name}`" for name in sorted(names))
        msg = f"{page!r} is no page of hz here. Its pages begin with {known}."
        raise HeinzelError(msg)
    return "/" + parts.path.strip("/") + rest


def pane_id(name: str, path: str, panes: Collection[str]) -> str:
    """The one of `panes` that is meant: `acme:library`, or `library` when that is clear on the page `path`.

    Raises:
        HeinzelError: If there is none, or more than one.
    """
    if name in panes:
        return name
    own = ".".join(urlsplit(path).path.removeprefix(PLUGINS).split("/")[:-1])
    if f"{own}:{name}" in panes:
        return f"{own}:{name}"
    found = [pane for pane in panes if pane.partition(":")[2] == name]
    if len(found) == 1:
        return found[0]
    msg = f"{name!r} names no footer pane of a plugin, or more than one. "
    msg += f"There are {', '.join(f'`{pane}`' for pane in sorted(panes))}." if panes else NO_PANES
    raise HeinzelError(msg)


def with_pane(path: str, pane: str) -> str:
    """`path` with the footer pane `pane` open: the app reads it from the address."""
    parts = urlsplit(path)
    kept = [(name, value) for name, value in parse_qsl(parts.query, keep_blank_values=True) if name != "panel"]
    query = urlencode([*kept, ("panel", pane)], safe=":", quote_via=quote)
    return parts._replace(query=query).geturl()


def file_name(path: str, *, width: int, dark: bool) -> str:
    """The name a picture of `path` gets: `hz-acme-board-440-dark.png`."""
    words = (
        re.sub(r"[^A-Za-z0-9]+", "-", unquote(path.removeprefix(PLUGINS))).strip("-").lower()[:60].strip("-") or "start"
    )
    return f"hz-{words}-{width}{'-dark' if dark else ''}.png"
