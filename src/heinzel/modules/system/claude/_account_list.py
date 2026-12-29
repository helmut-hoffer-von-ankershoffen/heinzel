"""What hz remembers of the connectors in the person's Claude account: names and marks, nothing they hold (ADR 0216).

One small private file: how each connector is called, its host, whether it works there, and the names of its tools with
the marks their makers gave them. An address is kept as the digest every place goes by, for one the person typed into
Claude may carry a key. No account, no address of a person, no description and no answer is in it.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.system.claude._account_session",
    "heinzel.modules.system.claude._known_lists",
    "heinzel.modules.system.claude._sign_in_notes",
]

import json
import re
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, Final, Literal, cast
from urllib.parse import urlsplit

from pydantic import BaseModel, Field, ValidationError

from heinzel import HeinzelError
from heinzel.kernel import clean_text
from heinzel.modules.system.claude._account_session import ACCOUNT, called
from heinzel.modules.system.claude._known_lists import read_owned, write_owned
from heinzel.modules.system.claude._sign_in_notes import place_of

FILE: Final = "account.json"
MOST: Final = 200
_MOST_TOOLS: Final = 1000
_TOOL: Final = re.compile(r"[A-Za-z0-9_./-]{1,300}")
"""What MCP lets a tool be called."""

Standing = Literal["never", "ok", "not-installed", "signed-out", "too-old", "no-answer"]
"""What came of asking the account the last time."""
SAYS: Final[dict[Standing, str]] = {
    "never": "hz has not asked your Claude account yet.",
    "ok": "",
    "not-installed": "Claude Code is not installed.",
    "signed-out": "Sign in to Claude on this Mac.",
    "too-old": "Update Claude Code.",
    "no-answer": "Claude did not answer. Try again.",
}


class Marked(BaseModel):
    """One tool by its name, as Claude Code lists it."""

    name: str = Field(max_length=300)
    looks: bool = False
    """Whether its maker marks it as one that only reads, and not as one that destroys."""


class Connector(BaseModel):
    """One connector of the account."""

    server: str = Field(max_length=300, description="Its name in Claude Code, `claude.ai Gmail`.")
    place: str = Field(max_length=40, description="The digest of its address.")
    host: str = Field(max_length=300, description="`https://host`.")
    state: Literal["connected", "needs-sign-in", "unreachable"]
    tools: list[Marked] = Field(default_factory=list[Marked])

    @property
    def name(self) -> str:
        """What the person called it."""
        return self.server.removeprefix(ACCOUNT)

    def allowed(self) -> tuple[str, ...]:
        """The full names of its tools that only look; none that a tool which changes something has, too.

        Claude Code writes `a.b` and `a_b` the same way.
        """
        changing = {called(self.server, tool.name) for tool in self.tools if not tool.looks}
        looks = dict.fromkeys(called(self.server, tool.name) for tool in self.tools if tool.looks)
        return tuple(name for name in looks if name not in changing)


class Account(BaseModel):
    """The file's content."""

    version: int = 1
    taken: float = 0.0
    standing: Standing = "never"
    connectors: list[Connector] = Field(default_factory=list[Connector])

    def of(self, server: str) -> Connector | None:
        """The connector Claude Code calls `server`."""
        return next((each for each in self.connectors if each.server == server), None)


def connector_of(row: dict[str, Any]) -> Connector | None:
    """One row of Claude Code's list as hz keeps it; None for one hz can't tell apart by a name and an address."""
    server, config, status = str(row.get("name", "")), row.get("config"), row.get("status")
    url = cast("dict[str, Any]", config).get("url") if isinstance(config, dict) else None
    if not isinstance(url, str) or clean_text(server) != server or not server.removeprefix(ACCOUNT).strip():
        return None
    try:
        parts = urlsplit(url)
        host = f"https://{parts.hostname}" + (f":{parts.port}" if parts.port else "")
    except ValueError:
        return None
    if parts.scheme != "https" or not parts.hostname:
        return None
    listed = row.get("tools")
    rows = cast("list[object]", listed) if isinstance(listed, list) else []
    tools = [mark for each in rows if (mark := _marked(each)) is not None]
    try:
        return Connector(
            server=server,
            place=place_of(url),
            host=host,
            state="connected"
            if status == "connected"
            else "needs-sign-in"
            if status == "needs-auth"
            else "unreachable",
            tools=tools[:_MOST_TOOLS],
        )
    except ValidationError:
        return None


def _marked(row: object) -> Marked | None:
    if not isinstance(row, dict):
        return None
    tool = cast("dict[str, Any]", row)
    name, marks = tool.get("name"), tool.get("annotations")
    said = cast("dict[str, Any]", marks) if isinstance(marks, dict) else {}
    if not isinstance(name, str) or _TOOL.fullmatch(name) is None:
        return None
    return Marked(name=name, looks=said.get("readOnly") is True and said.get("destructive") in (None, False))


def connectors_of(rows: list[dict[str, Any]]) -> list[Connector]:
    """The connectors in Claude Code's list, one for each address and each name among its tools."""
    found: dict[str, Connector] = {}
    spaces = set[str]()
    for connector in filter(None, map(connector_of, rows[:MOST])):
        space = called(connector.server, "")
        if connector.place not in found and space not in spaces:
            found[connector.place] = connector
            spaces.add(space)
    return list(found.values())


class AccountFile:
    """The file in `folder`; None remembers it in memory only."""

    def __init__(self, folder: Path | None, now: Callable[[], float] = time.time) -> None:
        """Keep it in `folder`."""
        self._path = folder / FILE if folder is not None else None
        self._kept = Account()
        self._stands: tuple[int, int, int] | None = None
        self.now = now

    def read(self) -> Account:
        """What hz remembers; an unreadable file is as good as none."""
        if self._path is None:
            return self._kept
        try:
            info = self._path.stat()
            stands = (info.st_mtime_ns, info.st_size, info.st_ino)
            if stands != self._stands:  # another process of hz may have written it
                self._kept, self._stands = Account.model_validate(json.loads(read_owned(self._path))), stands
        except (HeinzelError, OSError, ValueError):
            return Account()
        return self._kept

    def write(self, standing: Standing, connectors: list[Connector] | None = None) -> Account:
        """Remember how the account stands now; without `connectors` those of before stay."""
        kept = self.read().connectors if connectors is None else connectors
        self._kept = Account(taken=self.now(), standing=standing, connectors=kept)
        if self._path is not None:
            write_owned(self._path, self._kept.model_dump_json().encode())
        return self._kept


__all__ = ["FILE", "SAYS", "Account", "AccountFile", "Connector", "Marked", "Standing", "connectors_of"]
