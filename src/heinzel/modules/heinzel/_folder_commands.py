"""The commands of a job that works in a folder: the same runner, record and end as for every command (ADR 0224).

What is different: they reach the one folder and nothing the Heinzels share, so they stand in nobody's way and nobody
in theirs; git can sign in at the servers of the folder's remotes; none goes on in the background, and the time of the
run is the time of each. A rehearsal works in a copy of the folder, without a network and without a sign-in.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel",
    "heinzel.modules.heinzel._command_beside",
    "heinzel.modules.heinzel._command_mark",
    "heinzel.modules.heinzel._command_models",
    "heinzel.modules.heinzel._command_start",
    "heinzel.modules.heinzel._space_record",
]

import json
import os
import secrets
import shutil
import time
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final, override

from heinzel import HeinzelError
from heinzel.modules.heinzel import _command_beside as beside
from heinzel.modules.heinzel import _command_fence as fence
from heinzel.modules.heinzel import _command_keeper as keeper
from heinzel.modules.heinzel import _folder_space as space
from heinzel.modules.heinzel._command_beside import Mark
from heinzel.modules.heinzel._command_mark import running
from heinzel.modules.heinzel._command_models import Command
from heinzel.modules.heinzel._command_start import keep
from heinzel.modules.heinzel._commands import MEMORY, MORE, PRINTED, Commands, Known, Running
from heinzel.modules.heinzel._space_record import STRANGER
from heinzel.services.core._private_control import private_write

if TYPE_CHECKING:
    from heinzel import Kernel
    from heinzel.modules.heinzel._command_may import Turn
    from heinzel.modules.heinzel._session_crud import SessionCrud

_ALPHABET: Final = "0123456789abcdefghjkmnpqrstvwxyz"
LEAST: Final = 10.0
"""Seconds a run must still have for a command to begin."""


@dataclass(slots=True)
class Works:
    """Where one run works, and how."""

    folder: Path
    """The folder its person chose; in a rehearsal the copy of it."""
    cache: Path
    """What uv, npm and others put aside, for as long as the run goes on."""
    run: str
    until: float
    """When its work is over, on the monotonic clock."""
    rehearsal: bool = False
    servers: dict[str, list[str]] = field(default_factory=dict[str, list[str]])
    """Those of the folder's remotes that its person said yes to with the folder: no command can add one."""
    new: tuple[str, ...] = ()
    """Servers that came into the folder's git settings after that yes: git signs in at none of them."""

    @property
    def left(self) -> float:
        """Seconds it may still work."""
        return self.until - time.monotonic()

    def begin(self, seconds: float) -> None:
        """Its time begins now: what it waited for its turn does not count."""
        self.until = time.monotonic() + seconds


class FolderCommands(Commands):
    """The commands of one run in a folder."""

    def __init__(
        self,
        kernel: "Kernel",
        crud: "SessionCrud",
        session: str,
        works: Works,
        fixed: "Mapping[str, str] | None" = None,
    ) -> None:
        """`works`: where, for how long, and whether it only rehearses. `fixed`: as for every command."""
        super().__init__(kernel, crud, session, fixed)
        self.works = works

    def _where(self, folder: str) -> Path:
        """Where a command begins: the folder, or one in it.

        Raises:
            HeinzelError: If that is no folder in there.
        """
        top = self.works.folder
        at = Path(os.path.realpath(top / folder))
        if at.is_relative_to(top) and at.is_dir():
            return at
        msg = f"There is no folder “{folder}” in {top}; a command begins in that folder or in one below it"
        raise HeinzelError(msg)

    @override
    def _begin(self, one: Running, turn: "Turn", going: list[Known]) -> None:
        asked, works = one.asked, self.works
        if works.left < LEAST:
            msg = "The time of this run is over; write the report now"
            raise HeinzelError(msg)
        network = asked.network and not works.rehearsal  # the command asked before a run says no
        if network and not self.online():
            msg = "Web access for commands was switched off on this Mac while this ran, so nothing more runs here"
            raise HeinzelError(msg)
        at = self._where(asked.folder)
        self._look(self.record(works.folder), going)
        name = "c-" + "".join(secrets.choice(_ALPHABET) for _ in range(10))
        place, out = self._mine / name, self._outputs(STRANGER) / f"{name}.txt"
        home, signs_in = place / "home", bool(works.servers) and network
        place.mkdir(mode=0o700)
        (home / "bin").mkdir(mode=0o700, parents=True)
        env = {
            **self._fixed,
            **space.environment(
                home, works.folder, works.cache, network=network, run=works.run, rehearsal=works.rehearsal
            ),
        }
        try:
            space.lay_out(home, signs_in=signs_in)
        except (HeinzelError, OSError):
            shutil.rmtree(place, ignore_errors=True)
            raise
        openings = space.openings(works.folder, home, works.cache, network=network, signs_in=signs_in)
        openings = replace(openings, look=(*openings.look, out))  # `cat` asks about the file it writes into
        seconds = max(1.0, min(asked.minutes * 60.0, works.left))
        about = Command(
            id=name,
            session=self._session,
            name=asked.name,
            command=asked.command,
            folder=str(at),
            started=datetime.now(UTC),
            minutes=max(1, round(seconds / 60)),
            network=network,
            **Mark(STRANGER, read=False, private=False)._asdict(),
            given=str(works.folder),
            turn=turn.id,
            alone=True,
        )
        beside.write_down(place, about)
        start: dict[str, Any] = {
            "id": name,
            "argv": fence.around(name, openings, ["/bin/bash", "-c", asked.command]),
            "env": env,
            "cwd": str(at),
            "home": str(home),
            "seconds": seconds,
            "most": PRINTED,
            "memory": MEMORY,
            "service": os.getpid(),  # this process carries out the run, and nothing of the run outlives it
            "processes": running() + MORE,
        }
        if signs_in:
            start |= {"signs": works.servers, "git": space.own_git() or "/usr/bin/git"}
        private_write(place / keeper.START, json.dumps(start))
        one.pipe = keep(place, out)
        one.about = about

    @override
    def wait(self, started: Iterable[Running], stops: Callable[[], bool], seconds: float = 0.0) -> bool:
        """Wait for all of them, as long as the run may work."""
        return super().wait(started, stops, max(LEAST, self.works.left + LEAST))

    @override
    def _goes_on(self, one: Running, going: list[Known]) -> None:
        """End it: nothing goes on without the run."""
        del going
        if one.about is not None:
            self.stop(one.about.id)
            self._finished(one)


__all__ = ["FolderCommands", "Works"]
