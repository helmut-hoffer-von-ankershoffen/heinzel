"""The view let: an installed, versioned view bundle a module offers, fingerprinted at declaration (ADR 0094).

`heinzel.kernel.look._views` stays its published path: `ViewLet` keeps it as its `__module__`, a process that holds the
class there keeps its own after a wheel swap, and the checks read the
limits and helpers here at call time, which the published facade forwards a patch to.
"""

import contextlib
import re
from collections.abc import Generator
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Literal, cast

from pydantic import TypeAdapter

from heinzel.services.look._views import _bundle, _parts
from heinzel.spec._basic_lets import Let
from heinzel.spec._contributions import About
from heinzel.spec._effects import Effect
from heinzel.spec._lets import NAME_PATTERN
from heinzel.spec._look_lets import published_at

_published = published_at("heinzel.kernel.look._views")

VIEW_ABI = 1
MAX_ORDER = 9999
MAX_REFRESH = 86400
MAX_TEXT = 280
MAX_ACTIONS = 8
ViewSlot = Literal["page", "panel", "sidebar", "settings", "background"]
_ASSET = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,240}$")

_unread: ContextVar[bool] = ContextVar("heinzel_view_bundles_unread", default=False)


@contextlib.contextmanager
def bundles_unread() -> Generator[None]:
    """Declare views without reading their bundles, for a process that serves none, such as the run of one job.

    Such a view is like one whose bundle was not built yet: `ViewLet.prepared` reads it when somebody asks for it.
    """
    token = _unread.set(True)
    try:
        yield
    finally:
        _unread.reset(token)


@_published
@dataclass(frozen=True, kw_only=True, slots=True)
class ViewLet(Let):
    """A module-owned factory bundle; the head supplies the shared SDK, never another React runtime."""

    directory: Path
    source: str
    title: str
    fallback: str
    entry: str = "index.js"
    abi: int = VIEW_ABI
    slot: ViewSlot = "panel"
    order: int = 500
    refresh: int = 60
    section: str | None = None
    route: str | None = None
    actions: dict[str, Effect] = field(default_factory=dict[str, Effect])
    plugin_icon: str | None = None
    """An icon of the plugin's own (`<package>/icons/<name>.svg`) on the view's tab and page header."""
    about: About | None = None
    """Where the page's numbers come from, behind a small (i) in its corner; words that hold for every reading."""
    diagnostic: str | None = field(init=False, default=None)
    fingerprint: str = field(init=False)
    files: tuple[tuple[str, str], ...] = field(init=False, repr=False)
    refused_at: int | None = field(init=False, default=None, repr=False, compare=False)
    """The bundle directory's mtime (ns) when its bundle was refused; `prepared` reads it again only after a change."""

    def _validate_metadata(self) -> None:
        """Validate metadata and fingerprint exactly the files the head may serve.

        Raises:
            ValueError: If metadata, paths, sizes or the entry module are invalid.
        """
        if not NAME_PATTERN.fullmatch(self.name) or not NAME_PATTERN.fullmatch(self.source):
            msg = "View and source names must be module operation names"
            raise ValueError(msg)
        if self.plugin_icon is not None and not NAME_PATTERN.fullmatch(self.plugin_icon):
            msg = "A view's plugin_icon is the lowercase, dashed name of a file in icons/"
            raise ValueError(msg)
        about = cast("object", self.about)  # a dataclass checks no types: a plugin may pass anything
        if about is not None and not isinstance(about, About):
            msg = "A view's about is an `About`, e.g. About(where=\"The shop's own order list\")"
            raise ValueError(msg)
        if about is not None and self.slot not in {"page", "panel"}:
            msg = f"Only a page or panel takes `about`; this view's slot is {self.slot!r}"
            raise ValueError(msg)
        self._validate_numbers()
        for text in (self.title, self.fallback):
            if not text.strip() or len(text) > MAX_TEXT or any(not c.isprintable() for c in text):
                msg = "View titles and fallbacks need bounded, printable text"
                raise ValueError(msg)
        if self.route is not None and (not re.fullmatch(r"/[a-z0-9][a-z0-9/-]*", self.route) or "//" in self.route):
            msg = "A view route must be a fixed local page path"
            raise ValueError(msg)
        if self.slot == "page" and self.route is None:
            msg = "A page view must declare its route"
            raise ValueError(msg)
        self._validate_actions()
        if not self.entry.endswith(".js"):
            msg = "A view entry must be a JavaScript module"
            raise ValueError(msg)
        _parts(self.entry)

    def _validate_numbers(self) -> None:
        if any(type(value) is not int for value in (self.abi, self.order, self.refresh)):
            msg = "View ABI, order and refresh must be strict integers"
            raise ValueError(msg)
        slot: object = self.slot  # a Python caller can pass anything
        if slot not in {"page", "panel", "sidebar", "settings", "background"} or self.abi < 1:
            msg = "Unsupported view slot or SDK ABI"
            raise ValueError(msg)
        if not 0 <= self.order <= MAX_ORDER or not 1 <= self.refresh <= MAX_REFRESH:
            msg = "View order or refresh is out of bounds"
            raise ValueError(msg)

    def _validate_actions(self) -> None:
        if len(self.actions) > MAX_ACTIONS or any(not NAME_PATTERN.fullmatch(name) for name in self.actions):
            msg = "A view has at most eight named actions"
            raise ValueError(msg)
        for action in self.actions.values():
            TypeAdapter(Effect).validate_python(action)

    def __post_init__(self) -> None:
        """Validate the declaration without making a broken optional view hide Python operations."""
        self._validate_metadata()
        if _unread.get() or not self.directory.exists():
            # Editable Python installs remain useful before the independent frontend build has run.
            object.__setattr__(self, "files", ())
            object.__setattr__(self, "fingerprint", "")
            return
        try:
            files, fingerprint = _bundle(self.directory, self.entry)
        except (OSError, ValueError):
            files, fingerprint = (), ""
            object.__setattr__(self, "diagnostic", "Build this plugin's view bundle before opening its view")
            object.__setattr__(self, "refused_at", _mtime(self.directory))
        object.__setattr__(self, "files", files)
        object.__setattr__(self, "fingerprint", fingerprint)

    def prepared(self) -> "ViewLet":
        """Recheck an editable declaration after its independent frontend build.

        A refused bundle (over a limit, a link, no entry) is read again only once its directory's own mtime changed,
        so a request never pays for reading it whole. Only the top directory's entries move that mtime: a change deeper
        down stays refused until the top changes or the process restarts (fail closed).
        """
        if self.files or (self.refused_at is not None and _mtime(self.directory) == self.refused_at):
            return self
        fresh = replace(self)
        if not fresh.files and fresh.refused_at is not None:
            # Remembered on the kept declaration, not only on the copy: the next request reads nothing.
            object.__setattr__(self, "refused_at", fresh.refused_at)
        return fresh


def _mtime(directory: Path) -> int | None:
    try:
        return directory.stat().st_mtime_ns
    except OSError:
        return None


__all__ = [
    "MAX_ACTIONS",
    "MAX_ORDER",
    "MAX_REFRESH",
    "MAX_TEXT",
    "VIEW_ABI",
    "_ASSET",
    "ViewLet",
    "ViewSlot",
    "_bundle",
    "_parts",
    "_published",
]
