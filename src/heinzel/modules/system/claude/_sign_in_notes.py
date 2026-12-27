"""What hz notes about the sign-ins at remote MCP servers, without a secret: who asks for one, since when there is one.

One small file for the person, `sign-ins.json` beside their switches. The list of places reads only this; the tokens lie
in the keychain (ADR 0216).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = ["heinzel.modules.system.claude._catalogue", "heinzel.modules.system.claude._launch"]

import contextlib
import hashlib
import json
import secrets
from collections.abc import Callable, Generator
from contextlib import contextmanager
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, cast

from heinzel import HeinzelError
from heinzel.modules.system.claude._catalogue import canonical
from heinzel.modules.system.claude._launch import Launch
from heinzel.services.core._durable_state import lock_exclusive
from heinzel.services.core._private_control import private_directory, private_read, private_write


def place_of(address: str) -> str:
    """The name of a place that says nothing about it: what the page, the keychain and a sign-in call it."""
    address = canonical(address)
    return f"mcp-{hashlib.sha256(address.encode()).hexdigest()[:20]}"


@dataclass(frozen=True, slots=True)
class Entry:
    """What the file beside the keychain says of one place."""

    since: str = ""
    """When the person signed in; empty while nobody is."""
    account: str = ""
    over: bool = False
    """The maker no longer takes it."""
    wants: bool = False
    """The server asked for a sign-in."""
    closed: str = ""
    """Why hz can't sign in there, found out at a press."""
    stamp: str = ""
    """Changes with every change in the keychain, so that another process reads that again."""


class SignInNotes:
    """The notes of one person, in `folder`; without one hz notes nothing."""

    def __init__(self, folder: Path | None) -> None:
        """Keep them in `folder`."""
        self._path = folder / "sign-ins.json" if folder is not None else None

    def _all(self) -> dict[str, Entry]:
        """Every place the file names.

        Raises:
            HeinzelError: If it can't be read.
        """
        if self._path is None or not self._path.exists():
            return {}
        try:
            said = cast("dict[str, dict[str, Any]]", json.loads(private_read(self._path)))
            return {place: Entry(**entry) for place, entry in said.items()}
        except (OSError, ValueError, TypeError, AttributeError) as exc:
            msg = f"hz can't read which places you are signed in at ({type(exc).__name__})"
            raise HeinzelError(msg) from None

    def entry(self, address: str) -> Entry:
        """What is known of the sign-in at `address`; an unreadable file is as good as none here, for it only shows."""
        try:
            return self._all().get(place_of(address), Entry())
        except HeinzelError:
            return Entry()

    @contextmanager
    def _alone(self, address: str = "") -> Generator[None]:
        """Keep every other thread and process from changing the sign-in at `address`, or without one the notes.

        Every place has a lock of its own, for its maker is asked meanwhile and may be slow; the one of the notes is
        held for a moment only, also inside the other.

        Raises:
            HeinzelError: If there is no place to keep one, or another one stays busy.

        Yields:
            While this thread alone may change it.
        """
        if self._path is None:
            msg = "hz has no folder to keep a sign-in in"
            raise HeinzelError(msg)
        private_directory(self._path.parent)
        name = f"sign-in-{place_of(address)}.lock" if address else "sign-ins.lock"
        with self._path.with_name(name).open("w") as handle:
            lock_exclusive(handle, "A sign-in", 45.0)
            yield

    def _note(self, address: str, change: Callable[[Entry], Entry | None]) -> None:
        """Change what the file says of one place; None takes it out."""
        with self._alone():
            entries = self._all()
            changed = change(entries.get(place_of(address), Entry()))
            entries.pop(place_of(address), None)
            if changed is not None:
                entries[place_of(address)] = replace(changed, stamp=secrets.token_hex(8))
            fields = Entry.__dataclass_fields__
            said = {place: {name: getattr(entry, name) for name in fields} for place, entry in entries.items()}
            private_write(cast("Path", self._path), json.dumps(said, ensure_ascii=False))

    def wants(self, address: str) -> None:
        """The server at `address` asked for a sign-in; where there is one, it no longer takes it."""
        entry = self.entry(address)
        if self._path is None or entry.over or (entry.wants and not entry.since):
            return
        with contextlib.suppress(HeinzelError, OSError):
            self._note(address, lambda now: replace(now, wants=True, over=bool(now.since) and now.stamp == entry.stamp))

    def try_again(self, address: str) -> None:
        """The person wants the server at `address` asked again, whatever it said before."""
        if self._path is None or not self.entry(address).wants:
            return
        with contextlib.suppress(HeinzelError, OSError):
            self._note(address, lambda entry: replace(entry, wants=False))

    def waits(self, launch: Launch) -> bool:
        """Whether the server of `launch` is not to be asked before the person signs in."""
        if launch.transport != "http" or any(name.lower() == "authorization" for name in launch.headers):
            return False
        entry = self.entry(launch.url)
        return entry.over or (entry.wants and not entry.since)

    def closed(self, address: str, why: str) -> None:
        """Hz can't sign in at `address`, and why."""
        with contextlib.suppress(HeinzelError, OSError):
            self._note(address, lambda entry: replace(entry, closed=why))


__all__ = ["Entry", "SignInNotes", "place_of"]
