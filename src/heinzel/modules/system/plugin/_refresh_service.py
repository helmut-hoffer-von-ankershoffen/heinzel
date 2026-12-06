"""Updating one plugin from its local checkout or folder, on a person's request (ADR 0116, amended).

A part of `PluginService`, which it extends; the checks on the checkout are in `_refresh`.
"""

__lazy_modules__ = ["heinzel.modules.system.plugin"]

import json
import shlex
from importlib.metadata import Distribution
from pathlib import Path
from typing import Any, Literal, cast
from urllib.parse import unquote, urlsplit

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

from heinzel import HeinzelError
from heinzel.kernel import CorePin, Installation
from heinzel.modules.system.plugin import _refresh
from heinzel.modules.system.plugin._models import PluginChange, PluginInfo
from heinzel.modules.system.plugin._refresh_models import PluginRefresh


def _refresh_source_block(name: str, pin: CorePin) -> "_refresh.Blocked | None":
    """Why a source that is no checkout or folder on this machine can't be refreshed here; None for a folder."""
    if pin.kind == "index":
        return _refresh.Blocked(
            f"{name} comes from the package index.", "`hz system update` moves it; automatic updates do too."
        )
    if pin.git is not None:
        follows = pin.kind in {"ref", "default"}
        return _refresh.Blocked(
            f"{name} is installed from {pin.git}, a repository on the network, not a checkout here.",
            "`hz system update` moves it along its branch."
            if follows
            else f"Install the commit you want: hz system plugin add {shlex.quote(pin.git)}@REF",
        )
    if pin.kind != "local":
        return _refresh.Blocked(
            f"{name} is installed from a link, which has no place to update from.",
            "Install it again from the link or repository you want: hz system plugin add SOURCE",
        )
    return None


class RefreshesPlugins:
    """The refresh of a plugin installed from a checkout or folder; what it needs of the rest is declared here."""

    _installation: Installation

    def _host_list(self, *, plugins_only: bool = True) -> list[PluginInfo]:
        """The installed plugins, read from the tool folder."""
        raise NotImplementedError

    def _host_distributions(self) -> list[Distribution]:
        """The distributions of the tool folder."""
        raise NotImplementedError

    def _git_environment(self) -> dict[str, str]:
        """The environment git runs in, with the person's credentials."""
        raise NotImplementedError

    def add(self, spec: str, *, confirm: bool = False, with_recommended: bool = True) -> PluginChange:
        """Install `spec`, as `hz system plugin add` does."""
        raise NotImplementedError

    def develop(self, path: Path) -> PluginChange:
        """Install the plugin in a folder, as `hz system plugin develop` does."""
        raise NotImplementedError

    def refresh(self, distribution: str, *, preview: bool = False) -> PluginRefresh:
        """Update one plugin installed from a git checkout or a folder on this machine, on a person's request.

        A git checkout is fetched and fast-forwarded only when its tree is clean and its branch tracks a remote
        branch; a folder is read as it is. Then the plugin is installed again from it. `preview` changes nothing
        and says whether that would work. Automatic updates never do this (ADR 0116).

        Raises:
            HeinzelError: If the plugin isn't installed from such a source, or the update is blocked (the reason and
                the fix are the message); with `preview` a block is the result instead.
        """
        name = canonicalize_name(distribution)
        pin = next(
            (p for p in self._installation.plugin_pins() if canonicalize_name(Requirement(p.requirement).name) == name),
            None,
        )
        if pin is None:
            msg = f"{distribution} is not installed with Heinzelmännchen."
            raise HeinzelError(msg)
        installed = next((p for p in self._host_list() if canonicalize_name(p.distribution) == name), None)
        before = installed.revision if installed else None
        blocked = self._refresh_blocked(name, pin)
        if isinstance(blocked, _refresh.Blocked):
            return self._refresh_result(name, "blocked", pin, blocked, preview=preview)
        if isinstance(blocked, Path):
            return self._refresh_checkout(name, pin, blocked, before, preview=preview)
        if preview:
            return self._refresh_result(name, "ready", pin, None)
        self.develop(Path(str(pin.ref)))
        return self._refresh_result(name, "updated", pin, None)

    def _refresh_checkout(
        self, name: str, pin: CorePin, path: Path, before: str | None, *, preview: bool
    ) -> PluginRefresh:
        """Fast-forward the checkout at `path` and install `name` again from it."""
        ready = _refresh.inspect(path)
        if isinstance(ready, _refresh.Blocked):
            return self._refresh_result(name, "blocked", pin, ready, preview=preview)
        if preview:
            return self._refresh_result(name, "ready", pin, None, before=before, after=ready.head)
        moved = _refresh.advance(path, ready, self._git_environment())
        if isinstance(moved, _refresh.Blocked):
            return self._refresh_result(name, "blocked", pin, moved, preview=preview)
        if before is not None and moved == before:
            return self._refresh_result(name, "current", pin, None, before=before, after=moved)
        self.add(pin.source_at(moved), confirm=True, with_recommended=False)
        return self._refresh_result(name, "updated", pin, None, before=before, after=moved)

    def _refresh_blocked(self, name: str, pin: CorePin) -> "_refresh.Blocked | Path | None":
        """Why `pin` can't be refreshed, or the checkout path of a git source; None for a plain folder."""
        if pin.git is not None and urlsplit(pin.git).scheme == "file":
            return Path(unquote(urlsplit(pin.git).path))
        if (blocked := _refresh_source_block(name, pin)) is not None:
            return blocked
        return self._folder_block(name, Path(str(pin.ref)))

    def _folder_block(self, name: str, folder: Path) -> "_refresh.Blocked | None":
        """Why the folder `name` is installed from can't be installed again; None if it can."""
        if not folder.is_dir():
            return _refresh.Blocked(
                f"{name} is installed from {folder}, which is not a folder (a kept copy, or gone).",
                f"hz system keep {shlex.quote(name)} --undo, or add the plugin again from its folder.",
            )
        if not (folder / "pyproject.toml").is_file():
            return _refresh.Blocked(f"{folder} has no pyproject.toml any more.", "Put the plugin's files back.")
        for dist in self._host_distributions():
            if canonicalize_name(dist.name) == name:
                record = cast("dict[str, Any]", json.loads(dist.read_text("direct_url.json") or "{}"))
                if cast("dict[str, Any]", record.get("dir_info") or {}).get("editable") is True:
                    return _refresh.Blocked(
                        f"{name} is installed editable from {folder}: it already runs that folder's files.",
                        "Restart hz to load your changes.",
                    )
        return None

    @staticmethod
    def _refresh_result(  # noqa: PLR0913 - one result, each fact by keyword
        name: str,
        state: Literal["ready", "blocked", "current", "updated"],
        pin: CorePin,
        blocked: "_refresh.Blocked | None",
        *,
        preview: bool = False,
        before: str | None = None,
        after: str | None = None,
    ) -> PluginRefresh:
        """The answer; a block is raised unless it is only a preview.

        Raises:
            HeinzelError: If it is blocked and not a preview.
        """
        if blocked is not None and not preview:
            msg = f"{blocked.reason} {blocked.fix}"
            raise HeinzelError(msg)
        source: Literal["git", "folder", "other"] = (
            "git" if pin.git is not None else "folder" if pin.kind == "local" else "other"
        )
        message = {
            "ready": f"{name} can be updated from its {source}.",
            "current": f"{name} is already at the newest commit of its checkout.",
            "updated": f"Updated {name} from its {source}. Restart hz to load it.",
            "blocked": blocked.reason if blocked else "",
        }[state]
        return PluginRefresh(
            distribution=name,
            state=state,
            source=source,
            message=message,
            reason=blocked.reason if blocked else None,
            fix=blocked.fix if blocked else None,
            installed=before[:12] if before else None,
            available=after[:12] if after else None,
            restart_required=state == "updated",
        )
