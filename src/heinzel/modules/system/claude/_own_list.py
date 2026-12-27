"""The places a person put on their list themselves, and what they took off it (ADR 0216).

A small private file beside the switches: the name and address of each place they connected or added, which of Codex's
servers they switched on, and which places they removed. A place that Claude's or Codex's own settings bring is only
hidden here; nothing is changed there. No secret is in it: an address that carries one is refused.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.system.claude._catalogue",
    "heinzel.modules.system.claude._entry_keys",
]

import json
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path
from typing import Any, cast
from urllib.parse import urlsplit

from pydantic import BaseModel, Field, ValidationError

from heinzel import HeinzelError
from heinzel.kernel import clean_text
from heinzel.modules.system.claude._catalogue import canonical, offer_at
from heinzel.modules.system.claude._entry_keys import keys_in_address
from heinzel.services.core._durable_state import lock_exclusive
from heinzel.services.core._private_control import private_directory, private_read, private_write

FILE = "places.json"
MOST = 100
_LONGEST = 2000


class Mine(BaseModel):
    """One place the person connected or added."""

    name: str = Field(min_length=1, max_length=60)
    address: str = Field(max_length=_LONGEST)


class Places(BaseModel):
    """The file's content."""

    version: int = 1
    mine: list[Mine] = Field(default_factory=list[Mine], max_length=MOST)
    switched_on: list[str] = Field(default_factory=list[str], description="Places of Codex the person switched on.")
    hidden: dict[str, str] = Field(default_factory=dict[str, str], description="What the person removed, with names.")


class OwnList:
    """Reads and changes the file; None as `folder` has an empty list and takes nothing."""

    def __init__(self, folder: Path | None) -> None:
        """Keep the list in `folder`."""
        self._path = folder / FILE if folder is not None else None

    def _loaded(self) -> Places:
        """The list as the file has it, an empty one before there is a file.

        Raises:
            HeinzelError: If the file can't be read.
        """
        if self._path is None or not self._path.exists():
            return Places()
        try:
            return Places.model_validate(json.loads(private_read(self._path)))
        except (OSError, ValueError, ValidationError) as exc:
            msg = f"hz can't read your own list of places ({type(exc).__name__}); nothing was changed"
            raise HeinzelError(msg) from None

    def read(self) -> Places:
        """The list; an unreadable one names nothing, so nothing in it is used."""
        try:
            return self._loaded()
        except HeinzelError:
            return Places()

    @contextmanager
    def change(self) -> Generator[Places]:
        """Change the list in place while nobody else does.

        Raises:
            HeinzelError: If it can't be read or written.

        Yields:
            The list to change.
        """
        if self._path is None:
            msg = "hz has no folder to keep your list of places in"
            raise HeinzelError(msg)
        private_directory(self._path.parent)
        with self._path.with_suffix(".lock").open("w") as handle:
            lock_exclusive(handle, "Your list of places")
            places = self._loaded()
            yield places
            private_write(self._path, places.model_dump_json(indent=1))


def usable_address(given: str) -> str:
    """An address the person typed, as hz keeps it.

    Raises:
        HeinzelError: If it is no plain https address, or carries a key.
    """
    address = given.strip()
    if "://" not in address:
        address = f"https://{address}"
    try:
        parts = urlsplit(address)
        fine = "." in (parts.hostname or "") and parts.port != 0
    except ValueError:
        fine, parts = False, urlsplit("")
    if not fine or parts.scheme != "https" or len(address) > _LONGEST or not address.isascii() or " " in address:
        msg = "That is no address of an MCP server. It begins with https:// and stands on the page of its maker"
        raise HeinzelError(msg)
    if parts.username or parts.password or any(keys_in_address(address)):
        msg = (
            "There is a key in that address, and hz's list is no safe place for one. Add the address without it; "
            "hz then asks you to sign in"
        )
        raise HeinzelError(msg)
    return canonical(address.partition("#")[0])


def usable_name(given: str | None, address: str, taken: set[str]) -> str:
    """A name for the place at `address` that no other one has: as given, as hz knows it, or from its address."""
    offer = offer_at(address)
    name = " ".join(clean_text(given or "").split())[:40] or (offer.name if offer else "") or _from(address)
    tried, count = name, 2
    while tried.lower() in taken:
        tried, count = f"{name} {count}", count + 1
    return tried


def _from(address: str) -> str:
    """`mcp.library.example/v1` gives "Library"."""
    parts = (urlsplit(address).hostname or "").split(".")
    named = [part for part in parts[:-1] if part not in {"mcp", "www", "api", "server", "app"}] or parts
    return named[-1].replace("-", " ").title()


def codex_entry(given: dict[str, Any]) -> dict[str, Any] | None:
    """A server of Codex's settings in the form Claude's have; None if it is off there, or none hz can use."""
    if given.get("enabled") is False:
        return None
    if isinstance(given.get("url"), str):
        plain, named = given.get("http_headers"), given.get("env_http_headers")
        headers: dict[str, object] = {
            **(cast("dict[str, object]", plain) if isinstance(plain, dict) else {}),
            **{
                name: f"${{{value}}}"
                for name, value in (cast("dict[str, object]", named).items() if isinstance(named, dict) else ())
            },
        }
        if isinstance(token := given.get("bearer_token_env_var"), str):
            headers["Authorization"] = f"Bearer ${{{token}}}"
        return {"type": "http", "url": given["url"], **({"headers": headers} if headers else {})}
    if isinstance(given.get("command"), str):
        return {name: given[name] for name in ("command", "args", "env") if name in given}
    return None


__all__ = ["Mine", "OwnList", "Places", "codex_entry", "usable_address", "usable_name"]
