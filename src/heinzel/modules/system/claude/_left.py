"""What becomes of the MCP servers hz runs when hz itself is ended for good (ADR 0197).

A server hz started ends with hz, or after a while without a call (ADR 0162). When hz has no time for that, most servers
end by themselves, because their input is closed; the others would go on with the person's tokens in their hands. So one
small private file for each running server says which hz started it, which group it leads and which programs were in it
when it had begun to answer, for `npx` or a shell may be gone by the end; each with the moment it was born, no name, no
command. The background service looks at them, and ends a group whose hz is gone, with the same proof as a command a job
left (`heinzel.services.core._left_programs`).

A file of its own, which no published hz has loaded (ADR 0180).
"""

import contextlib
import json
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

from heinzel import HeinzelError
from heinzel.services.core._left_programs import born, end_group, programs_in
from heinzel.services.core._private_control import private_read, private_write


def running_beside(switches: Path) -> Path:
    """Where the files of the running servers are: beside the file of the switches, for every hz of this person."""
    return switches.parent / "running"


def note_running(folder: Path, group: int) -> Callable[[], None]:
    """Note the server that leads `group`, started by this process; the answer forgets it again.

    It is noted twice, when it starts and when it answers: by then what it started itself is there as well.
    """
    path, me = folder / f"{group}.json", os.getpid()
    said = {"pid": me, "born": born(me), "group": group, "group_born": born(group), "programs": programs_in(group)}
    with contextlib.suppress(HeinzelError, OSError):  # a server also runs where hz can't note it
        private_write(path, json.dumps(said))
    return lambda: path.unlink(missing_ok=True)


def end_left(folder: Path) -> int:
    """End the servers whose hz is gone; how many that were. A file that can't be read names nothing to end."""
    ended = 0
    for path in sorted(folder.glob("*.json")):
        try:
            said = cast("dict[str, Any]", json.loads(private_read(path)))
            owner, moment = int(said["pid"]), str(said["born"])
            group, group_born = int(said["group"]), str(said["group_born"])
            programs = {int(pid): str(moment) for pid, moment in said.get("programs", {}).items()}
        except (HeinzelError, OSError, ValueError, KeyError, TypeError, AttributeError):
            path.unlink(missing_ok=True)
            continue
        if moment and born(owner) == moment:
            continue
        left = end_group(group, group_born, programs)
        ended += left == "ended"
        if left != "still runs":  # then it is asked again in a minute
            path.unlink(missing_ok=True)
    return ended


__all__ = ["end_left", "note_running", "running_beside"]
